"""清空批次資料。預設保留「檔案指紋快取」(分數與縮圖); 加 --all 則全部清空。
用法: python reset_db.py [--all]   (不會動 NAS 與 output)"""
import glob
import os
import sys

from picker import db
from picker.config import load_config

cfg = load_config()
db.init_db(cfg["db_path"])
c = db.connect(cfg["db_path"])
with c:
    c.execute("DELETE FROM photos")
    c.execute("DELETE FROM batches")
    c.execute("DELETE FROM sqlite_sequence WHERE name IN ('photos','batches')")
    if "--all" in sys.argv:
        for t in ("files", "file_cache", "index_roots"):
            c.execute(f"DELETE FROM {t}")
if "--all" in sys.argv:
    for f in glob.glob(os.path.join(cfg["cache_dir"], "thumbs", "*.jpg")):
        os.remove(f)
print("cleaned", "(含快取)" if "--all" in sys.argv else "(保留快取)")
