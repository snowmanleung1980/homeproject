# Source / merge status

## App layout (HP)

`C:\Users\Snowman\Documents\Project\iaq_download\android-web-downloader\`

| Area | Status |
| --- | --- |
| `src/tsi7545/` | From PR #13 `cursor/android-7545-webusb-m1-ec45` @ `a43141f` |
| `src/am520/` | **Merged** from Agent Store export `internal/am520-webusb-export/` (full modules) |
| `FIELD.md` | Combined AM520 + 7545 field runbook |
| `src/main.ts` | Instrument picker wired for both AM520 (FTDI) and 7545 |

## AM520 export provenance

| Item | Value |
| --- | --- |
| Store path | `/cursor/stores/bc-86ed7bf9-2ca9-4b4c-b110-ded14f789b15/internal/am520-webusb-export/` |
| Files | `am520/{ftdi,framing,commands,catalog,download,csv,types,index}.ts` + `FIELD.md` |
| Local merge | Replaced stub; kept `src/tsi7545/` |

## Docs (local only)

Copied under `iaq_download/docs/` from Agent Store; gitignored from public PR.

## Machine note

Acer `C:\Users\snowm\Project` is **not** this HP. Use Documents\Project path above.
