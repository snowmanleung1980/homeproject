# IAQ report

所有室內空氣質素（IAQ）報告相關檔案都放在這個資料夾。

## 資料夾

- `equipment/` — 儀器登記。打開 `ENV Equipment List.xlsm`（同一層要有 `sqlite3.dll` 同 `ENV_Equipment.db`）。
- `processing/` — 日常處理：現場表格、`Raw_seperate_V1.2.xlsm`、正式版 perSet、同 `RAW` sample。
- `export-perset/` — 新 perSet 功能嘅開發區。而家 `ExportInstrumentRaw` 喺呢度試。同事試完、確認無問題，先複製去 `processing` 嘅正式版。
- `docs/` — fill-missing 交接說明。

舊路徑 `excel_db`、`raw data processing`、`export perset` 仍然可以用，會自動指向新位置。

## 注意

- 唔好將呢啲工作檔推去公開 GitHub；版本存放喺實驗室網絡嘅 Gitea。
- 改 macro 要先喺副本測試，唔好一開始就改正式 workbook。
- `processing\RAW` 係唯一一份 sample；export 出嚟嘅檔請另選資料夾，唔好蓋過 sample。