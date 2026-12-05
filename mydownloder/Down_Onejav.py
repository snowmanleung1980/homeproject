#!/usr/bin/env python3
r"""
OneJav torrent downloader for Thonny / Raspberry Pi.

Press Run in Thonny. Files go to SMB \\192.168.1.180\bt\Watch\123

Bypasses Cloudflare via zendriver (Chromium).

Install in Thonny (Tools → Manage packages):
  smbprotocol, zendriver
Also install Chromium on the Pi: sudo apt install chromium-browser
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# ==================== Settings (edit these) ====================
SMB_HOST = "192.168.1.180"
SMB_SHARE = "bt"
SMB_DIR = r"Watch\123"
SMB_USERNAME = os.environ.get("SMB_USERNAME") or "guest"
SMB_PASSWORD = os.environ.get("SMB_PASSWORD") or ""

START_PAGE = 1
END_PAGE = 10
DELAY = 1.0
PAGE_DELAY = 2.0
MAX_DOWNLOADS = None
SMB_TEST_ONLY = False
HEADED = False  # True = show browser window
# ===============================================================

BASE_URL = "https://onejav.com/new?page={}"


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
    kind: str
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


def _is_download_href(href: str) -> bool:
    return (
        "/download/" in href
        and "onejav.com_" in href
        and href.endswith(".torrent")
    )


async def _wait_for_clearance(page: Any, timeout_s: float = 90.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        html = await page.get_content()
        title = await page.evaluate("document.title || ''")
        challenge = (
            "Just a moment" in html
            or "security verification" in html.lower()
            or "cf-browser-verification" in html
        )
        if not challenge and len(html) > 5000 and "onejav" in title.lower():
            return
        await page.sleep(1)
    raise TimeoutError("Cloudflare clearance timed out on onejav.com")


async def _collect_download_links(page: Any) -> list[str]:
    links = await page.evaluate(
        """
        [...document.querySelectorAll('a[href]')]
          .map(a => a.getAttribute('href'))
          .filter(Boolean)
        """
    )
    out: list[str] = []
    seen: set[str] = set()
    for href in links or []:
        if not _is_download_href(href):
            continue
        url = href if href.startswith("http") else f"https://onejav.com{href}"
        if url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out


async def _download_via_fetch(page: Any, url: str, timeout_s: float = 45.0) -> bytes:
    from zendriver import cdp

    loop = asyncio.get_running_loop()
    future: asyncio.Future[bytes] = loop.create_future()

    async def on_paused(event: cdp.fetch.RequestPaused) -> None:
        try:
            req_url = event.request.url
            is_torrent = (
                req_url.endswith(".torrent")
                or "file.onejav.com" in req_url
                or "/torrents/" in req_url
            )
            if (
                is_torrent
                and event.response_status_code
                and int(event.response_status_code) == 200
                and not future.done()
            ):
                body, is_b64 = await page.send(cdp.fetch.get_response_body(event.request_id))
                data = base64.b64decode(body) if is_b64 else body.encode("latin1")
                if data.startswith(b"d") or b"announce" in data[:256]:
                    future.set_result(data)
        except Exception as exc:
            if not future.done():
                future.set_exception(exc)
        finally:
            try:
                await page.send(cdp.fetch.continue_response(event.request_id))
            except Exception:
                try:
                    await page.send(cdp.fetch.continue_request(event.request_id))
                except Exception:
                    pass

    await page.send(
        cdp.fetch.enable(
            patterns=[
                cdp.fetch.RequestPattern(
                    url_pattern="*",
                    request_stage=cdp.fetch.RequestStage.RESPONSE,
                )
            ]
        )
    )
    page.add_handler(cdp.fetch.RequestPaused, on_paused)
    try:
        await page.get(url)
        return await asyncio.wait_for(asyncio.shield(future), timeout=timeout_s)
    finally:
        try:
            page.remove_handlers(cdp.fetch.RequestPaused, on_paused)
        except Exception:
            pass
        try:
            await page.send(cdp.fetch.disable())
        except Exception:
            pass


async def scrape_pages(
    start_page: int,
    end_page: int,
    target: OutputTarget,
    delay: float = DELAY,
    page_delay: float = PAGE_DELAY,
    headless: bool = True,
    max_downloads: int | None = MAX_DOWNLOADS,
) -> int:
    import zendriver as zd

    print(
        f"Scraping pages {start_page}–{end_page} via Chromium (Cloudflare bypass)\n",
        flush=True,
    )
    browser = await zd.start(headless=headless, sandbox=False)
    total = 0
    try:
        first = await browser.get(BASE_URL.format(start_page))
        await _wait_for_clearance(first)
        print("Cloudflare clearance OK", flush=True)

        for page_no in range(start_page, end_page + 1):
            if max_downloads is not None and total >= max_downloads:
                break

            print(f"--- Processing page {page_no} ---", flush=True)
            page = await browser.get(BASE_URL.format(page_no))
            await _wait_for_clearance(page)
            links = await _collect_download_links(page)
            print(f"Found {len(links)} torrent link(s)", flush=True)

            links_found = 0
            for torrent_url in links:
                if max_downloads is not None and total >= max_downloads:
                    break

                filename = torrent_url.rsplit("/", 1)[-1]
                if not filename.endswith(".torrent"):
                    filename += ".torrent"

                if file_exists(target, filename):
                    print(f" -> Skip (exists): {filename}")
                    continue

                try:
                    data = await _download_via_fetch(page, torrent_url)
                    saved = save_bytes(target, filename, data)
                    print(f" -> Saved: {saved} ({len(data)} bytes)", flush=True)
                    links_found += 1
                    total += 1
                except Exception as exc:
                    print(f" -> Failed {filename}: {exc}")

                try:
                    page = await browser.get(BASE_URL.format(page_no))
                    await _wait_for_clearance(page)
                except Exception:
                    pass
                await asyncio.sleep(delay)

            print(f"Finished page {page_no}. Downloaded {links_found} new file(s).")
            await asyncio.sleep(page_delay)
    finally:
        await browser.stop()

    return total


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OneJav → SMB (Thonny-safe single file)")
    parser.add_argument("-s", "--start", type=int, default=START_PAGE)
    parser.add_argument("-e", "--end", type=int, default=END_PAGE)
    parser.add_argument("-o", "--output", default=None)
    parser.add_argument("--smb-host", default=None)
    parser.add_argument("--smb-share", default=None)
    parser.add_argument("--smb-dir", default=None)
    parser.add_argument("--smb-user", default=None)
    parser.add_argument("--smb-password", default=None)
    parser.add_argument("--smb-test-only", action="store_true", default=SMB_TEST_ONLY)
    parser.add_argument("--delay", type=float, default=DELAY)
    parser.add_argument("--page-delay", type=float, default=PAGE_DELAY)
    parser.add_argument("--max", type=int, default=MAX_DOWNLOADS)
    parser.add_argument("--headed", action="store_true", default=HEADED)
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

    try:
        total = asyncio.run(
            scrape_pages(
                args.start,
                args.end,
                target,
                delay=args.delay,
                page_delay=args.page_delay,
                headless=not args.headed,
                max_downloads=args.max,
            )
        )
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    except Exception as exc:
        print(f"Fatal: {exc}", file=sys.stderr)
        return 1

    print(f"\nBatch complete. {total} file(s) saved to {target.display}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
