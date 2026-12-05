#!/usr/bin/env python3
r"""
Sukebei torrent downloader for Thonny / Raspberry Pi.

Press Run in Thonny. Files go to SMB \\192.168.1.180\bt\Watch\123

Install in Thonny (Tools → Manage packages): requests, beautifulsoup4, smbprotocol
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# ==================== Settings (edit these) ====================
SMB_HOST = "192.168.1.180"
SMB_SHARE = "bt"
SMB_DIR = r"Watch\123"
SMB_USERNAME = os.environ.get("SMB_USERNAME") or "guest"
SMB_PASSWORD = os.environ.get("SMB_PASSWORD") or ""

START_PAGE = 1
END_PAGE = 2
DELAY = 1.5
PAGE_DELAY = 3.0
# Set to a number to stop early, or None for all links on the pages
MAX_DOWNLOADS = None
# True = only test SMB connection, then exit
SMB_TEST_ONLY = False
# ===============================================================

BASE_URL = "https://sukebei.nyaa.si/?f=2&c=2_2&q=&s=seeders&o=desc&p={}"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


@dataclass
class SmbConfig:
    host: str
    share: str
    directory: str
    username: str
    password: str

    @property
    def unc_dir(self) -> str:
        base = f"\\\\{self.host}\\{self.share}"
        rel = self.directory.strip().strip("\\").replace("/", "\\")
        return f"{base}\\{rel}" if rel else base

    def file_unc(self, filename: str) -> str:
        return f"{self.unc_dir.rstrip(chr(92))}\\{filename}"


@dataclass
class OutputTarget:
    kind: str  # "smb" | "local"
    display: str
    local_path: Path | None = None
    smb: SmbConfig | None = None


def _normalize_smb_unc(raw: str) -> str:
    text = raw.strip()
    if text.lower().startswith("smb:"):
        text = text[4:]
    text = text.replace("/", "\\")
    while text.startswith("\\\\\\"):
        text = text[1:]
    if not text.startswith("\\\\"):
        text = "\\\\" + text.lstrip("\\")
    return text.replace("/", "\\")


def make_smb_target(
    host: str = SMB_HOST,
    share: str = SMB_SHARE,
    directory: str = SMB_DIR,
    username: str = SMB_USERNAME,
    password: str = SMB_PASSWORD,
) -> OutputTarget:
    cfg = SmbConfig(host, share, directory, username, password)
    return OutputTarget(kind="smb", display=cfg.unc_dir, smb=cfg)


def make_local_target(path: str | Path) -> OutputTarget:
    p = Path(path).expanduser()
    return OutputTarget(kind="local", display=str(p), local_path=p)


def parse_output(raw: str | None, username: str, password: str) -> OutputTarget:
    if not raw:
        return make_smb_target(username=username, password=password)
    looks_smb = (
        raw.lower().startswith("smb:")
        or raw.startswith("\\\\")
        or raw.startswith("//")
        or re.match(r"^\d+\.\d+\.\d+\.\d+[\\/]", raw) is not None
    )
    if not looks_smb:
        return make_local_target(raw)
    unc = _normalize_smb_unc(raw)
    parts = unc.lstrip("\\").split("\\")
    if len(parts) < 2:
        raise ValueError(f"Invalid SMB UNC: {raw}")
    return make_smb_target(
        host=parts[0],
        share=parts[1],
        directory="\\".join(parts[2:]),
        username=username,
        password=password,
    )


def connect_output(target: OutputTarget) -> None:
    if target.kind == "local":
        assert target.local_path is not None
        target.local_path.mkdir(parents=True, exist_ok=True)
        print(f"Local output ready: {target.local_path.resolve()}", flush=True)
        return

    import smbclient

    assert target.smb is not None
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
            f"SMB OK — {len(entries)} item(s)"
            + (f": {preview}" if preview else ""),
            flush=True,
        )
    except Exception as exc:
        raise ConnectionError(
            f"SMB connect failed for {cfg.unc_dir}: {exc}. "
            "Edit SMB_USERNAME / SMB_PASSWORD at the top of this script."
        ) from exc


def file_exists(target: OutputTarget, filename: str) -> bool:
    if target.kind == "local":
        assert target.local_path is not None
        return (target.local_path / filename).exists()
    import smbclient

    assert target.smb is not None
    try:
        return smbclient.path.exists(target.smb.file_unc(filename))
    except Exception:
        return False


def save_bytes(target: OutputTarget, filename: str, data: bytes) -> str:
    if target.kind == "local":
        assert target.local_path is not None
        path = target.local_path / filename
        path.write_bytes(data)
        return str(path)
    import smbclient

    assert target.smb is not None
    path = target.smb.file_unc(filename)
    with smbclient.open_file(path, mode="wb") as fh:
        fh.write(data)
    return path


def download_torrent(session: requests.Session, url: str) -> bytes | None:
    try:
        response = session.get(url, headers=HEADERS, timeout=30)
        if response.status_code == 200 and response.content:
            return response.content
        print(f" -> Failed {url} (Status: {response.status_code})")
        return None
    except requests.RequestException as exc:
        print(f" -> Error downloading {url}: {exc}")
        return None


def scrape_pages(
    start_page: int,
    end_page: int,
    target: OutputTarget,
    delay: float = DELAY,
    page_delay: float = PAGE_DELAY,
    max_downloads: int | None = MAX_DOWNLOADS,
) -> int:
    print(f"Scraping pages {start_page}–{end_page}\n", flush=True)
    session = requests.Session()
    downloaded_urls: set[str] = set()
    total = 0

    for page in range(start_page, end_page + 1):
        if max_downloads is not None and total >= max_downloads:
            break

        print(f"--- Processing page {page} ---", flush=True)
        try:
            response = session.get(BASE_URL.format(page), headers=HEADERS, timeout=30)
            if response.status_code != 200:
                print(f"Could not load page {page} (Status: {response.status_code})")
                continue

            soup = BeautifulSoup(response.text, "html.parser")
            links_found = 0

            for a_tag in soup.find_all("a", href=True):
                if max_downloads is not None and total >= max_downloads:
                    break
                href = a_tag["href"]
                if "/download/" not in href or not href.endswith(".torrent"):
                    continue

                torrent_url = (
                    href if href.startswith("http") else f"https://sukebei.nyaa.si{href}"
                )
                if torrent_url in downloaded_urls:
                    continue
                downloaded_urls.add(torrent_url)

                filename = torrent_url.rsplit("/", 1)[-1]
                if file_exists(target, filename):
                    print(f" -> Skip (exists): {filename}")
                    continue

                data = download_torrent(session, torrent_url)
                if data is None:
                    continue

                saved = save_bytes(target, filename, data)
                print(f" -> Saved: {saved}", flush=True)
                links_found += 1
                total += 1
                time.sleep(delay)

            print(f"Finished page {page}. Downloaded {links_found} new file(s).")
            time.sleep(page_delay)
        except requests.RequestException as exc:
            print(f"Error scraping page {page}: {exc}")

    return total


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sukebei → SMB (Thonny-safe single file)")
    parser.add_argument("-s", "--start", type=int, default=START_PAGE)
    parser.add_argument("-e", "--end", type=int, default=END_PAGE)
    parser.add_argument("-o", "--output", default=None, help="Local path or SMB UNC")
    parser.add_argument("--smb-host", default=None)
    parser.add_argument("--smb-share", default=None)
    parser.add_argument("--smb-dir", default=None)
    parser.add_argument("--smb-user", default=None)
    parser.add_argument("--smb-password", default=None)
    parser.add_argument("--smb-test-only", action="store_true", default=SMB_TEST_ONLY)
    parser.add_argument("--delay", type=float, default=DELAY)
    parser.add_argument("--page-delay", type=float, default=PAGE_DELAY)
    parser.add_argument("--max", type=int, default=MAX_DOWNLOADS)
    # Thonny may inject extra args; ignore unknowns
    args, _unknown = parser.parse_known_args(argv)
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.start < 1 or args.end < args.start:
        print("Invalid page range", file=sys.stderr)
        return 2

    user = args.smb_user if args.smb_user is not None else SMB_USERNAME
    password = args.smb_password if args.smb_password is not None else SMB_PASSWORD

    try:
        if args.smb_host or args.smb_share or args.smb_dir:
            target = make_smb_target(
                host=args.smb_host or SMB_HOST,
                share=args.smb_share or SMB_SHARE,
                directory=args.smb_dir or SMB_DIR,
                username=user,
                password=password,
            )
        else:
            target = parse_output(args.output, user, password)
        connect_output(target)
    except Exception as exc:
        print(f"Output connect failed: {exc}", file=sys.stderr)
        return 1

    if args.smb_test_only:
        print("SMB test only — exiting.")
        return 0

    total = scrape_pages(
        args.start,
        args.end,
        target,
        delay=args.delay,
        page_delay=args.page_delay,
        max_downloads=args.max,
    )
    print(f"\nBatch complete. {total} file(s) saved to {target.display}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
