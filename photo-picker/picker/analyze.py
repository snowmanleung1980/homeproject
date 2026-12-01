"""本機快速分析: 模糊、曝光、人臉、pHash、粗篩與本機分數。影片僅在此階段解碼影格。"""
import math
import os
import time

import cv2
import imagehash
import numpy as np

import threading

from . import cache
from . import db as dbm
from .imgio import is_video, load_for_analysis, load_video_for_analysis

cv2.setNumThreads(1)  # 由我們自己的執行緒池並行, 避免過度搶佔 CPU
_local = threading.local()


def _face_cascade():
    # CascadeClassifier 非執行緒安全, 每個執行緒各建一個
    if not hasattr(_local, "cascade"):
        _local.cascade = False
        try:
            path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
            c = cv2.CascadeClassifier(path)
            if not c.empty():
                _local.cascade = c
        except Exception:
            pass
    return _local.cascade


def analyze_image(img, *, faces_enabled: bool = True) -> dict:
    arr = np.asarray(img)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    mean = float(gray.mean())
    dark = float((gray < 20).mean())
    bright = float((gray > 235).mean())

    faces = 0
    if faces_enabled:
        cascade = _face_cascade()
        if cascade:
            try:
                found = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=6, minSize=(40, 40))
                faces = int(len(found))
            except Exception:
                faces = 0

    sharp = min(1.0, math.log10(1 + blur) / math.log10(1 + 400))
    expo = max(0.0, 1 - abs(mean - 125) / 110) * (1 - min(1.0, dark + bright))
    local = 0.6 * sharp + 0.3 * expo + 0.1 * (min(faces, 3) / 3)
    return {
        "blur": blur,
        "brightness": mean,
        "faces": faces,
        "phash": str(imagehash.phash(img)),
        "local_score": round(local, 4),
    }


def _thread_conn(cfg: dict):
    # 每個執行緒自己的唯讀用連線, 用來查快取 (SQLite WAL 允許同時讀)
    if not hasattr(_local, "conn"):
        _local.conn = dbm.connect(cfg["db_path"])
    return _local.conn


def ensure_thumb(cfg: dict, path: str, fp, pid=None):
    """確保縮圖存在 (快取容量不足被刪掉時, 從原檔重新產生)。失敗回傳 None。"""
    p = cache.thumb_path(cfg, fp, pid)
    if os.path.exists(p):
        return p
    try:
        if is_video(path, cfg):
            loaded = load_video_for_analysis(path, cfg["thumb_size"], cfg)
        else:
            loaded = load_for_analysis(path, cfg["thumb_size"], cfg)
        loaded["img"].save(p, "JPEG", quality=cfg["thumb_quality"])
        return p
    except Exception:  # noqa: BLE001
        return None


def process_one(row: dict, cfg: dict) -> dict:
    """在執行緒中處理一張照片或一支影片, 回傳要更新到 DB 的欄位。例外不外拋。

    優先複用列上／files 已有的 fp; 若快取已有分析結果就直接沿用。
    影片失敗 → status=error, 不 stall 整批 (呼叫端繼續下一個 Leader)。
    """
    try:
        path = row["path"]
        fp = row.get("fp") or cache.safe_fingerprint(path)
        if fp is None:
            raise OSError("無法讀取檔案")
        hit = cache.get(_thread_conn(cfg), fp)
        new = False
        decode = "cache"
        if hit is not None and hit["analyzed"]:
            res = {c: hit[c] for c in cache.ANALYSIS_COLS}
        else:
            faces_enabled = bool(cfg.get("prep", {}).get("faces", True))
            if is_video(path, cfg):
                loaded = load_video_for_analysis(path, cfg["thumb_size"], cfg)
                # 影片 prep 不做臉部偵測 (影格取樣已夠貴)
                faces_enabled = False
            else:
                loaded = load_for_analysis(path, cfg["thumb_size"], cfg)
            img = loaded["img"]
            decode = loaded.get("decode") or "full"
            res = analyze_image(img, faces_enabled=faces_enabled)
            img.save(cache.thumb_path(cfg, fp), "JPEG", quality=cfg["thumb_quality"])
            res["tech_score"] = res["local_score"]  # 美學階段會再依 CLIP 分數更新 local_score
            res.update(
                {
                    "ts": loaded["ts"] or row["mtime"] or time.time(),
                    "width": img.size[0],
                    "height": img.size[1],
                    "orig_long": loaded["orig_long_edge"],
                }
            )
            new = True

        # 粗篩門檻每次依目前設定重算 (改設定不用重做分析)
        res["reject_reason"] = cache.reject_reason(cfg, res.get("orig_long"), res.get("blur"), res.get("brightness"))
        res.update({"fp": fp, "local_score": res.get("tech_score"), "status": "prepped", "error": None})
        if new:
            res["_new"] = True  # 提醒主執行緒寫入快取
        res["_decode"] = decode
        return res
    except Exception as e:  # noqa: BLE001
        # 影片／照片失敗都標 error 並跳過, 不向上拋以免 stall batch
        return {"status": "error", "error": f"{type(e).__name__}: {e}"[:300], "_decode": "error"}
