import math
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created TEXT DEFAULT (datetime('now','localtime')),
    folders TEXT NOT NULL,
    sample_n INTEGER DEFAULT 0,
    b_ratio REAL DEFAULT 0.3,
    a_ratio REAL DEFAULT 0.05,
    model TEXT,
    status TEXT DEFAULT 'new',
    scan_done INTEGER DEFAULT 0,
    last_message TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL,
    path TEXT NOT NULL,
    size INTEGER,
    mtime REAL,
    sidecar TEXT,
    status TEXT DEFAULT 'scanned',   -- scanned / prepped / exact_dup / error
    error TEXT,
    ts REAL,                         -- 拍攝時間 (epoch)
    width INTEGER,
    height INTEGER,
    blur REAL,
    brightness REAL,
    faces INTEGER,
    phash TEXT,
    local_score REAL,
    reject_reason TEXT,
    dup_of INTEGER,
    cand INTEGER DEFAULT 0,
    vlm_score REAL,
    vlm_json TEXT,
    vlm_error TEXT,
    vlm_tries INTEGER DEFAULT 0,
    manual INTEGER DEFAULT 0,        -- 1 強制入選, -1 排除
    UNIQUE(batch_id, path)
);
CREATE INDEX IF NOT EXISTS idx_photos_batch_status ON photos(batch_id, status);
CREATE INDEX IF NOT EXISTS idx_photos_phash ON photos(phash);

-- 檔案目錄: 每個實際檔案一筆 (路徑 -> 指紋)
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL UNIQUE,
    root TEXT,                       -- 由哪個索引根目錄掃到
    size INTEGER,
    mtime REAL,
    fp TEXT,                         -- 指紋 (大小 + 頭/中/尾 64KB 雜湊)
    last_seen REAL,
    missing_since REAL               -- 最近一次掃描找不到的起始時間
);
CREATE INDEX IF NOT EXISTS idx_files_fp ON files(fp);
CREATE INDEX IF NOT EXISTS idx_files_root ON files(root);
-- 以指紋為鍵的分析結果 (與路徑、批次無關)
CREATE TABLE IF NOT EXISTS file_cache (
    fp TEXT PRIMARY KEY,
    analyzed INTEGER DEFAULT 0,
    ts REAL, width INTEGER, height INTEGER, orig_long INTEGER,
    blur REAL, brightness REAL, faces INTEGER, phash TEXT, tech_score REAL,
    aes_model TEXT, aesthetic REAL, emb BLOB,
    vlm_model TEXT, vlm_prompt_hash TEXT, vlm_score REAL, vlm_json TEXT,
    updated REAL
);
CREATE TABLE IF NOT EXISTS index_roots (path TEXT PRIMARY KEY, last_scan REAL, last_count INTEGER);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS delete_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    batch_id INTEGER NOT NULL,
    photo_id INTEGER NOT NULL,
    dup_kind TEXT NOT NULL,
    mode TEXT NOT NULL,
    src_path TEXT NOT NULL,
    quarantine_path TEXT,
    file_size INTEGER NOT NULL,
    full_hash TEXT,
    action_status TEXT NOT NULL,
    error_msg TEXT,
    created_at TEXT NOT NULL,
    restored_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_delete_audit_batch ON delete_audit(batch_id, action_status);
