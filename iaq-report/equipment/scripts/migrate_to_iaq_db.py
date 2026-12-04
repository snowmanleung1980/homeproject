#!/usr/bin/env python3
"""Migrate ENV_Equipment.db -> IAQ.db and ensure project/raw schema.

Safe to re-run: copies only when IAQ.db is missing/empty shell,
always creates project/raw/schema_meta if absent, always backs up first.
Does not delete ENV_Equipment.db (rollback copy).
"""
from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

EQ = Path(__file__).resolve().parent.parent
SRC = EQ / "ENV_Equipment.db"
IAQ = EQ / "IAQ.db"
BACKUP = EQ / "_archive" / "db"


def backup(path: Path, prefix: str) -> Path:
    BACKUP.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = BACKUP / f"{prefix}_{stamp}.db"
    shutil.copy2(path, dst)
    return dst


def ensure_schema(con: sqlite3.Connection) -> None:
    cur = con.cursor()
    cur.executescript(
        """
        PRAGMA foreign_keys=ON;

        CREATE TABLE IF NOT EXISTS schema_meta (
          key TEXT PRIMARY KEY NOT NULL,
          value TEXT,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS project (
          project_id INTEGER PRIMARY KEY AUTOINCREMENT,
          project_key TEXT NOT NULL UNIQUE,
          quotation_no TEXT,
          tla_report_no TEXT,
          tla_dos_no TEXT,
          sgs_report_no TEXT,
          company TEXT,
          contact_person TEXT,
          telephone TEXT,
          email TEXT,
          category TEXT,
          scope_type TEXT,
          site_premises TEXT,
          measurement_date TEXT,
          status TEXT NOT NULL DEFAULT 'PLANNED',
          year INTEGER,
          source_team TEXT,
          contract_amount REAL,
          project_amount REAL,
          area_m2 REAL,
          primary_points INTEGER,
          duplicate_points INTEGER,
          oa_points INTEGER,
          fb_points INTEGER,
          total_points INTEGER,
          remark TEXT,
          record_status TEXT NOT NULL DEFAULT 'ACTIVE',
          source_sheet TEXT,
          source_row INTEGER,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS raw_file (
          raw_file_id INTEGER PRIMARY KEY AUTOINCREMENT,
          file_name TEXT NOT NULL,
          original_path TEXT,
          stored_path TEXT,
          equipment_short_id TEXT,
          equipment_no TEXT,
          logging_date TEXT,
          parameter TEXT,
          format_family TEXT,
          project_id INTEGER,
          file_size INTEGER,
          file_sha256 TEXT,
          row_count INTEGER,
          import_status TEXT NOT NULL DEFAULT 'REGISTERED',
          parse_notes TEXT,
          notes TEXT,
          imported_by TEXT,
          imported_at TEXT,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          FOREIGN KEY(project_id) REFERENCES project(project_id),
          FOREIGN KEY(equipment_no) REFERENCES equipment(equipment_no),
          UNIQUE(file_name, logging_date, equipment_short_id)
        );

        CREATE INDEX IF NOT EXISTS idx_project_key ON project(project_key);
        CREATE INDEX IF NOT EXISTS idx_project_company ON project(company);
        CREATE INDEX IF NOT EXISTS idx_project_status ON project(status);
        CREATE INDEX IF NOT EXISTS idx_project_year ON project(year);
        CREATE INDEX IF NOT EXISTS idx_project_quotation ON project(quotation_no);
        CREATE INDEX IF NOT EXISTS idx_project_record_status ON project(record_status);
        CREATE INDEX IF NOT EXISTS idx_raw_file_short ON raw_file(equipment_short_id);
        CREATE INDEX IF NOT EXISTS idx_raw_file_date ON raw_file(logging_date);
        CREATE INDEX IF NOT EXISTS idx_raw_file_param ON raw_file(parameter);
        CREATE INDEX IF NOT EXISTS idx_raw_file_status ON raw_file(import_status);
        CREATE INDEX IF NOT EXISTS idx_raw_file_project ON raw_file(project_id);

        CREATE VIEW IF NOT EXISTS vw_active_project AS
        SELECT * FROM project WHERE record_status='ACTIVE';

        CREATE VIEW IF NOT EXISTS vw_raw_file_active AS
        SELECT * FROM raw_file WHERE import_status <> 'DELETED';
        """
    )
    now = datetime.now().isoformat(timespec="seconds")
    cur.execute(
        "INSERT OR REPLACE INTO schema_meta(key,value,updated_at) VALUES (?,?,?)",
        ("schema_name", "IAQ", now),
    )
    cur.execute(
        "INSERT OR REPLACE INTO schema_meta(key,value,updated_at) VALUES (?,?,?)",
        ("schema_version", "1", now),
    )
    con.commit()


def main() -> None:
    if not SRC.exists():
        raise SystemExit(f"Missing source DB: {SRC}")

    print("backup ENV_Equipment ->", backup(SRC, "ENV_Equipment_pre_iaq_migrate"))

    need_copy = (not IAQ.exists()) or IAQ.stat().st_size <= 8192
    if IAQ.exists():
        print("backup IAQ ->", backup(IAQ, "IAQ_before_migrate"))
    if need_copy:
        shutil.copy2(SRC, IAQ)
        print("copied ENV_Equipment.db -> IAQ.db")
    else:
        print("IAQ.db already populated; ensuring schema only")

    con = sqlite3.connect(str(IAQ))
    ensure_schema(con)
    eq = con.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]
    pj = con.execute("SELECT COUNT(*) FROM project").fetchone()[0]
    rf = con.execute("SELECT COUNT(*) FROM raw_file").fetchone()[0]
    print(f"equipment={eq} project={pj} raw_file={rf}")
    print("done:", IAQ)
    con.close()


if __name__ == "__main__":
    main()
