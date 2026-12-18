import type { CsvExportMeta, SampleRow } from "./types";
import { padLogIndex } from "./framing";

const CSV_HEADER = [
  "device_model",
  "serial",
  "log_index",
  "started_at",
  "sample_index",
  "value",
  "flag",
] as const;

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

/** Format Date → YYYYMMDD-HHMM (local components of the given Date). */
export function formatStamp(d: Date): string {
  return (
    `${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}` +
    `-${pad2(d.getHours())}${pad2(d.getMinutes())}`
  );
}

/**
 * Parse startedAt (`YYYY-MM-DDTHH:MM:SS`) into filename stamp YYYYMMDD-HHMM.
 * Returns null if unparseable.
 */
export function startedAtToStamp(startedAt: string | null | undefined): string | null {
  if (!startedAt) return null;
  const m = startedAt.match(
    /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::\d{2})?/,
  );
  if (!m) return null;
  return `${m[1]}${m[2]}${m[3]}-${m[4]}${m[5]}`;
}

/**
 * C5 filename API: `logIndex?: number`
 * - with logIndex → `AM520_{serial}_log{ll}_{YYYYMMDD-HHMM}.csv` (instrument start time)
 * - omit logIndex → `AM520_{serial}_multi_{YYYYMMDD-HHMM}.csv` (batch phone clock)
 */
export function buildCsvFilename(meta: CsvExportMeta): string {
  const serial = (meta.serial || "UNKNOWN").replace(/[^\w.-]+/g, "_");
  if (meta.logIndex != null) {
    const ll = padLogIndex(meta.logIndex);
    const stamp = startedAtToStamp(meta.startedAt) ?? "unknown-time";
    return `AM520_${serial}_log${ll}_${stamp}.csv`;
  }
  const batch = meta.batchDownloadedAt ?? new Date();
  return `AM520_${serial}_multi_${formatStamp(batch)}.csv`;
}

function csvEscape(value: string | number): string {
  const s = String(value);
  if (/[",\n\r]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

/**
 * One log → CSV text with provenance columns (C5).
 * logIndex in meta is optional for filename; rows still need a concrete log_index column —
 * pass `rowLogIndex` when exporting a single log (defaults to meta.logIndex ?? 0).
 */
export function samplesToCsv(
  samples: SampleRow[],
  meta: CsvExportMeta,
  rowLogIndex?: number,
): string {
  const li = rowLogIndex ?? meta.logIndex ?? 0;
  const started = meta.startedAt ?? "";
  const lines: string[] = [CSV_HEADER.join(",")];
  for (let i = 0; i < samples.length; i++) {
    const row = samples[i]!;
    lines.push(
      [
        csvEscape(meta.deviceModel),
        csvEscape(meta.serial),
        csvEscape(li),
        csvEscape(started),
        csvEscape(i),
        csvEscape(row.value),
        csvEscape(row.flag),
      ].join(","),
    );
  }
  return `${lines.join("\r\n")}\r\n`;
}

export function buildCsvBlob(
  samples: SampleRow[],
  meta: CsvExportMeta,
  rowLogIndex?: number,
): { filename: string; blob: Blob; text: string } {
  const text = samplesToCsv(samples, meta, rowLogIndex);
  const filename = buildCsvFilename(meta);
  const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
  return { filename, blob, text };
}
