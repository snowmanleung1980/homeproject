#!/usr/bin/env python3
"""SMB + local output for Down_Sukebei / Down_Onejav."""

from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass
from pathlib import Path


# Defaults used by both Down_*.py scripts (edit here or override via CLI/env)
DEFAULT_SMB_HOST = "192.168.1.180"
DEFAULT_SMB_SHARE = "bt"
DEFAULT_SMB_DIR = r"Watch\123"  # path inside the share
DEFAULT_SMB_USERNAME = os.environ.get("SMB_USERNAME") or os.environ.get("SMB_USER") or "guest"
DEFAULT_SMB_PASSWORD = os.environ.get("SMB_PASSWORD") or os.environ.get("SMB_PASS") or ""


@dataclass
class SmbConfig:
    host: str = DEFAULT_SMB_HOST
    share: str = DEFAULT_SMB_SHARE
    directory: str = DEFAULT_SMB_DIR  # relative path inside share
    username: str = DEFAULT_SMB_USERNAME
    password: str = DEFAULT_SMB_PASSWORD

    @property
    def unc_dir(self) -> str:
        base = f"\\\\{self.host}\\{self.share}"
        rel = self.directory.strip().strip("\\").replace("/", "\\")
        return f"{base}\\{rel}" if rel else base

    def file_unc(self, filename: str) -> str:
        return f"{self.unc_dir.rstrip('\\')}\\{filename}"


@dataclass(frozen=True)
class OutputTarget:
    kind: str  # "smb" | "local"
    display: str
    local_path: Path | None = None
    smb: SmbConfig | None = None


def _normalize_smb_unc(raw: str) -> str:
    r"""Accept smb://, smb:\\, //host/share/path, or \\host\share\path."""
    text = raw.strip()
    if text.lower().startswith("smb:"):
        text = text[4:]
    text = text.replace("/", "\\")
    while text.startswith("\\\\\\"):
        text = text[1:]
    if not text.startswith("\\\\"):
        text = "\\\\" + text.lstrip("\\")
    return text.replace("/", "\\")


def smb_config_from_unc(
    unc: str,
    username: str | None = None,
    password: str | None = None,
) -> SmbConfig:
    normalized = _normalize_smb_unc(unc)
    parts = normalized.lstrip("\\").split("\\")
    if len(parts) < 2:
        raise ValueError(f"Invalid SMB UNC (need \\\\host\\share\\...): {unc}")
    host, share = parts[0], parts[1]
    directory = "\\".join(parts[2:]) if len(parts) > 2 else ""
    return SmbConfig(
        host=host,
        share=share,
        directory=directory,
        username=username if username is not None else DEFAULT_SMB_USERNAME,
        password=password if password is not None else DEFAULT_SMB_PASSWORD,
    )


def add_smb_arguments(parser: argparse.ArgumentParser) -> None:
    """Attach SMB / output CLI flags used by both Down_*.py scripts."""
    g = parser.add_argument_group("SMB / output")
    g.add_argument(
        "-o",
        "--output",
        default=None,
        help=(
            "Local dir OR SMB UNC. Default: "
            f"\\\\{DEFAULT_SMB_HOST}\\{DEFAULT_SMB_SHARE}\\{DEFAULT_SMB_DIR}"
        ),
    )
    g.add_argument("--smb-host", default=None, help=f"SMB host (default: {DEFAULT_SMB_HOST})")
    g.add_argument("--smb-share", default=None, help=f"SMB share (default: {DEFAULT_SMB_SHARE})")
    g.add_argument(
        "--smb-dir",
        default=None,
        help=rf"Path inside share (default: {DEFAULT_SMB_DIR})",
    )
    g.add_argument(
        "--smb-user",
        default=None,
        help="SMB username (default: env SMB_USERNAME or 'guest')",
    )
    g.add_argument(
        "--smb-password",
        default=None,
        help="SMB password (default: env SMB_PASSWORD or empty)",
    )
    g.add_argument(
        "--smb-test-only",
        action="store_true",
        help="Connect to SMB, list the folder, then exit",
    )


