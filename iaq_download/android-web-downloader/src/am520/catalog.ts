import type { LogInfo, Transport } from "./types";
import { qoToMinProbe, sendExpect, shouldStopCatalog } from "./commands";
import {
  isErrorReply,
  padLogIndex,
  parseEchoValue,
  parseIntField,
  qxCommand,
} from "./framing";

const SURVEY_FIELDS = [1, 2, 3, 4, 5, 6, 7, 13, 14, 15, 16] as const;

export function formatStartedAt(parts: {
  year: number | null;
  month: number | null;
  day: number | null;
  hour: number | null;
  minute: number | null;
  second: number | null;
}): string | null {
  const { year, month, day, hour, minute, second } = parts;
  if (
    year == null ||
    month == null ||
    day == null ||
    hour == null ||
    minute == null ||
    second == null
  ) {
    return null;
  }
  const y = String(year).padStart(4, "0");
  const mo = String(month).padStart(2, "0");
  const d = String(day).padStart(2, "0");
  const h = String(hour).padStart(2, "0");
  const mi = String(minute).padStart(2, "0");
  const s = String(second).padStart(2, "0");
  return `${y}-${mo}-${d}T${h}:${mi}:${s}`;
}

/** Parse QX reply value for a given ll+field (pure). */
export function parseQxValue(line: string, ll: number, field: number): string | null {
  const mnemonic = qxCommand(ll, field);
  if (isErrorReply(line)) return null;
  return parseEchoValue(line, mnemonic);
}

export async function surveyLog(
  transport: Transport,
  ll: number,
): Promise<{ info: LogInfo; allError: boolean }> {
  const fields: Record<number, string | null> = {};
  let errorCount = 0;

  for (const ff of SURVEY_FIELDS) {
    const cmd = qxCommand(ll, ff);
    const line = await sendExpect(transport, cmd);
    if (isErrorReply(line)) {
      errorCount += 1;
      fields[ff] = null;
    } else {
      fields[ff] = parseQxValue(line, ll, ff);
    }
  }

  const year = parseIntField(fields[1] ?? null);
  const month = parseIntField(fields[2] ?? null);
  const day = parseIntField(fields[3] ?? null);
  const hour = parseIntField(fields[4] ?? null);
  const minute = parseIntField(fields[5] ?? null);
  const second = parseIntField(fields[6] ?? null);
  const sampleCount = parseIntField(fields[13] ?? null);
  // Survey set is 01–07,13–16 (no QX{ll}09 label); label filled later if needed.
  const label: string | null = null;

  const startedAt = formatStartedAt({ year, month, day, hour, minute, second });
  const allError = errorCount === SURVEY_FIELDS.length;
  const occupied =
    !allError &&
    (startedAt != null || (sampleCount != null && sampleCount >= 0));

  const info: LogInfo = {
    logIndex: ll,
    logIndexPad: padLogIndex(ll),
    year,
    month,
    day,
    hour,
    minute,
    second,
    startedAt,
    sampleCount,
    label,
    occupied,
  };

  return { info, allError };
}

/**
 * Catalog from ll=01… (and include 00): probe upward with C2 stop.
 * Starts at 0 to match pcap (`QX00**`).
 */
export async function catalogLogs(
  transport: Transport,
  qo: number | null,
  options?: { hardCap?: number; onProgress?: (info: LogInfo) => void },
): Promise<LogInfo[]> {
  const minProbe = qoToMinProbe(qo);
  const hardCap = options?.hardCap ?? 99;
  const results: LogInfo[] = [];
  let consecutiveErrors = 0;
  let ll = 0;

  while (ll <= hardCap) {
    if (
      shouldStopCatalog({
        nextLl: ll,
        minProbe,
        consecutiveErrors,
        hardCap,
      })
    ) {
      break;
    }

    const { info, allError } = await surveyLog(transport, ll);
    if (allError) {
      consecutiveErrors += 1;
    } else {
      consecutiveErrors = 0;
      results.push(info);
      options?.onProgress?.(info);
    }

    ll += 1;
    if (
      shouldStopCatalog({
        nextLl: ll,
        minProbe,
        consecutiveErrors,
        hardCap,
      })
    ) {
      break;
    }
  }

  return results;
}
