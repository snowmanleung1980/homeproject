#!/usr/bin/env python3
"""Windows full download for TSI 7545 (VID 0894 PID 0008) via WinUSB/pyusb.

Mirrors android-web-downloader/src/tsi7545 protocol (identify → catalog 0..99 →
PREP+RD 0x2020 per record → one CSV per occupied log). Does not touch Android.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

# Packed Y-2000 / M / D / h / m / s at end of each 512-byte record body (LogDat2 Date/Time).
RECORD_TIME_OFFSET = 496

import usb.core
import usb.util

try:
    import libusb_package
except ImportError:  # pragma: no cover
    libusb_package = None

VID = 0x0894
PID = 0x0008
EP_OUT = 0x02
EP_IN = 0x82
MAX_PACKET = 64

REG_SERIAL = 0x0007
REG_MODEL = 0x0008
REG_FW = 0x2070
REG_LOG_HEADER = 0x2010
REG_LOG_RECORD = 0x2020

EMPTY_OCCUPANCY = 0xFFFFFFFF
CATALOG_MAX_INDEX = 99
RECORD_BODY_BYTES = 512
SENTINEL_F32_BITS = 0x6258D719
SENTINEL_APPROX = 1e21


@dataclass
class Frame:
    cmd: int
    length: int
    status: int
    reg: Optional[int]
    payload: bytes
    raw: bytes


@dataclass
class DeviceIdentity:
    model: str
    serial: str
    firmware: str


@dataclass
class LogHeader:
    log_index: int
    name: str
    occupied: bool
    occupancy_id: int
    size_like: int
    raw_body: bytes = field(default=b"", repr=False)
    # Optional meta decoded from header when known (may be empty offline).
    start_time: Optional[datetime] = None
    duration_seconds: Optional[int] = None
    interval_seconds: Optional[int] = None


@dataclass
class ChannelSample:
    co2_ppm: Optional[float] = None
    temp_f: Optional[float] = None
    temp_c: Optional[float] = None
    humidity_like: Optional[float] = None
    humidity_pct: Optional[float] = None
    sample_time: Optional[datetime] = None
    extras: list = field(default_factory=list)


@dataclass
class LogRecord:
    log_index: int
    record_index: int
    body: bytes
    channels: ChannelSample


@dataclass
class DownloadedLog:
    header: LogHeader
    records: list[LogRecord]
    partial: bool
    stop_reason: str
    error_message: Optional[str] = None


class Tsi7545Transport:
    def __init__(self, timeout_ms: int = 8000):
        self.timeout_ms = timeout_ms
        self.dev: Optional[usb.core.Device] = None
        self.iface = 0
        self._buf = bytearray()

    def open(self) -> None:
        backend = None
        if libusb_package is not None:
            backend = libusb_package.get_libusb1_backend()
        self.dev = usb.core.find(idVendor=VID, idProduct=PID, backend=backend)
        if self.dev is None:
            raise RuntimeError("TSI 7545 not found (0894:0008). Confirm WinUSB + plug.")
        try:
            self.dev.set_configuration()
        except usb.core.USBError as exc:
            if "busy" not in str(exc).lower() and "configured" not in str(exc).lower():
                raise
        cfg = self.dev.get_active_configuration()
        intf = cfg[(0, 0)]
        self.iface = intf.bInterfaceNumber
        try:
            if self.dev.is_kernel_driver_active(self.iface):
                self.dev.detach_kernel_driver(self.iface)
        except (NotImplementedError, usb.core.USBError):
            pass
        usb.util.claim_interface(self.dev, self.iface)
        try:
            self.dev.clear_halt(EP_OUT)
            self.dev.clear_halt(EP_IN)
        except usb.core.USBError:
            pass
        self.drain_in(0.5)
        self._buf.clear()

    def close(self) -> None:
        if self.dev is None:
            return
        try:
            usb.util.release_interface(self.dev, self.iface)
        except Exception:
            pass
        usb.util.dispose_resources(self.dev)
        self.dev = None

    def drain_in(self, seconds: float) -> int:
        """Discard pending IN bytes (stale ACKs / prior-session lag)."""
        assert self.dev is not None
        total = 0
        deadline = time.perf_counter() + seconds
        while time.perf_counter() < deadline:
            try:
                chunk = self._read_chunk(100)
            except usb.core.USBError:
                continue
            if chunk:
                total += len(chunk)
        self._buf.clear()
        return total

    def swallow_short_acks(self, seconds: float = 0.2) -> int:
        """After SEL/PREP, consume only length==6 control/ACK frames."""
        assert self.dev is not None
        skipped = 0
        deadline = time.perf_counter() + seconds
        while time.perf_counter() < deadline:
            try:
                chunk = self._read_chunk(80)
            except usb.core.USBError:
                continue
            if not chunk:
                continue
            self._buf.extend(chunk)
            while len(self._buf) >= 6:
                length = struct.unpack_from("<H", self._buf, 2)[0]
                if length == 6 and len(self._buf) >= 6:
                    del self._buf[:6]
                    skipped += 1
                    continue
                # Non-ACK data arrived early — leave it for the next RD reassembly.
                return skipped
            # Incomplete header — keep waiting briefly.
        return skipped

    def transfer_out(self, data: bytes) -> None:
        assert self.dev is not None
        offset = 0
        while offset < len(data):
            chunk = data[offset : offset + MAX_PACKET]
            n = self.dev.write(EP_OUT, chunk, timeout=self.timeout_ms)
            if n != len(chunk):
                raise usb.core.USBError(f"bulk OUT short write {n}/{len(chunk)}")
            offset += n

    def _read_chunk(self, timeout_ms: int, size: int = 1024) -> bytes:
        assert self.dev is not None
        data = self.dev.read(EP_IN, size, timeout=timeout_ms)
        return bytes(data)

    def request_frame(
        self,
        out: bytes,
        timeout_ms: Optional[int] = None,
        expect_reg: Optional[int] = None,
    ) -> Frame:
        """OUT then reassemble IN data frame; skip short ACKs; optionally match reg.

        WinUSB sessions often return status=3/6 ACKs (sometimes with a 2-byte reg
        tail in the same URB) before the real 0x2010/0x2020 payload. Re-OUT a few
        times while skipping those ACKs, then keep reading until the full frame
        length is buffered.
        """
        timeout = timeout_ms if timeout_ms is not None else self.timeout_ms
        deadline = time.perf_counter() + (timeout / 1000.0)
        outs_sent = 0
        max_outs = 6
        self._buf.clear()
        self.transfer_out(out)
        outs_sent += 1
        last_progress = time.perf_counter()
        assembling = False

        while time.perf_counter() < deadline:
            remaining_ms = max(50, int((deadline - time.perf_counter()) * 1000))
            try:
                chunk = self._read_chunk(min(remaining_ms, 500))
            except usb.core.USBError as exc:
                if "timeout" in str(exc).lower() or getattr(exc, "errno", None) in (110, 10060):
                    if (
                        not assembling
                        and not self._buf
                        and outs_sent < max_outs
                        and (time.perf_counter() - last_progress) > 0.25
                    ):
                        time.sleep(0.2)
                        try:
                            self.transfer_out(out)
                            outs_sent += 1
                            last_progress = time.perf_counter()
                        except usb.core.USBError:
                            pass
                    continue
                raise
            if not chunk:
                continue
            last_progress = time.perf_counter()
            self._buf.extend(chunk)
            while True:
                frame = self._try_pop_frame()
                if frame is None:
                    # Partial large frame buffered?
                    if len(self._buf) >= 6:
                        length = struct.unpack_from("<H", self._buf, 2)[0]
                        if 8 <= length <= 8192 and len(self._buf) < length:
                            assembling = True
                    break
                if frame.length == 6:
                    # Short ACK (status 3 or 6). Wait briefly then re-OUT —
                    # immediate re-clock floods the device and prevents the
                    # real 0x2010/0x2020 payload from arriving.
                    if not assembling and outs_sent < max_outs:
                        time.sleep(0.2)
                        try:
                            self.transfer_out(out)
                            outs_sent += 1
                            last_progress = time.perf_counter()
                        except usb.core.USBError:
                            pass
                    continue
                if expect_reg is not None and frame.reg is not None and frame.reg != expect_reg:
                    if outs_sent < max_outs:
                        self.transfer_out(out)
                        outs_sent += 1
                        last_progress = time.perf_counter()
                    continue
                return frame
        raise TimeoutError(
            f"bulk IN frame timeout after OUT {out.hex()} expect_reg={expect_reg} outs={outs_sent}"
        )

    def _try_pop_frame(self) -> Optional[Frame]:
        while True:
            if len(self._buf) < 6:
                if 0 < len(self._buf) < 6:
                    cmd_guess = (
                        struct.unpack_from("<H", self._buf, 0)[0]
                        if len(self._buf) >= 2
                        else 0xFFFF
                    )
                    if cmd_guess not in (0x0001, 0x0002, 0x001C):
                        self._buf.clear()
                return None

            cmd = struct.unpack_from("<H", self._buf, 0)[0]
            if cmd not in (0x0001, 0x0002, 0x001C):
                # Drop orphan tails like 10 20 / 70 20 left after 8-byte ACK URBs.
                del self._buf[0]
                continue

            length = struct.unpack_from("<H", self._buf, 2)[0]
            if length < 6 or length > 8192:
                del self._buf[0]
                continue
            if len(self._buf) < length:
                return None
            raw = bytes(self._buf[:length])
            del self._buf[:length]
            cmd, length, status = struct.unpack_from("<HHH", raw, 0)
            reg = struct.unpack_from("<H", raw, 6)[0] if length >= 8 else None
            payload = raw[8:length] if length >= 8 else b""
            return Frame(cmd=cmd, length=length, status=status, reg=reg, payload=payload, raw=raw)


def encode_read_register(reg: int) -> bytes:
    return struct.pack("<HHHH", 0x0002, 8, 0, reg)


def encode_select_log(log_index: int) -> bytes:
    if not 0 <= log_index <= 99:
        raise ValueError(f"log_index out of range: {log_index}")
    return bytes([0x01, 0x00, 0x0B, 0x00, 0x00, 0x00, 0x10, 0x40, 0x04, 0x00, log_index & 0xFF])


def encode_prep_record(record_index: int, log_index: int) -> bytes:
    if not 0 <= log_index <= 99:
        raise ValueError(f"log_index out of range: {log_index}")
    return (
        bytes([0x01, 0x00, 0x0F, 0x00, 0x00, 0x00, 0x20, 0x40, 0x04, 0x00])
        + struct.pack("<I", record_index & 0xFFFFFFFF)
        + bytes([log_index & 0xFF])
    )


def decode_tagged_ascii(payload: bytes) -> str:
    start = 0
    if len(payload) >= 2 and struct.unpack_from("<H", payload, 0)[0] == 0x0001:
        start = 2
    data = payload[start:]
    end = data.find(b"\x00")
    if end < 0:
        end = len(data)
    return data[:end].decode("ascii", errors="replace").strip()


def strip_type_tag(payload: bytes) -> bytes:
    if len(payload) >= 2 and struct.unpack_from("<H", payload, 0)[0] == 0x0001:
        return payload[2:]
    return payload


def read_ascii_field(body: bytes, offset: int, max_len: int) -> str:
    slice_ = body[offset : offset + max_len]
    end = slice_.find(b"\x00")
    if end < 0:
        end = len(slice_)
    return slice_[:end].decode("ascii", errors="replace").strip()


def identify(transport: Tsi7545Transport, read_fw: bool = False) -> DeviceIdentity:
    # FW RD (0x2070) often returns only a short ACK on WinUSB and can desync the
    # pipeline; skip by default for download sessions.
    serial = decode_tagged_ascii(
        transport.request_frame(
            encode_read_register(REG_SERIAL), timeout_ms=5000, expect_reg=REG_SERIAL
        ).payload
    )
    model = decode_tagged_ascii(
        transport.request_frame(
            encode_read_register(REG_MODEL), timeout_ms=5000, expect_reg=REG_MODEL
        ).payload
    ) or "7545"
    fw = ""
    if read_fw:
        try:
            fw = decode_tagged_ascii(
                transport.request_frame(
                    encode_read_register(REG_FW), timeout_ms=5000, expect_reg=REG_FW
                ).payload
            )
        except TimeoutError:
            fw = ""
    return DeviceIdentity(model=model, serial=serial, firmware=fw)


def decode_packed_datetime(raw6: bytes) -> Optional[datetime]:
    """Decode 6-byte Y-2000,M,D,h,m,s (observed at record body+496)."""
    if len(raw6) < 6:
        return None
    y, m, d, hh, mm, ss = raw6[:6]
    try:
        if not (0 <= y <= 99 and 1 <= m <= 12 and 1 <= d <= 31 and hh < 24 and mm < 60 and ss < 60):
            return None
        return datetime(2000 + y, m, d, hh, mm, ss)
    except ValueError:
        return None


def encode_packed_datetime(dt: datetime) -> bytes:
    y = dt.year - 2000
    if not (0 <= y <= 99):
        raise ValueError(f"year out of packed range: {dt}")
    return bytes([y, dt.month, dt.day, dt.hour, dt.minute, dt.second])


def parse_log_header(log_index: int, frame: Frame) -> LogHeader:
    body = strip_type_tag(frame.payload)
    name = read_ascii_field(body, 0, 12) or f"Slot {log_index}"
    occupancy_id = struct.unpack_from("<I", body, 12)[0] if len(body) >= 16 else EMPTY_OCCUPANCY
    size_like = struct.unpack_from("<I", body, 16)[0] if len(body) >= 20 else 0
    start_time = None
    duration_seconds = None
    interval_seconds = None
    # Scan header for packed datetimes (same layout as record tail).
    for off in range(20, max(20, len(body) - 5)):
        dt = decode_packed_datetime(body[off : off + 6])
        if dt is not None and start_time is None:
            start_time = dt
    # Heuristic: three LE float32 12.0 at +40 are common; following BE-ish
    # trailing bytes 60 often appear — treat as possible interval seconds when 1..3600.
    if len(body) >= 64 and body[60:64] == bytes([0, 0, 0, 0x3C]):
        interval_seconds = 60
    elif len(body) >= 64 and body[63] in range(1, 61) and body[60:63] == b"\x00\x00\x00":
        interval_seconds = int(body[63])
    return LogHeader(
        log_index=log_index,
        name=name,
        occupied=occupancy_id != EMPTY_OCCUPANCY,
        occupancy_id=occupancy_id,
        size_like=size_like,
        raw_body=bytes(body),
        start_time=start_time,
        duration_seconds=duration_seconds,
        interval_seconds=interval_seconds,
    )


def read_log_header(transport: Tsi7545Transport, log_index: int) -> LogHeader:
    # SEL, swallow its ACK (+ orphan tails), then RD 0x2010 with retries.
    transport.transfer_out(encode_select_log(log_index))
    transport.swallow_short_acks(0.25)
    transport._buf.clear()
    frame = transport.request_frame(
        encode_read_register(REG_LOG_HEADER),
        timeout_ms=15000,
        expect_reg=REG_LOG_HEADER,
    )
    return parse_log_header(log_index, frame)


def decode_record_body(body: bytes) -> ChannelSample:
    sample = ChannelSample()
    view = memoryview(body)
    pairs: list[dict] = []
    for offset in range(0, len(body) - 7, 8):
        bits = struct.unpack_from("<I", view, offset)[0]
        flag = struct.unpack_from("<I", view, offset + 4)[0]
        if bits == SENTINEL_F32_BITS and flag == 0:
            continue
        value = struct.unpack_from("<f", view, offset)[0]
        if not (value == value) or abs(value) >= SENTINEL_APPROX * 0.5:  # NaN or sentinel-ish
            continue
        pairs.append({"offset": offset, "value": value, "flag": flag})

    # Flag map varies by firmware; also use magnitude heuristics.
    for p in pairs:
        v, flag = p["value"], p["flag"]
        if sample.co2_ppm is None and (flag in (0x00010202, 0x00010002) and 200 <= v <= 10000):
            sample.co2_ppm = v
        elif sample.temp_f is None and (flag in (0x00010102, 0x00010002) and 40 <= v <= 120):
            sample.temp_f = v
        elif sample.humidity_like is None and (flag == 0x00010002 and 0 < v < 2):
            sample.humidity_like = v
        else:
            sample.extras.append(
                {"offset": p["offset"], "value": round(v, 3), "flag": flag}
            )

    if sample.temp_f is not None:
        sample.temp_c = (sample.temp_f - 32.0) * 5.0 / 9.0
    if sample.humidity_like is not None:
        # Instrument stores RH as 0–1 fraction; LogDat2 uses %rh.
        sample.humidity_pct = (
            sample.humidity_like * 100.0 if sample.humidity_like <= 1.5 else sample.humidity_like
        )
    if len(body) >= RECORD_TIME_OFFSET + 6:
        sample.sample_time = decode_packed_datetime(body[RECORD_TIME_OFFSET : RECORD_TIME_OFFSET + 6])
    return sample


class EndOfLog(Exception):
    """Device returned status=13 on RD 0x2020 — no more records for this log."""


def read_record(
    transport: Tsi7545Transport,
    log_index: int,
    record_index: int,
    *,
    attempts: int = 8,
) -> LogRecord:
    """PREP + RD 0x2020 with explicit ACK retries (proven on WinUSB).

    A framed response with length==6 and status==13 means end-of-log on this
    stack (observed after the last valid record).
    """
    transport._buf.clear()
    transport.transfer_out(encode_prep_record(record_index, log_index))
    try:
        transport._read_chunk(250, size=2048)
    except usb.core.USBError:
        pass
    transport._buf.clear()

    out = encode_read_register(REG_LOG_RECORD)
    saw_status13 = False
    for _attempt in range(attempts):
        transport.transfer_out(out)
        time.sleep(0.12)
        try:
            chunk = transport._read_chunk(800, size=2048)
        except usb.core.USBError:
            continue
        if len(chunk) < 6:
            continue
        length = struct.unpack_from("<H", chunk, 2)[0]
        status = struct.unpack_from("<H", chunk, 4)[0]
        reg = struct.unpack_from("<H", chunk, 6)[0] if len(chunk) >= 8 else None

        if length == 6 and status == 13:
            saw_status13 = True
            continue
        if length == 522 and status == 0 and reg == REG_LOG_RECORD:
            raw = chunk[:522]
            if len(chunk) < 522:
                buf = bytearray(chunk)
                while len(buf) < 522:
                    buf.extend(transport._read_chunk(800, size=2048))
                raw = bytes(buf[:522])
            body = strip_type_tag(raw[8:522])
            if len(body) > RECORD_BODY_BYTES:
                body = body[:RECORD_BODY_BYTES]
            if len(body) < RECORD_BODY_BYTES:
                body = body + b"\x00" * (RECORD_BODY_BYTES - len(body))
            time.sleep(0.05)
            return LogRecord(
                log_index=log_index,
                record_index=record_index,
                body=body,
                channels=decode_record_body(body),
            )
        # length==6 status 3/6 ACKs — retry
        time.sleep(0.1)

    if saw_status13:
        raise EndOfLog(f"log={log_index} record={record_index} status=13")
    raise TimeoutError(
        f"record log={log_index} idx={record_index} no 0x2020 after {attempts} attempts"
    )


def survey_catalog(
    transport: Tsi7545Transport,
    max_index: int = CATALOG_MAX_INDEX,
    early_stop_empty_streak: Optional[int] = None,
) -> list[LogHeader]:
    headers: list[LogHeader] = []
    empty_streak = 0
    saw_occupied = False
    for log_index in range(0, max_index + 1):
        print(f"[catalog] log_index={log_index}", flush=True)
        header = read_log_header(transport, log_index)
        headers.append(header)
        mark = "OCCUPIED" if header.occupied else "empty"
        print(
            f"  {mark} name={header.name!r} occupancy=0x{header.occupancy_id:08x} size_like={header.size_like}",
            flush=True,
        )
        if header.occupied:
            saw_occupied = True
            empty_streak = 0
        else:
            empty_streak += 1
            if (
                early_stop_empty_streak is not None
                and saw_occupied
                and empty_streak >= early_stop_empty_streak
            ):
                print(f"[catalog] early-stop after {empty_streak} empty slots", flush=True)
                break
    return headers


def is_likely_terminal_body(body: bytes) -> bool:
    return all(b == 0 for b in body)


def download_log(
    transport: Tsi7545Transport,
    header: LogHeader,
    max_records: int = 100_000,
    expected_count: Optional[int] = None,
) -> DownloadedLog:
    if not header.occupied:
        return DownloadedLog(header=header, records=[], partial=False, stop_reason="end", error_message="empty")

    limit = expected_count if expected_count is not None else max_records
    known = expected_count is not None
    records: list[LogRecord] = []
    stop_reason = "end"
    error_message: Optional[str] = None
    partial = False

    # Re-select before pulling records (WinUSB sessions need a fresh SEL).
    try:
        transport.transfer_out(encode_select_log(header.log_index))
        transport.swallow_short_acks(0.2)
        transport._buf.clear()
        _ = read_log_header(transport, header.log_index)
    except Exception as exc:  # noqa: BLE001
        print(f"[download] re-SEL warning: {exc}", flush=True)

    for record_index in range(limit):
        print(f"[download] {header.name} record {record_index}", flush=True)
        try:
            rec = read_record(transport, header.log_index, record_index)
            if not known and records and is_likely_terminal_body(rec.body):
                stop_reason = "end"
                break
            records.append(rec)
        except EndOfLog as exc:
            stop_reason = "end"
            error_message = str(exc)
            partial = False
            break
        except Exception as exc:  # noqa: BLE001 — end-of-log discovery
            if not records:
                stop_reason = "error"
                error_message = str(exc)
                partial = False
            elif known:
                stop_reason = "error"
                error_message = str(exc)
                partial = True
            else:
                stop_reason = "end"
                error_message = str(exc)
                partial = False
            break

    if not known and len(records) >= max_records:
        stop_reason = "max"
        partial = True
    elif known and len(records) == limit:
        stop_reason = "end"
        partial = False

    print(
        f"[download] done {header.name}: {len(records)} records ({stop_reason})",
        flush=True,
    )
    return DownloadedLog(
        header=header,
        records=records,
        partial=partial,
        stop_reason=stop_reason,
        error_message=error_message,
    )


def sanitize_filename(s: str) -> str:
    s = re.sub(r"[^\w.\-]+", "_", s)
    return s.strip("_") or "x"


def csv_escape(value: str) -> str:
    if any(c in value for c in '",\n\r'):
        return '"' + value.replace('"', '""') + '"'
    return value


def test_id_from_name(name: str) -> str:
    m = re.search(r"(\d+)\s*$", name.strip())
    return m.group(1).zfill(3) if m else ""


def format_duration(seconds: int) -> str:
    if seconds < 0:
        seconds = 0
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{days}:{hours:02d}:{minutes:02d}:{secs:02d}"


def resolve_log_times(
    header: LogHeader,
    records: list[LogRecord],
) -> tuple[Optional[datetime], Optional[int], list[Optional[datetime]]]:
    """Return (start_time, duration_seconds, per-record sample times)."""
    sample_times: list[Optional[datetime]] = []
    for rec in records:
        st = rec.channels.sample_time
        if st is None and len(rec.body) >= RECORD_TIME_OFFSET + 6:
            st = decode_packed_datetime(rec.body[RECORD_TIME_OFFSET : RECORD_TIME_OFFSET + 6])
        sample_times.append(st)

    known = [t for t in sample_times if t is not None]
    start = header.start_time
    duration = header.duration_seconds

    if start is None and header.interval_seconds and known:
        # Single-point logs: LogDat2 Start = first sample − interval.
        start = known[0] - timedelta(seconds=header.interval_seconds)
    if start is None and len(known) >= 2:
        start = known[0]
    if duration is None and start is not None and known:
        duration = int((known[-1] - start).total_seconds())
        if duration < 0:
            duration = 0
    if duration is None and len(known) >= 2:
        duration = int((known[-1] - known[0]).total_seconds())
    return start, duration, sample_times


def write_logdat2_file(
    path: Path,
    identity: DeviceIdentity,
    dl: DownloadedLog,
    *,
    calibration_meter: str = "",
) -> Path:
    """Write LogDat2-like ASCII TSV (.xls extension convention)."""
    start, duration, sample_times = resolve_log_times(dl.header, dl.records)
    test_id = test_id_from_name(dl.header.name)
    notes = dl.header.name

    rows: list[tuple[datetime, float, float, float]] = []
    for rec, st in zip(dl.records, sample_times):
        ch = rec.channels
        if st is None or ch.co2_ppm is None or ch.temp_c is None or ch.humidity_pct is None:
            # Still emit row if we have channels but no time
            if ch.co2_ppm is None:
                continue
            st = st or datetime(2000, 1, 1)
        temp_c = ch.temp_c if ch.temp_c is not None else (
            (ch.temp_f - 32.0) * 5.0 / 9.0 if ch.temp_f is not None else float("nan")
        )
        hum = ch.humidity_pct if ch.humidity_pct is not None else (
            ch.humidity_like * 100.0
            if ch.humidity_like is not None and ch.humidity_like <= 1.5
            else (ch.humidity_like or float("nan"))
        )
        rows.append((st, float(ch.co2_ppm), float(temp_c), float(hum)))

    if not rows and not dl.records:
        path.write_text("LogDat2 Data File\n\n(no records)\n", encoding="utf-8")
        return path

    co2s = [r[1] for r in rows]
    ts = [r[2] for r in rows]
    hs = [r[3] for r in rows]

    def fmt_num(v: float, digits: int) -> str:
        if digits == 0:
            return str(int(round(v)))
        return f"{v:.{digits}f}"

    start_date = start.strftime("%d/%m/%Y") if start else ""
    start_time = start.strftime("%H:%M:%S") if start else ""
    dur_s = duration if duration is not None else 0
    lines = [
        "LogDat2 Data File",
        "",
        f"Model Number:\t{identity.model}",
        f"Serial Number:\t{identity.serial}",
        f"Test ID:\t{test_id}",
        f"Test Abbreviation:\t{dl.header.name}",
        f"Start Date:\t{start_date}",
        f"Start Time:\t{start_time}",
        f"Duration (dd:hh:mm:ss):\t{format_duration(dur_s)}",
        f"Number of points:\t{len(rows)}",
        f"Notes:\t{notes}",
        "",
        "Statistics\tChannel:\tCO2\tT\tH",
        "\tUnits:\tppm\tdeg C\t%rh",
        f"\tAverage:\t{fmt_num(sum(co2s)/len(co2s),0) if co2s else ''}\t{fmt_num(sum(ts)/len(ts),1) if ts else ''}\t{fmt_num(sum(hs)/len(hs),1) if hs else ''}",
        f"\tMinimum:\t{fmt_num(min(co2s),0) if co2s else ''}\t{fmt_num(min(ts),1) if ts else ''}\t{fmt_num(min(hs),1) if hs else ''}",
    ]
    if rows:
        rmin, rmax = rows[0], rows[0]
        lines += [
            f"\tTime of Minimum:\t{rmin[0].strftime('%H:%M:%S')}\t{rmin[0].strftime('%H:%M:%S')}\t{rmin[0].strftime('%H:%M:%S')}",
            f"\tDate of Minimum:\t{rmin[0].strftime('%d/%m/%Y')}\t{rmin[0].strftime('%d/%m/%Y')}\t{rmin[0].strftime('%d/%m/%Y')}",
            f"\tMaximum:\t{fmt_num(max(co2s),0)}\t{fmt_num(max(ts),1)}\t{fmt_num(max(hs),1)}",
            f"\tTime of Maximum:\t{rmax[0].strftime('%H:%M:%S')}\t{rmax[0].strftime('%H:%M:%S')}\t{rmax[0].strftime('%H:%M:%S')}",
            f"\tDate of Maximum:\t{rmax[0].strftime('%d/%m/%Y')}\t{rmax[0].strftime('%d/%m/%Y')}\t{rmax[0].strftime('%d/%m/%Y')}",
        ]
    lines += [
        "",
        f"Calibration\tMeter:\t{calibration_meter}",
        "Calibration\tSensor:",
        "\tCal. Date",
        "",
        "Date\tTime\tCO2\tT\tH",
        "dd/MM/yyyy\thh:mm:ss\tppm\tdeg C\t%rh",
    ]
    for st, co2, temp_c, hum in rows:
        lines.append(
            f"{st.strftime('%d/%m/%Y')}\t{st.strftime('%H:%M:%S')}\t"
            f"{fmt_num(co2,0)}\t{fmt_num(temp_c,1)}\t{fmt_num(hum,1)}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_csv_files(
    out_dir: Path,
    identity: DeviceIdentity,
    downloads: Iterable[DownloadedLog],
    batch_at: datetime,
) -> list[Path]:
    stamp = batch_at.strftime("%Y%m%d-%H%M")
    paths: list[Path] = []
    for dl in downloads:
        if not dl.header.occupied:
            continue
        name_part = f"_{sanitize_filename(dl.header.name)}" if dl.header.name else ""
        filename = (
            f"{sanitize_filename(identity.model)}_{sanitize_filename(identity.serial)}"
            f"_log{dl.header.log_index:02d}{name_part}_{stamp}.csv"
        )
        path = out_dir / filename
        start, duration, sample_times = resolve_log_times(dl.header, dl.records)
        started_at = start.isoformat(timespec="seconds") if start else ""
        header = [
            "device_model",
            "serial",
            "log_index",
            "started_at",
            "log_name",
            "sample_index",
            "sample_date",
            "sample_time",
            "co2_ppm",
            "temp_c",
            "temp_f",
            "humidity_pct",
            "duration_seconds",
            "extras_json",
            "body_hex512",
            "download_partial",
            "stop_reason",
        ]
        lines = [",".join(header)]
        for rec, st in zip(dl.records, sample_times):
            ch = rec.channels
            extras = json.dumps(ch.extras, separators=(",", ":"))
            cells = [
                csv_escape(identity.model),
                csv_escape(identity.serial),
                str(dl.header.log_index),
                csv_escape(started_at),
                csv_escape(dl.header.name),
                str(rec.record_index),
                st.strftime("%d/%m/%Y") if st else "",
                st.strftime("%H:%M:%S") if st else "",
                "" if ch.co2_ppm is None else f"{ch.co2_ppm:.3f}",
                "" if ch.temp_c is None else f"{ch.temp_c:.3f}",
                "" if ch.temp_f is None else f"{ch.temp_f:.3f}",
                "" if ch.humidity_pct is None else f"{ch.humidity_pct:.3f}",
                "" if duration is None else str(duration),
                csv_escape(extras),
                rec.body.hex(),
                "1" if dl.partial else "0",
                csv_escape(dl.stop_reason),
            ]
            lines.append(",".join(cells))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        paths.append(path)

        # LogDat2-shaped TSV (official .xls naming).
        xls_name = f"{sanitize_filename(dl.header.name)}.xls"
        xls_path = out_dir / xls_name
        write_logdat2_file(xls_path, identity, dl)
        paths.append(xls_path)

        # Raw record dumps + header body for offline re-decode.
        raw_dir = out_dir / "raw" / f"log{dl.header.log_index:02d}"
        raw_dir.mkdir(parents=True, exist_ok=True)
        if dl.header.raw_body:
            (raw_dir / "header.bin").write_bytes(dl.header.raw_body)
        for rec in dl.records:
            (raw_dir / f"rec{rec.record_index:05d}.bin").write_bytes(rec.body)
    return paths


def export_from_download_dir(download_dir: Path, out_dir: Optional[Path] = None) -> list[Path]:
    """Offline LogDat2/CSV rebuild from a previous downloads/ folder."""
    catalog_path = download_dir / "catalog.json"
    if not catalog_path.is_file():
        raise FileNotFoundError(f"missing catalog.json in {download_dir}")
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    identity = DeviceIdentity(**catalog["identity"])
    batch_at = datetime.now().astimezone()
    out = out_dir or (download_dir / "logdat2_export")
    out.mkdir(parents=True, exist_ok=True)

    downloads: list[DownloadedLog] = []
    for h in catalog.get("headers", []):
        if not h.get("occupied"):
            continue
        log_index = int(h["log_index"])
        raw_dir = download_dir / "raw" / f"log{log_index:02d}"
        header_raw = b""
        hdr_path = raw_dir / "header.bin"
        if hdr_path.is_file():
            header_raw = hdr_path.read_bytes()
        header = LogHeader(
            log_index=log_index,
            name=h.get("name") or f"Slot {log_index}",
            occupied=True,
            occupancy_id=int(h.get("occupancy_id") or 0),
            size_like=int(h.get("size_like") or 0),
            raw_body=header_raw,
        )
        if header_raw:
            # Re-parse meta from saved header body.
            fake = Frame(cmd=2, length=8 + 2 + len(header_raw), status=0, reg=REG_LOG_HEADER,
                         payload=b"\x01\x00" + header_raw, raw=b"")
            parsed = parse_log_header(log_index, fake)
            header = parsed

        records: list[LogRecord] = []
        for bin_path in sorted(raw_dir.glob("rec*.bin")):
            body = bin_path.read_bytes()
            if len(body) < RECORD_BODY_BYTES:
                body = body + b"\x00" * (RECORD_BODY_BYTES - len(body))
            m = re.search(r"rec(\d+)", bin_path.name)
            ri = int(m.group(1)) if m else len(records)
            records.append(
                LogRecord(
                    log_index=log_index,
                    record_index=ri,
                    body=body[:RECORD_BODY_BYTES],
                    channels=decode_record_body(body[:RECORD_BODY_BYTES]),
                )
            )
        downloads.append(
            DownloadedLog(
                header=header,
                records=records,
                partial=False,
                stop_reason="end",
            )
        )

    return write_csv_files(out, identity, downloads, batch_at)


def header_to_json(h: LogHeader) -> dict:
    return {
        "log_index": h.log_index,
        "name": h.name,
        "occupied": h.occupied,
        "occupancy_id": h.occupancy_id,
        "size_like": h.size_like,
        "start_time": h.start_time.isoformat(timespec="seconds") if h.start_time else None,
        "duration_seconds": h.duration_seconds,
        "interval_seconds": h.interval_seconds,
        "has_raw_body": bool(h.raw_body),
    }


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="TSI 7545 full catalog + CSV download (WinUSB)")
    p.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output folder (default: iaq_download/downloads/7545_<serial>_<stamp>)",
    )
    p.add_argument("--max-index", type=int, default=99, help="Catalog max log_index (default 99)")
    p.add_argument(
        "--early-stop-empty",
        type=int,
        default=None,
        help="Stop catalog after N consecutive empty slots once an occupied log was seen",
    )
    p.add_argument("--max-records", type=int, default=100000, help="Safety cap per log")
    p.add_argument("--timeout-ms", type=int, default=8000, help="Default USB timeout")
    p.add_argument(
        "--catalog-only",
        action="store_true",
        help="Only survey catalog; do not download records",
    )
    p.add_argument(
        "--from-dir",
        type=Path,
        default=None,
        help="Offline: rebuild CSV + LogDat2 .xls from an existing downloads/ folder",
    )
    p.add_argument(
        "--assume-interval-sec",
        type=int,
        default=None,
        help="When header has no start/interval, assume this logging interval (seconds) "
        "so Start = first_sample − interval (LogDat2 single-point pattern)",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    if args.from_dir is not None:
        download_dir = args.from_dir
        catalog = json.loads((download_dir / "catalog.json").read_text(encoding="utf-8"))
        identity = DeviceIdentity(**catalog["identity"])
        batch_at = datetime.now().astimezone()
        out = args.out_dir or (download_dir / "logdat2_export")
        out.mkdir(parents=True, exist_ok=True)
        dls: list[DownloadedLog] = []
        for h in catalog.get("headers", []):
            if not h.get("occupied"):
                continue
            log_index = int(h["log_index"])
            raw_dir = download_dir / "raw" / f"log{log_index:02d}"
            header_raw = b""
            hdr_path = raw_dir / "header.bin"
            if hdr_path.is_file():
                header_raw = hdr_path.read_bytes()
            if header_raw:
                fake = Frame(
                    cmd=2,
                    length=10 + len(header_raw),
                    status=0,
                    reg=REG_LOG_HEADER,
                    payload=b"\x01\x00" + header_raw,
                    raw=b"",
                )
                header = parse_log_header(log_index, fake)
            else:
                header = LogHeader(
                    log_index=log_index,
                    name=h.get("name") or f"Slot {log_index}",
                    occupied=True,
                    occupancy_id=int(h.get("occupancy_id") or 0),
                    size_like=int(h.get("size_like") or 0),
                )
            if args.assume_interval_sec and header.interval_seconds is None:
                header.interval_seconds = args.assume_interval_sec
            records: list[LogRecord] = []
            for bin_path in sorted(raw_dir.glob("rec*.bin")):
                body = bin_path.read_bytes()
                if len(body) < RECORD_BODY_BYTES:
                    body = body + b"\x00" * (RECORD_BODY_BYTES - len(body))
                m = re.search(r"rec(\d+)", bin_path.name)
                ri = int(m.group(1)) if m else len(records)
                records.append(
                    LogRecord(
                        log_index=log_index,
                        record_index=ri,
                        body=body[:RECORD_BODY_BYTES],
                        channels=decode_record_body(body[:RECORD_BODY_BYTES]),
                    )
                )
            dls.append(
                DownloadedLog(header=header, records=records, partial=False, stop_reason="end")
            )
        paths = write_csv_files(out, identity, dls, batch_at)
        print("[offline] wrote:")
        for p in paths:
            print(f"  {p} ({p.stat().st_size} bytes)")
        return 0

    batch_at = datetime.now().astimezone()
    transport = Tsi7545Transport(timeout_ms=args.timeout_ms)
    try:
        transport.open()
        print("[identify] …", flush=True)
        identity = identify(transport)
        print(
            f"[identify] model={identity.model} serial={identity.serial} fw={identity.firmware}",
            flush=True,
        )

        headers = survey_catalog(
            transport,
            max_index=args.max_index,
            early_stop_empty_streak=args.early_stop_empty,
        )
        occupied = [h for h in headers if h.occupied]
        print(f"[catalog] occupied={len(occupied)} / scanned={len(headers)}", flush=True)

        out_dir = args.out_dir
        if out_dir is None:
            stamp = batch_at.strftime("%Y%m%d-%H%M")
            root = Path(__file__).resolve().parents[1] / "downloads"
            out_dir = root / f"7545_{sanitize_filename(identity.serial)}_{stamp}"
        out_dir.mkdir(parents=True, exist_ok=True)

        if args.assume_interval_sec:
            for h in headers:
                if h.occupied and h.interval_seconds is None:
                    h.interval_seconds = args.assume_interval_sec

        catalog_path = out_dir / "catalog.json"
        catalog_path.write_text(
            json.dumps(
                {
                    "when": batch_at.isoformat(timespec="seconds"),
                    "identity": asdict(identity),
                    "headers": [header_to_json(h) for h in headers],
                    "occupied_count": len(occupied),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"[write] {catalog_path}", flush=True)

        downloads: list[DownloadedLog] = []
        if args.catalog_only:
            print("[download] skipped (--catalog-only)", flush=True)
        else:
            for header in occupied:
                downloads.append(
                    download_log(transport, header, max_records=args.max_records)
                )

        csv_paths = write_csv_files(out_dir, identity, downloads, batch_at)
        summary = {
            "identity": asdict(identity),
            "out_dir": str(out_dir),
            "catalog": str(catalog_path),
            "occupied": [header_to_json(h) for h in occupied],
            "downloads": [
                {
                    "log_index": d.header.log_index,
                    "name": d.header.name,
                    "records": len(d.records),
                    "partial": d.partial,
                    "stop_reason": d.stop_reason,
                    "error_message": d.error_message,
                }
                for d in downloads
            ],
            "csv_files": [
                {"path": str(p), "bytes": p.stat().st_size} for p in csv_paths
            ],
        }
        summary_path = out_dir / "download_summary.json"
        summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, indent=2), flush=True)
        print(f"[write] {summary_path}", flush=True)

        if not args.catalog_only and occupied and not any(d.records for d in downloads):
            return 2
        return 0
    finally:
        transport.close()


if __name__ == "__main__":
    raise SystemExit(main())
