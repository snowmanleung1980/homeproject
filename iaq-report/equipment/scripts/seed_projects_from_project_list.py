#!/usr/bin/env python3
"""Seed/overlay project rows from Project List.xlsm into IAQ.db.

Uses zip/XML so openpyxl is not required. Upserts by project_key.
Does not delete DB rows absent from Excel.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, date, timedelta
from pathlib import Path

EQ = Path(__file__).resolve().parent.parent
IAQ = EQ / "IAQ.db"
PROJECT_LIST = EQ / "Project List.xlsm"
NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def col_to_num(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def cell_ref(ref: str):
    m = re.match(r"([A-Z]+)(\d+)", ref)
    return int(m.group(2)), col_to_num(m.group(1))


def load_shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    out = []
    for si in root.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}si"):
        texts = [
            t.text or ""
            for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
        ]
        out.append("".join(texts))
    return out


def excel_serial_to_text(val: str) -> str:
    try:
        num = float(val)
    except ValueError:
        return val
    if num > 20000 and num < 80000:
        d = date(1899, 12, 30) + timedelta(days=int(num))
        return d.isoformat()
    return val


def sheet_grid(z, target: str, ss: list[str], max_row=5000, max_col=40):
    root = ET.fromstring(z.read(target))
    grid = defaultdict(dict)
    for c in root.findall(".//m:sheetData/m:row/m:c", NS):
        ref = c.attrib.get("r")
        if not ref:
            continue
        row, col = cell_ref(ref)
        if row > max_row or col > max_col:
            continue
        v = c.find("m:v", NS)
        if v is None or v.text is None:
            continue
        val = v.text
        if c.attrib.get("t") == "s":
            val = ss[int(val)]
        elif re.fullmatch(r"\d+(\.\d+)?", val or ""):
            # keep numeric-looking; date-ish converted later by header
            pass
        grid[row][col] = val
    return grid


def norm(h: str) -> str:
    return re.sub(r"\s+", " ", (h or "").replace("\n", " ").strip()).upper()


def find_header(grid):
    for r in range(1, 11):
        vals = [norm(str(grid[r].get(c, ""))) for c in sorted(grid.get(r, {}))]
        joined = " | ".join(vals)
        if "QUOTATION" in joined or "COMPANY" in joined:
            return r, {norm(str(v)): c for c, v in grid[r].items() if str(v).strip()}
    return 0, {}


def col_by_aliases(headers: dict, aliases: list[str]):
    for a in aliases:
        key = norm(a)
        if key in headers:
            return headers[key]
    return None


def guess_year(name: str):
    m = re.search(r"(20\d{2})", name)
    return int(m.group(1)) if m else None


def guess_team(name: str):
    u = name.upper()
    if "TLA" in u:
        return "TLA"
    if "EHS" in u:
        return "EHS"
    return "OTHER"


def is_project_sheet(name: str) -> bool:
    u = name.upper()
    return "_PROJECT_" in u or ("PROJECT" in u and re.search(r"20\d{2}", u))


def main() -> None:
    if not IAQ.exists():
        raise SystemExit(f"Missing {IAQ}")
    if not PROJECT_LIST.exists():
        raise SystemExit(f"Missing {PROJECT_LIST}")

    backup = EQ / "_archive" / "db"
    backup.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak = backup / f"IAQ_before_project_seed_{stamp}.db"
    shutil.copy2(IAQ, bak)
    print("backup", bak)

    con = sqlite3.connect(str(IAQ))
    cur = con.cursor()
    processed = skipped = 0

    with zipfile.ZipFile(PROJECT_LIST) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        sheets = []
        for s in wb.findall(".//m:sheets/m:sheet", NS):
            sheets.append(
                (
                    s.attrib["name"],
                    s.attrib[
                        "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                    ],
                )
            )
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}
        ss = load_shared_strings(z)

        for name, rid in sheets:
            if not is_project_sheet(name):
                continue
            target = rid_to_target[rid]
            if not target.startswith("xl/"):
                target = "xl/" + target
            grid = sheet_grid(z, target, ss)
            header_row, headers = find_header(grid)
            if not header_row:
                print("skip no header", name)
                continue
            print("sheet", name, "header", header_row)
            year = guess_year(name)
            team = guess_team(name)

            def get(row, aliases, as_date=False):
                c = col_by_aliases(headers, aliases)
                if c is None:
                    return None
                val = grid.get(row, {}).get(c)
                if val is None or str(val).strip() == "":
                    return None
                text = str(val).strip()
                if as_date:
                    text = excel_serial_to_text(text)
                return text

            max_r = max(grid.keys()) if grid else header_row
            for row in range(header_row + 1, max_r + 1):
                quotation = get(row, ["Quotation No.", "Quotation No"])
                tla = get(row, ["TLA Report No.", "TLA Report No"])
                dos = get(row, ["TLA DOS. No.", "TLA DOS No.", "DOS No."])
                sgs = get(row, ["SGS Report No.", "SGS Report No"])
                company = get(row, ["Company (+ Contract No if any)", "Company"])
                contact = get(row, ["Contact Person"])
                tel = get(row, ["Telephone", "Tel"])
                email = get(row, ["E-Mail", "E-mail", "Email"])
                category = get(row, ["Category"])
                scope = get(
                    row,
                    [
                        "IAQ / IAQ Cert FS/ IAQ Cert RN / Others",
                        "Scope Type",
                        "Scope",
                    ],
                )
                site = get(row, ["Site / Premises", "Site", "Premises"])
                meas = get(row, ["Measurement Date"], as_date=True)
                status = get(row, ["Status", "Change Quo Status", "約期"]) or "PLANNED"
                if tla:
                    key = tla.upper()
                elif quotation:
                    key = quotation.upper()
                elif sgs:
                    key = sgs.upper()
                else:
                    if company or site:
                        skipped += 1
                    continue

                cur.execute(
                    """
                    INSERT INTO project(
                      project_key,quotation_no,tla_report_no,tla_dos_no,sgs_report_no,
                      company,contact_person,telephone,email,category,scope_type,
                      site_premises,measurement_date,status,year,source_team,
                      record_status,source_sheet,source_row,updated_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'ACTIVE',?,?,?)
                    ON CONFLICT(project_key) DO UPDATE SET
                      quotation_no=excluded.quotation_no,
                      tla_report_no=excluded.tla_report_no,
                      tla_dos_no=excluded.tla_dos_no,
                      sgs_report_no=excluded.sgs_report_no,
                      company=excluded.company,
                      contact_person=excluded.contact_person,
                      telephone=excluded.telephone,
                      email=excluded.email,
                      category=excluded.category,
                      scope_type=excluded.scope_type,
                      site_premises=excluded.site_premises,
                      measurement_date=excluded.measurement_date,
                      status=excluded.status,
                      year=excluded.year,
                      source_team=excluded.source_team,
                      source_sheet=excluded.source_sheet,
                      source_row=excluded.source_row,
                      updated_at=excluded.updated_at
                    """,
                    (
                        key,
                        quotation,
                        tla,
                        dos,
                        sgs,
                        company,
                        contact,
                        tel,
                        email,
                        category,
                        scope,
                        site,
                        meas,
                        status,
                        year,
                        team,
                        name,
                        row,
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )
                processed += 1

    con.commit()
    total = cur.execute("SELECT COUNT(*) FROM project").fetchone()[0]
    print(f"upserted={processed} skipped={skipped} project_total={total}")
    con.close()


if __name__ == "__main__":
    main()
