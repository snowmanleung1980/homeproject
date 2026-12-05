#!/usr/bin/env python3
r"""
OneJav torrent downloader for Thonny / Raspberry Pi.

Saves .torrent files over WebDAV (no SMB).
Bypasses Cloudflare via zendriver (Chromium).

Thonny packages: requests, zendriver
Also: sudo apt install chromium-browser
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import os
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin

import requests

# ==================== Settings (edit these) ====================
# Synology examples:
#   http://192.168.1.180:5005/bt/Watch/123/
#   https://192.168.1.180:5006/bt/Watch/123/
WEBDAV_URL = os.environ.get("WEBDAV_URL") or "http://192.168.1.180:5005/bt/Watch/123/"
WEBDAV_USERNAME = os.environ.get("WEBDAV_USERNAME") or "Snowman"
WEBDAV_PASSWORD = os.environ.get("WEBDAV_PASSWORD") or ""

LOCAL_DIR = ""  # e.g. "/home/kipi/Desktop/torrents"

START_PAGE = 1
END_PAGE = 10
DELAY = 1.0
PAGE_DELAY = 2.0
MAX_DOWNLOADS = None
WEBDAV_TEST_ONLY = False
HEADED = False
# ===============================================================

BASE_URL = "https://onejav.com/new?page={}"


def _dav_base() -> str:
    return WEBDAV_URL if WEBDAV_URL.endswith("/") else WEBDAV_URL + "/"


def _dav_session() -> requests.Session:
    s = requests.Session()
    if WEBDAV_USERNAME:
        s.auth = (WEBDAV_USERNAME, WEBDAV_PASSWORD)
    s.verify = False
    return s


def dav_file_url(filename: str) -> str:
    return urljoin(_dav_base(), quote(filename))


def connect_output(local_dir: str | None = None) -> str:
    if local_dir:
        path = Path(local_dir).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        print(f"Local output ready: {path.resolve()}", flush=True)
        return str(path)

    base = _dav_base()
    print(f"Connecting WebDAV {base}", flush=True)
    print(f"  user: {WEBDAV_USERNAME!r}", flush=True)
    s = _dav_session()
    try:
        r = s.request("PROPFIND", base, headers={"Depth": "0"}, timeout=20)
        if r.status_code in (401, 403):
            raise ConnectionError(
                f"WebDAV auth failed ({r.status_code}). "
                "Check WEBDAV_USERNAME / WEBDAV_PASSWORD."
            )
        if r.status_code == 404:
            _dav_mkcol_parents(s, base)
            r = s.request("PROPFIND", base, headers={"Depth": "0"}, timeout=20)
        if r.status_code not in (200, 207, 301, 302):
            raise ConnectionError(
                f"WebDAV connect failed ({r.status_code}): {r.text[:200]}"
            )
        print("WebDAV OK", flush=True)
        return "webdav"
    except requests.RequestException as exc:
        raise ConnectionError(
            f"WebDAV connect failed for {base}: {exc}. "
            "Enable WebDAV on the NAS; Synology often uses :5005 (http) or :5006 (https)."
        ) from exc


def _dav_mkcol_parents(session: requests.Session, folder_url: str) -> None:
    from urllib.parse import urlparse

    parsed = urlparse(folder_url)
    parts = [p for p in parsed.path.split("/") if p]
    built = f"{parsed.scheme}://{parsed.netloc}"
    for part in parts:
        built = built.rstrip("/") + "/" + quote(part)
        session.request("MKCOL", built + "/", timeout=15)


def file_exists(dest: str, filename: str) -> bool:
    if dest != "webdav":
        return (Path(dest) / filename).exists()
    r = _dav_session().request("HEAD", dav_file_url(filename), timeout=15)
    return r.status_code == 200


def save_bytes(dest: str, filename: str, data: bytes) -> str:
    if dest != "webdav":
        path = Path(dest) / filename
        path.write_bytes(data)
        return str(path)
    url = dav_file_url(filename)
    r = _dav_session().put(url, data=data, timeout=60)
    if r.status_code not in (200, 201, 204):
        raise RuntimeError(f"WebDAV PUT failed ({r.status_code}) for {url}: {r.text[:200]}")
    return url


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
    dest: str,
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
                if file_exists(dest, filename):
                    print(f" -> Skip (exists): {filename}")
                    continue
                try:
                    data = await _download_via_fetch(page, torrent_url)
                    saved = save_bytes(dest, filename, data)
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
    p = argparse.ArgumentParser(description="OneJav → WebDAV")
    p.add_argument("-s", "--start", type=int, default=START_PAGE)
    p.add_argument("-e", "--end", type=int, default=END_PAGE)
    p.add_argument("--webdav-url", default=None)
    p.add_argument("--webdav-user", default=None)
    p.add_argument("--webdav-password", default=None)
    p.add_argument("-o", "--output", default=None)
    p.add_argument("--test-only", action="store_true", default=WEBDAV_TEST_ONLY)
    p.add_argument("--delay", type=float, default=DELAY)
    p.add_argument("--page-delay", type=float, default=PAGE_DELAY)
    p.add_argument("--max", type=int, default=MAX_DOWNLOADS)
    p.add_argument("--headed", action="store_true", default=HEADED)
    args, _ = p.parse_known_args(argv)
    return args


def main(argv: list[str] | None = None) -> int:
    global WEBDAV_URL, WEBDAV_USERNAME, WEBDAV_PASSWORD

    try:
        import urllib3

        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    except Exception:
        pass

    args = parse_args(argv)
    if args.webdav_url:
        WEBDAV_URL = args.webdav_url
    if args.webdav_user is not None:
        WEBDAV_USERNAME = args.webdav_user
    if args.webdav_password is not None:
        WEBDAV_PASSWORD = args.webdav_password

    if args.start < 1 or args.end < args.start:
        print("Invalid page range", file=sys.stderr)
        return 2

    local = args.output or LOCAL_DIR or None
    try:
        dest = connect_output(local if local else None)
    except Exception as exc:
        print(f"Output connect failed: {exc}", file=sys.stderr)
        return 1

    if args.test_only:
        print("WebDAV test only — exiting.")
        return 0

    try:
        total = asyncio.run(
            scrape_pages(
                args.start,
                args.end,
                dest,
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

    print(f"\nBatch complete. {total} file(s) saved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
