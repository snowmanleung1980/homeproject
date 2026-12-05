#!/usr/bin/env python3
"""
Download .torrent files from sukebei.nyaa.si → SMB watch folder on Raspberry Pi.

Edit the SMB_* defaults below, or pass --smb-user / --smb-password / -o.
"""

from __future__ import annotations

import argparse
import sys
import time

import requests
from bs4 import BeautifulSoup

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

BASE_URL = "https://sukebei.nyaa.si/?f=2&c=2_2&q=&s=seeders&o=desc&p={}"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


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
    target,
    delay: float = 1.5,
    page_delay: float = 3.0,
    max_downloads: int | None = None,
) -> int:
    print(f"Scraping pages {start_page}–{end_page}\n")

    session = requests.Session()
    downloaded_urls: set[str] = set()
    total = 0

    for page in range(start_page, end_page + 1):
        if max_downloads is not None and total >= max_downloads:
            break

        print(f"--- Processing page {page} ---")
        page_url = BASE_URL.format(page)

        try:
            response = session.get(page_url, headers=HEADERS, timeout=30)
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
                if exists(target, filename):
                    print(f" -> Skip (exists): {filename}")
                    continue

                data = download_torrent(session, torrent_url)
                if data is None:
                    continue

                saved = write_bytes(target, filename, data)
                print(f" -> Saved to SMB/local: {saved}")
                links_found += 1
                total += 1
                time.sleep(delay)

            print(f"Finished page {page}. Downloaded {links_found} new torrent file(s).")
            time.sleep(page_delay)

        except requests.RequestException as exc:
            print(f"Error scraping page {page}: {exc}")

    return total


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Sukebei → SMB. Default save: "
            rf"\\{SMB_HOST}\{SMB_SHARE}\{SMB_DIR}"
        )
    )
    parser.add_argument("-s", "--start", type=int, default=1, help="First page (default: 1)")
    parser.add_argument("-e", "--end", type=int, default=2, help="Last page (default: 2)")
    parser.add_argument("--delay", type=float, default=1.5, help="Seconds between downloads")
    parser.add_argument("--page-delay", type=float, default=3.0, help="Seconds between pages")
    parser.add_argument("--max", type=int, default=None, help="Stop after N successful downloads")
    add_smb_arguments(parser)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.start < 1 or args.end < args.start:
        print("Invalid page range: --start must be >= 1 and --end >= --start", file=sys.stderr)
        return 2

    # Apply script-level defaults if CLI left user/pass unset and constants were edited
    if args.smb_user is None and SMB_USERNAME:
        args.smb_user = SMB_USERNAME
    if args.smb_password is None and SMB_PASSWORD:
        args.smb_password = SMB_PASSWORD
    if args.smb_host is None and args.output is None:
        args.smb_host = SMB_HOST
        args.smb_share = args.smb_share or SMB_SHARE
        args.smb_dir = args.smb_dir or SMB_DIR

    try:
        target = resolve_output_from_args(args)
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
    print(f"\nBatch complete. {total} new torrent file(s) saved to {target.display}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
