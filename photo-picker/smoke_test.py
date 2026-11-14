"""煙霧測試: python smoke_test.py <資料夾> [張數]  (只讀取 NAS, 結果存到測試用批次)"""
import json
import sys
import time

from picker import db as dbm
from picker.config import load_config
from picker.runner import Runner

cfg = load_config()
dbm.init_db(cfg["db_path"])
folder = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 15

c = dbm.connect(cfg["db_path"])
with c:
    cur = c.execute(
        "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model) VALUES (?,?,?,?,?,?)",
        ("smoke", json.dumps([folder], ensure_ascii=False), n, 0.5, 0.2, None),
    )
bid = cur.lastrowid
r = Runner(cfg)
t0 = time.time()
r.start(bid)
last = None
while r.is_active():
    s = r.snapshot()
    line = (s["stage"], s["done"], s["total"], s["message"])
    if line != last:
        print(f"{time.time() - t0:6.1f}s", *line)
        last = line
    time.sleep(1)
print("progress:", dbm.batch_progress(c, bid))
print("status:", c.execute("SELECT status,last_message FROM batches WHERE id=?", (bid,)).fetchone()[:])
for p in c.execute("SELECT id,path,status,error,blur,brightness,faces,local_score,reject_reason,dup_of,cand,vlm_score,vlm_error FROM photos WHERE batch_id=?", (bid,)):
    print(dict(p))
a, b = dbm.compute_sets(c, bid)
print("A:", len(a), "B:", len(b), "total time", round(time.time() - t0, 1))
