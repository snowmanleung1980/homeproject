"""快取管理: 清除久未出現的檔案、縮圖容量上限、統計、匯入舊批次資料。"""
import os
import time

from . import cache
from . import db as dbm


def purge_missing(conn, cfg: dict) -> int:
    """檔案消失超過 missing_days 天 -> 視為已刪除, 清掉它的快取與縮圖。回傳清除的檔案數。"""
    limit = time.time() - float(cfg["cache"].get("missing_days", 30)) * 86400
    rows = conn.execute("SELECT id, fp FROM files WHERE missing_since IS NOT NULL AND missing_since<?", (limit,)).fetchall()
    if not rows:
        return 0
    fps = {r["fp"] for r in rows if r["fp"]}
    with conn:
        conn.executemany("DELETE FROM files WHERE id=?", [(r["id"],) for r in rows])
        for fp in fps:
            still = conn.execute("SELECT 1 FROM files WHERE fp=? LIMIT 1", (fp,)).fetchone()
            if not still:  # 沒有任何檔案還用這個指紋才清 (複製的檔案仍在就保留)
                conn.execute("DELETE FROM file_cache WHERE fp=?", (fp,))
                try:
                    os.remove(cache.thumb_path(cfg, fp))
                except OSError:
                    pass
    return len(rows)


def thumb_usage(cfg: dict):
    d = cache.thumbs_dir(cfg)
    files, total = [], 0
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.name.endswith(".jpg"):
                    st = e.stat()
                    files.append((st.st_mtime, st.st_size, e.path))
                    total += st.st_size
    except OSError:
        pass
    return files, total


def trim_thumbs(cfg: dict, limit_gb: float | None = None) -> int:
    """縮圖超過容量上限 -> 刪最久沒用的 (降到上限 90%)。只刪縮圖, 分數與特徵都保留; 需要時會從原檔重做。"""
    limit = (limit_gb if limit_gb is not None else float(cfg["cache"].get("max_thumb_gb", 100))) * 1024**3
    files, total = thumb_usage(cfg)
    if total <= limit:
        return 0
    files.sort()
    target, removed = limit * 0.9, 0
    for _, size, path in files:
        if total <= target:
            break
        try:
            os.remove(path)
            total -= size
            removed += 1
        except OSError:
            pass
    return removed


def stats(conn, cfg: dict) -> dict:
    def n(sql):
        return conn.execute(sql).fetchone()[0]

    files, tsize = thumb_usage(cfg)
    dbsize = os.path.getsize(cfg["db_path"]) if os.path.exists(cfg["db_path"]) else 0
    return {
        "files": n("SELECT COUNT(*) FROM files WHERE missing_since IS NULL"),
        "files_no_fp": n("SELECT COUNT(*) FROM files WHERE missing_since IS NULL AND fp IS NULL"),
        "files_missing": n("SELECT COUNT(*) FROM files WHERE missing_since IS NOT NULL"),
        "cached": n("SELECT COUNT(*) FROM file_cache WHERE analyzed=1"),
        "aesthetic": n("SELECT COUNT(*) FROM file_cache WHERE aesthetic IS NOT NULL"),
        "vlm": n("SELECT COUNT(*) FROM file_cache WHERE vlm_score IS NOT NULL"),
        "thumbs": len(files),
        "thumb_gb": round(tsize / 1024**3, 2),
        "thumb_limit_gb": float(cfg["cache"].get("max_thumb_gb", 100)),
        "db_mb": round(dbsize / 1024**2, 1),
        "roots": [dict(r) for r in conn.execute("SELECT path,last_scan,last_count FROM index_roots ORDER BY path")],
    }


def import_old(job, cfg: dict):
    """把舊批次 (尚未有指紋) 的分析結果匯入快取: 讀每個檔案的少量資料算指紋, 縮圖改名為指紋命名。
    原檔已不存在 (例如筆電副本被搬走) 的會略過。"""
    conn = dbm.connect(cfg["db_path"])
    try:
        rows = conn.execute(
            """SELECT p.*, b.model AS bmodel FROM photos p JOIN batches b ON b.id=p.batch_id
               WHERE p.fp IS NULL AND p.status='prepped'"""
        ).fetchall()
        job.progress(total=len(rows), message=f"匯入舊批次 {len(rows)} 張")
        default_vlm = cfg["lmstudio"]["model"]
        aes_model = cfg.get("aesthetic", {}).get("model", "vit_l_14")
        ok = skipped = 0
        for i, p in enumerate(rows, 1):
            job.check()
            job.progress(done=i)
            fp = cache.safe_fingerprint(p["path"])
            if not fp:
                skipped += 1
                continue
            old_thumb = os.path.join(cache.thumbs_dir(cfg), f"{p['id']}.jpg")
            new_thumb = cache.thumb_path(cfg, fp)
            if os.path.exists(old_thumb):
                if os.path.exists(new_thumb):
                    os.remove(old_thumb)
                else:
                    os.replace(old_thumb, new_thumb)
            with conn:
                conn.execute("UPDATE photos SET fp=? WHERE id=?", (fp, p["id"]))
                # 舊資料沒存原圖長邊; 因解析度太低被淘汰的不匯入, 之後遇到會重新分析
                if p["reject_reason"] != "解析度太低" and not cache.get(conn, fp):
                    tech = p["tech_score"] if p["tech_score"] is not None else p["local_score"]
                    cache.put_analysis(conn, fp, {
                        "ts": p["ts"], "width": p["width"], "height": p["height"], "orig_long": None,
                        "blur": p["blur"], "brightness": p["brightness"], "faces": p["faces"],
                        "phash": p["phash"], "tech_score": tech,
                    })
                h = cache.get(conn, fp)
                if h is not None and p["aesthetic"] is not None and p["aesthetic"] >= 0 and p["emb"] and h["aesthetic"] is None:
                    cache.put_aesthetic(conn, fp, aes_model, p["aesthetic"], p["emb"])
                if h is not None and p["vlm_score"] is not None and h["vlm_score"] is None:
                    cache.put_vlm(conn, fp, p["bmodel"] or default_vlm, p["vlm_score"], p["vlm_json"])
            ok += 1
        job.progress(message=f"匯入完成: {ok} 張進入快取, {skipped} 張原檔找不到而略過")
    finally:
        conn.close()
