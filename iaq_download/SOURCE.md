# Source / merge gaps

## Used source (fullest available)

| Item | Value |
| --- | --- |
| Repo | `snowmanleung1980/homeproject` |
| Branch | `cursor/android-7545-webusb-m1-ec45` |
| PR | [#13](https://github.com/snowmanleung1980/homeproject/pull/13) |
| Commit | `a43141f0dd084416e6f4be1c9374bf6e1839f31e` |
| App path in branch | `iaq-report/android-web-downloader/` |
| Landed here as | `iaq_download/android-web-downloader/` |

Tree includes **full `src/tsi7545/`** plus **AM520 stub only** (`src/am520/stub.ts`, picker shell, `MERGE-WITH-AM520.md`).

## AM520 branch (missing)

| Item | Value |
| --- | --- |
| Requested | `cursor/android-am520-webusb-m1` |
| GitHub | **404** — branch never published |
| Commit `3a79d4c` | **not found** on GitHub |
| Gitea `snowman/Project` | no android/am520/webusb heads |
| Agent note | `docs/notes/am520-webusb-m1-m2-handoff.md` — local-only on worker `bc-325960ca`; not pushed (IAQ → Acer/Gitea policy) |

### Merge gaps (AM520 full modules not present)

Expected from handoff but **absent** here:

- `src/am520/ftdi.ts`, `framing.ts`, `commands.ts`, `catalog.ts`, `download.ts`, `csv.ts`
- App-root `FIELD.md` (AM520 OTG / HTTPS runbook)
- AM520 vitest suite (handoff claimed `npm test` → 26 passed)

Present instead: stub + `MERGE-WITH-AM520.md` coordination notes from the 7545 PR.

## Docs copied (Agent Store → `iaq_download/docs/`)

From Project store `bc-86ed7bf9-2ca9-4b4c-b110-ded14f789b15` (read-only):

- `docs/android-web-downloader-plan.md`
- `docs/am520-pcap-analysis.md`
- `docs/tsi7545-pcap-analysis.md`
- `docs/project-context.md`
- `docs/plans/dual-download-heads.plan.md`
- `docs/notes/am520-webusb-m1-m2-handoff.md`
- `docs/notes/tsi7545-android-spike-result.md`
- `docs/notes/android-am520-7545-download.md`

## Unrelated Project folders

Left untouched (`iaq-report`, `MB_form_web`, `mydownloder`, etc.).
