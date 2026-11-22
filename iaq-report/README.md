# IAQ report

所有室內空氣質素（IAQ）報告相關檔案都放在這個資料夾。

## 資料夾

- `equipment/` — 統一 **IAQ DB**（`IAQ.db`）同三路 UI：
  - Equipment：`ENV Equipment List.xlsm` + `edb.bas` / `edb_ui.bas`
  - Project List：`pdb.bas` / `pdb_ui.bas`（sheets：`Project_Home` / `Project_Editor` / `Project_Search`）
  - RAW data management：`rdb.bas` / `rdb_ui.bas`（sheets：`RAW_Home` / `RAW_Editor` / `RAW_Search`；先做檔案 registry）
  - 同一層要有 `sqlite3.dll`。舊 `ENV_Equipment.db` 保留作 rollback；正式讀寫改用 `IAQ.db`。
  - `Project List.xlsm` 仍係原來嘅年分 source 簿（未改）；DB UI 住喺 equipment 簿。
- `processing/` — 日常處理：現場表格、`Raw_seperate_V1.2.xlsm`、正式版 perSet、同 `RAW` sample。
- `export-perset/` — 新 perSet 功能嘅開發區。而家 `ExportInstrumentRaw` 喺呢度試。同事試完、確認無問題，先複製去 `processing` 嘅正式版。
- `docs/` — fill-missing 交接說明。

舊路徑 `excel_db`、`raw data processing`、`export perset` 仍然可以用，會自動指向新位置。

## IAQ DB 啟用（本機）

1. （可選）`python equipment\migrate_to_iaq_db.py` — backup 後確保 `IAQ.db` schema。
2. 用 Excel 打開 `equipment\ENV Equipment List.xlsm`。
3. 若 VBA 未更新：Alt+F11 匯入/取代 `edb.bas`、`edb_ui.bas`、`pdb.bas`、`pdb_ui.bas`、`rdb.bas`、`rdb_ui.bas`，然後跑 `UI_SetupAll`。
4. 或跑 `equipment\import_iaq_modules.ps1`（需要 Trust access to VBA project object model）。
5. Home 有 Equipment / Project List / RAW 入口。

## 注意

- 唔好將呢啲工作檔推去公開 GitHub；版本存放喺實驗室網絡嘅 Gitea。
- 改 macro 要先喺副本測試，唔好一開始就改正式 workbook。
- `processing\RAW` 係唯一一份 sample；export 出嚟嘅檔請另選資料夾，唔好蓋過 sample。
- `Project List.xlsm` 有客戶資料；預設唔 commit 去公開 remote。