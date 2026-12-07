/**
 * High-level register R/W helpers for TSI 7545.
 */

import {
  decodeTaggedAscii,
  encodePrepRecord,
  encodeReadRegister,
  encodeSelectLog,
  readAsciiField,
  u32le,
  type Frame,
} from "./framing";
import type { BulkTransport } from "./transport";
import {
  EMPTY_OCCUPANCY,
  REG_FW,
  REG_LOG_HEADER,
  REG_LOG_RECORD,
  REG_MODEL,
  REG_SERIAL,
  RECORD_BODY_BYTES,
  type DeviceIdentity,
  type LogHeader,
  type LogRecord,
} from "./types";
import { decodeRecordBody } from "./channels";

async function writeThenRead(
  transport: BulkTransport,
  out: Uint8Array,
  opts?: { timeoutMs?: number },
): Promise<Frame> {
  // Arm IN before OUT via requestFrame (shared bulk EP# on 7545).
  return transport.requestFrame(out, { timeoutMs: opts?.timeoutMs ?? 8000 });
}

export async function readRegister(
  transport: BulkTransport,
  reg: number,
  timeoutMs = 8000,
): Promise<Frame> {
  return writeThenRead(transport, encodeReadRegister(reg), { timeoutMs });
}

export async function identifyDevice(transport: BulkTransport): Promise<DeviceIdentity> {
  const serialFrame = await readRegister(transport, REG_SERIAL);
  const modelFrame = await readRegister(transport, REG_MODEL);
  const fwFrame = await readRegister(transport, REG_FW);

  return {
    serial: decodeTaggedAscii(serialFrame.payload),
    model: decodeTaggedAscii(modelFrame.payload) || "7545",
    firmware: decodeTaggedAscii(fwFrame.payload),
  };
}

export async function selectLog(
  transport: BulkTransport,
  logIndex: number,
): Promise<void> {
  // OUT only — do not arm a short timed IN here. A timed-out transferIn on the
  // shared EP# leaves an orphaned URB that can swallow the following RD response.
  // Short ACKs are skipped while reassembling the subsequent RD 0x2010 frame.
  await transport.transferOut(encodeSelectLog(logIndex));
}

export function parseLogHeader(logIndex: number, frame: Frame): LogHeader {
  // Payload after 8-byte hdr: type 01 00 + body
  let body = frame.payload;
  if (body.length >= 2) {
    const tag = body[0]! | (body[1]! << 8);
    if (tag === 0x0001) body = body.subarray(2);
  }

  const name = readAsciiField(body, 0, 12);
  const occupancyView = new DataView(body.buffer, body.byteOffset, body.byteLength);
  const occupancyId = body.length >= 16 ? u32le(occupancyView, 12) : EMPTY_OCCUPANCY;
  const sizeLike = body.length >= 20 ? u32le(occupancyView, 16) : 0;
  const occupied = occupancyId !== EMPTY_OCCUPANCY;

  return {
    logIndex,
    name: name || `Slot ${logIndex}`,
    occupied,
    occupancyId,
    sizeLike,
    rawBody: body.slice(),
  };
}

export async function readLogHeader(
  transport: BulkTransport,
  logIndex: number,
): Promise<LogHeader> {
  await selectLog(transport, logIndex);
  const frame = await readRegister(transport, REG_LOG_HEADER, 12_000);
  if (frame.reg !== undefined && frame.reg !== REG_LOG_HEADER) {
    // Still attempt parse — some stacks omit reg on continuation
  }
  return parseLogHeader(logIndex, frame);
}

export async function readRecord(
  transport: BulkTransport,
  logIndex: number,
  recordIndex: number,
): Promise<LogRecord> {
  // PREP OUT only — same orphaned-IN hazard as selectLog if we timed-wait for ACK.
  await transport.transferOut(encodePrepRecord(recordIndex, logIndex));
  const frame = await readRegister(transport, REG_LOG_RECORD, 10_000);
  let body = frame.payload;
  if (body.length >= 2) {
    const tag = body[0]! | (body[1]! << 8);
    if (tag === 0x0001) body = body.subarray(2);
  }
  if (body.length > RECORD_BODY_BYTES) {
    body = body.subarray(0, RECORD_BODY_BYTES);
  }
  // Pad short bodies so channel walker is stable
  if (body.length < RECORD_BODY_BYTES) {
    const padded = new Uint8Array(RECORD_BODY_BYTES);
    padded.set(body);
    body = padded;
  }

  return {
    logIndex,
    recordIndex,
    body,
    channels: decodeRecordBody(body),
  };
}
