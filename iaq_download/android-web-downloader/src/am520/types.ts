/** Shared AM520 protocol types (portable; no WebUSB dependency). */

export interface DeviceIdentity {
  model: string;
  serial: string;
  identify: string;
  qo: number | null;
  qf: string | null;
  qe: string | null;
  qc: string | null;
}

export interface LogInfo {
  /** Log index as integer (0, 1, 2…). */
  logIndex: number;
  /** Zero-padded two-digit index used on the wire (`00`…`99`). */
  logIndexPad: string;
  year: number | null;
  month: number | null;
  day: number | null;
  hour: number | null;
  minute: number | null;
  second: number | null;
  /** ISO-like start from QX{ll}01–06 when available. */
  startedAt: string | null;
  /** Sample count from QX{ll}13; null if ERROR / unparseable. */
  sampleCount: number | null;
  label: string | null;
  /** True when catalog got usable start fields or a non-error count. */
  occupied: boolean;
}

export interface SampleRow {
  value: number;
  flag: number;
}

export interface DownloadResult {
  logIndex: number;
  samples: SampleRow[];
  endedWith: "END" | "idle" | "hard-timeout" | "skipped-empty";
  expectedCount: number | null;
  partial: boolean;
}

export interface CsvExportMeta {
  deviceModel: string;
  serial: string;
  /** Optional: when set, C5 single-log filename; omit → multi + batch clock. */
  logIndex?: number;
  startedAt: string | null;
  /** Used only when logIndex omitted (multi path). */
  batchDownloadedAt?: Date;
}

export interface Transport {
  writeLine(cmd: string): Promise<void>;
  /** Read until a CRLF line arrives or timeout. */
  readLine(timeoutMs?: number): Promise<string>;
  /**
   * Stream bytes until callback returns true (done) or hard stall.
   * Implementations must strip FTDI status headers before delivering bytes.
   */
  readUntil(
    onChunk: (text: string) => boolean | void,
    options: { idleMsAfterExpected?: number; hardStallMs: number; expectedReached: () => boolean },
  ): Promise<"END" | "idle" | "hard-timeout">;
}
