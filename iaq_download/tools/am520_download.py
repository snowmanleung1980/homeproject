#!/usr/bin/env python3
"""Windows AM520 (FTDI 0403:6001) full download via COM serial.

Mirrors android-web-downloader/src/am520 protocol over pyserial (VCP), not WinUSB.
No Android changes.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover
    print("pyserial required: pip install pyserial", file=sys.stderr)
    raise

VID = 0x0403
PID = 0x6001
BAUD = 115200
CRLF = "\r\n"
LINE_TIMEOUT_S = 2.0
IDLE_AFTER_EXPECTED_S = 2.0
HARD_STALL_S = 5.0
SURVEY_FIELDS = list(range(1, 17))  # richest: QX{ll}01..16
SAMPLE_LINE_RE = re.compile(r"^\s*[-+]?\d+(?:\.\d+)?\s+\d+$")


@dataclass
class DeviceIdentity:
    model: str
    serial: str
    identify: str
    qo: Optional[int]
    qf: Optional[str]
    qe: Optional[str]
    qc: Optional[str]


@dataclass
class LogInfo:
    log_index: int
    started_at: Optional[str]
    sample_count: Optional[int]
    label: Optional[str]
    occupied: bool
    fields: dict[str, Optional[str]] = field(default_factory=dict)
    year: Optional[int] = None
    month: Optional[int] = None
    day: Optional[int] = None
    hour: Optional[int] = None
    minute: Optional[int] = None
    second: Optional[int] = None
    # Best-effort decode from QX07 / duration÷(n-1)
    interval_seconds: Optional[int] = None
    duration_seconds: Optional[int] = None
    avg_value: Optional[float] = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None


@dataclass
class SampleRow:
    value: float
    flag: int
    sample_index: int
    sample_at: Optional[str] = None


@dataclass
class DownloadResult:
    log: LogInfo
    samples: list[SampleRow]
    ended_with: str
    partial: bool


class SerialTransport:
    def __init__(self, port: str, baud: int = BAUD):
        self.ser = serial.Serial(
            port=port,
            baudrate=baud,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.05,
            write_timeout=3,
        )
        self.ser.dtr = True
        self.ser.rts = True
        time.sleep(0.25)
        self.ser.reset_input_buffer()
        self._buf = ""

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:
            pass

    def write_line(self, cmd: str) -> None:
        text = cmd if cmd.endswith("\r\n") else f"{cmd}{CRLF}"
        self.ser.write(text.encode("ascii", errors="ignore"))
        self.ser.flush()

    def _pull(self) -> None:
        chunk = self.ser.read(4096)
        if chunk:
            self._buf += chunk.decode("latin1", errors="replace")

    def read_line(self, timeout_s: float = LINE_TIMEOUT_S) -> str:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            self._pull()
            if "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                return line.rstrip("\r")
            time.sleep(0.01)
        # timeout: return whatever we have as a partial line
        if self._buf:
            line = self._buf
            self._buf = ""
            return line.rstrip("\r\n")
        return ""

    def read_until_qy(
        self,
        *,
        expected: Optional[int],
        idle_after_expected_s: float = IDLE_AFTER_EXPECTED_S,
        hard_stall_s: float = HARD_STALL_S,
        on_sample=None,
    ) -> tuple[list[SampleRow], str, bool]:
        samples: list[SampleRow] = []
        saw_end = False
        last_byte = time.monotonic()
        started = time.monotonic()
        while True:
            self._pull()
            progressed = False
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                line = line.rstrip("\r")
                progressed = True
                last_byte = time.monotonic()
                t = line.strip()
                if not t:
                    continue
                if re.fullmatch(r"QY\d{2}", t, flags=re.I):
                    continue
                if t == "END":
                    saw_end = True
                    continue
                if SAMPLE_LINE_RE.match(line):
                    parts = line.strip().split()
                    samples.append(
                        SampleRow(
                            value=float(parts[0]),
                            flag=int(parts[1]),
                            sample_index=len(samples),
                        )
                    )
                    if on_sample:
                        on_sample(len(samples))
            if saw_end:
                return samples, "END", False
            now = time.monotonic()
            idle = now - last_byte
            expected_reached = (
                expected is not None and expected > 0 and len(samples) >= expected
            )
            if expected_reached and idle >= idle_after_expected_s:
                return samples, "idle", len(samples) < (expected or 0)
            if not expected_reached and idle >= hard_stall_s and now - started > 0.5:
                # only stall-out if we have seen some silence after start
                if len(samples) > 0 or now - started >= hard_stall_s:
                    return samples, "hard-timeout", True
            if not progressed:
                time.sleep(0.01)


def is_error_reply(line: str) -> bool:
    t = line.strip()
    return t == "ERROR" or bool(re.search(r"\bERROR\b", t))


def parse_echo_value(line: str, mnemonic: str) -> Optional[str]:
    trimmed = line.rstrip()
    if is_error_reply(trimmed):
        return None
    upper = trimmed.upper()
    m = mnemonic.upper()
    if not upper.startswith(m):
        return None
    rest = trimmed[len(m) :]
    if rest.startswith(" "):
        rest = rest[1:]
    return rest.rstrip()


def parse_int_field(raw: Optional[str]) -> Optional[int]:
    if raw is None:
        return None
    m = re.search(r"-?\d+", raw.strip())
    if not m:
        return None
    return int(m.group(0))


def parse_float_field(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    m = re.search(r"[-+]?\d+(?:\.\d+)?", raw.strip())
    if not m:
        return None
    return float(m.group(0))


def pad_ll(ll: int) -> str:
    return f"{ll:02d}"


def qx_cmd(ll: int, field: int) -> str:
    return f"QX{pad_ll(ll)}{field:02d}"


def qy_cmd(ll: int) -> str:
    return f"QY{pad_ll(ll)}"


def send_expect(tr: SerialTransport, cmd: str, timeout_s: float = LINE_TIMEOUT_S) -> str:
    tr.write_line(cmd)
    return tr.read_line(timeout_s)


def find_am520_port(explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    matches = []
    for p in list_ports.comports():
        if p.vid == VID and p.pid == PID:
            matches.append(p.device)
        elif p.hwid and f"VID_{VID:04X}&PID_{PID:04X}" in p.hwid.upper().replace(
            "0X", ""
        ):
            matches.append(p.device)
        elif p.hwid and "VID_0403&PID_6001" in p.hwid.upper():
            matches.append(p.device)
    if not matches:
        # fallback: Windows often exposes COM after FTDI BUS id
        for p in list_ports.comports():
            h = (p.hwid or "").upper()
            if "0403" in h and "6001" in h:
                matches.append(p.device)
    if not matches:
        raise SystemExit(
            "AM520 FTDI 0403:6001 not found. Plug device or pass --port COMx."
        )
    return matches[0]


def identify(tr: SerialTransport) -> DeviceIdentity:
    rdmn = send_expect(tr, "RDMN")
    if is_error_reply(rdmn):
        rdmn = send_expect(tr, "RDMN")
    model = (parse_echo_value(rdmn, "RDMN") or "AM520").strip() or "AM520"
    rdsn = send_expect(tr, "RDSN")
    serial_no = (parse_echo_value(rdsn, "RDSN") or "UNKNOWN").strip() or "UNKNOWN"
    qf = parse_echo_value(send_expect(tr, "QF"), "QF")
    qe = parse_echo_value(send_expect(tr, "QE"), "QE")
    qc = parse_echo_value(send_expect(tr, "QC"), "QC")
    qo_line = send_expect(tr, "QO")
    qo = parse_int_field(parse_echo_value(qo_line, "QO"))
    identify_line = send_expect(tr, "IDENTIFY").strip() or "AM520-USBVCOM"
    return DeviceIdentity(
        model="AM520" if "AM520" in model.upper() else model,
        serial=serial_no,
        identify=identify_line,
        qo=qo,
        qf=qf,
        qe=qe,
        qc=qc,
    )


def format_started_at(
    year: Optional[int],
    month: Optional[int],
    day: Optional[int],
    hour: Optional[int],
    minute: Optional[int],
    second: Optional[int],
) -> Optional[str]:
    if None in (year, month, day, hour, minute, second):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"


def decode_interval_duration(
    field07: Optional[str], sample_count: Optional[int]
) -> tuple[Optional[int], Optional[int]]:
    """Best-effort decode of QX07 (pcap: duration / interval code).

    Heuristic observed on this unit:
    - large values (e.g. 0300 with n=147) ≈ total duration seconds
    - small values (e.g. 0001 with n=22) ≈ logging interval seconds
    """
    code = parse_int_field(field07)
    if code is None:
        return None, None
    n = sample_count
    if n is None:
        return None, code
    if n <= 0:
        return None, None
    if n == 1:
        return code, code
    # If code looks like a short interval relative to sample count, treat as interval.
    if code > 0 and code < n:
        return code, code * (n - 1)
    # Otherwise treat as duration seconds.
    duration = code
    step = duration / (n - 1)
    if abs(step - round(step)) < 0.15 and round(step) >= 1:
        return int(round(step)), duration
    if duration % n == 0:
        return duration // n, duration
    return None, duration


def is_sentinel_empty(info: LogInfo) -> bool:
    """Empty log slots often reply with year 2099 and sample_count 0 (not ERROR)."""
    if info.sample_count == 0:
        return True
    if info.year is not None and info.year >= 2099:
        return True
    if info.started_at and info.started_at.startswith("2099-"):
        return True
    return False


def survey_log(tr: SerialTransport, ll: int) -> tuple[LogInfo, bool]:
    fields: dict[str, Optional[str]] = {}
    errors = 0
    for ff in SURVEY_FIELDS:
        cmd = qx_cmd(ll, ff)
        line = send_expect(tr, cmd)
        if is_error_reply(line):
            errors += 1
            fields[f"{ff:02d}"] = None
        else:
            fields[f"{ff:02d}"] = parse_echo_value(line, cmd)

    year = parse_int_field(fields.get("01"))
    month = parse_int_field(fields.get("02"))
    day = parse_int_field(fields.get("03"))
    hour = parse_int_field(fields.get("04"))
    minute = parse_int_field(fields.get("05"))
    second = parse_int_field(fields.get("06"))
    sample_count = parse_int_field(fields.get("13"))
    label = fields.get("09")
    if label is not None:
        label = label.strip() or None
    started = format_started_at(year, month, day, hour, minute, second)
    interval, duration = decode_interval_duration(fields.get("07"), sample_count)
    all_error = errors == len(SURVEY_FIELDS)
    info = LogInfo(
        log_index=ll,
        started_at=started,
        sample_count=sample_count,
        label=label,
        occupied=False,
        fields=fields,
        year=year,
        month=month,
        day=day,
        hour=hour,
        minute=minute,
        second=second,
        interval_seconds=interval,
        duration_seconds=duration,
        avg_value=parse_float_field(fields.get("14")),
        min_value=parse_float_field(fields.get("15")),
        max_value=parse_float_field(fields.get("16")),
    )
    occupied = (not all_error) and (not is_sentinel_empty(info)) and (
        started is not None or (sample_count is not None and sample_count > 0)
    )
    info.occupied = occupied
    # Treat sentinel empties like errors for the catalog fuse once past QO.
    return info, all_error or is_sentinel_empty(info)


def should_stop(next_ll: int, min_probe: int, consec_err: int, hard_cap: int = 99) -> bool:
    if next_ll > hard_cap:
        return True
    if next_ll > min_probe and consec_err >= 3:
        return True
    return False


def catalog_logs(tr: SerialTransport, qo: Optional[int]) -> list[LogInfo]:
    min_probe = qo if qo is not None else 0
    results: list[LogInfo] = []
    consec = 0
    ll = 0
    while ll <= 99:
        if should_stop(ll, min_probe, consec):
            break
        info, all_err = survey_log(tr, ll)
        if all_err:
            consec += 1
        else:
            consec = 0
            results.append(info)
            print(
                f"[catalog] log{ll:02d} occupied={info.occupied} "
                f"started={info.started_at} n={info.sample_count} label={info.label!r}"
            )
        ll += 1
        if should_stop(ll, min_probe, consec):
            break
    return results


def attach_sample_times(log: LogInfo, samples: list[SampleRow]) -> None:
    if not log.started_at or not samples:
        return
    try:
        start = datetime.fromisoformat(log.started_at)
    except ValueError:
        return
    interval = log.interval_seconds
    if interval is None and log.duration_seconds and len(samples) > 1:
        # fallback: uniform span over duration
        step = log.duration_seconds / (len(samples) - 1)
        for i, s in enumerate(samples):
            s.sample_at = (start + timedelta(seconds=step * i)).strftime(
                "%Y-%m-%dT%H:%M:%S"
            )
        return
    if interval is None:
        # still stamp index 0
        samples[0].sample_at = start.strftime("%Y-%m-%dT%H:%M:%S")
        return
    for i, s in enumerate(samples):
        s.sample_at = (start + timedelta(seconds=interval * i)).strftime(
            "%Y-%m-%dT%H:%M:%S"
        )


def download_log(tr: SerialTransport, log: LogInfo) -> DownloadResult:
    expected = log.sample_count
    if expected == 0:
        return DownloadResult(log=log, samples=[], ended_with="skipped-empty", partial=False)
    tr.write_line(qy_cmd(log.log_index))
    samples, ended, partial = tr.read_until_qy(
        expected=expected,
        on_sample=lambda n: print(f"\r  samples {n}/{expected or '?'}", end="", flush=True),
    )
    print()
    attach_sample_times(log, samples)
    if expected is not None and len(samples) < expected and ended != "END":
        partial = True
    return DownloadResult(log=log, samples=samples, ended_with=ended, partial=partial)


def sanitize(s: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", s).strip("_") or "x"


def write_richest_csv(
    path: Path,
    identity: DeviceIdentity,
    result: DownloadResult,
) -> Path:
    """Richest practical CSV: provenance + meta + per-sample clock when known."""
    log = result.log
    fieldnames = [
        "device_model",
        "serial",
        "identify",
        "qo",
        "qf",
        "qe",
        "qc",
        "log_index",
        "label",
        "started_at",
        "interval_seconds",
        "duration_seconds",
        "sample_count_meta",
        "avg_meta",
        "min_meta",
        "max_meta",
        "units",
        "sample_index",
        "sample_at",
        "value",
        "flag",
        "ended_with",
        "partial",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for s in result.samples:
            w.writerow(
                {
                    "device_model": identity.model,
                    "serial": identity.serial,
                    "identify": identity.identify,
                    "qo": identity.qo if identity.qo is not None else "",
                    "qf": identity.qf or "",
                    "qe": identity.qe or "",
                    "qc": identity.qc or "",
                    "log_index": log.log_index,
                    "label": log.label or "",
                    "started_at": log.started_at or "",
                    "interval_seconds": log.interval_seconds
                    if log.interval_seconds is not None
                    else "",
                    "duration_seconds": log.duration_seconds
                    if log.duration_seconds is not None
                    else "",
                    "sample_count_meta": log.sample_count
                    if log.sample_count is not None
                    else "",
                    "avg_meta": log.avg_value if log.avg_value is not None else "",
                    "min_meta": log.min_value if log.min_value is not None else "",
                    "max_meta": log.max_value if log.max_value is not None else "",
                    "units": "mg/m3",
                    "sample_index": s.sample_index,
                    "sample_at": s.sample_at or "",
                    "value": s.value,
                    "flag": s.flag,
                    "ended_with": result.ended_with,
                    "partial": str(result.partial).lower(),
                }
            )
    return path


def write_legacy_csv(
    path: Path,
    identity: DeviceIdentity,
    result: DownloadResult,
) -> Path:
    """Compat schema matching prior WebUSB field CSVs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "device_model",
                "serial",
                "log_index",
                "started_at",
                "sample_index",
                "value",
                "flag",
            ]
        )
        for s in result.samples:
            w.writerow(
                [
                    identity.model,
                    identity.serial,
                    result.log.log_index,
                    result.log.started_at or "",
                    s.sample_index,
                    s.value,
                    s.flag,
                ]
            )
    return path


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AM520 Windows COM download (FTDI VCP)")
    p.add_argument("--port", help="COM port (default: auto-detect 0403:6001)")
    p.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory (default: downloads/AM520_<serial>_<stamp>)",
    )
    p.add_argument(
        "--logs",
        help="Comma list of log indices to download (default: all occupied)",
    )
    p.add_argument(
        "--catalog-only",
        action="store_true",
        help="Identify + catalog only; do not QY download",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    port = find_am520_port(args.port)
    print(f"[open] {port} 115200 8N1 DTR/RTS")
    tr = SerialTransport(port)
    try:
        identity = identify(tr)
        print(
            f"[id] model={identity.model} serial={identity.serial} "
            f"identify={identity.identify} QO={identity.qo} "
            f"QF={identity.qf} QE={identity.qe} QC={identity.qc}"
        )
        logs = catalog_logs(tr, identity.qo)
        occupied = [x for x in logs if x.occupied]
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M")
        out = args.out_dir or Path("downloads") / (
            f"AM520_{sanitize(identity.serial)}_{stamp}"
        )
        out.mkdir(parents=True, exist_ok=True)
        (out / "identity.json").write_text(
            json.dumps(asdict(identity), indent=2), encoding="utf-8"
        )
        (out / "catalog.json").write_text(
            json.dumps([asdict(x) for x in logs], indent=2), encoding="utf-8"
        )
        print(f"[out] {out}")

        if args.catalog_only:
            return 0

        if args.logs:
            want = {int(x.strip()) for x in args.logs.split(",") if x.strip() != ""}
            targets = [x for x in occupied if x.log_index in want]
        else:
            targets = occupied

        results: list[DownloadResult] = []
        for log in targets:
            print(f"[download] QY{log.log_index:02d} expected={log.sample_count}")
            r = download_log(tr, log)
            results.append(r)
            print(
                f"  got={len(r.samples)} ended={r.ended_with} partial={r.partial}"
            )
            started_stamp = "unknown-time"
            if log.started_at:
                m = re.match(
                    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})", log.started_at
                )
                if m:
                    started_stamp = f"{m.group(1)}{m.group(2)}{m.group(3)}-{m.group(4)}{m.group(5)}"
            base = (
                f"AM520_{sanitize(identity.serial)}_log{log.log_index:02d}_{started_stamp}"
            )
            rich = write_richest_csv(out / f"{base}_rich.csv", identity, r)
            legacy = write_legacy_csv(out / f"{base}.csv", identity, r)
            print(f"  wrote {rich.name} + {legacy.name}")

        summary = {
            "identity": asdict(identity),
            "port": port,
            "downloaded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "logs": [
                {
                    "log_index": r.log.log_index,
                    "started_at": r.log.started_at,
                    "expected": r.log.sample_count,
                    "got": len(r.samples),
                    "ended_with": r.ended_with,
                    "partial": r.partial,
                    "interval_seconds": r.log.interval_seconds,
                    "duration_seconds": r.log.duration_seconds,
                    "label": r.log.label,
                }
                for r in results
            ],
        }
        (out / "download_summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        print("[done]", json.dumps(summary["logs"], indent=2))
        return 0
    finally:
        tr.close()


if __name__ == "__main__":
    sys.exit(main())
