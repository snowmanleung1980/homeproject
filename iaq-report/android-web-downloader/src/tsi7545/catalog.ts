/**
 * Catalog scan for TSI 7545: SEL + RD 0x2010 for log_index 0..99.
 * Empty slot: occupancy u32 at header+12 == 0xffffffff.
 */

import { readLogHeader } from "./commands";
import type { BulkTransport } from "./transport";
import {
  CATALOG_MAX_INDEX,
  type LogHeader,
  type ProgressFn,
} from "./types";

export interface CatalogOptions {
  /** Inclusive max index (default 99). */
  maxIndex?: number;
  /** Stop early after this many consecutive empty slots past first occupied? Off by default — pcap scans full 0–99. */
  earlyStopEmptyStreak?: number;
  onProgress?: ProgressFn;
  signal?: AbortSignal;
}

export async function surveyCatalog(
  transport: BulkTransport,
  options: CatalogOptions = {},
): Promise<LogHeader[]> {
  const maxIndex = options.maxIndex ?? CATALOG_MAX_INDEX;
  const earlyStop = options.earlyStopEmptyStreak;
  const headers: LogHeader[] = [];
  let emptyStreak = 0;
  let sawOccupied = false;

  for (let logIndex = 0; logIndex <= maxIndex; logIndex++) {
    if (options.signal?.aborted) {
      throw new DOMException("Catalog aborted", "AbortError");
    }

    options.onProgress?.({
      logIndex,
      logName: "",
      recordIndex: 0,
      recordCountSoFar: headers.filter((h) => h.occupied).length,
      phase: "catalog",
      message: `掃描 log_index ${logIndex}`,
    });

    const header = await readLogHeader(transport, logIndex);
    headers.push(header);

    if (header.occupied) {
      sawOccupied = true;
      emptyStreak = 0;
    } else {
      emptyStreak += 1;
      if (
        earlyStop !== undefined &&
        sawOccupied &&
        emptyStreak >= earlyStop
      ) {
        break;
      }
    }
  }

  return headers;
}

export function occupiedLogs(headers: LogHeader[]): LogHeader[] {
  return headers.filter((h) => h.occupied);
}
