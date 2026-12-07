/**
 * End-to-end 7545 session: open → identify → catalog → download → CSV.
 */

import { occupiedLogs, surveyCatalog } from "./catalog";
import { identifyDevice } from "./commands";
import { logsToCsvFiles, shareOrDownloadCsv, type CsvFile } from "./csv";
import { downloadLogs, type DownloadedLog, type DownloadLogOptions } from "./download";
import {
  openTsi7545Transport,
  TSI7545_BUILD_ID,
  type BulkTransport,
  type UsbDebugFn,
} from "./transport";
import type { DeviceIdentity, LogHeader, ProgressFn } from "./types";

export interface Tsi7545Session {
  transport: BulkTransport;
  identity: DeviceIdentity;
  close(): Promise<void>;
}

export async function connect7545(options?: {
  preferNative?: boolean;
  device?: USBDevice;
  onDebug?: UsbDebugFn;
}): Promise<Tsi7545Session> {
  const transport = await openTsi7545Transport(options);
  try {
    options?.onDebug?.(`[${TSI7545_BUILD_ID}] identify RD 0x0007…`);
    const identity = await identifyDevice(transport);
    return {
      transport,
      identity,
      close: () => transport.close(),
    };
  } catch (err) {
    await transport.close();
    throw err;
  }
}

export async function runCatalog(
  session: Tsi7545Session,
  opts?: { onProgress?: ProgressFn; signal?: AbortSignal; maxIndex?: number },
): Promise<LogHeader[]> {
  return surveyCatalog(session.transport, {
    onProgress: opts?.onProgress,
    signal: opts?.signal,
    maxIndex: opts?.maxIndex,
  });
}

export async function runDownloadSelected(
  session: Tsi7545Session,
  headers: LogHeader[],
  selectedIndexes: number[],
  opts?: DownloadLogOptions,
): Promise<{ downloads: DownloadedLog[]; csvFiles: CsvFile[] }> {
  const selected = headers.filter(
    (h) => h.occupied && selectedIndexes.includes(h.logIndex),
  );
  const downloads = await downloadLogs(session.transport, selected, opts);
  const csvFiles = logsToCsvFiles(session.identity, downloads);
  return { downloads, csvFiles };
}

export async function exportAllCsv(files: CsvFile[]): Promise<void> {
  for (const file of files) {
    await shareOrDownloadCsv(file);
  }
}

export { occupiedLogs };
