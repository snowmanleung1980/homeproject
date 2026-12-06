# Merge with AM520 WebUSB spike

**7545 branch:** `cursor/android-7545-webusb-m1-ec45`  
**7545 path:** `iaq-report/android-web-downloader/src/tsi7545/`  
**AM520 worker:** parallel cloud agent (owns FTDI / app-shell primary)

## Why this layout

AM520 and 7545 spiked in parallel. This branch created the shared app folder
`iaq-report/android-web-downloader/` with:

| Path | Owner |
| --- | --- |
| `src/tsi7545/*` | this branch (complete protocol + UI hook) |
| `src/shared/csv-provenance.ts` | shared filename / provenance columns |
| `src/am520/*` | **merged** from store export `internal/am520-webusb-export/` (HP) |
| `src/main.ts` | instrument picker (AM520 \| 7545) |

## Merge steps (recommended)

1. Land AM520 spike branch first **or** rebase this branch onto it.
2. Keep **all** of `src/tsi7545/` from this branch.
3. Replace `src/am520/stub.ts` + README with real `ftdi/framing/commands/catalog/download/csv`.
4. Reconcile `src/main.ts` / `index.html` / `package.json`:
   - Prefer one Vite app shell.
   - Keep instrument picker buttons.
   - Wire AM520 connect to real module; leave 7545 `connect7545()` as-is.
5. Prefer **one** `src/shared/csv-provenance.ts` — if AM520 duplicated helpers, delete duplicate and import shared.
6. Run `npm test` && `npm run build` in `iaq-report/android-web-downloader/`.

### If both branches created `android-web-downloader/`

```bash
git fetch origin
git checkout cursor/android-7545-webusb-m1-ec45
git rebase origin/<am520-branch>
# resolve: take AM520 for src/am520/*, take ours for src/tsi7545/*, merge main.ts carefully
```

Alternate: worktree checkout of AM520 branch and copy `src/tsi7545/` + shared CSV + picker UI into it.

## Do not

- Push IAQ protocol docs to public GitHub (Project store / home Gitea only).
- Merge multi-log CSV into one time series.
- Assume WebUSB claim works on every Android OEM for vendor bulk — native stub remains.
