"""手動備份 / 同步 (資料夾由使用者在介面選擇, 通常是 NAS 上的資料夾)。
- 資料庫: 用 SQLite 線上備份, 執行中也安全; 不要把資料庫直接放在 NAS 上執行。
- 縮圖: 單向複製新增的檔案 (筆電 -> 備份資料夾), 或反向還原 (備份資料夾 -> 筆電)。
- 還原資料庫: 只把備份裡的「檔案指紋快取」合併進目前資料庫 (不覆蓋你現有的批次與選擇)。"""
import glob
import os
import shutil
import sqlite3
import time

from . import cache
from . import db as dbm

DB_PREFIX = "photos_"


def _copy_new(job, src_files: list[str], dst_dir: str, label: str) -> tuple[int, int]:
    os.makedirs(dst_dir, exist_ok=True)
    existing = set(os.listdir(dst_dir))
    todo = [p for p in src_files if os.path.basename(p) not in existing]
    job.progress(total=len(todo), message=f"{label}: 需複製 {len(todo)} 個 (已存在 {len(src_files) - len(todo)} 個)")
    ok = 0
    for i, p in enumerate(todo, 1):
        job.check()
        try:
            tmp = os.path.join(dst_dir, os.path.basename(p) + ".part")
            shutil.copyfile(p, tmp)
            os.replace(tmp, os.path.join(dst_dir, os.path.basename(p)))
            ok += 1
        except OSError:
            pass
        job.progress(done=i)
    return ok, len(todo) - ok


def backup(job, cfg: dict, dest: str, with_thumbs: bool):
    if not os.path.isdir(dest):
        raise OSError(f"備份資料夾不存在或 NAS 未連線: {dest}")
    keep = int(cfg["cache"].get("backup_keep", 7))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    job.progress(total=1, message="備份資料庫中...")
    target = os.path.join(dest, f"{DB_PREFIX}{stamp}.sqlite")
    tmp = target + ".part"
    src = sqlite3.connect(cfg["db_path"])
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    os.replace(tmp, target)
    old = sorted(glob.glob(os.path.join(dest, f"{DB_PREFIX}*.sqlite")))
    for p in old[:-keep] if keep > 0 else []:
        try:
            os.remove(p)
        except OSError:
            pass
    msg = f"資料庫已備份: {os.path.basename(target)} (保留最近 {keep} 份)"
    if with_thumbs:
        thumbs = glob.glob(os.path.join(cache.thumbs_dir(cfg), "*.jpg"))
        # 舊式以 id 命名的縮圖不同步 (只有指紋命名的才能跨電腦共用)
        thumbs = [p for p in thumbs if "-" in os.path.basename(p)]
        ok, fail = _copy_new(job, thumbs, os.path.join(dest, "thumbs"), "同步縮圖")
        msg += f" | 縮圖新增 {ok} 個" + (f", 失敗 {fail}" if fail else "")
    job.progress(message=msg + " | 完成")


def restore(job, cfg: dict, src: str, with_thumbs: bool):
    if not os.path.isdir(src):
        raise OSError(f"備份資料夾不存在或 NAS 未連線: {src}")
    dbs = sorted(glob.glob(os.path.join(src, f"{DB_PREFIX}*.sqlite")))
    msg = ""
    if dbs:
        latest = dbs[-1]
        job.progress(total=1, message=f"合併快取: {os.path.basename(latest)}")
        conn = dbm.connect(cfg["db_path"])
        try:
            conn.execute("ATTACH DATABASE ? AS bk", (latest,))
            cols = [r[1] for r in conn.execute("PRAGMA bk.table_info(file_cache)")]
            if not cols:
                raise RuntimeError("備份檔沒有檔案指紋快取 (可能是舊版備份)")
            names = ",".join(cols)
            with conn:
                before = conn.execute("SELECT COUNT(*) FROM file_cache").fetchone()[0]
                # 只補進本機沒有的; 本機已有的以本機為準
                conn.execute(f"INSERT OR IGNORE INTO file_cache({names}) SELECT {names} FROM bk.file_cache")
                after = conn.execute("SELECT COUNT(*) FROM file_cache").fetchone()[0]
                # 備份裡有 AI/美學分數而本機沒有的, 也補上
                conn.execute(
                    """UPDATE file_cache SET aes_model=(SELECT aes_model FROM bk.file_cache b WHERE b.fp=file_cache.fp),
                       aesthetic=(SELECT aesthetic FROM bk.file_cache b WHERE b.fp=file_cache.fp),
                       emb=(SELECT emb FROM bk.file_cache b WHERE b.fp=file_cache.fp)
                       WHERE aesthetic IS NULL AND fp IN (SELECT fp FROM bk.file_cache WHERE aesthetic IS NOT NULL)"""
                )
                conn.execute(
                    """UPDATE file_cache SET vlm_model=(SELECT vlm_model FROM bk.file_cache b WHERE b.fp=file_cache.fp),
                       vlm_score=(SELECT vlm_score FROM bk.file_cache b WHERE b.fp=file_cache.fp),
                       vlm_json=(SELECT vlm_json FROM bk.file_cache b WHERE b.fp=file_cache.fp)
                       WHERE vlm_score IS NULL AND fp IN (SELECT fp FROM bk.file_cache WHERE vlm_score IS NOT NULL)"""
                )
            conn.execute("DETACH DATABASE bk")
            msg = f"快取新增 {after - before} 筆"
        finally:
            conn.close()
    else:
        msg = "備份資料夾內沒有資料庫備份"
    if with_thumbs:
        thumbs = glob.glob(os.path.join(src, "thumbs", "*.jpg"))
        ok, fail = _copy_new(job, thumbs, cache.thumbs_dir(cfg), "還原縮圖")
        msg += f" | 縮圖還原 {ok} 個" + (f", 失敗 {fail}" if fail else "")
    job.progress(message=msg + " | 完成")
