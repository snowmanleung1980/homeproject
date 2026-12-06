"""批次處理流程: 掃描 -> L0 exact-dup -> prep(Leader) -> CLIP -> 去重/挑選 -> AI 精選。
每張照片處理完立即寫入 SQLite, 可隨時暫停/停止, 之後從中斷處續跑。"""
import json
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import cache
from . import db as dbm
from .analyze import ensure_thumb, process_one
from .grouping import apply_grouping, emb_to_blob
from .imgio import is_video
from .scan import scan_folders
from .vlm import VLM

# prep 完成後可 bulk 複製到同 fp Followers 的欄位
_PREP_COPY_COLS = (
    "fp",
    "ts",
    "width",
    "height",
    "orig_long",
    "blur",
    "brightness",
    "faces",
    "phash",
    "tech_score",
    "local_score",
    "reject_reason",
    "status",
    "error",
)


class StopRequested(Exception):
    pass


def _leader_key(row) -> tuple:
    """穩定 Leader 規則: 最短 path → 最早 mtime → 最小 id。"""
    path = row["path"] or ""
    mtime = row["mtime"] if row["mtime"] is not None else float("inf")
    return (len(path), path, mtime, row["id"])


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
        # Phase 0 / Wave 1 基準計數 (寫入批次訊息, 方便對照加速)
        self.stats = {
            "l0_followers": 0,
            "prep_leaders": 0,
            "prep_followers_bulk": 0,
            "singleton_skip": 0,
            "preview_hit": 0,
            "full_decode": 0,
            "video_prep": 0,
            "video_prep_error": 0,
            "scan_sec": 0.0,
            "l0_sec": 0.0,
            "prep_sec": 0.0,
            "aes_sec": 0.0,
            "select_sec": 0.0,
        }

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
            "stats": dict(self.stats),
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
                conn.execute(
                    "UPDATE batches SET status=?, last_message=? WHERE id=?",
                    (status, msg, self.batch_id),
                )
        conn.close()

    def _begin_stage(self, name: str, total: int):
        self.stage, self.stage_done, self.stage_total = name, 0, total
        self.stage_start = time.time()

    def _stats_line(self) -> str:
        s = self.stats
        parts = [
            f"L0跳過 {s['l0_followers']}",
            f"prep Leader {s['prep_leaders']}/bulk {s['prep_followers_bulk']}",
            f"singleton跳過CLIP {s['singleton_skip']}",
            f"秒數 scan {s['scan_sec']:.1f}/l0 {s['l0_sec']:.1f}/prep {s['prep_sec']:.1f}/aes {s['aes_sec']:.1f}/sel {s['select_sec']:.1f}",
        ]
        return " · ".join(parts)

    def _main(self, bid: int):
        conn = dbm.connect(self.cfg["db_path"])
        try:
            self._set_status("running", "")
            self._do_scan(conn, bid)
            self._fill_fps(conn, bid)
            self._do_l0(conn, bid)
            self._do_prep(conn, bid)
            self._do_aesthetic(conn, bid)
            self._do_select(conn, bid)
            self._do_vlm(conn, bid)
            self.stage = "done"
            self.message = f"全部完成 · {self._stats_line()}"
            self._set_status("done", self.message)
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
        t0 = time.time()
        self._begin_stage("掃描資料夾", 0)
        self.message = "正在掃描 NAS 資料夾 (只讀取檔名)..."
        items = scan_folders(json.loads(b["folders"]), b["sample_n"] or 0, self._checkpoint, self.cfg)
        with conn:
            conn.executemany(
                "INSERT OR IGNORE INTO photos(batch_id,path,size,mtime,sidecar) VALUES (?,?,?,?,?)",
                [(bid, *it) for it in items],
            )
            conn.execute("UPDATE batches SET scan_done=1 WHERE id=?", (bid,))
        self.stats["scan_sec"] = time.time() - t0
        self.message = f"找到 {len(items)} 張照片 ({self.stats['scan_sec']:.1f}s)"

    def _fill_fps(self, conn, bid: int):
        """預填／補齊 photos.fp: 先複用 files.fp, 缺的再算 byte fingerprint (不解碼)。"""
        pcfg = self.cfg.get("prep", {})
        reuse = pcfg.get("reuse_files_fp", True)
        self._begin_stage("預填指紋", 0)
        if reuse:
            with conn:
                conn.execute(
                    """UPDATE photos SET fp=(
                           SELECT f.fp FROM files f
                           WHERE f.path=photos.path AND f.fp IS NOT NULL
                       )
                       WHERE batch_id=? AND fp IS NULL
                         AND EXISTS (SELECT 1 FROM files f WHERE f.path=photos.path AND f.fp IS NOT NULL)""",
                    (bid,),
                )
        rows = conn.execute(
            "SELECT id,path FROM photos WHERE batch_id=? AND status='scanned' AND fp IS NULL",
            (bid,),
        ).fetchall()
        if not rows:
            return
        self._begin_stage("補算指紋", len(rows))
        self.message = f"補算 {len(rows)} 個尚未索引的指紋 (只讀頭中尾 64KB)..."
        workers = max(1, int(self.cfg.get("cache", {}).get("index_workers") or self.cfg["workers"]))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            fps = list(ex.map(lambda r: cache.safe_fingerprint(r["path"]), rows))
        with conn:
            conn.executemany(
                "UPDATE photos SET fp=? WHERE id=?",
                [(fp, r["id"]) for r, fp in zip(rows, fps) if fp],
            )
        self.stage_done = len(rows)

    def _do_l0(self, conn, bid: int):
        """Post-scan L0: 同 fp 只留 Leader; Follower 標 exact_dup, 跳過 prep+CLIP。"""
        if not self.cfg.get("dup", {}).get("l0_before_prep", True):
            return
        t0 = time.time()
        self._begin_stage("L0 exact-dup", 0)
        # 重跑時: 若先前 L0 的 Leader 尚未 prep, 先把 Followers 拉回 scanned 再重算
        with conn:
            conn.execute(
                """UPDATE photos SET status='scanned', dup_of=NULL, grp=NULL, cand=0
                   WHERE batch_id=? AND status='exact_dup'
                     AND dup_of IN (
                       SELECT id FROM photos WHERE batch_id=? AND status='scanned'
                     )""",
                (bid, bid),
            )
        rows = conn.execute(
            """SELECT id, path, mtime, fp FROM photos
               WHERE batch_id=? AND status='scanned' AND fp IS NOT NULL""",
            (bid,),
        ).fetchall()
        by_fp: dict[str, list] = defaultdict(list)
        for r in rows:
            by_fp[r["fp"]].append(r)
        updates = []
        for fp, members in by_fp.items():
            if len(members) < 2:
                continue
            members.sort(key=_leader_key)
            leader = members[0]
            for m in members[1:]:
                updates.append((leader["id"], leader["id"], m["id"]))
        if updates:
            with conn:
                conn.executemany(
                    """UPDATE photos SET status='exact_dup', dup_of=?, grp=?, cand=0,
                           error=NULL WHERE id=?""",
                    updates,
                )
        self.stats["l0_followers"] = len(updates)
        self.stats["l0_sec"] = time.time() - t0
        self.message = f"L0: 跳過 {len(updates)} 張 exact dup ({self.stats['l0_sec']:.1f}s)"

    def _bulk_copy_followers(self, conn, bid: int, fp: str, leader_id: int, res: dict) -> int:
        """把 Leader 的 prep 分析欄 bulk 複製到同 batch+fp 其他列, 並維持 exact_dup 綁定。"""
        # 不複製 status=prepped 到 Follower
        cols = [c for c in _PREP_COPY_COLS if c in res and c != "status"]
        if not cols:
            n = 0
        else:
            set_sql = ", ".join(f"{c}=?" for c in cols)
            vals = [res[c] for c in cols]
            cur = conn.execute(
                f"UPDATE photos SET {set_sql} WHERE batch_id=? AND fp=? AND id!=?",
                (*vals, bid, fp, leader_id),
            )
            n = cur.rowcount
        conn.execute(
            """UPDATE photos SET status='exact_dup', dup_of=?, grp=?, cand=0, error=NULL
               WHERE batch_id=? AND fp=? AND id!=?""",
            (leader_id, leader_id, bid, fp, leader_id),
        )
        return n

    def _do_prep(self, conn, bid: int):
        with conn:  # 上次失敗的重試一次
            conn.execute("UPDATE photos SET status='scanned' WHERE batch_id=? AND status='error'", (bid,))
        t0 = time.time()
        total = conn.execute("SELECT COUNT(*) FROM photos WHERE batch_id=?", (bid,)).fetchone()[0]
        todo = conn.execute(
            "SELECT COUNT(*) FROM photos WHERE batch_id=? AND status='scanned'", (bid,)
        ).fetchone()[0]
        self._begin_stage("讀取/縮圖/分析 (NAS → 筆電快取)", todo)
        self.cache_hits = 0
        self.stats["prep_leaders"] = 0
        self.stats["prep_followers_bulk"] = 0
        self.stats["preview_hit"] = 0
        self.stats["full_decode"] = 0
        self.stats["video_prep"] = 0
        self.stats["video_prep_error"] = 0
        self.message = f"共 {total} 張, 待處理 {todo} 張 (Leader–Follower)"
        workers = int(self.cfg["workers"])
        leader_follower = self.cfg.get("prep", {}).get("leader_follower", True)
        write_batch = max(1, int(self.cfg.get("prep", {}).get("write_batch", 48)))

        with ThreadPoolExecutor(max_workers=workers) as ex:
            while True:
                self._checkpoint()
                rows = conn.execute(
                    """SELECT id,path,mtime,fp FROM photos
                       WHERE batch_id=? AND status='scanned' ORDER BY id LIMIT ?""",
                    (bid, max(workers * 6, write_batch * 2)),
                ).fetchall()
                if not rows:
                    break

                # ThreadPool 之前依 fp 分組: 每個唯一 fp 只派一個 Leader
                leaders = []
                if leader_follower:
                    by_fp: dict[str | None, list] = defaultdict(list)
                    for r in rows:
                        by_fp[r["fp"]].append(r)
                    for fp, members in by_fp.items():
                        if fp is None:
                            leaders.extend(members)  # 無 fp 各做各的
                            continue
                        members.sort(key=_leader_key)
                        leaders.append(members[0])
                        # 同批內其餘同 fp 先標成 exact_dup, 等 Leader 完成再 bulk
                        extras = members[1:]
                        if extras:
                            with conn:
                                conn.executemany(
                                    """UPDATE photos SET status='exact_dup', dup_of=?, grp=?, cand=0
                                       WHERE id=? AND status='scanned'""",
                                    [(members[0]["id"], members[0]["id"], m["id"]) for m in extras],
                                )
                            self.stats["l0_followers"] += len(extras)
                else:
                    leaders = list(rows)

                if not leaders:
                    continue

                futs = [(r, ex.submit(process_one, dict(r), self.cfg)) for r in leaders]
                # Rank 6: 累積 write_batch 筆再一次 BEGIN IMMEDIATE commit（非每 Leader 一交易）
                pending: list[tuple] = []

                def _flush_prep_writes() -> None:
                    if not pending:
                        return
                    flushed: list[tuple] = []
                    with conn:
                        for row, res, is_new, decode, pid, fp in pending:
                            cols = ",".join(f"{k}=?" for k in res)
                            if is_new and res.get("fp") and res.get("status") == "prepped":
                                cache.put_analysis(conn, res["fp"], res)
                            conn.execute(f"UPDATE photos SET {cols} WHERE id=?", (*res.values(), pid))
                            n_bulk = 0
                            if leader_follower and fp and res.get("status") == "prepped":
                                n_bulk = self._bulk_copy_followers(conn, bid, fp, pid, res)
                            flushed.append((row, res, is_new, decode, n_bulk))
                    for row, res, is_new, decode, n_bulk in flushed:
                        self.stats["prep_leaders"] += 1
                        self.stats["prep_followers_bulk"] += n_bulk
                        if decode == "preview":
                            self.stats["preview_hit"] += 1
                        elif decode == "full":
                            self.stats["full_decode"] += 1
                        elif decode == "video_frames":
                            self.stats["video_prep"] += 1
                        elif decode == "error" and res.get("status") == "error":
                            # 僅統計影片失敗 (副檔名); 照片 error 不計入 video_prep_error
                            if is_video(row["path"] or "", self.cfg):
                                self.stats["video_prep_error"] += 1
                        self.stage_done += 1 + n_bulk
                        self.cache_hits += 0 if is_new else (1 if res.get("status") == "prepped" else 0)
                    pending.clear()

                for row, fut in futs:
                    res = fut.result()
                    is_new = res.pop("_new", False)
                    decode = res.pop("_decode", None)
                    pid = row["id"]
                    fp = res.get("fp") or row["fp"]
                    pending.append((row, res, is_new, decode, pid, fp))
                    if len(pending) >= write_batch:
                        _flush_prep_writes()
                _flush_prep_writes()

        self.stats["prep_sec"] = time.time() - t0
        msg = f"prep {self.stats['prep_sec']:.1f}s · Leader {self.stats['prep_leaders']} · bulk {self.stats['prep_followers_bulk']}"
        if self.cache_hits:
            msg += f" · 快取命中 {self.cache_hits}"
        if self.stats["preview_hit"] or self.stats["full_decode"]:
            msg += f" · 預覽命中 {self.stats['preview_hit']}/全解碼 {self.stats['full_decode']}"
        if self.stats["video_prep"] or self.stats["video_prep_error"]:
            msg += f" · 影片prep {self.stats['video_prep']}/失敗 {self.stats['video_prep_error']}"
        self.message = msg

    def _singleton_ids(self, conn, bid: int) -> set[int]:
        """時間窗內沒有鄰居的 prepped 列 (排除 exact_dup / 已 reject)。"""
        window = float(self.cfg.get("grouping", {}).get("window_sec", 180))
        rows = conn.execute(
            """SELECT id, COALESCE(ts, mtime, 0) AS t FROM photos
               WHERE batch_id=? AND status='prepped' AND reject_reason IS NULL
               ORDER BY t, id""",
            (bid,),
        ).fetchall()
        if not rows:
            return set()
        times = [float(r["t"] or 0) for r in rows]
        ids = [r["id"] for r in rows]
        alone = set()
        n = len(rows)
        j_lo = 0
        for i in range(n):
            while j_lo < i and times[i] - times[j_lo] > window:
                j_lo += 1
            has_left = j_lo < i
            has_right = (i + 1 < n) and (times[i + 1] - times[i] <= window)
            if not has_left and not has_right:
                alone.add(ids[i])
        return alone

    def _do_aesthetic(self, conn, bid: int):
        """CLIP 美學評分 (只讀筆電上的縮圖, 不碰 NAS)。結果與技術分融合成 local_score。"""
        acfg = self.cfg.get("aesthetic", {})
        if not acfg.get("enabled"):
            return
        t0 = time.time()
        model_name = acfg.get("model", "vit_l_14")
        where = "batch_id=? AND status='prepped' AND reject_reason IS NULL AND aesthetic IS NULL"
        # 快取裡已有同模型的美學分數與特徵 -> 直接套用, 不必重算
        with conn:
            for r in conn.execute(
                f"SELECT id, fp, tech_score FROM photos WHERE {where} AND fp IS NOT NULL", (bid,)
            ).fetchall():
                h = cache.get(conn, r["fp"])
                if h is not None and h["aes_model"] == model_name and h["aesthetic"] is not None and h["emb"] is not None:
                    conn.execute(
                        "UPDATE photos SET aesthetic=?, local_score=?, emb=? WHERE id=?",
                        (h["aesthetic"], cache.blend_score(self.cfg, r["tech_score"], h["aesthetic"]), h["emb"], r["id"]),
                    )

        skip_ids: set[int] = set()
        if self.cfg.get("dup", {}).get("singleton_skip_clip", True):
            # 仍缺 aesthetic 的列中, 時間窗內無鄰居者跳過 CLIP (aesthetic 維持 NULL)
            pending = {
                r["id"]
                for r in conn.execute(f"SELECT id FROM photos WHERE {where}", (bid,)).fetchall()
            }
            skip_ids = self._singleton_ids(conn, bid) & pending
            self.stats["singleton_skip"] = len(skip_ids)
        else:
            self.stats["singleton_skip"] = 0

        todo_rows = [
            r
            for r in conn.execute(f"SELECT id FROM photos WHERE {where} ORDER BY id", (bid,)).fetchall()
            if r["id"] not in skip_ids
        ]
        todo = len(todo_rows)
        if todo == 0:
            self.stats["aes_sec"] = time.time() - t0
            if skip_ids:
                self.message = f"CLIP: singleton 跳過 {len(skip_ids)} 張, 無需評分"
            return
        self._begin_stage("CLIP 美學評分 (載入模型中...)", todo)
        try:
            if self._aes is None:
                from .aesthetic import Aesthetic

                self._aes = Aesthetic(self.cfg)
        except Exception as e:  # noqa: BLE001
            self.message = f"CLIP 載入失敗, 略過美學評分: {type(e).__name__}: {e}"[:200]
            return
        runtime = getattr(self._aes, "runtime", "pytorch")
        fb = getattr(self._aes, "fallback_reason", None)
        self.stage = f"CLIP 美學評分 ({self._aes.name}/{runtime})"
        if fb:
            self.message = f"CLIP runtime 回退 pytorch: {fb}"[:200]
        while True:
            self._checkpoint()
            rows = conn.execute(
                f"SELECT id, path, fp, tech_score, local_score FROM photos WHERE {where} ORDER BY id LIMIT ?",
                (bid, self._aes.batch * 4),
            ).fetchall()
            rows = [r for r in rows if r["id"] not in skip_ids][: self._aes.batch]
            if not rows:
                # 可能只剩 singleton; 確認是否還有非 skip 待做
                left = [
                    r["id"]
                    for r in conn.execute(f"SELECT id FROM photos WHERE {where}", (bid,)).fetchall()
                    if r["id"] not in skip_ids
                ]
                if not left:
                    break
                continue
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
        self.stats["aes_sec"] = time.time() - t0
        self.message = (
            f"CLIP {self.stats['aes_sec']:.1f}s · singleton跳過 {self.stats['singleton_skip']}"
        )

    def _do_select(self, conn, bid: int):
        """去重/連拍 + 挑出候選 (B 集合)。純本機運算, 很快。"""
        self._checkpoint()
        t0 = time.time()
        self._begin_stage("去重與候選", 0)
        r = apply_grouping(conn, bid, self.cfg)
        self.stats["select_sec"] = time.time() - t0
        pools = r.get("pools", 1)
        pool_note = f" · 媒體池 {pools}" if pools > 1 else ""
        self.message = (
            f"相似照片分成 {r['groups']} 組, 剔除 {r['dropped']} 張, 候選 {r['cand']} 張"
            f" ({self.stats['select_sec']:.1f}s) · L0綁定 {r.get('l0_bound', 0)}{pool_note}"
        )

    def _do_vlm(self, conn, bid: int):
        b = conn.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
        model = b["model"] or self.cfg["lmstudio"]["model"]
        vlm = VLM(self.cfg)
        prompt_hash = vlm.prompt_hash
        where = """batch_id=? AND ((cand=1 AND dup_of IS NULL) OR manual=1) AND reject_reason IS NULL
                   AND vlm_score IS NULL AND vlm_tries<3"""
        # 快取命中: fp + vlm_model + vlm_prompt_hash 皆相符才套用
        with conn:
            for r in conn.execute(f"SELECT id, fp FROM photos WHERE {where} AND fp IS NOT NULL", (bid,)).fetchall():
                h = cache.get(conn, r["fp"])
                if (
                    h is not None
                    and h["vlm_model"] == model
                    and h["vlm_prompt_hash"] == prompt_hash
                    and h["vlm_score"] is not None
                ):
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
                        cache.put_vlm(conn, row["fp"], model, score, js_text, prompt_hash)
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
