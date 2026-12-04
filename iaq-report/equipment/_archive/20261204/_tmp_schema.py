import sqlite3
from pathlib import Path

db = Path(__file__).resolve().parent / "IAQ.db"
c = sqlite3.connect(str(db))
tables = [r[0] for r in c.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
).fetchall()]
print("TABLES:", tables)
for t in tables:
    cols = [x[1] for x in c.execute(f"PRAGMA table_info({t})").fetchall()]
    n = c.execute(f"SELECT COUNT(*) FROM [{t}]").fetchone()[0]
    print(f"{t} ({n}): {cols}")
views = [r[0] for r in c.execute(
    "SELECT name FROM sqlite_master WHERE type='view' ORDER BY name"
).fetchall()]
print("VIEWS:", views)
