"""本機網頁介面。只綁定 127.0.0.1。啟動: python server.py"""
import json
import os
import string
import sys
from pathlib import Path

import psutil
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from picker import backup as backupm
from picker import cachemgr
from picker import db as dbm
from picker import deleter as delm
from picker import duplicates as dupm
from picker import indexer
from picker import cache
from picker.analyze import ensure_thumb
from picker.config import ROOT, _DELETE_DEFAULTS, load_config
from picker.jobs import Job
from picker.exporter import Exporter
from picker.grouping import apply_grouping
from picker.runner import Runner
from picker.scan import count_photos
from picker.vlm import VLM

cfg = load_config()
dbm.init_db(cfg["db_path"], cfg)
runner = Runner(cfg)
exporter = Exporter(cfg)
job = Job()  # 索引 / 匯入 / 備份 (與批次各自獨立, 可同時進行)
app = FastAPI(title="Photo Picker")
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")


def conn():
    return dbm.connect(cfg["db_path"])


def _set_low_priority():
    if cfg.get("low_priority"):
        try:
            p = psutil.Process()
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10)
        except Exception:
            pass


@app.get("/", response_class=HTMLResponse)
def index():
    return (ROOT / "static" / "index.html").read_text(encoding="utf-8")


# ---------- 資料夾瀏覽 (唯讀) ----------
@app.get("/api/drives")
def drives():
    out = []
    for letter in string.ascii_uppercase:
        p = f"{letter}:\\"
        if os.path.exists(p):
            out.append(p)
    return out


@app.get("/api/browse")
def browse(path: str):
    try:
        dirs = []
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False) and not e.name.startswith((".", "@", "#", "$")):
                        dirs.append(e.name)
                except OSError:
                    continue
        dirs.sort(key=str.lower)
    except OSError as e:
        raise HTTPException(400, f"無法開啟: {e}")
    parent = str(Path(path).parent) if Path(path).parent != Path(path) else None
    return {"path": path, "parent": parent, "dirs": dirs}


@app.get("/api/count")
def count(path: str):
    return {"count": count_photos(path, limit=50000, cfg=cfg)}


# ---------- 批次 ----------
class NewBatch(BaseModel):
    name: str
    folders: list[str]
    sample_n: int = 100
    b_ratio: float = 0.3
    a_ratio: float = 0.05
    model: str | None = None
    keep_n: int = 2        # 每個相似組最多保留幾張
    sim: float = 0.90      # 相似度門檻


@app.post("/api/batches")
def create_batch(b: NewBatch):
    if not b.folders:
        raise HTTPException(400, "請至少選擇一個資料夾")
    c = conn()
    with c:
        cur = c.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,keep_n,sim) VALUES (?,?,?,?,?,?,?,?)",
            (b.name or "pilot", json.dumps(b.folders, ensure_ascii=False), b.sample_n, b.b_ratio, b.a_ratio,
             b.model, max(1, b.keep_n), b.sim),
        )
    c.close()
    return {"id": cur.lastrowid}


@app.get("/api/batches")
def list_batches():
    c = conn()
    rows = [dict(r) for r in c.execute("SELECT * FROM batches ORDER BY id DESC")]
    for r in rows:
        r["progress"] = dbm.batch_progress(c, r["id"])
    c.close()
    return rows


class Ratios(BaseModel):
    a_ratio: float
    b_ratio: float


@app.post("/api/batches/{bid}/ratios")
def set_ratios(bid: int, r: Ratios):
    c = conn()
    with c:
        c.execute("UPDATE batches SET a_ratio=?, b_ratio=? WHERE id=?", (r.a_ratio, r.b_ratio, bid))
    c.close()
    return {"ok": True}


class Regroup(BaseModel):
    keep_n: int
    sim: float


