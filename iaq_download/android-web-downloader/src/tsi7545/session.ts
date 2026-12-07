/**
 * End-to-end 7545 session: open → identify → catalog → download → CSV.
 */

import { occupiedLogs, surveyCatalog } from "./catalog";
import { identifyDevice, readRegister } from "./commands";
import { logsToCsvFiles, shareOrDownloadCsv, type CsvFile } from "./csv";
import { downloadLogs, type DownloadedLog, type DownloadLogOptions } from "./download";
import { decodeTaggedAscii } from "./framing";
import {
  openAndProbeIdentify,
  openTsi7545Transport,
  TSI7545_BUILD_ID,
  type BulkTransport,
  type UsbDebugFn,
} from "./transport";
import {
  REG_FW,
  REG_MODEL,
  type DeviceIdentity,
  type LogHeader,
  type ProgressFn,
} from "./types";

export interface Tsi7545Session {
  transport: BulkTransport;
  identity: DeviceIdentity;
  /** Which identify probe strategy succeeded (pass 3). */
  strategy?: string;
  close(): Promise<void>;
}

export async function connect7545(options?: {
  preferNative?: boolean;
  device?: USBDevice;
  onDebug?: UsbDebugFn;
  /** Skip multi-strategy probe (tests / native). */
  simple?: boolean;
}): Promise<Tsi7545Session> {
  if (options?.preferNative || options?.simple) {
    const transport = await openTsi7545Transport(options);
    try {
      options?.onDebug?.(`[${TSI7545_BUILD_ID}] identify (simple)…`);
      const identity = await identifyDevice(transport);
      return {
        transport,
        identity,
        strategy: "simple",
        close: () => transport.close(),
      };
    } catch (err) {
      await transport.close();
      throw err;
    }
  }

  // Pass 3: probe open/handshake variants until RD 0x0007 yields IN bytes.
  const { transport, serialFrame, strategy } = await openAndProbeIdentify({
    device: options?.device,
    onDebug: options?.onDebug,
  });
  try {
    options?.onDebug?.(`[${TSI7545_BUILD_ID}] identify continue after ${strategy}`);
    const modelFrame = await readRegister(transport, REG_MODEL, 12_000);
    const fwFrame = await readRegister(transport, REG_FW, 12_000);
    const identity: DeviceIdentity = {
      serial: decodeTaggedAscii(serialFrame.payload),
      model: decodeTaggedAscii(modelFrame.payload) || "7545",
      firmware: decodeTaggedAscii(fwFrame.payload),
    };
    return {
      transport,
      identity,
      strategy,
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
