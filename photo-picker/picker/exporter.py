"""把 A / B 集合複製到 output 資料夾 (讀 NAS 原檔, 寫筆電; 不改動 NAS)。"""
import csv
import json
import os
import shutil
import threading
from datetime import datetime

from . import db as dbm


class Exporter:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.state = {"active": False, "done": 0, "total": 0, "message": "", "folder": ""}
        self.thread: threading.Thread | None = None

    def start(self, bid: int) -> bool:
        if self.thread and self.thread.is_alive():
            return False
        self.state = {"active": True, "done": 0, "total": 0, "message": "準備中", "folder": ""}
        self.thread = threading.Thread(target=self._run, args=(bid,), daemon=True)
        self.thread.start()
        return True

    def _run(self, bid: int):
        conn = dbm.connect(self.cfg["db_path"])
        try:
            b = conn.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
            a_ids, b_ids = dbm.compute_sets(conn, bid)
            # Phase B: never export quarantined rows
            a_ids = self._filter_active(conn, a_ids)
            b_ids = self._filter_active(conn, b_ids)
            safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in b["name"]).strip() or f"batch{bid}"
            root = os.path.join(self.cfg["output_dir"], safe)
            self.state["folder"] = root
            jobs = [("A_best", a_ids), ("B_good", b_ids)]
            self.state["total"] = sum(len(x) for _, x in jobs)
            for sub, ids in jobs:
                self._export_set(conn, root, sub, ids)
            self.state["message"] = f"完成: A {len(a_ids)} 張, B {len(b_ids)} 張"
        except Exception as e:  # noqa: BLE001
            self.state["message"] = f"匯出失敗: {type(e).__name__}: {e}"
        finally:
            self.state["active"] = False
            conn.close()

    @staticmethod
    def _filter_active(conn, ids: list[int]) -> list[int]:
        out = []
        for pid in ids:
            row = conn.execute(
                "SELECT quarantined_at FROM photos WHERE id=?", (pid,)
            ).fetchone()
            if row and row["quarantined_at"] is None:
                out.append(pid)
        return out

    def _export_set(self, conn, root: str, sub: str, ids: list[int]):
        dest = os.path.join(root, sub)
        os.makedirs(dest, exist_ok=True)
        with open(os.path.join(root, f"{sub}.csv"), "w", newline="", encoding="utf-8-sig") as cf:
            w = csv.writer(cf)
            w.writerow(["序號", "輸出檔名", "原始路徑", "拍攝時間", "AI分", "本機分", "CLIP美學", "AI說明"])
            for seq, pid in enumerate(ids, 1):
                p = conn.execute(
                    "SELECT * FROM photos WHERE id=? AND quarantined_at IS NULL", (pid,)
                ).fetchone()
                if not p:
                    continue
                d = datetime.fromtimestamp(p["ts"] or p["mtime"] or 0).strftime("%Y%m%d_%H%M%S")
                name = f"{d}_{seq:04d}_{os.path.basename(p['path'])}"
                target = os.path.join(dest, name)
                try:
                    if not os.path.exists(target):
                        shutil.copy2(p["path"], target)
                        if p["sidecar"] and os.path.exists(p["sidecar"]):
                            ext = os.path.splitext(p["sidecar"])[1]
                            shutil.copy2(p["sidecar"], os.path.splitext(target)[0] + ext)
                except OSError as e:
                    self.state["message"] = f"複製失敗: {os.path.basename(p['path'])} ({e})"
                reason = json.loads(p["vlm_json"]).get("reason", "") if p["vlm_json"] else ""
                w.writerow([seq, name, p["path"], d, p["vlm_score"], p["local_score"], p["aesthetic"], reason])
                self.state["done"] += 1
