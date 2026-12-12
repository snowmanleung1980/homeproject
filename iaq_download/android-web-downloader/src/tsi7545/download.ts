/**
 * Multi-log download: for each selected log_index, PREP + RD 0x2020 per record.
 *
 * Row count: do NOT trust header +16 (pcap: uncertain). Pull until:
 * - optional maxRecords, or
 * - RD fails / unexpected frame, or
 * - hard stall timeout between records.
 */

import { readRecord } from "./commands";
import type { BulkTransport } from "./transport";
import type { LogHeader, LogRecord, ProgressFn } from "./types";

export interface DownloadLogOptions {
  /** Soft upper bound per log (safety). Default 100_000. */
  maxRecords?: number;
  /**
   * Optional known record counts by log_index (pcap / TrakPro).
   * When set, download exactly N records (0..N-1) instead of probing until error.
   */
  expectedCounts?: Record<number, number>;
  /** Abort if no successful record for this many ms. Default 5000. */
  stallTimeoutMs?: number;
  onProgress?: ProgressFn;
  signal?: AbortSignal;
}

export interface DownloadedLog {
  header: LogHeader;
  records: LogRecord[];
  partial: boolean;
  stopReason: "end" | "max" | "error" | "abort" | "stall";
  errorMessage?: string;
}

export async function downloadLog(
  transport: BulkTransport,
  header: LogHeader,
  options: DownloadLogOptions = {},
): Promise<DownloadedLog> {
  if (!header.occupied) {
    return {
      header,
      records: [],
      partial: false,
      stopReason: "end",
      errorMessage: "empty slot — skipped",
    };
  }

  const expected = options.expectedCounts?.[header.logIndex];
  const maxRecords =
    expected !== undefined ? expected : (options.maxRecords ?? 100_000);
  const knownCount = expected !== undefined;
  const stallTimeoutMs = options.stallTimeoutMs ?? 5_000;
  const records: LogRecord[] = [];
  let stopReason: DownloadedLog["stopReason"] = "end";
  let errorMessage: string | undefined;
  let partial = false;

  for (let recordIndex = 0; recordIndex < maxRecords; recordIndex++) {
    if (options.signal?.aborted) {
      stopReason = "abort";
      partial = records.length > 0;
      break;
    }

    options.onProgress?.({
      logIndex: header.logIndex,
      logName: header.name,
      recordIndex,
      recordCountSoFar: records.length,
      phase: "download",
      message: `下載 ${header.name} record ${recordIndex}`,
    });

    try {
      const record = await withStall(
        readRecord(transport, header.logIndex, recordIndex),
        stallTimeoutMs,
      );
      // Heuristic end (probe mode only): zeroed body after at least one real record
      if (!knownCount && records.length > 0 && isLikelyTerminalBody(record.body)) {
        stopReason = "end";
        break;
      }
      records.push(record);
    } catch (err) {
      if (records.length === 0) {
        stopReason = "error";
        errorMessage = String(err);
        partial = false;
      } else if (knownCount) {
        stopReason = err instanceof StallError ? "stall" : "error";
        errorMessage = String(err);
        partial = true;
      } else {
        // First failure after some records → treat as end-of-log (host in pcap
        // knew N; we discover N by exhausting).
        stopReason = err instanceof StallError ? "stall" : "end";
        errorMessage = String(err);
        partial = stopReason === "stall";
      }
      break;
    }
  }

  if (!knownCount && records.length >= maxRecords) {
    stopReason = "max";
    partial = true;
  } else if (knownCount && records.length === maxRecords) {
    stopReason = "end";
    partial = false;
  }

  options.onProgress?.({
    logIndex: header.logIndex,
    logName: header.name,
    recordIndex: Math.max(0, records.length - 1),
    recordCountSoFar: records.length,
    phase: stopReason === "error" ? "error" : "download",
    message: `完成 ${header.name}: ${records.length} records (${stopReason})`,
  });

  return { header, records, partial, stopReason, errorMessage };
}

export async function downloadLogs(
  transport: BulkTransport,
  headers: LogHeader[],
  options: DownloadLogOptions = {},
): Promise<DownloadedLog[]> {
  const out: DownloadedLog[] = [];
  for (const header of headers) {
    if (options.signal?.aborted) break;
    if (!header.occupied) continue;
    out.push(await downloadLog(transport, header, options));
  }
  options.onProgress?.({
    logIndex: -1,
    logName: "",
    recordIndex: 0,
    recordCountSoFar: out.reduce((n, d) => n + d.records.length, 0),
    phase: "done",
    message: `全部完成：${out.length} logs`,
  });
  return out;
}

class StallError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "StallError";
  }
}

function withStall<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const t = setTimeout(() => reject(new StallError(`record stall >${ms}ms`)), ms);
    promise.then(
      (v) => {
        clearTimeout(t);
        resolve(v);
      },
      (e) => {
        clearTimeout(t);
        reject(e);
      },
    );
  });
}

function isLikelyTerminalBody(body: Uint8Array): boolean {
  // All-zero body is a weak end signal (not observed in pcap as stop — keep conservative).
  for (let i = 0; i < body.length; i++) {
    if (body[i] !== 0) return false;
  }
  return true;
}
