# Android Web Downloader (AM520 + TSI 7545)

Phone OTG download head (PWA / future Capacitor). Protocol knowledge from Project
pcap docs — not reinvented here.

## Instruments

| | AM520 | TSI 7545 |
| --- | --- | --- |
| USB | FTDI `0403:6001` | Vendor Bulk `0894:0008` |
| Code | `src/am520/` (merge pending) | `src/tsi7545/` |
| Transport | WebUSB + FTDI | WebUSB first; native stub if claim fails |

## Dev

```bash
cd iaq-report/android-web-downloader
npm install
npm test
npm run dev
```

Serve over **HTTPS** on the phone (Secure Context required for WebUSB).

## Field test (7545) — tomorrow

See `FIELD-TEST-7545.md`.

## Merge

See `MERGE-WITH-AM520.md`.
