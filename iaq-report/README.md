# IAQ report

所有室內空氣質素（IAQ）報告相關檔案都放在這個資料夾。

## 資料夾

- `equipment/` — 統一 **IAQ DB** 同 UI：
  - **`IAQ system.xlsm`** — Snowman 主 UI（Equipment / Project / RAW：新增、修改、刪除、搜尋、匯入）。同一層要有 `IAQ.db` + `sqlite3.dll`。
  - **`ENV Equipment List.xlsm`** — 同事人手 Excel 儀器表（manual track）。改完後 Sync → `IAQ.db`。
  - **`Project List.xlsm`** — 同事人手專案表（manual track）。由 `IAQ system.xlsm` 的 Project 頁，或腳本 seed → `IAQ.db`。
  - VBA 源碼：`edb.bas` / `edb_ui.bas` / `pdb.bas` / `pdb_ui.bas` / `rdb.bas` / `rdb_ui.bas`
- `processing/` — 日常處理：現場表格、`Raw_seperate_V1.2.xlsm`、正式版 perSet、同 `RAW` sample。
- `export-perset/` — 新 perSet 功能嘅開發區。而家 `ExportInstrumentRaw` 喺呢度試。同事試完、確認無問題，先複製去 `processing` 嘅正式版。
- `docs/` — fill-missing 交接說明。

舊路徑 `excel_db`、`raw data processing`、`export perset` 仍然可以用，會自動指向新位置。

## 點開邊個檔

1. 日常 UI：打開 `equipment\IAQ system.xlsm`
2. 若 sheets/macros 未建好：Alt+F8 → `UI_SetupAll`（或跑 `equipment\build_iaq_system.ps1`）

## 由人手 Excel 覆蓋／種入 DB

**儀器**
1. 同事改 `ENV Equipment List.xlsm` 嘅 `Equip_List` / `Suspended`
2. 喺該簿 Home 按 **Sync Equip_List/Suspended to IAQ DB**  
   （`IAQ system.xlsm` 入面嘅 Sync 只 sync **本簿** sheets，唔係同事人手表）

**專案**
1. 同事改 `Project List.xlsm` 年分 sheets
2. 喺 `IAQ system.xlsm` → Project home → **Seed/overlay from Project List.xlsm**  
   或跑：`python equipment\seed_projects_from_project_list.py`

政策：upsert by key；Excel 冇嘅列 **唔會** 從 DB 刪除。Sync 前會 backup `IAQ.db`。

## 注意

- 唔好將呢啲工作檔推去公開 GitHub；版本存放喺實驗室網絡嘅 Gitea。
- 改 macro 要先喺副本測試，唔好一開始就改正式 workbook。
- `processing\RAW` 係唯一一份 sample；export 出嚟嘅檔請另選資料夾，唔好蓋過 sample。
- `Project List.xlsm` 有客戶資料；預設唔 commit 去公開 remote。
