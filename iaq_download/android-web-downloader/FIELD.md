# FIELD.md (HP iaq_download)

> **7545 path:** content below is from `FIELD-TEST-7545.md` (PR #13).
> **AM520 path:** full AM520 `FIELD.md` was never published (branch `cursor/android-am520-webusb-m1` missing). See `../SOURCE.md`.

---
# TSI 7545 phone field test steps

**Goal:** Enumerate `0894:0008` → identify → catalog occupied logs → download → per-`log_index` CSV.  
**Reference capture counts:** Test 001=508, Test 002=22, Test 003=76 (same unit as pcap).

## Gear

1. Android phone with **USB OTG / USB host**.
2. **OTG data** cable / adapter (not charge-only).
3. Chrome or Edge (Chromium) — latest stable.
4. PWA / page hosted on **HTTPS** Secure Context (Tailscale HTTPS or TLS reverse proxy). Do **not** use plain `http://192.168.x.x`.
5. TSI 7545 powered; optional Windows TrakPro on PC for row-count cross-check.

## Steps

1. Open IAQ Downloader on the phone (HTTPS).
2. Select instrument **TSI 7545**.
3. Tap **連接 7545** → accept system USB permission for TSI device.
4. Confirm UI shows model `7545`, serial (e.g. `T75452405006`), firmware, transport `webusb` (or `native` if plugin injected).
5. Tap **掃描 0–99**. Expect 3 occupied names (or whatever is on the unit); empty slots must not be selectable.
6. Leave occupied logs checked (or subset) → **下載勾選**.
7. Keep screen awake (app requests Wake Lock). Watch progress messages.
8. Tap **分享／存檔** — one CSV per log. Filenames like `7545_{serial}_log00_Test_001_{stamp}.csv`.
9. Open CSV: columns include `device_model,serial,log_index,started_at` plus partial channel fields and `body_hex512`.
10. Compare row counts to TrakPro export for the same logs.

## Pass / fail signals

| Check | Pass |
| --- | --- |
| Enumerate | Chrome shows TSI / `0894:0008` in picker |
| Identify | model + serial match instrument label |
| Empty slot | occupancy `0xffffffff` → not downloaded |
| Multi-log | ≥2 logs in one session without re-plug |
| CSV split | separate files (or clearly split by `log_index`) — never one merged series |
| WebUSB fail | Clear error; no silent hang — native stub message if applicable |

## If WebUSB claim / transfer fails

1. Note OEM / Android version / Chrome version in field notes.
2. App already falls through to `window.__IAQ_NATIVE_USB__` — not bound in PWA → expect explicit `NativeUsbUnavailableError` / claim error text.
3. Next path: Capacitor + Android `UsbManager` plugin per `src/tsi7545/native-bridge.ts` contract (do not block AM520 PWA).

## Risks vs AM520 (same session)

| Risk | 7545 | AM520 |
| --- | --- | --- |
| USB class | Vendor `0xff` bulk — OEM WebUSB flaky | FTDI serial — more common path |
| Framing | Binary reassembly across 64 B URBs + ACK skip | ASCII CRLF + strip 2-byte FTDI status |
| Record count | Header+16 ≠ N; probe or TrakPro-known N | `QX{ll}13` sample count |
| Channel map | **Partial** (CO₂/T/RH heuristic) | Scalar sample lines |
| Production shell | Likely needs Capacitor sooner | Pure WebUSB may suffice longer |

