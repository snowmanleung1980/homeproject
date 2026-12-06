# FIELD.md — IAQ Android Web Downloader (HP)

Combined field runbook for **AM520** + **TSI 7545**.  
App root: `C:\Users\Snowman\Documents\Project\iaq_download\android-web-downloader`

```powershell
cd C:\Users\Snowman\Documents\Project\iaq_download\android-web-downloader
npm i
npm test
npm run build
npm run preview -- --host
```

Serve over **HTTPS** (Tailscale Serve / Caddy). Do **not** use plain `http://192.168.x.x`.

---

# AM520 — HTTPS / OTG（C1）

WebUSB（`navigator.usb`）與 PWA Service Worker **都需要 Secure Context**。

## 建議路徑

### A. Tailscale HTTPS（最快）

1. 筆電跑 `npm run build && npm run preview`（預設 `4173`）。
2. 同一台機開 Tailscale Serve：
   ```bash
   tailscale serve --bg 4173
   ```
3. 手機加入同一 Tailnet，用 Serve 的 `https://…` 開 Chrome。
4. 可「加到主畫面」做 PWA。

### B. Caddy 反代 + 私有網域（DNS-01）

```caddyfile
am520.example.internal {
  reverse_proxy 127.0.0.1:4173
}
```

## OTG 檢查清單（AM520）

- [ ] 手機支援 USB OTG / USB host
- [ ] 使用 **OTG / data** 線（排除 charge-only）
- [ ] 轉接頭能供電並枚舉
- [ ] Chrome 權限對話可見 **FTDI 0403:6001**
- [ ] 本頁以 **HTTPS** 載入
- [ ] 連接後顯示 model + serial（`RDSN`）
- [ ] 目錄掃描出 log；空槽 `QX13=0` 不下載
- [ ] 單 log CSV：`AM520_{serial}_log{ll}_{YYYYMMDD-HHMM}.csv`
- [ ] 下載中 Wake Lock
- [ ] 分享／存檔可送出 CSV

## 本機開發（非現場）

```bash
cd iaq_download/android-web-downloader
npm install
npm run dev -- --host
```

---

# TSI 7545 phone field test

**Goal:** Enumerate `0894:0008` → identify → catalog occupied logs → download → per-`log_index` CSV.  
**Reference capture counts:** Test 001=508, Test 002=22, Test 003=76.

## Gear

1. Android phone with USB OTG / USB host.
2. OTG **data** cable (not charge-only).
3. Chrome/Edge Chromium + **HTTPS** Secure Context.
4. TSI 7545 powered; optional TrakPro for row-count check.

## Steps

1. Open IAQ Downloader (HTTPS).
2. Select **TSI 7545**.
3. Tap **連接 7545** → accept USB permission.
4. Confirm model `7545`, serial, firmware, transport `webusb` (or `native`).
5. Tap **掃描 0–99**. Empty slots not selectable.
6. **下載勾選** → keep Wake Lock → **分享／存檔**.
7. Filenames like `7545_{serial}_log00_Test_001_{stamp}.csv`.
8. Compare row counts to TrakPro.

## Pass / fail

| Check | Pass |
| --- | --- |
| Enumerate | TSI / `0894:0008` in picker |
| Identify | model + serial match label |
| Empty slot | occupancy `0xffffffff` → not downloaded |
| Multi-log | ≥2 logs without re-plug |
| CSV split | separate files by `log_index` |
| WebUSB fail | Clear error; native stub message if applicable |

## If WebUSB claim fails (7545)

Note OEM / Android / Chrome. App falls through to `window.__IAQ_NATIVE_USB__` — unbound in PWA → explicit error. Next: Capacitor + `UsbManager` per `src/tsi7545/native-bridge.ts`.

## Risks vs AM520

| Risk | 7545 | AM520 |
| --- | --- | --- |
| USB class | Vendor bulk — OEM flaky | FTDI serial — common path |
| Framing | Binary 64 B URBs + ACK | ASCII CRLF + FTDI status strip |
| Record count | Header+16 ≠ N | `QX{ll}13` |
| Channel map | Partial | Scalar sample lines |
