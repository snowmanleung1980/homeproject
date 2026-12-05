#!/usr/bin/env python3
"""Local + SMB output helpers for torrent downloads."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


DEFAULT_SMB_UNC = r"\\192.168.1.180\bt\Watch\123"
DEFAULT_LOCAL_DIR = Path.home() / "Downloads" / "torrent"


@dataclass(frozen=True)
class OutputTarget:
    """Where torrent files should be written."""

    kind: str  # "local" | "smb"
    display: str
    local_path: Path | None = None
    smb_unc: str | None = None  # \\host\share\path


def _normalize_smb(raw: str) -> str:
    r"""Accept smb://, smb:\\, //host/share, or \\host\share forms."""
    text = raw.strip()
    if text.lower().startswith("smb:"):
        text = text[4:]
    text = text.replace("/", "\\")
    while text.startswith("\\\\"):
        # keep exactly two leading backslashes
        if text.startswith("\\\\\\"):
            text = text[1:]
        else:
            break
    if not text.startswith("\\\\"):
        text = "\\\\" + text.lstrip("\\")
    # collapse accidental mixed forms like \\host/share
    text = text.replace("/", "\\")
    return text


def parse_output_spec(spec: str | None) -> OutputTarget:
    """
    Parse CLI/env output destination.

    Examples:
      ~/Downloads/torrent
      /mnt/bt/Watch/123
      \\\\192.168.1.180\\bt\\Watch\\123
      smb://192.168.1.180/bt/Watch/123
      smb:\\\\192.168.1.180\\bt\\Watch\\123
    """
    if not spec:
        env = os.environ.get("TORRENT_DOWNLOAD_DIR") or os.environ.get("SMB_UNC")
        if env:
            return parse_output_spec(env)
        return parse_output_spec(DEFAULT_SMB_UNC)

    raw = spec.strip()
    looks_smb = (
        raw.lower().startswith("smb:")
        or raw.startswith("\\\\")
        or raw.startswith("//")
        or re.match(r"^\d+\.\d+\.\d+\.\d+[\\/]", raw) is not None
    )
    if looks_smb:
        unc = _normalize_smb(raw)
        return OutputTarget(kind="smb", display=unc, smb_unc=unc)

    path = Path(raw).expanduser()
    return OutputTarget(kind="local", display=str(path), local_path=path)


def _smb_register(host: str) -> None:
    import smbclient

    user = os.environ.get("SMB_USERNAME") or os.environ.get("SMB_USER") or "guest"
    password = os.environ.get("SMB_PASSWORD") or os.environ.get("SMB_PASS") or ""
    smbclient.register_session(host, username=user, password=password)


def ensure_target(target: OutputTarget) -> None:
    if target.kind == "local":
        assert target.local_path is not None
        target.local_path.mkdir(parents=True, exist_ok=True)
        return

    assert target.smb_unc is not None
    import smbclient

    parts = target.smb_unc.lstrip("\\").split("\\")
    if len(parts) < 2:
        raise ValueError(f"Invalid SMB UNC: {target.smb_unc}")
    host, share = parts[0], parts[1]
    sub = "\\".join(parts[2:]) if len(parts) > 2 else ""
    _smb_register(host)
    # Ensure directory exists (share root may already exist)
    dir_unc = f"\\\\{host}\\{share}"
    if sub:
        dir_unc = f"{dir_unc}\\{sub}"
    try:
        smbclient.makedirs(dir_unc, exist_ok=True)
    except Exception:
        # Some servers disallow makedirs but allow writes into an existing folder.
        if not smbclient.path.isdir(dir_unc):
            raise


def exists(target: OutputTarget, filename: str) -> bool:
    if target.kind == "local":
        assert target.local_path is not None
        return (target.local_path / filename).exists()

    assert target.smb_unc is not None
    import smbclient

    path = f"{target.smb_unc.rstrip('\\')}\\{filename}"
    try:
        return smbclient.path.exists(path)
    except Exception:
        return False


def write_bytes(target: OutputTarget, filename: str, data: bytes) -> str:
    """Write file bytes; return display path written."""
    if target.kind == "local":
        assert target.local_path is not None
        path = target.local_path / filename
        path.write_bytes(data)
        return str(path)

    assert target.smb_unc is not None
    import smbclient

    path = f"{target.smb_unc.rstrip('\\')}\\{filename}"
    with smbclient.open_file(path, mode="wb") as fh:
        # smbclient file objects expect bytes
        fh.write(data)
    return path


def default_output_help() -> str:
    return (
        f"Output dir or SMB UNC (default: {DEFAULT_SMB_UNC}). "
        "Examples: /mnt/bt/Watch/123  or  smb://192.168.1.180/bt/Watch/123. "
        "SMB credentials: SMB_USERNAME / SMB_PASSWORD."
    )