@app.post("/api/batches/{bid}/regroup")
def regroup(bid: int, r: Regroup):
    """改變相似照片設定後重新分組。只用資料庫中已有的特徵, 不需重跑評分。
    注意: 新增的候選照片若還沒有 AI 分數, 需再按一次「開始/續跑」補評。"""
    if runner.is_active() and runner.batch_id == bid:
        raise HTTPException(400, "批次執行中, 請先停止")
    c = conn()
    with c:
        c.execute("UPDATE batches SET keep_n=?, sim=? WHERE id=?", (max(1, r.keep_n), r.sim, bid))
    res = apply_grouping(c, bid, cfg)
    c.close()
    return res


@app.delete("/api/batches/{bid}")
def delete_batch(bid: int):
    if runner.is_active() and runner.batch_id == bid:
        raise HTTPException(400, "批次執行中, 請先停止")
    c = conn()
    ids = [r[0] for r in c.execute("SELECT id FROM photos WHERE batch_id=? AND fp IS NULL", (bid,))]
    with c:
        c.execute("DELETE FROM photos WHERE batch_id=?", (bid,))
        c.execute("DELETE FROM batches WHERE id=?", (bid,))
    c.close()
    # 有指紋的縮圖與分數屬於「檔案快取」, 刪批次時保留, 下次掃到同一個檔案可直接沿用
    for i in ids:  # 只刪舊式 (以 id 命名、尚未匯入快取) 的縮圖
        try:
            os.remove(os.path.join(cfg["cache_dir"], "thumbs", f"{i}.jpg"))
        except OSError:
            pass
    return {"ok": True}


# ---------- 檔案指紋快取: 索引 / 匯入 / 備份 / 同步 ----------
class IndexReq(BaseModel):
    roots: list[str]
    force: bool = False


@app.post("/api/index/start")
def index_start(r: IndexReq):
    if not r.roots:
        raise HTTPException(400, "請至少選擇一個資料夾")
    if not job.start("索引", indexer.index_roots, cfg, r.roots, r.force):
        raise HTTPException(400, "已有索引/備份工作在進行")
    return {"ok": True}


@app.post("/api/cache/import-old")
def cache_import_old():
    if not job.start("匯入舊批次", cachemgr.import_old, cfg):
        raise HTTPException(400, "已有索引/備份工作在進行")
    return {"ok": True}


class BackupReq(BaseModel):
    folder: str
    thumbs: bool = True


@app.post("/api/cache/backup")
def cache_backup(r: BackupReq):
    if not job.start("備份", backupm.backup, cfg, r.folder, r.thumbs):
        raise HTTPException(400, "已有索引/備份工作在進行")
    return {"ok": True}


@app.post("/api/cache/restore")
def cache_restore(r: BackupReq):
    if not job.start("還原", backupm.restore, cfg, r.folder, r.thumbs):
        raise HTTPException(400, "已有索引/備份工作在進行")
    return {"ok": True}


@app.post("/api/job/stop")
def job_stop():
    job.stop()
    return {"ok": True}


@app.get("/api/cache/stats")
def cache_stats():
    c = conn()
    s = cachemgr.stats(c, cfg)
    c.close()
    s["backup_dir"] = _setting("backup_dir")
    return s


def _setting(key):
    c = conn()
    v = dbm.get_setting(c, key, "")
    c.close()
    return v


class Setting(BaseModel):
    key: str
    value: str


_DELETE_SETTING_KEYS = frozenset(f"delete.{k}" for k in _DELETE_DEFAULTS) | {
    "delete.mode",
    "delete.quarantine_dir",
}


@app.get("/api/settings")
def get_settings():
    c = conn()
    try:
        dcfg = delm.effective_delete_cfg(c, cfg)
        return {
            "backup_dir": dbm.get_setting(c, "backup_dir", "") or "",
            "delete": dcfg,
        }
    finally:
        c.close()


