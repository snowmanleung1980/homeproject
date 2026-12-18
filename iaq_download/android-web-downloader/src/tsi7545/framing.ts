/**
 * Little-endian framed messages for TSI 7545 vendor bulk.
 *
 * Layout: u16 cmd | u16 length | u16 status | u16 reg? | payload…
 * Large responses span multiple 64 B IN URBs; skip length==6 / status==6 ACKs.
 */

export interface Frame {
  cmd: number;
  length: number;
  status: number;
  reg?: number;
  /** Bytes after the 8-byte header (when length >= 8), including type tag. */
  payload: Uint8Array;
  raw: Uint8Array;
}

export function u16le(view: DataView, offset: number): number {
  return view.getUint16(offset, true);
}

export function u32le(view: DataView, offset: number): number {
  return view.getUint32(offset, true);
}

export function encodeFrame(
  cmd: number,
  status: number,
  reg: number | undefined,
  payload: Uint8Array = new Uint8Array(0),
): Uint8Array {
  const hasReg = reg !== undefined;
  const length = (hasReg ? 8 : 6) + payload.length;
  const out = new Uint8Array(length);
  const view = new DataView(out.buffer);
  view.setUint16(0, cmd, true);
  view.setUint16(2, length, true);
  view.setUint16(4, status, true);
  if (hasReg) {
    view.setUint16(6, reg, true);
    out.set(payload, 8);
  } else if (payload.length) {
    out.set(payload, 6);
  }
  return out;
}

export function encodeReadRegister(reg: number): Uint8Array {
  return encodeFrame(0x0002, 0, reg);
}

export function encodeSelectLog(logIndex: number): Uint8Array {
  if (logIndex < 0 || logIndex > 99) {
    throw new RangeError(`log_index out of range: ${logIndex}`);
  }
  const payload = new Uint8Array([0x10, 0x40, 0x04, 0x00, logIndex & 0xff]);
  // SEL uses cmd=0x0001, length=11: header(6) + body starts with what pcap
  // shows as reg-ish 10 40 then 04 00 + index — treated as payload after status.
  // Wire form: 01 00 0b 00 00 00 10 40 04 00 <idx>
  // So bytes 6.. are NOT a normal reg u16 alone — keep raw layout.
  const out = new Uint8Array(11);
  const view = new DataView(out.buffer);
  view.setUint16(0, 0x0001, true);
  view.setUint16(2, 11, true);
  view.setUint16(4, 0, true);
  out.set(payload, 6);
  return out;
}

export function encodePrepRecord(recordIndex: number, logIndex: number): Uint8Array {
  if (logIndex < 0 || logIndex > 99) {
    throw new RangeError(`log_index out of range: ${logIndex}`);
  }
  // 01 00 0f 00 00 00 20 40 04 00 <record_u32_le> <log_index_u8>
  const out = new Uint8Array(15);
  const view = new DataView(out.buffer);
  view.setUint16(0, 0x0001, true);
  view.setUint16(2, 15, true);
  view.setUint16(4, 0, true);
  out[6] = 0x20;
  out[7] = 0x40;
  out[8] = 0x04;
  out[9] = 0x00;
  view.setUint32(10, recordIndex >>> 0, true);
  out[14] = logIndex & 0xff;
  return out;
}

export function encodePoll(): Uint8Array {
  // 1c 00 06 00 00 00
  return encodeFrame(0x001c, 0, undefined);
}

export function isShortAck(bytes: Uint8Array): boolean {
  if (bytes.length < 6) return false;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const length = u16le(view, 2);
  const status = u16le(view, 4);
  return length === 6 && status === 6;
}

export function parseFrameHeader(bytes: Uint8Array): {
  cmd: number;
  length: number;
  status: number;
  reg?: number;
} | null {
  if (bytes.length < 6) return null;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const cmd = u16le(view, 0);
  const length = u16le(view, 2);
  const status = u16le(view, 4);
  if (length < 6) return null;
  const reg = length >= 8 && bytes.length >= 8 ? u16le(view, 6) : undefined;
  return { cmd, length, status, reg };
}

export function finalizeFrame(raw: Uint8Array): Frame {
  const header = parseFrameHeader(raw);
  if (!header) {
    throw new Error(`Invalid frame (${raw.length} bytes)`);
  }
  const payload =
    header.length >= 8 && raw.length >= 8
      ? raw.subarray(8, header.length)
      : new Uint8Array(0);
  return {
    cmd: header.cmd,
    length: header.length,
    status: header.status,
    reg: header.reg,
    payload,
    raw: raw.subarray(0, header.length),
  };
}

/**
 * Reassemble multi-URB bulk IN into one framed message.
 * Skips interleaved short ACK frames (length==6, status==6).
 */
export class FrameReassembler {
  private buffer = new Uint8Array(0);

  reset(): void {
    this.buffer = new Uint8Array(0);
  }

  /** Append a bulk IN chunk; returns completed frames (may be >1 if ACKs). */
  push(chunk: Uint8Array): Frame[] {
    if (!chunk.length) return [];
    const merged = new Uint8Array(this.buffer.length + chunk.length);
    merged.set(this.buffer, 0);
    merged.set(chunk, this.buffer.length);
    this.buffer = merged;

    const frames: Frame[] = [];
    while (this.buffer.length >= 6) {
      // Drop leading short ACKs
      if (isShortAck(this.buffer.subarray(0, Math.min(6, this.buffer.length)))) {
        if (this.buffer.length < 6) break;
        // Confirm full 6-byte ACK
        const maybe = this.buffer.subarray(0, 6);
        if (isShortAck(maybe)) {
          frames.push(finalizeFrame(maybe));
          this.buffer = this.buffer.subarray(6);
          continue;
        }
      }

      const header = parseFrameHeader(this.buffer);
      if (!header) break;
      if (this.buffer.length < header.length) break;

      const slice = this.buffer.subarray(0, header.length);
      if (isShortAck(slice)) {
        frames.push(finalizeFrame(slice));
      } else {
        frames.push(finalizeFrame(slice));
      }
      this.buffer = this.buffer.subarray(header.length);
    }
    return frames;
  }
}

/** Decode ASCII C-string after optional type tag `01 00`. */
export function decodeTaggedAscii(payload: Uint8Array): string {
  let start = 0;
  if (payload.length >= 2) {
    const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
    if (u16le(view, 0) === 0x0001) start = 2;
  }
  const bytes = payload.subarray(start);
  let end = bytes.length;
  for (let i = 0; i < bytes.length; i++) {
    if (bytes[i] === 0) {
      end = i;
      break;
    }
  }
  return new TextDecoder("ascii").decode(bytes.subarray(0, end)).trim();
}

export function readAsciiField(body: Uint8Array, offset: number, maxLen: number): string {
  const slice = body.subarray(offset, offset + maxLen);
  let end = slice.length;
  for (let i = 0; i < slice.length; i++) {
    if (slice[i] === 0) {
      end = i;
      break;
    }
  }
  return new TextDecoder("ascii").decode(slice.subarray(0, end)).trim();
}
