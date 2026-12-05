#!/usr/bin/env python3
"""
Download .torrent files from onejav.com → SMB watch folder on Raspberry Pi.

OneJav is behind Cloudflare; this uses zendriver (Chromium) + CDP Fetch
to clear the challenge and capture torrent bytes.

Edit the SMB_* defaults below, or pass --smb-user / --smb-password / -o.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import sys
import time
from typing import Any

from storage import (
    DEFAULT_SMB_DIR,
    DEFAULT_SMB_HOST,
    DEFAULT_SMB_PASSWORD,
    DEFAULT_SMB_SHARE,
    DEFAULT_SMB_USERNAME,
    add_smb_arguments,
    connect_output,
    exists,
    resolve_output_from_args,
    write_bytes,
)

# ---- SMB destination (edit on the Pi; CLI/env override these) ----
SMB_HOST = DEFAULT_SMB_HOST          # 192.168.1.180
SMB_SHARE = DEFAULT_SMB_SHARE        # bt
SMB_DIR = DEFAULT_SMB_DIR            # Watch\123
SMB_USERNAME = DEFAULT_SMB_USERNAME  # guest / your NAS user
SMB_PASSWORD = DEFAULT_SMB_PASSWORD  # set here or via --smb-password

BASE_URL = "https://onejav.com/new?page={}"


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
    """Navigate to torrent URL and capture response body via CDP Fetch."""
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
    target,
    delay: float = 1.0,
    page_delay: float = 2.0,
    headless: bool = True,
    max_downloads: int | None = None,
) -> int:
    import zendriver as zd

    print(f"Scraping pages {start_page}–{end_page} via Chromium (Cloudflare bypass)\n")

    browser = await zd.start(headless=headless, sandbox=False)
    total = 0
    try:
        first = await browser.get(BASE_URL.format(start_page))
        await _wait_for_clearance(first)
        print("Cloudflare clearance OK")

        for page_no in range(start_page, end_page + 1):
            if max_downloads is not None and total >= max_downloads:
                break

            print(f"--- Processing page {page_no} ---")
            page = await browser.get(BASE_URL.format(page_no))
            await _wait_for_clearance(page)
            links = await _collect_download_links(page)
            print(f"Found {len(links)} torrent link(s)")

            links_found = 0
            for torrent_url in links:
                if max_downloads is not None and total >= max_downloads:
                    break

                filename = torrent_url.rsplit("/", 1)[-1]
                if not filename.endswith(".torrent"):
                    filename += ".torrent"

                if exists(target, filename):
                    print(f" -> Skip (exists): {filename}")
                    continue

                try:
                    data = await _download_via_fetch(page, torrent_url)
                    saved = write_bytes(target, filename, data)
                    print(f" -> Saved to SMB/local: {saved} ({len(data)} bytes)")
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

            print(f"Finished page {page_no}. Downloaded {links_found} new torrent file(s).")
            await asyncio.sleep(page_delay)
    finally:
        await browser.stop()

    return total


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "OneJav → SMB (Cloudflare-aware). Default save: "
            rf"\\{SMB_HOST}\{SMB_SHARE}\{SMB_DIR}"
        )
    )
    parser.add_argument("-s", "--start", type=int, default=1, help="First page (default: 1)")
    parser.add_argument("-e", "--end", type=int, default=10, help="Last page (default: 10)")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between downloads")
    parser.add_argument("--page-delay", type=float, default=2.0, help="Seconds between pages")
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Show browser window (use if headless Cloudflare fails)",
    )
    parser.add_argument("--max", type=int, default=None, help="Stop after N successful downloads")
    add_smb_arguments(parser)
    return parser.parse_args(argv)


def _apply_script_smb_defaults(args: argparse.Namespace) -> None:
    if args.smb_user is None and SMB_USERNAME:
        args.smb_user = SMB_USERNAME
    if args.smb_password is None and SMB_PASSWORD:
        args.smb_password = SMB_PASSWORD
    if args.smb_host is None and args.output is None:
        args.smb_host = SMB_HOST
        args.smb_share = args.smb_share or SMB_SHARE
        args.smb_dir = args.smb_dir or SMB_DIR


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.start < 1 or args.end < args.start:
        print("Invalid page range: --start must be >= 1 and --end >= --start", file=sys.stderr)
        return 2

    _apply_script_smb_defaults(args)

    try:
        target = resolve_output_from_args(args)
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

    print(f"\nBatch complete. {total} new torrent file(s) saved to {target.display}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
