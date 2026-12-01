"""掃描 NAS 資料夾 (唯讀: 只列目錄與取得檔案大小/時間)。"""
import os
import random

from .imgio import RAW_EXT, is_hidden_dir, is_photo


def iter_files(top: str):
    """遞迴列出照片。跳過 @eaDir / #recycle 等系統資料夾。"""
    stack = [top]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not is_hidden_dir(e.name):
                                stack.append(e.path)
                        elif e.is_file() and is_photo(e.name) and not e.name.startswith("."):
                            st = e.stat()
                            yield e.path, st.st_size, st.st_mtime
                    except OSError:
                        continue
        except OSError:
            continue


def scan_folders(folders: list[str], sample_n: int, stop_check) -> list[tuple]:
    """回傳 [(path, size, mtime, sidecar)]。RAW+JPG/HEIC 同名只保留一筆, RAW 記為 sidecar。"""
    groups: dict[tuple, list] = {}
    count = 0
    for folder in folders:
        for path, size, mtime in iter_files(folder):
            d, fn = os.path.split(path)
            stem = os.path.splitext(fn)[0]
            groups.setdefault((d.lower(), stem.lower()), []).append((path, size, mtime))
            count += 1
            if count % 500 == 0:
                stop_check()
    items = []
    for entries in groups.values():
        raws = [e for e in entries if os.path.splitext(e[0])[1].lower() in RAW_EXT]
        others = [e for e in entries if e not in raws]
        if others:
            main = sorted(others, key=lambda e: e[0])[0]
            side = raws[0][0] if raws else None
        else:
            main, side = raws[0], None
        items.append((main[0], main[1], main[2], side))
    items.sort(key=lambda x: x[0])
    if sample_n and sample_n < len(items):
        items = sorted(random.Random(42).sample(items, sample_n), key=lambda x: x[0])
    return items


def count_photos(folder: str, limit: int = 100000) -> int:
    """快速統計某資料夾 (含子資料夾) 的照片數, 供介面顯示。"""
    n = 0
    for _ in iter_files(folder):
        n += 1
        if n >= limit:
            break
    return n
