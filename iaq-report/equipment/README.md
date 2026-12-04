# IAQ equipment folder

Single hub for the lab equipment / project / RAW registry.

## Root (keep clear)

| File | Role |
| --- | --- |
| `IAQ system.xlsm` | Snowman UI hub (open this) |
| `IAQ.db` | SQLite source of truth |
| `sqlite3.dll` / `sqlite3.def` | x64 SQLite beside the workbook |
| `ENV Equipment List.xlsm` | Colleague manual equipment list |
| `Project List.xlsm` | Colleague manual project list |
| `README.md` | This file |

## Subfolders

| Folder | Contents |
| --- | --- |
| `scripts\` | Build, migrate, seed helpers |
| `vba\` | VBA source modules (`.bas`) imported by the build script |
| `_archive\` | Dated backups, old workbooks, legacy `ENV_Equipment.db` |
| `_archive\db\` | Runtime DB snapshots taken before seed/sync |

## Rebuild UI workbook

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build_iaq_system.ps1
```

Requires Excel with “Trust access to the VBA project object model”.

## Seed / migrate (optional CLI)

```powershell
python .\scripts\migrate_to_iaq_db.py
python .\scripts\seed_projects_from_project_list.py
python .\scripts\seed_demo_and_smoke.py
```

Or use **External Manual Excel Sync** buttons on the Home sheet inside `IAQ system.xlsm`.

## Sheets in `IAQ system.xlsm`

`Home` · `Equipment` · `Projects` · `RAW` · `_SYS_STATE` (VeryHidden)

UI labels are English. Do not rename the workbook to `IAQ.xlsm`.
