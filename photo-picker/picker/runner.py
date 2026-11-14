"""批次處理流程: 掃描 -> 縮圖/分析 -> 去重/候選 -> AI 精選。
每張照片處理完立即寫入 SQLite, 可隨時暫停/停止, 之後從中斷處續跑。"""
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import cache
from . import db as dbm
from .analyze import ensure_thumb, process_one
from .grouping import apply_grouping, emb_to_blob
from .scan import scan_folders
from .vlm import VLM


class StopRequested(Exception):
    pass


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


class Runner:
    """同一時間只處理一個批次。"""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.thread: threading.Thread | None = None
        self.batch_id: int | None = None
        self._stop = threading.Event()
        self._run = threading.Event()  # set = 執行, clear = 暫停
        self.stage = ""
        self.stage_done = 0
        self.stage_total = 0
        self.stage_start = 0.0
        self.message = ""
        self._aes = None  # CLIP 模型 (第一次使用時才載入, 之後重複使用)
        self.cache_hits = 0
        self._lock = threading.Lock()

    def is_active(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, bid: int) -> bool:
        with self._lock:
            if self.is_active():
                return self.batch_id == bid
            self.batch_id = bid
            self.message = ""
            self._stop.clear()
            self._run.set()
            self.thread = threading.Thread(target=self._main, args=(bid,), daemon=True)
            self.thread.start()
            return True

    def pause(self):
        self._run.clear()
        self._set_status("paused")

    def resume(self):
        self._run.set()
        self._set_status("running")

    def stop(self):
        self._stop.set()
        self._run.set()  # 讓暫停中的執行緒醒來並結束

    def snapshot(self) -> dict:
        elapsed = time.time() - self.stage_start if self.stage_start else 0
        eta = None
        if self.stage_done > 5 and self.stage_total > self.stage_done and elapsed > 0:
            eta = int(elapsed / self.stage_done * (self.stage_total - self.stage_done))
        return {
            "active": self.is_active(),
            "batch_id": self.batch_id,
            "stage": self.stage,
            "done": self.stage_done,
            "total": self.stage_total,
            "eta_sec": eta,
            "paused": self.is_active() and not self._run.is_set(),
            "message": self.message,
        }

    def _checkpoint(self):
        if self._stop.is_set():
            raise StopRequested()
        while not self._run.wait(0.5):
            if self._stop.is_set():
                raise StopRequested()
        if self._stop.is_set():
            raise StopRequested()

    def _set_status(self, status: str, msg: str | None = None):
        if self.batch_id is None:
            return
        conn = dbm.connect(self.cfg["db_path"])
        with conn:
            if msg is None:
                conn.execute("UPDATE batches SET status=? WHERE id=?", (status, self.batch_id))
            else:
                conn.execute("UPDATE batches SET status=?, last_message=? WHERE id=?", (status, msg, self.batch_id))
        conn.close()

    def _begin_stage(self, name: str, total: int):
        self.stage, self.stage_done, self.stage_total = name, 0, total
        self.stage_start = time.time()

    def _main(self, bid: int):
        conn = dbm.connect(self.cfg["db_path"])
        try:
            self._set_status("running", "")
            self._do_scan(conn, bid)
            self._do_prep(conn, bid)
            self._do_aesthetic(conn, bid)
            self._do_select(conn, bid)
            self._do_vlm(conn, bid)
            self.stage, self.message = "done", "全部完成"
            self._set_status("done", "全部完成")
        except StopRequested:
            self.message = "已停止, 可按「開始/續跑」從中斷處繼續"
            self._set_status("stopped", self.message)
        except Exception as e:  # noqa: BLE001
            self.message = f"錯誤: {type(e).__name__}: {e}"
            self._set_status("error", self.message)
        finally:
            conn.close()

    def _do_scan(self, conn, bid: int):
        b = conn.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
        if b["scan_done"]:
            return
        self._begin_stage("掃描資料夾", 0)
        self.message = "正在掃描 NAS 資料夾 (只讀取檔名)..."
        items = scan_folders(json.loads(b["folders"]), b["sample_n"] or 0, self._checkpoint)
        with conn:
            conn.executemany(
                "INSERT OR IGNORE INTO photos(batch_id,path,size,mtime,sidecar) VALUES (?,?,?,?,?)",
                [(bid, *it) for it in items],
            )
            conn.execute("UPDATE batches SET scan_done=1 WHERE id=?", (bid,))
        self.message = f"找到 {len(items)} 張照片"

    def _do_prep(self, conn, bid: int):
        with conn:  # 上次失敗的重試一次
            conn.execute("UPDATE photos SET status='scanned' WHERE batch_id=? AND status='error'", (bid,))
        total = conn.execute("SELECT COUNT(*) FROM photos WHERE batch_id=?", (bid,)).fetchone()[0]
        todo = conn.execute("SELECT COUNT(*) FROM photos WHERE batch_id=? AND status='scanned'", (bid,)).fetchone()[0]
        self._begin_stage("讀取/縮圖/分析 (NAS → 筆電快取)", todo)
        self.cache_hits = 0
        self.message = f"共 {total} 張, 待處理 {todo} 張"
        workers = int(self.cfg["workers"])
        with ThreadPoolExecutor(max_workers=workers) as ex:
            while True:
                self._checkpoint()
                rows = conn.execute(
                    "SELECT id,path,mtime FROM photos WHERE batch_id=? AND status='scanned' ORDER BY id LIMIT ?",
                    (bid, workers * 3),
                ).fetchall()
                if not rows:
                    break
                futs = [(r["id"], ex.submit(process_one, dict(r), self.cfg)) for r in rows]
                for pid, fut in futs:
                    res = fut.result()
                    is_new = res.pop("_new", False)
                    cols = ",".join(f"{k}=?" for k in res)
                    with conn:
                        if is_new:
                            cache.put_analysis(conn, res["fp"], res)
                        conn.execute(f"UPDATE photos SET {cols} WHERE id=?", (*res.values(), pid))
                    self.stage_done += 1
                    self.cache_hits += 0 if is_new else (1 if res.get("status") == "prepped" else 0)
        if self.cache_hits:
            self.message = f"{self.cache_hits} 張直接沿用快取 (免重算)"

    def _do_aesthetic(self, conn, bid: int):
        """CLIP 美學評分 (只讀筆電上的縮圖, 不碰 NAS)。結果與技術分融合成 local_score。"""
        acfg = self.cfg.get("aesthetic", {})
        if not acfg.get("enabled"):
            return
        model_name = acfg.get("model", "vit_l_14")
        where = "batch_id=? AND status='prepped' AND reject_reason IS NULL AND aesthetic IS NULL"
        # 快取裡已有同模型的美學分數與特徵 -> 直接套用, 不必重算
        with conn:
            for r in conn.execute(f"SELECT id, fp, tech_score FROM photos WHERE {where} AND fp IS NOT NULL", (bid,)).fetchall():
                h = cache.get(conn, r["fp"])
                if h is not None and h["aes_model"] == model_name and h["aesthetic"] is not None and h["emb"] is not None:
                    conn.execute(
                        "UPDATE photos SET aesthetic=?, local_score=?, emb=? WHERE id=?",
                        (h["aesthetic"], cache.blend_score(self.cfg, r["tech_score"], h["aesthetic"]), h["emb"], r["id"]),
                    )
        todo = conn.execute(f"SELECT COUNT(*) FROM photos WHERE {where}", (bid,)).fetchone()[0]
        if todo == 0:
            return
        self._begin_stage("CLIP 美學評分 (載入模型中...)", todo)
        try:
            if self._aes is None:
                from .aesthetic import Aesthetic

                self._aes = Aesthetic(self.cfg)
        except Exception as e:  # noqa: BLE001
            self.message = f"CLIP 載入失敗, 略過美學評分: {type(e).__name__}: {e}"[:200]
            return
        self.stage = f"CLIP 美學評分 ({self._aes.name})"
        while True:
            self._checkpoint()
            rows = conn.execute(
                f"SELECT id, path, fp, tech_score, local_score FROM photos WHERE {where} ORDER BY id LIMIT ?",
                (bid, self._aes.batch),
            ).fetchall()
            if not rows:
                break
            paths = [ensure_thumb(self.cfg, r["path"], r["fp"], r["id"]) or "" for r in rows]
            scores, embs = self._aes.score_files(paths)
            with conn:
                for r, s, e in zip(rows, scores, embs):
                    if s is None:
                        conn.execute("UPDATE photos SET aesthetic=-1 WHERE id=?", (r["id"],))  # -1 = 失敗, 沿用技術分
                        continue
                    tech = r["tech_score"] if r["tech_score"] is not None else r["local_score"]
                    blob = emb_to_blob(e)
                    conn.execute(
                        "UPDATE photos SET aesthetic=?, local_score=?, emb=? WHERE id=?",
                        (s, cache.blend_score(self.cfg, tech, s), blob, r["id"]),
                    )
                    if r["fp"]:
                        cache.put_aesthetic(conn, r["fp"], model_name, s, blob)
            self.stage_done += len(rows)

    def _do_select(self, conn, bid: int):
        """去重/連拍 + 挑出候選 (B 集合)。純本機運算, 很快。"""
        self._checkpoint()
        self._begin_stage("去重與候選", 0)
        r = apply_grouping(conn, bid, self.cfg)
        self.message = f"相似照片分成 {r['groups']} 組, 剔除 {r['dropped']} 張, 候選 {r['cand']} 張"

    def _do_vlm(self, conn, bid: int):
        b = conn.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
        model = b["model"] or self.cfg["lmstudio"]["model"]
        vlm = VLM(self.cfg)
        where = """batch_id=? AND ((cand=1 AND dup_of IS NULL) OR manual=1) AND reject_reason IS NULL
                   AND vlm_score IS NULL AND vlm_tries<3"""
        # 快取裡已有同一個模型的 AI 分數 -> 直接套用
        with conn:
            for r in conn.execute(f"SELECT id, fp FROM photos WHERE {where} AND fp IS NOT NULL", (bid,)).fetchall():
                h = cache.get(conn, r["fp"])
                if h is not None and h["vlm_model"] == model and h["vlm_score"] is not None:
                    conn.execute(
                        "UPDATE photos SET vlm_score=?, vlm_json=?, vlm_error=NULL WHERE id=?",
                        (h["vlm_score"], h["vlm_json"], r["id"]),
                    )
        todo = conn.execute(f"SELECT COUNT(*) FROM photos WHERE {where}", (bid,)).fetchone()[0]
        self._begin_stage(f"AI 精選 ({model})", todo)
        while True:
            self._checkpoint()
            row = conn.execute(
                f"SELECT id, path, fp FROM photos WHERE {where} ORDER BY local_score DESC LIMIT 1", (bid,)
            ).fetchone()
            if not row:
                break
            pid = row["id"]
            try:
                thumb = ensure_thumb(self.cfg, row["path"], row["fp"], pid)
                if not thumb:
                    raise OSError("無法取得縮圖")
                with open(thumb, "rb") as f:
                    data = f.read()
                score, js = vlm.score(model, data)
                js_text = json.dumps(js, ensure_ascii=False)
                with conn:
                    conn.execute(
                        "UPDATE photos SET vlm_score=?, vlm_json=?, vlm_error=NULL WHERE id=?",
                        (score, js_text, pid),
                    )
                    if row["fp"]:
                        cache.put_vlm(conn, row["fp"], model, score, js_text)
                self.stage_done += 1
                self.message = ""
            except (httpx.ConnectError, httpx.ConnectTimeout):
                self.message = "連不到 LM Studio, 請開啟 Local Server; 等待中..."
                for _ in range(int(self.cfg["lmstudio"]["retry_wait"] * 2)):
                    self._checkpoint()
                    time.sleep(0.5)
            except Exception as e:  # noqa: BLE001
                with conn:
                    conn.execute(
                        "UPDATE photos SET vlm_tries=vlm_tries+1, vlm_error=? WHERE id=?",
                        (f"{type(e).__name__}: {e}"[:300], pid),
                    )
                self.message = f"AI 評分失敗一張: {type(e).__name__}"