CREATE INDEX IF NOT EXISTS idx_delete_audit_photo ON delete_audit(photo_id);
"""


def get_setting(conn, key: str, default=None):
    r = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def set_setting(conn, key: str, value) -> None:
    with conn:
        conn.execute(
            "INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    # 與 connect(timeout=30) 對齊（毫秒）; 併發 Job+Runner 寫入時少 database is locked
    conn.execute("PRAGMA busy_timeout=30000")
    # 寫交易用 BEGIN IMMEDIATE（with conn: / 自動交易皆適用）
    conn.isolation_level = "IMMEDIATE"
    return conn


def init_db(path: str, cfg: dict | None = None) -> None:
    conn = connect(path)
    with conn:
        conn.executescript(SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(photos)")}
        for col, typ in (("aesthetic", "REAL"), ("tech_score", "REAL"), ("emb", "BLOB"), ("grp", "INTEGER"),
                         ("fp", "TEXT"), ("orig_long", "INTEGER")):  # 舊資料庫升級
            if col not in cols:
                conn.execute(f"ALTER TABLE photos ADD COLUMN {col} {typ}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_fp ON photos(fp)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_batch_fp ON photos(batch_id, fp)")
        bcols = {r["name"] for r in conn.execute("PRAGMA table_info(batches)")}
        for col, typ in (("sim", "REAL"), ("keep_n", "INTEGER"),
                         ("dup_selection_version", "INTEGER NOT NULL DEFAULT 0")):
            if col not in bcols:
                conn.execute(f"ALTER TABLE batches ADD COLUMN {col} {typ}")
        # Find-dup Phase A/B: selection + quarantine stamp
        pcols = {r["name"] for r in conn.execute("PRAGMA table_info(photos)")}
        for col, typ in (("dup_action", "TEXT"), ("quarantined_at", "TEXT")):
            if col not in pcols:
                conn.execute(f"ALTER TABLE photos ADD COLUMN {col} {typ}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_quarantined ON photos(quarantined_at)")
        # Phase B: delete_audit (entity-file granularity) — also in SCHEMA for new DBs
        conn.execute(
            """CREATE TABLE IF NOT EXISTS delete_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                batch_id INTEGER NOT NULL,
                photo_id INTEGER NOT NULL,
                dup_kind TEXT NOT NULL,
                mode TEXT NOT NULL,
                src_path TEXT NOT NULL,
                quarantine_path TEXT,
                file_size INTEGER NOT NULL,
                full_hash TEXT,
                action_status TEXT NOT NULL,
                error_msg TEXT,
                created_at TEXT NOT NULL,
                restored_at TEXT
            )"""
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_delete_audit_batch ON delete_audit(batch_id, action_status)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_delete_audit_photo ON delete_audit(photo_id)"
        )
        # Phase A: file_cache VLM cache key = fp + vlm_model + vlm_prompt_hash
        fcols = {r["name"] for r in conn.execute("PRAGMA table_info(file_cache)")}
        for col, typ in (("vlm_model", "TEXT"), ("vlm_prompt_hash", "TEXT")):
            if col not in fcols:
                conn.execute(f"ALTER TABLE file_cache ADD COLUMN {col} {typ}")
        # Backfill NULL model/prompt_hash on rows that already have VLM scores
        from .vlm import vlm_prompt_hash

        ph = vlm_prompt_hash()
        model = None
        if cfg and isinstance(cfg.get("lmstudio"), dict):
            model = cfg["lmstudio"].get("model")
        if not model:
            try:
                from .config import load_config

                model = load_config().get("lmstudio", {}).get("model")
            except Exception:  # noqa: BLE001
                model = None
        model = model or "qwen2.5-vl-7b-instruct"
        conn.execute(
            """UPDATE file_cache
               SET vlm_model=COALESCE(vlm_model, ?),
                   vlm_prompt_hash=COALESCE(vlm_prompt_hash, ?)
               WHERE vlm_score IS NOT NULL
                 AND (vlm_model IS NULL OR vlm_prompt_hash IS NULL)""",
            (model, ph),
        )
        # 程式上次異常結束時, 把執行中的批次改為已停止, 可再按「開始」續跑
        conn.execute("UPDATE batches SET status='stopped' WHERE status IN ('running','paused')")
    conn.close()


def batch_progress(db: sqlite3.Connection, bid: int) -> dict:
    def n(sql, *args):
        return db.execute(sql, (bid, *args)).fetchone()[0]

    total = n("SELECT COUNT(*) FROM photos WHERE batch_id=?")
    return {
        "total": total,
        "waiting_prep": n("SELECT COUNT(*) FROM photos WHERE batch_id=? AND status='scanned'"),
        "errors": n("SELECT COUNT(*) FROM photos WHERE batch_id=? AND status='error'"),
        "rejected": n("SELECT COUNT(*) FROM photos WHERE batch_id=? AND reject_reason IS NOT NULL"),
        "dups": n("SELECT COUNT(*) FROM photos WHERE batch_id=? AND dup_of IS NOT NULL AND reject_reason IS NULL"),
        "cand": n("SELECT COUNT(*) FROM photos WHERE batch_id=? AND cand=1"),
        "vlm_done": n("SELECT COUNT(*) FROM photos WHERE batch_id=? AND cand=1 AND vlm_score IS NOT NULL"),
        "vlm_failed": n("SELECT COUNT(*) FROM photos WHERE batch_id=? AND cand=1 AND vlm_error IS NOT NULL"),
    }


def final_score(vlm: float, local: float) -> float:
    """綜合分 (0-10): AI 評分 75% + 本機評分 25%"""
    return 0.75 * (vlm or 0) + 2.5 * (local or 0)


def compute_sets(db: sqlite3.Connection, bid: int):
    """回傳 (A_ids, B_ids), 皆依分數由高到低。可隨時重算, 不需重跑評分。
    Phase B: 永遠略過 quarantined_at IS NOT NULL。"""
    b = db.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
    total = db.execute(
        "SELECT COUNT(*) FROM photos WHERE batch_id=? AND status!='error' AND quarantined_at IS NULL",
        (bid,),
    ).fetchone()[0]
    rows = db.execute(
        """SELECT id, local_score, vlm_score, manual FROM photos
           WHERE batch_id=? AND manual!=-1 AND quarantined_at IS NULL AND
                 ((cand=1 AND dup_of IS NULL AND reject_reason IS NULL) OR manual=1)""",
        (bid,),
    ).fetchall()
    b_ids = [r["id"] for r in sorted(rows, key=lambda r: -(r["local_score"] or 0))]
    forced = [r for r in rows if r["manual"] == 1]
    scored = [r for r in rows if r["vlm_score"] is not None and r["manual"] != 1]
    scored.sort(key=lambda r: -final_score(r["vlm_score"], r["local_score"]))
    n_a = max(0, math.ceil(total * (b["a_ratio"] or 0)))
    a_ids = [r["id"] for r in forced]
    for r in scored:
        if len(a_ids) >= max(n_a, len(forced)):
            break
        a_ids.append(r["id"])
    return a_ids, b_ids
