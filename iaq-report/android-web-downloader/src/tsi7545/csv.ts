/**
 * CSV export for TSI 7545 — one file per log_index (do not merge series).
 * Provenance columns shared with AM520 via `shared/csv-provenance.ts`.
 * Channel columns marked partial until full map lands.
 */

import {
  buildLogCsvFilename,
  joinCsvLine,
  provenanceHeader,
  provenanceRow,
  csvEscape,
} from "../shared/csv-provenance";
import type { DeviceIdentity } from "./types";
import type { DownloadedLog } from "./download";

export interface CsvFile {
  filename: string;
  text: string;
  logIndex: number;
  rowCount: number;
}

export function logsToCsvFiles(
  identity: DeviceIdentity,
  downloads: DownloadedLog[],
  opts?: { batchAt?: Date },
): CsvFile[] {
  const batchAt = opts?.batchAt ?? new Date();
  const files: CsvFile[] = [];

  for (const dl of downloads) {
    if (!dl.header.occupied) continue;
    // Empty occupied? still emit header-only file for provenance.
    const filename = buildLogCsvFilename({
      deviceModel: identity.model || "7545",
      serial: identity.serial,
      logIndex: dl.header.logIndex,
      logName: dl.header.name,
      batchAt,
    });

    const header = [
      ...provenanceHeader(),
      "log_name",
      "sample_index",
      "co2_ppm_partial",
      "temp_f_partial",
      "humidity_like_partial",
      "extras_json",
      "body_hex512",
      "channel_map",
      "download_partial",
      "stop_reason",
    ];

    const lines = [joinCsvLine(header)];
    const startedAt = ""; // 7545 header decode does not yet yield start timestamp

    for (const rec of dl.records) {
      const extras = JSON.stringify(
        rec.channels.extras.map((e) => ({
          offset: e.offset,
          value: round(e.value),
          flag: e.flag,
        })),
      );
      lines.push(
        joinCsvLine([
          ...provenanceRow({
            device_model: identity.model || "7545",
            serial: identity.serial,
            log_index: dl.header.logIndex,
            started_at: startedAt,
          }),
          csvEscape(dl.header.name),
          String(rec.recordIndex),
          fmtOpt(rec.channels.co2Ppm),
          fmtOpt(rec.channels.tempF),
          fmtOpt(rec.channels.humidityLike),
          csvEscape(extras),
          hexOf(rec.body),
          "partial",
          dl.partial ? "1" : "0",
          csvEscape(dl.stopReason),
        ]),
      );
    }

    // Survey-only occupied log with 0 records: one metadata row
    if (dl.records.length === 0) {
      lines.push(
        joinCsvLine([
          ...provenanceRow({
            device_model: identity.model || "7545",
            serial: identity.serial,
            log_index: dl.header.logIndex,
            started_at: startedAt,
          }),
          csvEscape(dl.header.name),
          "",
          "",
          "",
          "",
          "[]",
          "",
          "partial",
          "1",
          csvEscape(dl.stopReason),
        ]),
      );
    }

    files.push({
      filename,
      text: lines.join("\n") + "\n",
      logIndex: dl.header.logIndex,
      rowCount: dl.records.length,
    });
  }

  return files;
}

function fmtOpt(n: number | undefined): string {
  return n === undefined ? "" : String(round(n));
}

function round(n: number): number {
  return Math.round(n * 1000) / 1000;
}

function hexOf(body: Uint8Array): string {
  let s = "";
  for (let i = 0; i < body.length; i++) {
    s += body[i]!.toString(16).padStart(2, "0");
  }
  return s;
}

/** Browser share / download helper. */
export async function shareOrDownloadCsv(file: CsvFile): Promise<"shared" | "downloaded"> {
  const blob = new Blob([file.text], { type: "text/csv;charset=utf-8" });
  const nav = typeof navigator !== "undefined" ? navigator : undefined;

  if (nav?.canShare && nav.share) {
    const shareFile = new File([blob], file.filename, { type: "text/csv" });
    if (nav.canShare({ files: [shareFile] })) {
      await nav.share({ files: [shareFile], title: file.filename });
      return "shared";
    }
  }

  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = file.filename;
  a.click();
  URL.revokeObjectURL(url);
  return "downloaded";
}
