#!/usr/bin/env python3
"""Download .torrent files from onejav.com — Raspberry Pi / Linux version."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://onejav.com/new?page={}"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}
DEFAULT_DOWNLOAD_DIR = Path(
    os.environ.get("TORRENT_DOWNLOAD_DIR", Path.home() / "Downloads" / "torrent")
)


def download_torrent(session: requests.Session, url: str, filepath: Path) -> bool:
    try:
        response = session.get(url, headers=HEADERS, timeout=30)
        if response.status_code == 200:
            filepath.write_bytes(response.content)
            print(f" -> Downloaded: {filepath.name}")
            return True
        print(f" -> Failed {filepath.name} (Status: {response.status_code})")
        return False
    except requests.RequestException as exc:
        print(f" -> Error downloading {filepath.name}: {exc}")
        return False


def scrape_pages(
    start_page: int,
    end_page: int,
    download_dir: Path,
    delay: float = 1.0,
    page_delay: float = 2.0,
) -> int:
    download_dir.mkdir(parents=True, exist_ok=True)
    print(f"Target directory: {download_dir.resolve()}")
    print(f"Scraping pages {start_page}–{end_page}\n")

    session = requests.Session()
    downloaded_urls: set[str] = set()
    total = 0

    for page in range(start_page, end_page + 1):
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
                href = a_tag["href"]
                # Match torrent endpoint and onejav filename prefix
                if "/torrent/" not in href or "onejav.com_" not in href:
                    continue

                torrent_url = (
                    href if href.startswith("http") else f"https://onejav.com{href}"
                )
                if torrent_url in downloaded_urls:
                    continue
                downloaded_urls.add(torrent_url)

                filename = torrent_url.rsplit("/", 1)[-1]
                if not filename.endswith(".torrent"):
                    filename += ".torrent"

                filepath = download_dir / filename
                if filepath.exists():
                    print(f" -> Skip (exists): {filename}")
                    continue

                if download_torrent(session, torrent_url, filepath):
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
        description="Scrape and download torrents from onejav.com (Raspberry Pi)."
    )
    parser.add_argument(
        "-s",
        "--start",
        type=int,
        default=1,
        help="First page to scrape (default: 1)",
    )
    parser.add_argument(
        "-e",
        "--end",
        type=int,
        default=10,
        help="Last page to scrape (default: 10)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_DOWNLOAD_DIR,
        help=f"Download directory (default: {DEFAULT_DOWNLOAD_DIR})",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Seconds between torrent downloads (default: 1.0)",
    )
    parser.add_argument(
        "--page-delay",
        type=float,
        default=2.0,
        help="Seconds between list pages (default: 2.0)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.start < 1 or args.end < args.start:
        print("Invalid page range: --start must be >= 1 and --end >= --start", file=sys.stderr)
        return 2

    total = scrape_pages(
        args.start,
        args.end,
        args.output.expanduser(),
        delay=args.delay,
        page_delay=args.page_delay,
    )
    print(f"\nBatch complete. {total} new torrent file(s) saved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
