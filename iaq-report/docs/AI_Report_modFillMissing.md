# AI 作業報告:modFillMissing 開發紀錄

## 1. 需求演進
1. 補 RAW 工作表 I 欄(O3)與 AA~AD(NO2)的缺漏資料。
2. 序列範圍由 AH:AO 的 A/B/C/D 標籤決定:從第一個 A 到最後的 D 或 C。
3. O3 用 AH/AJ/AL/AN 標籤欄;NO2 只用自己採樣點的標籤欄。
4. 缺口內插、頭尾用平均值 × 隨機(1 ± 20%),取 3 位小數。
5. AE 欄標記補過的欄位,並提供 Undo 與清標記巨集。
6. 用 AH4/AJ4/AL4/AN4 控制採樣點是否處理(空白或 0 就跳過)。
7. 邏輯擴充到 C、D、E、F、G、H、J,各欄小數位不同。
8. 確認:整欄在序列內沒有資料時,什麼都不做。

## 2. 設計決定
| 項目 | 做法 | 原因 |
|---|---|---|
| 序列範圍 | 讀標籤欄,第一個有標籤到最後一個有標籤 | 與 Output 使用同一組標籤 |
| NO2 對應 | 第 15 列 SP → 第 4 列 SP → 旁邊標籤欄 | 每個 NO2 欄只看自己的採樣點 |
| 採樣點啟用 | `SPInUse`:第 4 列非空白且不是 0 | 依使用者指定 |
| 內插 | 用 B 欄時間,跨午夜時加一天 | 時間不是等間隔 |
| 頭尾填值 | 平均 × (1 + (Rnd×2−1)×0.2) | 與前後值一致且有自然起伏 |
| 小數位 | `DecimalsOf` / `FormatOf` 按欄位決定 | 各欄精度不同 |
| 表格保護 | 執行時關閉 `AutoExpandListRange` | 寫 AE 欄時不讓 RAW 表格擴到 AE |
| 復原 | 依 AE 標記清格子 | 不碰原始資料 |

## 3. 程式結構(`modFillMissing.bas`)
- `FillMissingData`:主流程;逐欄決定標籤欄並呼叫 `FillSeries`,最後寫 AE 標記並顯示摘要。
- `UndoFilledData` / `ClearFilledMarks`:復原與清標記。
- `BuildTimeLine`:建立時間軸,處理跨午夜。
- `FillSeries`:找序列起訖、算平均、內插與頭尾補值。
- `IsNO2Col`、`DecimalsOf`、`FormatOf`:欄位類別與小數位。
- `SPInUse`、`ActiveLabelCols`、`NO2WindowCol`:採樣點啟用與標籤欄對應。
- `LabelOf`、`IsNumberCell`:輔助函式。

## 4. 驗證方式
- 複製 xlsm 到 `%TEMP%\fmtest\t.xlsm`,用 Excel COM 開啟(`AutomationSecurity=1`)。
- 匯入 `test.bas`,內容是正式檔把 `MsgBox` 換成 `Debug.Print`。
- 用 `$xl.Run($module.Name + '.FillMissingData')` 執行,外面包 `Start-Job` 和逾時,結束時清掉殘留的 Excel(保留使用者自己的 PID 18112)。
- 正式 `.bas` 以 Windows-1252、CRLF 寫入。

## 5. 驗證結果
| 情境 | 結果 |
|---|---|
| 第 4 列為 SP01/SP03/SP02/SP04 | AA、AB 各補約 54 格,AC 補 75 格,都在第 19~115 列 |
| AJ4 = 0 | AB 不補,AA、AC 照補 |
| 清空 C~J 開頭與中間格後補值 | 各欄小數位與格式正確;AE 標記為 `C, D, E, F, G, H, I, J` |
| 補值後執行 Undo | AE 標記清空 |
| 補值範圍 | 在平均值 ±20% 內 |

## 6. 過程中的問題與處理
- 編輯工具單次 `new_text` 超過約 6000 字元會被拒絕。大檔案分段寫入。
- 呼叫巨集時單用巨集名稱會失敗,要加模組名稱。
- 匯入新模組前沒移除舊模組,會變成 `modFillMissing1`。
- 一次 PowerShell `.Replace` 修補的輸出是空的,無法確認是否生效。我重新讀檔後用編輯器逐段重做。
- 早期 Undo 測試沒有看到輸出,後來補測後確認正常。
- 測試複本上我曾手動填 AA18、AB18 的儀器 ID,正式檔沒有,所以結果不能直接當成正式檔的結果。

## 7. 未解事項
1. AD 欄(SP04)在 AN 標籤欄沒有任何 A~D 標籤,所以不補。
2. 序列開頭的暖機期要不要維持空白,使用者尚未回覆。
3. G 欄取 1 位小數時,值只剩 0 或 0.1。
4. 只有在檔案複本上驗證過;尚未在正式檔實際執行。

## 8. 給下一位接手的 AI
- 先讀 `modFillMissing.bas`,不要重寫。
- 改動後用上面的 COM 流程在複本驗證,不要直接動正式檔。
- 使用者用繁體中文,回覆要簡短而準確。
- 位置:`C:\Users\Snowman\Documents\Project\raw data processing\`。
