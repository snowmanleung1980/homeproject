/**
 * Shared CSV provenance helpers (AM520 + TSI 7545).
 * Aligns with android-web-downloader-plan.md C5:
 * device_model, serial, log_index, started_at (+ sample columns).
 */

export interface ProvenanceFields {
  device_model: string;
  serial: string;
  log_index: number | string;
  started_at: string;
}

export function provenanceHeader(): string[] {
  return ["device_model", "serial", "log_index", "started_at"];
}

export function provenanceRow(p: ProvenanceFields): string[] {
  return [
    csvEscape(String(p.device_model)),
    csvEscape(String(p.serial)),
    String(p.log_index),
    csvEscape(String(p.started_at)),
  ];
}

export function csvEscape(value: string): string {
  if (/[",\n\r]/.test(value)) {
    return `"${value.replace(/"/g, '""')}"`;
  }
  return value;
}

export function joinCsvLine(cells: string[]): string {
  return cells.join(",");
}

/** Zero-pad log index for filenames: AM520 uses 01-based; 7545 uses 0-based → still pad width 2+. */
export function formatLogIndexForFilename(logIndex: number, width = 2): string {
  return String(logIndex).padStart(width, "0");
}

/**
 * Idempotent single-log filename.
 * AM520: `AM520_{serial}_log{ll}_{YYYYMMDD-HHMM}.csv`
 * 7545:  `7545_{serial}_log{ll}_{slug}_{YYYYMMDD-HHMM}.csv`
 */
export function buildLogCsvFilename(opts: {
  deviceModel: string;
  serial: string;
  logIndex?: number;
  /** Optional log name slug (7545). */
  logName?: string;
  /** Instrument-side start time when known; else batch clock. */
  startedAt?: Date;
  batchAt?: Date;
}): string {
  const model = sanitizeFilename(opts.deviceModel || "DEVICE");
  const serial = sanitizeFilename(opts.serial || "unknown");
  const when = opts.startedAt ?? opts.batchAt ?? new Date();
  const stamp = formatStamp(when);

  if (opts.logIndex === undefined) {
    return `${model}_${serial}_multi_${stamp}.csv`;
  }

  const ll = formatLogIndexForFilename(opts.logIndex);
  const namePart = opts.logName
    ? `_${sanitizeFilename(opts.logName)}`
    : "";
  return `${model}_${serial}_log${ll}${namePart}_${stamp}.csv`;
}

function formatStamp(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${y}${m}${day}-${hh}${mm}`;
}

function sanitizeFilename(s: string): string {
  return s.replace(/[^\w.\-]+/g, "_").replace(/^_+|_+$/g, "") || "x";
}
