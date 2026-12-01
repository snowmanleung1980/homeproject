"""只測到 CLIP 美學階段 (不呼叫 LM Studio): python test_aesthetic.py <資料夾> [張數]"""
import json
import sys
import time

from picker import db as dbm
from picker.config import load_config
from picker.runner import Runner

cfg = load_config()
dbm.init_db(cfg["db_path"])
folder, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20
c = dbm.connect(cfg["db_path"])
with c:
    bid = c.execute(
        "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio) VALUES (?,?,?,?,?)",
        ("aes_test", json.dumps([folder], ensure_ascii=False), n, 0.5, 0.2),
    ).lastrowid
r = Runner(cfg)
r.batch_id = bid
r._run.set()
t = time.time()
r._do_scan(c, bid)
r._do_prep(c, bid)
print(f"prep {time.time() - t:.1f}s")
t = time.time()
r._do_aesthetic(c, bid)
print(f"aesthetic {time.time() - t:.1f}s  msg={r.message!r}")
r._do_select(c, bid)
print("message:", r.message)
from picker.grouping import apply_grouping

for keep, sim in ((2, 0.90), (1, 0.90), (2, 0.85), (2, 0.94)):
    print("keep", keep, "sim", sim, apply_grouping(c, bid, cfg, sim=sim, keep=keep))
apply_grouping(c, bid, cfg, sim=0.90, keep=2)
rows = c.execute(
    "SELECT id,path,ts,aesthetic,local_score,grp,dup_of FROM photos WHERE batch_id=? AND grp IS NOT NULL ORDER BY ts", (bid,)
).fetchall()
sizes = {}
for p in rows:
    sizes[p["grp"]] = sizes.get(p["grp"], 0) + 1
print("組大小分布:", sorted(sizes.values(), reverse=True)[:15])
shown = 0
for g, n in sorted(sizes.items(), key=lambda x: -x[1]):
    if n < 2 or shown >= 6:
        continue
    shown += 1
    print(f"--- 組 {g} ({n} 張)")
    for p in rows:
        if p["grp"] == g:
            print("  ", "保留" if p["dup_of"] is None else "剔除", p["path"][-26:], "local", p["local_score"])

