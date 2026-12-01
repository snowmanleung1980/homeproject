"""檔案指紋快取測試 (使用獨立的暫存資料庫與快取, 不會動到正式資料):
python test_cache.py <含照片的來源資料夾> [張數]"""
import glob
import json
import os
import shutil
import sys
import tempfile
import time

from picker import backup, cache, cachemgr, indexer
from picker import db as dbm
from picker.config import load_config
from picker.jobs import Job
from picker.runner import Runner

cfg = load_config()
cfg["models_dir"] = os.path.join(cfg["cache_dir"], "models")  # 沿用已下載的 CLIP 模型
tmp = tempfile.mkdtemp(prefix="pp_test_")
cfg["db_path"] = os.path.join(tmp, "t.sqlite")
cfg["cache_dir"] = os.path.join(tmp, "cache")
os.makedirs(os.path.join(cfg["cache_dir"], "thumbs"))
dbm.init_db(cfg["db_path"])

src, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 12
files = sorted(p for p in glob.glob(os.path.join(src, "**", "*.jpg"), recursive=True))[:n]
a, b = os.path.join(tmp, "A"), os.path.join(tmp, "B")
os.makedirs(a)
for p in files:
    shutil.copy2(p, a)
print("測試照片", len(files), "張, 暫存:", tmp)


def run_batch(folder, name):
    c = dbm.connect(cfg["db_path"])
    with c:
        bid = c.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio) VALUES (?,?,?,?,?)",
            (name, json.dumps([folder]), 0, 0.5, 0.2),
        ).lastrowid
    r = Runner(cfg)
    r.batch_id = bid
    r._run.set()
    t = time.time()
    r._do_scan(c, bid)
    r._do_prep(c, bid)
    t_prep = time.time() - t
    msg1 = r.message
    t = time.time()
    r._do_aesthetic(c, bid)
    t_aes = time.time() - t
    r._do_select(c, bid)
    rows = c.execute("SELECT aesthetic,local_score FROM photos WHERE batch_id=? ORDER BY path", (bid,)).fetchall()
    print(f"[{name}] prep {t_prep:.1f}s ({msg1})  aesthetic {t_aes:.1f}s")
    out = [(round(x[0], 3) if x[0] is not None else None, x[1]) for x in rows]
    c.close()
    return out


# 1) 先索引 A
job = Job()
job.start("index", indexer.index_roots, cfg, [a], False)
job.thread.join()
c = dbm.connect(cfg["db_path"])
print("索引:", job.snapshot()["message"])
print("有指紋:", c.execute("SELECT COUNT(*), SUM(fp IS NOT NULL) FROM files").fetchone()[:])

# 2) 第一次處理 A (全部要算)
r1 = run_batch(a, "first")
# 3) 複製到不同路徑 B, 第二次處理 -> 應全部沿用快取
shutil.copytree(a, b)
r2 = run_batch(b, "copy")
print("結果一致:", r1 == r2, "| 快取筆數:", c.execute("SELECT COUNT(*), SUM(aesthetic IS NOT NULL) FROM file_cache").fetchone()[:])

# 4) 縮圖被容量上限清掉 -> 能從原檔重建
removed = cachemgr.trim_thumbs(cfg, limit_gb=0.0)
print("縮圖清掉", removed, "張; 剩", len(glob.glob(os.path.join(cache.thumbs_dir(cfg), '*.jpg'))))
from picker.analyze import ensure_thumb

row = c.execute("SELECT id,path,fp FROM photos LIMIT 1").fetchone()
print("縮圖重建:", bool(ensure_thumb(cfg, row["path"], row["fp"], row["id"])))

# 5) 搬動檔案 + 消失判定
shutil.rmtree(b)
job.start("index", indexer.index_roots, cfg, [tmp], False)
job.thread.join()
print("再索引 (B 被刪):", job.snapshot()["message"])
print("暫時找不到:", c.execute("SELECT COUNT(*) FROM files WHERE missing_since IS NOT NULL").fetchone()[0])
# 把 missing_since 改成 40 天前 -> 清除; A 的相同指紋仍在, 快取要保留
with c:
    c.execute("UPDATE files SET missing_since=missing_since-40*86400 WHERE missing_since IS NOT NULL")
print("清除:", cachemgr.purge_missing(c, cfg), "| 快取仍有", c.execute("SELECT COUNT(*) FROM file_cache").fetchone()[0])

# 6) 備份 / 還原
bk = os.path.join(tmp, "backup")
os.makedirs(bk)
job.start("backup", backup.backup, cfg, bk, True)
job.thread.join()
print("備份:", job.snapshot()["message"], os.listdir(bk))
with c:
    c.execute("DELETE FROM file_cache")
job.start("restore", backup.restore, cfg, bk, True)
job.thread.join()
print("還原:", job.snapshot()["message"], "| 快取", c.execute("SELECT COUNT(*) FROM file_cache").fetchone()[0])
print("統計:", {k: v for k, v in cachemgr.stats(c, cfg).items() if k != "roots"})
c.close()
shutil.rmtree(tmp, ignore_errors=True)
