#!/usr/bin/env python3
"""Seed a few demo project/RAW rows and smoke-test CRUD against IAQ.db.

Does not touch Project List.xlsm. Uses synthetic project keys and a few
sample files under processing/RAW for registry metadata only.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime
from pathlib import Path

EQ = Path(__file__).resolve().parent.parent
IAQ = EQ / "IAQ.db"
RAW_ROOT = EQ.parent / "processing" / "RAW"

NAME_RE = re.compile(
    r"^(?:EM-EQ-)?(\d{2,3})-(\d+)-(\d{8}|\d{4})",
    re.IGNORECASE,
)


def parse_name(name: str):
    stem = Path(name).stem
    stem = re.sub(r"^EM-EQ-", "", stem, flags=re.I)
    m = NAME_RE.match(stem.replace("EM-EQ-", ""))
    if not m:
        # looser: xxx-xx-yyyymmdd anywhere at start
        m2 = re.match(r"^(\d{2,3})-(\d+)-(\d{8}|\d{4})", stem)
        if not m2:
            return None, None
        return f"{m2.group(1)}-{m2.group(2)}", m2.group(3)
    return f"{m.group(1)}-{m.group(2)}", m.group(3)


def param_from_path(p: Path) -> str | None:
    for token in ("PM10", "CO2", "TVOC", "O3", "HCHO", "NO2", "Rn", "H2S"):
        if f"({token})" in str(p):
            return token
    return None


def main() -> None:
    if not IAQ.exists():
        raise SystemExit(f"Missing {IAQ}")

    con = sqlite3.connect(str(IAQ))
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    now = datetime.now().isoformat(timespec="seconds")

    demos = [
        {
            "project_key": "DEMO-RK2600004",
            "quotation_no": None,
            "tla_report_no": "RK2600004",
            "company": "Demo Road Asphalt Limited",
            "contact_person": "Demo Contact",
            "scope_type": "Others",
            "site_premises": "Demo RSP Monitoring site",
            "status": "IN_PROGRESS",
            "year": 2026,
            "source_team": "TLA",
        },
        {
            "project_key": "DEMO-EV250159",
            "quotation_no": "EV250159",
            "sgs_report_no": "HKES260100008849",
            "company": "Demo Chiu Lee Construction Limited",
            "contact_person": "Demo Stephen",
            "scope_type": "IAQ",
            "site_premises": "Demo Tung Wah College campus",
            "status": "COMPLETED",
            "year": 2026,
            "source_team": "EHS",
        },
    ]

    for d in demos:
        cur.execute(
            """
            INSERT INTO project(
              project_key, quotation_no, tla_report_no, sgs_report_no, company,
              contact_person, scope_type, site_premises, status, year, source_team,
              record_status, remark, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,'ACTIVE',?,?)
            ON CONFLICT(project_key) DO UPDATE SET
              company=excluded.company,
              contact_person=excluded.contact_person,
              scope_type=excluded.scope_type,
              site_premises=excluded.site_premises,
              status=excluded.status,
              year=excluded.year,
              source_team=excluded.source_team,
              updated_at=excluded.updated_at
            """,
            (
                d["project_key"],
                d.get("quotation_no"),
                d.get("tla_report_no"),
                d.get("sgs_report_no"),
                d["company"],
                d["contact_person"],
                d["scope_type"],
                d["site_premises"],
                d["status"],
                d["year"],
                d["source_team"],
                "demo seed for IAQ UI smoke test",
                now,
            ),
        )

    # CRUD smoke: update then search
    cur.execute(
        "UPDATE project SET remark=? WHERE project_key=?",
        ("demo remark updated", "DEMO-RK2600004"),
    )
    found = cur.execute(
        "SELECT project_key FROM project WHERE company LIKE ? AND record_status='ACTIVE'",
        ("%Demo Road%",),
    ).fetchall()
    assert any(r["project_key"] == "DEMO-RK2600004" for r in found), found

    samples = []
    if RAW_ROOT.exists():
        for p in sorted(RAW_ROOT.rglob("*")):
            if not p.is_file():
                continue
            if p.suffix.lower() not in {".csv", ".txt", ".xls", ".tsv"}:
                continue
            short, logging = parse_name(p.name)
            if not short or not logging:
                continue
            samples.append((p, short, logging, param_from_path(p)))
            if len(samples) >= 6:
                break

    for p, short, logging, parameter in samples:
        equipment_no = f"EM-EQ-{short}"
        row = cur.execute(
            "SELECT equipment_no FROM equipment WHERE equipment_no=?",
            (equipment_no,),
        ).fetchone()
        if not row:
            # try padded variants already in DB
            row = cur.execute(
                "SELECT equipment_no FROM equipment WHERE equipment_no LIKE ?",
                (f"%-{short}",),
            ).fetchone()
            equipment_no = row["equipment_no"] if row else None
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        cur.execute(
            """
            INSERT INTO raw_file(
              file_name, original_path, equipment_short_id, equipment_no,
              logging_date, parameter, format_family, file_size, file_sha256,
              import_status, parse_notes, imported_by, imported_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,'REGISTERED',?,?,?,?)
            ON CONFLICT(file_name, logging_date, equipment_short_id) DO UPDATE SET
              original_path=excluded.original_path,
              equipment_no=excluded.equipment_no,
              parameter=excluded.parameter,
              file_size=excluded.file_size,
              file_sha256=excluded.file_sha256,
              updated_at=excluded.updated_at
            """,
            (
                p.name,
                str(p),
                short,
                equipment_no,
                logging,
                parameter,
                None,
                p.stat().st_size,
                sha,
                "seeded from processing/RAW sample",
                "seed_demo_and_smoke",
                now,
                now,
            ),
        )

    # delete smoke on a disposable project
    cur.execute(
        """
        INSERT INTO project(project_key, company, status, year, source_team, record_status, updated_at)
        VALUES ('DEMO-DELETE-ME','Temp','PLANNED',2026,'OTHER','ACTIVE',?)
        ON CONFLICT(project_key) DO NOTHING
        """,
        (now,),
    )
    cur.execute("DELETE FROM project WHERE project_key='DEMO-DELETE-ME'")
    gone = cur.execute(
        "SELECT COUNT(*) AS c FROM project WHERE project_key='DEMO-DELETE-ME'"
    ).fetchone()["c"]
    assert gone == 0

    con.commit()
    print("projects", cur.execute("SELECT COUNT(*) FROM project").fetchone()[0])
    print("raw_file", cur.execute("SELECT COUNT(*) FROM raw_file").fetchone()[0])
    print("sample projects:")
    for r in cur.execute(
        "SELECT project_key, company, status, source_team FROM project WHERE project_key LIKE 'DEMO-%' ORDER BY 1"
    ):
        print(" ", dict(r))
    print("sample raw:")
    for r in cur.execute(
        "SELECT raw_file_id, file_name, equipment_short_id, logging_date, parameter FROM raw_file ORDER BY raw_file_id LIMIT 8"
    ):
        print(" ", dict(r))
    con.close()
    print("smoke OK")


if __name__ == "__main__":
    main()
