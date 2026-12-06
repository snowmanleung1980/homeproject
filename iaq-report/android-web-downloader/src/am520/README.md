# AM520 module placeholder

AM520 WebUSB / FTDI path is owned by the parallel spike worker.

**Expected layout after merge** (from `docs/android-web-downloader-plan.md` §3.4):

```
src/am520/
  ftdi.ts
  framing.ts
  commands.ts
  catalog.ts
  download.ts
  csv.ts
```

This tree currently only reserves the folder so the instrument picker can route
`AM520` here without colliding with `src/tsi7545/`.

See `/agent/repos/homeproject/iaq-report/android-web-downloader/MERGE-WITH-AM520.md`.