@app.post("/api/settings")
def save_setting(s: Setting):
    allowed = {"backup_dir"} | _DELETE_SETTING_KEYS
    if s.key not in allowed and not s.key.startswith("delete."):
        raise HTTPException(400, "不支援的設定")
    if s.key.startswith("delete.") and s.key not in _DELETE_SETTING_KEYS:
        # Allow only known delete.* keys
        raise HTTPException(400, f"不支援的設定: {s.key}")
    if s.key == "delete.mode" and s.value not in (
        "same_share_quarantine", "local_quarantine", "script_only", "permanent",
    ):
        raise HTTPException(400, "delete.mode 無效")
    c = conn()
    dbm.set_setting(c, s.key, s.value)
    c.close()
    return {"ok": True}


@app.post("/api/cache/trim")
def cache_trim():
    return {"removed": cachemgr.trim_thumbs(cfg)}


@app.post("/api/cache/purge-missing")
def cache_purge():
    c = conn()
    n = cachemgr.purge_missing(c, cfg)
    c.close()
    return {"purged": n}

# ---------- 控制 ----------
@app.post("/api/batches/{bid}/start")
def start(bid: int):
    if runner.is_active() and runner.batch_id != bid:
        raise HTTPException(400, "已有其他批次在執行")
    if runner.is_active():
        if runner.snapshot()["paused"]:
            runner.resume()
        return {"ok": True}
    _set_low_priority()
    runner.start(bid)
    return {"ok": True}


@app.post("/api/pause")
def pause():
    runner.pause()
    return {"ok": True}


@app.post("/api/stop")
def stop():
    runner.stop()
    return {"ok": True}


@app.get("/api/status")
def status():
    s = runner.snapshot()
    s["cpu"] = psutil.cpu_percent(interval=None)
    s["export"] = exporter.state
    s["job"] = job.snapshot()
    if s["batch_id"]:
        c = conn()
        s["progress"] = dbm.batch_progress(c, s["batch_id"])
        row = c.execute("SELECT status FROM batches WHERE id=?", (s["batch_id"],)).fetchone()
        s["batch_status"] = row["status"] if row else None
        c.close()
    return s


@app.get("/api/models")
def models():
    try:
        return {"models": VLM(cfg).models(), "default": cfg["lmstudio"]["model"]}
    except Exception as e:  # noqa: BLE001
        return {"models": [], "default": cfg["lmstudio"]["model"], "error": f"{type(e).__name__}: {e}"}


# ---------- 找重複 (Phase A: 檢視／選取；無刪檔) ----------
class DupSelectionItem(BaseModel):
    id: int
    action: str | None = None  # keep | delete | null


class DupSelectionBody(BaseModel):
    items: list[DupSelectionItem]


class DupClearBody(BaseModel):
    clear_all: bool = False  # False = only clear delete marks; True = clear keep+delete


@app.get("/api/batches/{bid}/duplicates")
def list_duplicates(
    bid: int,
    kind: str = "all",
    media: str = "all",
    min_size: int = 2,
    include_quarantined: bool = False,
    limit: int = 500,
):
    c = conn()
    try:
        return dupm.list_duplicate_groups(
            c, bid, kind=kind, media=media, min_size=min_size,
            include_quarantined=include_quarantined, cfg=cfg, limit=limit,
        )
    except dupm.SelectionError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


@app.post("/api/batches/{bid}/duplicates/selection")
def duplicates_selection(bid: int, body: DupSelectionBody):
    c = conn()
    try:
        return dupm.set_selection(
            c, bid, [it.model_dump() for it in body.items], cfg=cfg,
        )
    except dupm.SelectionError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


@app.post("/api/batches/{bid}/duplicates/selection/apply-l0-defaults")
def duplicates_apply_l0(bid: int):
    c = conn()
    try:
        return dupm.apply_l0_defaults(c, bid, cfg=cfg)
    except dupm.SelectionError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


@app.post("/api/batches/{bid}/duplicates/selection/clear")
def duplicates_clear_selection(bid: int, body: DupClearBody = DupClearBody()):
    c = conn()
    try:
        return dupm.clear_selection(c, bid, clear_all=bool(body.clear_all))
    except dupm.SelectionError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


