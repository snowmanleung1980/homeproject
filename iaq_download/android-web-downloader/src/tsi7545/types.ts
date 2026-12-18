/** TSI 7545 Vendor Bulk protocol types (VID:PID 0894:0008). */

export const TSI7545_VID = 0x0894;
export const TSI7545_PID = 0x0008;

export const EP_OUT = 0x02;
export const EP_IN = 0x82;
export const MAX_PACKET = 64;

export const CMD_SEL = 0x0001;
export const CMD_RD = 0x0002;
export const CMD_POLL = 0x001c;

export const REG_SERIAL = 0x0007;
export const REG_MODEL = 0x0008;
export const REG_COMBINED = 0x2030;
export const REG_FW = 0x2070;
export const REG_LOG_HEADER = 0x2010;
export const REG_LOG_RECORD = 0x2020;

/** Body op for catalog select: `10 40 04 00` + log_index_u8 */
export const SEL_LOG_OP = new Uint8Array([0x10, 0x40, 0x04, 0x00]);
/** Body op for download prep: `20 40 04 00` + record_u32_le + log_index_u8 */
export const PREP_RECORD_OP = new Uint8Array([0x20, 0x40, 0x04, 0x00]);

export const EMPTY_OCCUPANCY = 0xffff_ffff;
export const CATALOG_MAX_INDEX = 99;
export const RECORD_BODY_BYTES = 512;
/** Reassembled RD 0x2020 message length observed in pcap */
export const RECORD_MESSAGE_LENGTH = 522;

export interface DeviceIdentity {
  model: string;
  serial: string;
  firmware: string;
}

export interface LogHeader {
  logIndex: number;
  name: string;
  occupied: boolean;
  occupancyId: number;
  sizeLike: number;
  /** Raw header body after type tag (for later channel/config decode). */
  rawBody: Uint8Array;
}

export interface ChannelSample {
  /** Approximate channel labels — partial map from pcap (medium confidence). */
  co2Ppm?: number;
  tempF?: number;
  humidityLike?: number;
  /** Remaining (float,flag) pairs that are not sentinel. */
  extras: Array<{ value: number; flag: number; offset: number }>;
}

export interface LogRecord {
  logIndex: number;
  recordIndex: number;
  body: Uint8Array;
  channels: ChannelSample;
}

export interface DownloadProgress {
  logIndex: number;
  logName: string;
  recordIndex: number;
  recordCountSoFar: number;
  phase: "catalog" | "download" | "done" | "error";
  message?: string;
}

export type ProgressFn = (p: DownloadProgress) => void;
