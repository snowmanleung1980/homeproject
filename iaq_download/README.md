# iaq_download (HP)

Local project folder for tomorrow’s Android WebUSB instrument download test.

**Machine path:** `C:\Users\Snowman\Documents\Project\iaq_download`  
**Not Acer:** `C:\Users\snowm\Project` is absent on this HP; Acer path was not used.

## Layout

```
iaq_download/
  android-web-downloader/   # app (npm + field runbooks)
  docs/                     # plan + pcap notes (from Agent Store)
  README.md                 # this file
  SOURCE.md                 # provenance / merge gaps
```

## Tomorrow test (quick)

```powershell
cd C:\Users\Snowman\Documents\Project\iaq_download\android-web-downloader
npm i
npm test
npm run build
npm run preview -- --host
```

Field steps:

- **7545:** `android-web-downloader\FIELD-TEST-7545.md` (also mirrored as `FIELD.md`)
- **AM520:** full `FIELD.md` / modules **not on any remote** — see `SOURCE.md` merge gaps

Serve over **HTTPS** (Tailscale Serve / Caddy) for phone Chrome + WebUSB.