@app.get("/api/batches/{bid}/duplicates/{grp}")
def duplicate_group_detail(bid: int, grp: int, include_quarantined: bool = False):
    c = conn()
    try:
        return dupm.get_duplicate_group(
            c, bid, grp, include_quarantined=include_quarantined, cfg=cfg,
        )
    except dupm.SelectionError as e:
        raise HTTPException(404, str(e)) from e
    finally:
        c.close()


class DupDeleteBody(BaseModel):
    confirm_token: str | None = None
    mode: str | None = None
    quarantine_dir: str | None = None


@app.post("/api/batches/{bid}/duplicates/delete/dry-run")
def duplicates_delete_dry_run(bid: int, body: DupDeleteBody = DupDeleteBody()):
    c = conn()
    try:
        return delm.dry_run(
            c, bid, cfg,
            mode_override=body.mode,
            quarantine_dir_override=body.quarantine_dir,
        )
    except (delm.DeleteError, dupm.SelectionError) as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


@app.post("/api/batches/{bid}/duplicates/delete/commit")
def duplicates_delete_commit(bid: int, body: DupDeleteBody):
    if not body.confirm_token:
        raise HTTPException(400, "confirm_token required")
    # Job mutex: refuse if index/backup Job busy or this batch Runner active
    if job.is_active():
        raise HTTPException(400, "已有索引/備份工作在進行")
    if runner.is_active() and runner.batch_id == bid:
        raise HTTPException(400, "批次執行中, 請先停止")

    def _run(j, batch_id: int, token: str, mode, qdir):
        c2 = dbm.connect(cfg["db_path"])
        try:
            j.progress(message="隔離刪除中…")
            result = delm.commit_delete(
                c2, batch_id, cfg, token,
                job=None,  # already holding this Job slot
                runner=runner,
                mode_override=mode,
                quarantine_dir_override=qdir,
            )
            j.progress(
                done=result.get("file_count") or 0,
                total=result.get("file_count") or 0,
                message=f"完成: {result.get('action_status')}",
            )
            j.state["result"] = result
        finally:
            c2.close()

    if not job.start(
        "隔離刪除",
        _run,
        bid,
        body.confirm_token,
        body.mode,
        body.quarantine_dir,
    ):
        raise HTTPException(400, "已有索引/備份/刪除工作在進行")
    return {"ok": True, "job": "隔離刪除"}


@app.get("/api/delete/audit")
def delete_audit_list(
    batch_id: int | None = None,
    limit: int = 100,
    action_status: str | None = None,
):
    """Recent delete_audit rows. Filter: batch_id, limit, action_status (comma-separated)."""
    c = conn()
    try:
        return delm.list_audit(
            c, batch_id=batch_id, limit=limit, action_status=action_status,
        )
    finally:
        c.close()


class DeleteUndoBody(BaseModel):
    audit_ids: list[int] | None = None
    job_id: str | None = None


@app.post("/api/delete/undo")
def delete_undo(body: DeleteUndoBody):
    """Restore quarantine → src_path (conflict rename if occupied).

    Claims the same Job mutex as delete/commit; Runner active for target batch
    refused inside undo_deletes. Waits for the worker so response includes counts.
    """
    if not body.audit_ids and not body.job_id:
        raise HTTPException(400, "audit_ids[] and/or job_id required")

    box: dict = {}

    def _run(j, audit_ids, job_id):
        c2 = dbm.connect(cfg["db_path"])
        try:
            j.progress(message="還原隔離檔…")
            result = delm.undo_deletes(
                c2, cfg,
                audit_ids=audit_ids,
                job_id=job_id,
                job=None,  # already holding Job slot
                runner=runner,
            )
            box["result"] = result
            j.progress(
                done=result.get("success_count") or 0,
                total=(result.get("success_count") or 0) + (result.get("fail_count") or 0),
                message=(
                    f"還原成功 {result.get('success_count', 0)}／"
                    f"失敗 {result.get('fail_count', 0)}"
                ),
            )
            j.state["result"] = result
        except delm.DeleteError as e:
            box["error"] = str(e)
            j.state["message"] = f"錯誤: {e}"
            raise
        finally:
            c2.close()

    if not job.start("還原隔離", _run, body.audit_ids, body.job_id):
        raise HTTPException(400, "已有索引/備份/刪除工作在進行")
    # Wait so UI can show success/fail counts immediately
    if job.thread is not None:
        job.thread.join(timeout=600)
    if "error" in box:
        raise HTTPException(400, box["error"])
    return box.get("result") or {"ok": False, "restored": [], "errors": [], "success_count": 0, "fail_count": 0}


