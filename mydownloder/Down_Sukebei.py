#!/usr/bin/env python3
r"""
Sukebei torrent downloader for Thonny / Raspberry Pi.

Saves .torrent files over WebDAV (no SMB).

Thonny packages: requests, beautifulsoup4
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

# ==================== Settings (edit these) ====================
# Synology examples:
#   http://192.168.1.180:5005/bt/Watch/123/
#   https://192.168.1.180:5006/bt/Watch/123/
# Trailing slash recommended.
WEBDAV_URL = os.environ.get("WEBDAV_URL") or "http://192.168.1.180:5005/bt/Watch/123/"
WEBDAV_USERNAME = os.environ.get("WEBDAV_USERNAME") or "Snowman"
WEBDAV_PASSWORD = os.environ.get("WEBDAV_PASSWORD") or ""

# Or save locally instead of WebDAV (leave empty to use WebDAV)
LOCAL_DIR = ""  # e.g. "/home/kipi/Desktop/torrents"

START_PAGE = 1
END_PAGE = 2
DELAY = 1.5
PAGE_DELAY = 3.0
MAX_DOWNLOADS = None
WEBDAV_TEST_ONLY = False
# ===============================================================

BASE_URL = "https://sukebei.nyaa.si/?f=2&c=2_2&q=&s=seeders&o=desc&p={}"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


def _dav_base() -> str:
    return WEBDAV_URL if WEBDAV_URL.endswith("/") else WEBDAV_URL + "/"


def _dav_auth() -> tuple[str, str] | None:
    if WEBDAV_USERNAME:
        return (WEBDAV_USERNAME, WEBDAV_PASSWORD)
    return None


def _dav_session() -> requests.Session:
    s = requests.Session()
    s.auth = _dav_auth()
    s.verify = False  # many home NAS use self-signed HTTPS
    s.headers.update({"User-Agent": HEADERS["User-Agent"]})
    return s


def dav_file_url(filename: str) -> str:
    # quote path segment but keep slash structure in base
    return urljoin(_dav_base(), quote(filename))


def connect_output(local_dir: str | None = None) -> str:
    """Return 'webdav' or local path string after verifying destination."""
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
        # PROPFIND depth 0 = does folder exist / auth OK
        r = s.request(
            "PROPFIND",
            base,
            headers={"Depth": "0"},
            timeout=20,
        )
        if r.status_code in (401, 403):
            raise ConnectionError(
                f"WebDAV auth failed ({r.status_code}). "
                "Check WEBDAV_USERNAME / WEBDAV_PASSWORD."
            )
        if r.status_code == 404:
            # try create collection chain lightly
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
            "Enable WebDAV on the NAS and set WEBDAV_URL "
            "(Synology often :5005 http or :5006 https)."
        ) from exc


def _dav_mkcol_parents(session: requests.Session, folder_url: str) -> None:
    """Best-effort MKCOL for each path segment under the host."""
    from urllib.parse import urlparse

    parsed = urlparse(folder_url)
    parts = [p for p in parsed.path.split("/") if p]
    built = f"{parsed.scheme}://{parsed.netloc}"
    for part in parts:
        built = built.rstrip("/") + "/" + quote(part)
        resp = session.request("MKCOL", built + "/", timeout=15)
        # 201 created, 405/409 already exists — ignore
        if resp.status_code not in (201, 301, 302, 405, 409, 200):
            # keep going; PUT may still work if folder exists
            pass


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
    dest: str,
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
                if file_exists(dest, filename):
                    print(f" -> Skip (exists): {filename}")
                    continue

                data = download_torrent(session, torrent_url)
                if data is None:
                    continue
                saved = save_bytes(dest, filename, data)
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
    p = argparse.ArgumentParser(description="Sukebei → WebDAV")
    p.add_argument("-s", "--start", type=int, default=START_PAGE)
    p.add_argument("-e", "--end", type=int, default=END_PAGE)
    p.add_argument("--webdav-url", default=None)
    p.add_argument("--webdav-user", default=None)
    p.add_argument("--webdav-password", default=None)
    p.add_argument("-o", "--output", default=None, help="Local folder instead of WebDAV")
    p.add_argument("--test-only", action="store_true", default=WEBDAV_TEST_ONLY)
    p.add_argument("--delay", type=float, default=DELAY)
    p.add_argument("--page-delay", type=float, default=PAGE_DELAY)
    p.add_argument("--max", type=int, default=MAX_DOWNLOADS)
    args, _ = p.parse_known_args(argv)
    return args


def main(argv: list[str] | None = None) -> int:
    global WEBDAV_URL, WEBDAV_USERNAME, WEBDAV_PASSWORD

    # quiet urllib3 warning when verify=False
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

    total = scrape_pages(
        args.start,
        args.end,
        dest,
        delay=args.delay,
        page_delay=args.page_delay,
        max_downloads=args.max,
    )
    print(f"\nBatch complete. {total} file(s) saved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