def resolve_output_from_args(args: argparse.Namespace) -> OutputTarget:
    """Build OutputTarget from argparse namespace produced with add_smb_arguments()."""
    user = args.smb_user if getattr(args, "smb_user", None) is not None else DEFAULT_SMB_USERNAME
    password = (
        args.smb_password
        if getattr(args, "smb_password", None) is not None
        else DEFAULT_SMB_PASSWORD
    )

    # Explicit component overrides always mean SMB
    if args.smb_host or args.smb_share or args.smb_dir:
        cfg = SmbConfig(
            host=args.smb_host or DEFAULT_SMB_HOST,
            share=args.smb_share or DEFAULT_SMB_SHARE,
            directory=args.smb_dir or DEFAULT_SMB_DIR,
            username=user,
            password=password,
        )
        return OutputTarget(kind="smb", display=cfg.unc_dir, smb=cfg)

    raw = args.output
    if not raw:
        raw = os.environ.get("TORRENT_DOWNLOAD_DIR") or os.environ.get("SMB_UNC")

    if not raw:
        cfg = SmbConfig(username=user, password=password)
        return OutputTarget(kind="smb", display=cfg.unc_dir, smb=cfg)

    looks_smb = (
        raw.lower().startswith("smb:")
        or raw.startswith("\\\\")
        or raw.startswith("//")
        or re.match(r"^\d+\.\d+\.\d+\.\d+[\\/]", raw) is not None
    )
    if looks_smb:
        cfg = smb_config_from_unc(raw, username=user, password=password)
        return OutputTarget(kind="smb", display=cfg.unc_dir, smb=cfg)

    path = Path(raw).expanduser()
    return OutputTarget(kind="local", display=str(path), local_path=path)


def connect_output(target: OutputTarget) -> None:
    """
    Open/verify the destination before scraping.
    For SMB: register session, ensure folder, list a few entries.
    """
    if target.kind == "local":
        assert target.local_path is not None
        target.local_path.mkdir(parents=True, exist_ok=True)
        print(f"Local output ready: {target.local_path.resolve()}")
        return

    assert target.smb is not None
    import smbclient

    cfg = target.smb
    print(f"Connecting SMB {cfg.unc_dir}", flush=True)
    print(f"  user: {cfg.username!r}", flush=True)
    try:
        smbclient.register_session(cfg.host, username=cfg.username, password=cfg.password)
        try:
            smbclient.makedirs(cfg.unc_dir, exist_ok=True)
        except Exception:
            if not smbclient.path.isdir(cfg.unc_dir):
                raise
        entries = sorted(smbclient.listdir(cfg.unc_dir))
        preview = ", ".join(entries[:8]) + (" ..." if len(entries) > 8 else "")
        print(
            f"SMB OK — {len(entries)} item(s) in folder"
            + (f": {preview}" if preview else ""),
            flush=True,
        )
    except Exception as exc:
        raise ConnectionError(
            f"SMB connect failed for {cfg.unc_dir}: {exc}. "
            "Check host/share/LAN, and pass --smb-user / --smb-password "
            "(or SMB_USERNAME / SMB_PASSWORD)."
        ) from exc


def exists(target: OutputTarget, filename: str) -> bool:
    if target.kind == "local":
        assert target.local_path is not None
        return (target.local_path / filename).exists()

    assert target.smb is not None
    import smbclient

    try:
        return smbclient.path.exists(target.smb.file_unc(filename))
    except Exception:
        return False


def write_bytes(target: OutputTarget, filename: str, data: bytes) -> str:
    if target.kind == "local":
        assert target.local_path is not None
        path = target.local_path / filename
        path.write_bytes(data)
        return str(path)

    assert target.smb is not None
    import smbclient

    path = target.smb.file_unc(filename)
    with smbclient.open_file(path, mode="wb") as fh:
        fh.write(data)
    return path


# Back-compat aliases used by earlier revisions
def parse_output_spec(spec: str | None) -> OutputTarget:
    ns = argparse.Namespace(
        output=spec,
        smb_host=None,
        smb_share=None,
        smb_dir=None,
        smb_user=None,
        smb_password=None,
    )
    return resolve_output_from_args(ns)


def ensure_target(target: OutputTarget) -> None:
    connect_output(target)


def default_output_help() -> str:
    return (
        f"Output dir or SMB UNC (default: \\\\{DEFAULT_SMB_HOST}\\{DEFAULT_SMB_SHARE}\\{DEFAULT_SMB_DIR}). "
        "Use --smb-user / --smb-password for auth."
    )
