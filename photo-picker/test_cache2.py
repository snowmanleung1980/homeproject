"""消失判定 / 安全檢查 / 舊批次匯入 測試 (暫存資料庫, 不動正式資料): python test_cache2.py <來源資料夾> [張數]"""
import glob
import json
import os
import shutil
import sys
import tempfile
import time

from picker import cache, cachemgr, indexer
from picker import db as dbm
from picker.config import load_config
from picker.jobs import Job
from picker.runner import Runner

cfg = load_config()
cfg["aesthetic"]["enabled"] = False
tmp = tempfile.mkdtemp(prefix="pp_test2_")
cfg["db_path"] = os.path.join(tmp, "t.sqlite")
cfg["cache_dir"] = os.path.join(tmp, "cache")
os.makedirs(os.path.join(cfg["cache_dir"], "thumbs"))
dbm.init_db(cfg["db_path"])
src, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 30
files = sorted(glob.glob(os.path.join(src, "**", "*.jpg"), recursive=True))[:n]
root = os.path.join(tmp, "R")
os.makedirs(root)
for p in files:
    shutil.copy2(p, root)
c = dbm.connect(cfg["db_path"])
job = Job()


def idx(force=False):
    job.start("index", indexer.index_roots, cfg, [root], force)
    job.thread.join()
    return job.snapshot()["message"]


def q(sql):
    return c.execute(sql).fetchone()[0]


print("1 首次:", idx(), "| files", q("select count(*) from files"))
# 刪 3 個 -> 標為暫時找不到 (30 個, 少 3 個, 不到一半)
for p in sorted(os.listdir(root))[:3]:
    os.remove(os.path.join(root, p))
print("2 刪3個:", idx(), "| missing", q("select count(*) from files where missing_since is not null"))
# 搬回 1 個 -> 取消消失
shutil.copy2(files[0], root)
print("3 放回1個:", idx(), "| missing", q("select count(*) from files where missing_since is not null"))
# 模擬 NAS 離線: 資料夾整個不存在
os.rename(root, root + "_off")
print("4 NAS離線:", idx(), "| missing", q("select count(*) from files where missing_since is not null"))
os.rename(root + "_off", root)
# 模擬大量消失 (> 一半) -> 不應標記
keep = sorted(os.listdir(root))[:3]
hold = os.path.join(tmp, "hold")
os.makedirs(hold)
for p in os.listdir(root):
    if p not in keep:
        shutil.move(os.path.join(root, p), hold)
before = q("select count(*) from files where missing_since is not null")
print("5 大量消失:", idx(), "| missing", before, "->", q("select count(*) from files where missing_since is not null"))
print("5b 允許大量消失:", idx(True), "| missing", q("select count(*) from files where missing_since is not null"))
# 久未出現 -> 清除
with c:
    c.execute("UPDATE files SET missing_since=missing_since-40*86400 WHERE missing_since IS NOT NULL")
print("6 清除久未出現:", cachemgr.purge_missing(c, cfg), "| files 剩", q("select count(*) from files"))

# 舊批次匯入: 建批次並處理, 再還原成舊格式 (無 fp, 縮圖以 id 命名, 沒有快取)
for p in glob.glob(os.path.join(hold, "*")):
    shutil.move(p, root)
bid = c.execute("INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio) VALUES ('old',?,0,0.5,0.2)", (json.dumps([root]),)).lastrowid
c.commit()
r = Runner(cfg)
r.batch_id = bid
r._run.set()
r._do_scan(c, bid)
r._do_prep(c, bid)
for row in c.execute("select id,fp from photos").fetchall():
    os.replace(cache.thumb_path(cfg, row["fp"]), os.path.join(cache.thumbs_dir(cfg), f"{row['id']}.jpg"))
with c:
    c.execute("UPDATE photos SET fp=NULL")
    c.execute("DELETE FROM file_cache")
print("7 舊格式: photos", q("select count(*) from photos"), "| 快取", q("select count(*) from file_cache"))
job.start("import", cachemgr.import_old, cfg)
job.thread.join()
print("8 匯入:", job.snapshot()["message"], "| 快取", q("select count(*) from file_cache"), "| 有fp", q("select count(*) from photos where fp is not null"),
      "| 縮圖(指紋命名)", len([f for f in os.listdir(cache.thumbs_dir(cfg)) if "-" in f]))
c.close()
shutil.rmtree(tmp, ignore_errors=True)
