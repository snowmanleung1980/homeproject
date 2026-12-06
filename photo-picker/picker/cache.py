"""以「檔案指紋」為鍵的分析快取 (與路徑、批次無關)。
同一個檔案不管搬到哪個資料夾、複製到筆電、或在新批次再掃一次, 都能直接沿用先前的結果。"""
import hashlib
import os
import time

CHUNK = 64 * 1024
ANALYSIS_COLS = ("ts", "width", "height", "orig_long", "blur", "brightness", "faces", "phash", "tech_score")


def fingerprint(path: str) -> str:
    """大小 + 頭/中/尾各 64KB 的雜湊。只讀少量資料, 對 NAS 很友善。"""
    size = os.path.getsize(path)
    h = hashlib.blake2b(digest_size=16)
    h.update(str(size).encode())
    with open(path, "rb") as f:
        if size <= CHUNK * 3:
            h.update(f.read())
        else:
            h.update(f.read(CHUNK))
            f.seek(size // 2 - CHUNK // 2)
            h.update(f.read(CHUNK))
            f.seek(size - CHUNK)
            h.update(f.read(CHUNK))
    return f"{size}-{h.hexdigest()}"


def safe_fingerprint(path: str):
    try:
        return fingerprint(path)
    except OSError:
        return None


def thumbs_dir(cfg: dict) -> str:
    return os.path.join(cfg["cache_dir"], "thumbs")


def thumb_path(cfg: dict, fp, pid=None) -> str:
    """有指紋用指紋命名; 舊資料 (尚未匯入快取) 仍用照片 id。"""
    return os.path.join(thumbs_dir(cfg), f"{fp}.jpg" if fp else f"{pid}.jpg")


def touch(path: str) -> None:
    """記錄最近使用時間, 容量不足時優先刪最久沒用的縮圖。"""
    try:
        os.utime(path, None)
    except OSError:
        pass


def reject_reason(cfg: dict, orig_long, blur, brightness):
    if orig_long is not None and orig_long < cfg["min_long_edge"]:
        return "解析度太低"
    if blur is not None and blur < cfg["blur_min"]:
        return "模糊"
    if brightness is not None and brightness < cfg["dark_max_mean"]:
        return "過暗"
    if brightness is not None and brightness > cfg["bright_min_mean"]:
        return "過亮"
    return None


def blend_score(cfg: dict, tech, aes) -> float:
    """本機分 = (1-w) * 技術分 + w * 正規化美學分"""
    a = cfg.get("aesthetic", {})
    w = float(a.get("weight", 0.6))
    lo, hi = float(a.get("low", 4.0)), float(a.get("high", 7.0))
    norm = max(0.0, min(1.0, (aes - lo) / (hi - lo)))
    return round((1 - w) * (tech or 0) + w * norm, 4)


def get(conn, fp):
    return conn.execute("SELECT * FROM file_cache WHERE fp=?", (fp,)).fetchone()


def put_analysis(conn, fp: str, res: dict) -> None:
    cols = ",".join(ANALYSIS_COLS)
    ph = ",".join("?" * len(ANALYSIS_COLS))
    upd = ",".join(f"{c}=excluded.{c}" for c in ANALYSIS_COLS)
    conn.execute(
        f"INSERT INTO file_cache(fp,analyzed,{cols},updated) VALUES (?,1,{ph},?) "
        f"ON CONFLICT(fp) DO UPDATE SET analyzed=1,{upd},updated=excluded.updated",
        (fp, *[res.get(c) for c in ANALYSIS_COLS], time.time()),
    )


def put_aesthetic(conn, fp: str, model: str, score: float, emb_blob) -> None:
    conn.execute(
        "UPDATE file_cache SET aes_model=?, aesthetic=?, emb=?, updated=? WHERE fp=?",
        (model, score, emb_blob, time.time(), fp),
    )


def put_vlm(conn, fp: str, model: str, score: float, vlm_json: str, prompt_hash: str | None = None) -> None:
    conn.execute(
        "UPDATE file_cache SET vlm_model=?, vlm_prompt_hash=?, vlm_score=?, vlm_json=?, updated=? WHERE fp=?",
        (model, prompt_hash, score, vlm_json, time.time(), fp),
    )
