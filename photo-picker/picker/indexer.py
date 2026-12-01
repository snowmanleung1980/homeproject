"""NAS 索引: 階段 1 建目錄 (只列檔名/大小/時間) + 階段 2 算檔案指紋 (每檔只讀約 192KB)。
不做縮圖/分析, 所以可以一次掃整個 NAS; 之後建批次時, 已有指紋的檔案可跳過重複工作。"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

from . import cache
from . import db as dbm
from .cachemgr import purge_missing, trim_thumbs
from .imgio import is_hidden_dir, is_media


def _walk(root: str, job, cfg: dict | None = None):
    """遞迴列出媒體。回傳 (清單, 錯誤數)。任何資料夾讀取失敗都算錯誤 (用來避免誤判檔案消失)。

    僅列名 + DirEntry.stat(); **永不**解碼影格／OpenCV／寫縮圖。
    """
    out, errors, stack = [], 0, [root]
    while stack:
        job.check()
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not is_hidden_dir(e.name):
                                stack.append(e.path)
                        elif e.is_file() and is_media(e.name, cfg) and not e.name.startswith("."):
                            st = e.stat()
                            out.append((e.path, st.st_size, st.st_mtime))
                    except OSError:
                        errors += 1
        except OSError:
            errors += 1
        if len(out) % 2000 < 50:
            job.progress(message=f"建目錄中: 已找到 {len(out)} 個檔案 ({cur[-40:]})")
    return out, errors


def _prefix_sql():
    return "lower(substr(path,1,?))=lower(?)"


def index_roots(job, cfg: dict, roots: list[str], force: bool = False):
    conn = dbm.connect(cfg["db_path"])
    try:
        notes = []
        for root in roots:
            job.check()
            if not os.path.isdir(root):
                notes.append(f"略過 {root}: 無法存取 (NAS 未連線?), 不影響既有資料")
                continue
            notes.append(_index_one(job, conn, cfg, root, force))
        job.progress(message=" | ".join(notes))
        # 階段 2: 指紋 (照片與影片同一 byte-level fp; 不解碼)
        _fingerprint(job, conn, cfg, roots)
        n_purged = purge_missing(conn, cfg)
        trimmed = trim_thumbs(cfg)
        extra = f" | 清除久未出現的檔案快取 {n_purged} 筆" if n_purged else ""
        extra += f" | 縮圖超過上限, 已清掉 {trimmed} 張" if trimmed else ""
        job.progress(message=" | ".join(notes) + extra + " | 完成")
    finally:
        conn.close()


def _index_one(job, conn, cfg: dict, root: str, force: bool) -> str:
    start = time.time()
    found, errors = _walk(root, job, cfg)
    prefix = root.rstrip("\\/") + os.sep
    existing = {
        r["path"]: (r["size"], r["mtime"], r["fp"])
        for r in conn.execute(f"SELECT path,size,mtime,fp FROM files WHERE {_prefix_sql()}", (len(prefix), prefix))
    }
    seen, new_or_changed = [], []
    for p, size, mtime in found:
        old = existing.get(p)
        if old and old[0] == size and abs((old[1] or 0) - mtime) < 1 and old[2]:
            seen.append((start, p))
        else:
            new_or_changed.append((p, root, size, mtime, start))
    with conn:
        conn.executemany("UPDATE files SET last_seen=?, missing_since=NULL WHERE path=?", seen)
        conn.executemany(
            "INSERT INTO files(path,root,size,mtime,fp,last_seen,missing_since) VALUES (?,?,?,?,NULL,?,NULL) "
            "ON CONFLICT(path) DO UPDATE SET root=excluded.root,size=excluded.size,mtime=excluded.mtime,"
            "fp=NULL,last_seen=excluded.last_seen,missing_since=NULL",
            new_or_changed,
        )
    prev = conn.execute("SELECT last_count FROM index_roots WHERE path=?", (root,)).fetchone()
    prev_n = prev[0] if prev else 0
    msg = f"{os.path.basename(root.rstrip(chr(92)+'/')) or root}: {len(found)} 個檔案 (新增/變動 {len(new_or_changed)})"
    suspicious = prev_n > 20 and len(found) < prev_n * 0.5
    if errors:
        msg += f", 有 {errors} 處讀取失敗, 本次不標記消失檔案"
    elif suspicious and not force:
        msg += f", 檔案數比上次 ({prev_n}) 少超過一半, 本次不標記消失檔案 (確定要的話勾選「允許大量消失」再掃一次)"
    else:
        with conn:
            cur = conn.execute(
                f"UPDATE files SET missing_since=? WHERE {_prefix_sql()} AND last_seen<? AND missing_since IS NULL",
                (start, len(prefix), prefix, start),
            )
        if cur.rowcount:
            msg += f", {cur.rowcount} 個檔案暫時找不到"
        with conn:
            conn.execute(
                "INSERT INTO index_roots(path,last_scan,last_count) VALUES (?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET last_scan=excluded.last_scan,last_count=excluded.last_count",
                (root, start, len(found)),
            )
    return msg


def _fingerprint(job, conn, cfg: dict, roots: list[str]):
    where, args = [], []
    for r in roots:
        prefix = r.rstrip("\\/") + os.sep
        where.append(_prefix_sql())
        args += [len(prefix), prefix]
    rows = conn.execute(
        f"SELECT id,path FROM files WHERE fp IS NULL AND missing_since IS NULL AND ({' OR '.join(where)})", args
    ).fetchall()
    job.progress(total=len(rows), message=f"算檔案指紋 (共 {len(rows)} 個)")
    done = 0
    with ThreadPoolExecutor(max_workers=int(cfg["cache"].get("index_workers", 8))) as ex:
        for i in range(0, len(rows), 200):
            job.check()
            chunk = rows[i : i + 200]
            fps = list(ex.map(lambda r: cache.safe_fingerprint(r["path"]), chunk))
            with conn:
                conn.executemany(
                    "UPDATE files SET fp=? WHERE id=?", [(fp, r["id"]) for r, fp in zip(chunk, fps) if fp]
                )
            done += len(chunk)
            job.progress(done=done)
