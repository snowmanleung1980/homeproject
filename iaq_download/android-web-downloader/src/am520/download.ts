import type { DownloadResult, LogInfo, SampleRow, Transport } from "./types";
import { LineBuffer, parseSampleLine, qyCommand } from "./framing";

export const IDLE_AFTER_EXPECTED_MS = 2000;
export const HARD_STALL_MS = 5000;

/**
 * Pure streaming parser for QY payload text (no USB).
 * Feeds arbitrary chunks; returns when END seen or caller decides.
 */
export class QyStreamParser {
  private lines = new LineBuffer();
  readonly samples: SampleRow[] = [];
  sawEnd = false;
  headerSeen = false;

  push(text: string): void {
    for (const line of this.lines.push(text)) {
      this.handleLine(line);
    }
  }

  private handleLine(line: string): void {
    const t = line.trim();
    if (!t) return;
    if (/^QY\d{2}$/i.test(t)) {
      this.headerSeen = true;
      return;
    }
    if (t === "END") {
      this.sawEnd = true;
      return;
    }
    const sample = parseSampleLine(line);
    if (sample) this.samples.push(sample);
  }
}

/**
 * Download one log via QY{ll}.
 * C3: skip when sampleCount === 0; regex filter; idle 2s after expected; 5s stall abort keep partial.
 */
export async function downloadLog(
  transport: Transport,
  log: Pick<LogInfo, "logIndex" | "sampleCount">,
  options?: {
    idleAfterExpectedMs?: number;
    hardStallMs?: number;
    onSample?: (count: number) => void;
  },
): Promise<DownloadResult> {
  const expected = log.sampleCount;
  if (expected === 0) {
    return {
      logIndex: log.logIndex,
      samples: [],
      endedWith: "skipped-empty",
      expectedCount: 0,
      partial: false,
    };
  }

  const idleMs = options?.idleAfterExpectedMs ?? IDLE_AFTER_EXPECTED_MS;
  const hardMs = options?.hardStallMs ?? HARD_STALL_MS;
  const parser = new QyStreamParser();

  await transport.writeLine(qyCommand(log.logIndex));

  const endedWith = await transport.readUntil(
    (chunk) => {
      parser.push(chunk);
      options?.onSample?.(parser.samples.length);
      return parser.sawEnd;
    },
    {
      idleMsAfterExpected: idleMs,
      hardStallMs: hardMs,
      expectedReached: () =>
        expected != null && Number.isFinite(expected) && parser.samples.length >= expected,
    },
  );

  const partial =
    endedWith === "hard-timeout" ||
    (expected != null && parser.samples.length < expected && endedWith !== "END");

  return {
    logIndex: log.logIndex,
    samples: parser.samples,
    endedWith: parser.sawEnd ? "END" : endedWith,
    expectedCount: expected,
    partial,
  };
}

/**
 * Acquire Screen Wake Lock around a batch of QY downloads (C4).
 * Safe no-op when API missing (desktop / unsupported).
 */
export async function withWakeLock<T>(fn: () => Promise<T>): Promise<T> {
  let sentinel: WakeLockSentinel | null = null;
  try {
    if (typeof navigator !== "undefined" && navigator.wakeLock?.request) {
      try {
        sentinel = await navigator.wakeLock.request("screen");
      } catch {
        // Permission / visibility — continue without lock.
      }
    }
    return await fn();
  } finally {
    try {
      await sentinel?.release();
    } catch {
      // ignore
    }
  }
}

/** Test helper: simulate stall/idle policy over a byte stream timeline. */
export function decideReadEnd(opts: {
  sawEnd: boolean;
  msSinceLastByte: number;
  expectedReached: boolean;
  idleAfterExpectedMs?: number;
  hardStallMs?: number;
}): "END" | "idle" | "hard-timeout" | "continue" {
  if (opts.sawEnd) return "END";
  const idle = opts.idleAfterExpectedMs ?? IDLE_AFTER_EXPECTED_MS;
  const hard = opts.hardStallMs ?? HARD_STALL_MS;
  if (opts.expectedReached && opts.msSinceLastByte >= idle) return "idle";
  if (!opts.expectedReached && opts.msSinceLastByte >= hard) return "hard-timeout";
  return "continue";
}
