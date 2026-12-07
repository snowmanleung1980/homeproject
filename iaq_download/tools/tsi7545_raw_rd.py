#!/usr/bin/env python3
"""Minimal Windows raw probe for TSI 7545.

This sends one identify read:
  OUT 02 00 08 00 00 00 07 00
then attempts one bulk IN read on EP 0x82.

Designed for Windows with PyUSB + libusb backend.
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Optional

import usb.core
import usb.util

try:
    import libusb_package
except ImportError:  # pragma: no cover - handled at runtime for operator clarity.
    libusb_package = None


VID = 0x0894
PID = 0x0008
EP_OUT = 0x02
EP_IN = 0x82
DEFAULT_IN_SIZE = 64
DEFAULT_TIMEOUT_MS = 2000
IDENTIFY_RD = bytes.fromhex("02 00 08 00 00 00 07 00")

# The pcap only showed standard USB enumeration control traffic before the first
# identify read. Keep this toggle here so one edit can enable a vendor control
# experiment later if needed, but leave it off for the first run.
USE_OPTIONAL_VENDOR_CONTROL = False


def _hex_bytes(data: bytes) -> str:
    return " ".join(f"{b:02x}" for b in data)


def _timestamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _get_backend():
    if libusb_package is None:
        return None
    return libusb_package.get_libusb1_backend()


def open_device() -> usb.core.Device:
    backend = _get_backend()
    dev = usb.core.find(idVendor=VID, idProduct=PID, backend=backend)
    if dev is None:
        raise RuntimeError(
            "TSI 7545 not found. Confirm 0894:0008 is plugged into this HP laptop."
        )
    return dev


def prepare_device(dev: usb.core.Device) -> None:
    try:
        dev.set_configuration()
    except usb.core.USBError as exc:
        # On Windows the device may already be configured; ignore that case.
        if "busy" not in str(exc).lower():
            raise

    cfg = dev.get_active_configuration()
    intf = cfg[(0, 0)]
    # libusb on Windows/WinUSB does not implement kernel-driver queries.
    try:
        if dev.is_kernel_driver_active(intf.bInterfaceNumber):
            dev.detach_kernel_driver(intf.bInterfaceNumber)
    except (NotImplementedError, usb.core.USBError):
        pass
    usb.util.claim_interface(dev, intf.bInterfaceNumber)


def optional_vendor_control(dev: usb.core.Device, timeout_ms: int) -> Optional[int]:
    if not USE_OPTIONAL_VENDOR_CONTROL:
        return None

    # Placeholder only. The current pcap analysis did not identify a required
    # vendor control before the first RD. Adjust these values if a future capture
    # proves one is needed.
    bm_request_type = 0x40
    b_request = 0x00
    w_value = 0x0000
    w_index = 0x0000
    payload = b""
    return dev.ctrl_transfer(
        bm_request_type,
        b_request,
        w_value,
        w_index,
        payload,
        timeout=timeout_ms,
    )


def run_probe(read_size: int, timeout_ms: int) -> int:
    dev = None
    interface_number = 0
    try:
        dev = open_device()
        prepare_device(dev)
        interface_number = dev.get_active_configuration()[(0, 0)].bInterfaceNumber

        print(f"[{_timestamp()}] device: {VID:04x}:{PID:04x}")
        print(f"[{_timestamp()}] optional_vendor_control: {USE_OPTIONAL_VENDOR_CONTROL}")
        print(f"[{_timestamp()}] OUT payload ({len(IDENTIFY_RD)} bytes): {_hex_bytes(IDENTIFY_RD)}")

        if USE_OPTIONAL_VENDOR_CONTROL:
            t0 = time.perf_counter()
            ctrl_ret = optional_vendor_control(dev, timeout_ms)
            ctrl_ms = (time.perf_counter() - t0) * 1000.0
            print(f"[{_timestamp()}] CTRL ret={ctrl_ret} time_ms={ctrl_ms:.2f}")

        t0 = time.perf_counter()
        out_ret = dev.write(EP_OUT, IDENTIFY_RD, timeout=timeout_ms)
        out_ms = (time.perf_counter() - t0) * 1000.0
        print(f"[{_timestamp()}] BULK OUT ret={out_ret} time_ms={out_ms:.2f}")

        t0 = time.perf_counter()
        in_data = dev.read(EP_IN, read_size, timeout=timeout_ms)
        in_ms = (time.perf_counter() - t0) * 1000.0
        in_bytes = bytes(in_data)
        print(f"[{_timestamp()}] BULK IN ret={len(in_bytes)} time_ms={in_ms:.2f}")
        print(f"[{_timestamp()}] BULK IN hex: {_hex_bytes(in_bytes)}")
        return 0
    except usb.core.USBError as exc:
        print(f"[{_timestamp()}] USBError: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"[{_timestamp()}] {exc}", file=sys.stderr)
        return 3
    finally:
        if dev is not None:
            try:
                usb.util.release_interface(dev, interface_number)
            except Exception:
                pass
            usb.util.dispose_resources(dev)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Minimal TSI 7545 raw identify probe")
    parser.add_argument(
        "--read-size",
        type=int,
        default=DEFAULT_IN_SIZE,
        choices=(64, 512),
        help="bulk IN read size to request (default: 64)",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=DEFAULT_TIMEOUT_MS,
        help="USB timeout in milliseconds (default: 2000)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return run_probe(read_size=args.read_size, timeout_ms=args.timeout_ms)


if __name__ == "__main__":
    raise SystemExit(main())