# ---------- 結果 ----------
@app.get("/api/batches/{bid}/results")
def results(bid: int, which: str = "A", limit: int = 300):
    c = conn()
    a_ids, b_ids = dbm.compute_sets(c, bid)
    ids = a_ids if which == "A" else b_ids
    out = []
    for pid in ids[:limit]:
        p = c.execute("SELECT id,path,vlm_score,local_score,aesthetic,vlm_json,manual,grp FROM photos WHERE id=?", (pid,)).fetchone()
        reason = json.loads(p["vlm_json"]).get("reason", "") if p["vlm_json"] else ""
        gsize = c.execute("SELECT COUNT(*) FROM photos WHERE batch_id=? AND grp=?", (bid, p["grp"])).fetchone()[0] if p["grp"] else 1
        out.append({**{k: p[k] for k in ("id", "path", "vlm_score", "local_score", "aesthetic", "manual", "grp")},
                    "reason": reason, "group_size": gsize})
    c.close()
    return {"total": len(ids), "a_total": len(a_ids), "b_total": len(b_ids), "items": out}


class Manual(BaseModel):
    value: int  # 1 強制入選 / -1 排除 / 0 取消


@app.get("/api/photos/{pid}/group")
def photo_group(pid: int):
    """同一相似組的所有照片 (含被剔除的), 方便人工改選。"""
    c = conn()
    p = c.execute("SELECT batch_id, grp FROM photos WHERE id=?", (pid,)).fetchone()
    if not p or not p["grp"]:
        c.close()
        return {"items": []}
    rows = c.execute(
        """SELECT id,local_score,tech_score,aesthetic,vlm_score,dup_of,manual,ts,mtime
           FROM photos WHERE batch_id=? AND grp=?
           ORDER BY COALESCE(aesthetic, tech_score, local_score, ts, mtime) DESC""",
        (p["batch_id"], p["grp"]),
    ).fetchall()
    c.close()
    # aesthetic 可能為 NULL (Singleton Skip); 前端用 scoreKey 回退, 此處亦安全
    return {"items": [dict(r) for r in rows]}


@app.post("/api/photos/{pid}/manual")
def manual(pid: int, m: Manual):
    c = conn()
    with c:
        c.execute("UPDATE photos SET manual=? WHERE id=?", (m.value, pid))
    c.close()
    return {"ok": True}


@app.get("/api/thumb/{pid}")
def thumb(pid: int):
    c = conn()
    row = c.execute("SELECT path, fp FROM photos WHERE id=?", (pid,)).fetchone()
    c.close()
    if not row:
        raise HTTPException(404)
    p = ensure_thumb(cfg, row["path"], row["fp"], pid)  # 縮圖被容量上限清掉時, 自動從原檔重做
    if not p:
        raise HTTPException(404)
    cache.touch(p)
    return FileResponse(p, media_type="image/jpeg")


@app.post("/api/batches/{bid}/export")
def export(bid: int):
    if not exporter.start(bid):
        raise HTTPException(400, "匯出進行中")
    return {"ok": True}


@app.post("/api/open-output")
def open_output():
    os.startfile(cfg["output_dir"])  # 僅 Windows, 開啟本機輸出資料夾
    return {"ok": True}


if __name__ == "__main__":
    s = cfg["server"]
    print(f"Photo Picker: http://{s['host']}:{s['port']}")
    uvicorn.run(app, host=s["host"], port=s["port"], log_level="warning")
