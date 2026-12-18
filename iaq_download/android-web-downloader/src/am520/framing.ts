/** ASCII CRLF framing helpers — unit-testable without hardware. */

export const CRLF = "\r\n";

/** Sample line from QY stream, e.g. ` 0.122 0`. */
export const SAMPLE_LINE_RE = /^\s*[-+]?\d+(?:\.\d+)?\s+\d+$/;

export function encodeCommand(cmd: string): Uint8Array {
  const text = cmd.endsWith("\r\n") ? cmd : `${cmd}${CRLF}`;
  return new TextEncoder().encode(text);
}

export function isErrorReply(line: string): boolean {
  const t = line.trim();
  return t === "ERROR" || /\bERROR\b/.test(t);
}

export function stripLeadingSpace(line: string): string {
  return line.replace(/^\s+/, "");
}

/**
 * Parse reply that echoes mnemonic then value.
 * Examples: `RDMN AM520 `, `RDSN 5201630005 `, `QO0001`, `QX001300147`, `QX0014 0.122`
 */
export function parseEchoValue(line: string, mnemonic: string): string | null {
  const trimmed = line.trimEnd();
  const upper = trimmed.toUpperCase();
  const m = mnemonic.toUpperCase();
  if (isErrorReply(trimmed)) return null;
  if (!upper.startsWith(m)) return null;
  let rest = trimmed.slice(m.length);
  if (rest.startsWith(" ")) rest = rest.slice(1);
  return rest.trimEnd();
}

export function parseIntField(raw: string | null): number | null {
  if (raw == null) return null;
  const digits = raw.trim().match(/-?\d+/);
  if (!digits) return null;
  const n = Number(digits[0]);
  return Number.isFinite(n) ? n : null;
}

export function parseFloatField(raw: string | null): number | null {
  if (raw == null) return null;
  const m = raw.trim().match(/[-+]?\d+(?:\.\d+)?/);
  if (!m) return null;
  const n = Number(m[0]);
  return Number.isFinite(n) ? n : null;
}

export function parseSampleLine(line: string): { value: number; flag: number } | null {
  if (!SAMPLE_LINE_RE.test(line)) return null;
  const parts = line.trim().split(/\s+/);
  if (parts.length < 2) return null;
  const value = Number(parts[0]);
  const flag = Number(parts[1]);
  if (!Number.isFinite(value) || !Number.isFinite(flag)) return null;
  return { value, flag };
}

export function padLogIndex(ll: number): string {
  if (!Number.isInteger(ll) || ll < 0 || ll > 99) {
    throw new RangeError(`log index out of range 0–99: ${ll}`);
  }
  return String(ll).padStart(2, "0");
}

export function qxCommand(ll: number, field: number): string {
  return `QX${padLogIndex(ll)}${String(field).padStart(2, "0")}`;
}

export function qyCommand(ll: number): string {
  return `QY${padLogIndex(ll)}`;
}

/**
 * Line buffer that accepts raw UART text (already stripped of FTDI headers)
 * and yields complete CRLF lines.
 */
export class LineBuffer {
  private buf = "";

  push(chunk: string): string[] {
    this.buf += chunk;
    const lines: string[] = [];
    for (;;) {
      const i = this.buf.indexOf("\n");
      if (i < 0) break;
      let line = this.buf.slice(0, i);
      this.buf = this.buf.slice(i + 1);
      if (line.endsWith("\r")) line = line.slice(0, -1);
      lines.push(line);
    }
    return lines;
  }

  flushRemainder(): string {
    const rest = this.buf;
    this.buf = "";
    return rest;
  }

  clear(): void {
    this.buf = "";
  }
}

/** Strip FTDI 2-byte status header from each USB bulk-IN packet. */
export function stripFtdiStatus(packet: Uint8Array): Uint8Array {
  if (packet.byteLength <= 2) return new Uint8Array(0);
  return packet.subarray(2);
}
