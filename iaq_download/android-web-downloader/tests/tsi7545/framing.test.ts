import { describe, expect, it } from "vitest";
import {
  FrameReassembler,
  decodeTaggedAscii,
  encodePrepRecord,
  encodeReadRegister,
  encodeSelectLog,
  finalizeFrame,
  isShortAck,
} from "../../src/tsi7545/framing";
import { parseLogHeader } from "../../src/tsi7545/commands";
import { EMPTY_OCCUPANCY } from "../../src/tsi7545/types";
import { buildLogCsvFilename } from "../../src/shared/csv-provenance";
import { logsToCsvFiles } from "../../src/tsi7545/csv";
import type { DownloadedLog } from "../../src/tsi7545/download";
import { decodeRecordBody, SENTINEL_F32_BITS } from "../../src/tsi7545/channels";
import { resolveBulkEndpoints } from "../../src/tsi7545/transport";

function hex(s: string): Uint8Array {
  const clean = s.replace(/\s+/g, "");
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

function toHex(bytes: Uint8Array): string {
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

describe("tsi7545 endpoint resolve", () => {
  it("picks vendor bulk OUT/IN from descriptors (pcap EP 2 / 2)", () => {
    const device = {
      configuration: {
        configurationValue: 1,
        interfaces: [
          {
            interfaceNumber: 0,
            alternates: [
              {
                alternateSetting: 0,
                interfaceClass: 0xff,
                interfaceSubclass: 0,
                interfaceProtocol: 0,
                endpoints: [
                  { endpointNumber: 2, direction: "out", type: "bulk", packetSize: 64 },
                  { endpointNumber: 2, direction: "in", type: "bulk", packetSize: 64 },
                ],
              },
            ],
          },
        ],
      },
    } as unknown as USBDevice;
    const eps = resolveBulkEndpoints(device);
    expect(eps.iface).toBe(0);
    expect(eps.outEp).toBe(2);
    expect(eps.inEp).toBe(2);
    expect(eps.packetSize).toBe(64);
    expect(eps.source).toContain("iface0");
  });
});

describe("tsi7545 framing", () => {
  it("encodes identify RD payloads from pcap quick reference", () => {
    expect(toHex(encodeReadRegister(0x0007))).toBe("0200080000000700");
    expect(toHex(encodeReadRegister(0x0008))).toBe("0200080000000800");
    expect(toHex(encodeReadRegister(0x2070))).toBe("0200080000007020");
  });

  it("encodes SEL log 0 and PREP record 0 / log 0", () => {
    expect(toHex(encodeSelectLog(0))).toBe("01000b0000001040040000");
    expect(toHex(encodePrepRecord(0, 0))).toBe("01000f000000204004000000000000");
    expect(toHex(encodePrepRecord(507, 0))).toBe("01000f00000020400400fb01000000");
    expect(toHex(encodePrepRecord(0, 2))).toBe("01000f000000204004000000000002");
  });

  it("decodes tagged ASCII serial/model", () => {
    const serialPayload = hex("010054373534353234303530303600");
    expect(decodeTaggedAscii(serialPayload)).toBe("T75452405006");
    expect(decodeTaggedAscii(hex("01003735343500"))).toBe("7545");
  });

  it("skips short ACK while reassembling a large frame", () => {
    const ack = hex("020006000600"); // length=6 status=6
    expect(isShortAck(ack)).toBe(true);

    // Fake RD 0x2010 header: length=20 (8 hdr + 12 payload) split across chunks + ACK
    const full = hex("0200140000001020010054657374203030310000");
    const re = new FrameReassembler();
    expect(re.push(ack)).toHaveLength(1);
    const part1 = full.subarray(0, 8);
    const part2 = full.subarray(8);
    expect(re.push(part1)).toEqual([]);
    const frames = re.push(part2);
    expect(frames).toHaveLength(1);
    expect(frames[0]!.reg).toBe(0x2010);
    expect(frames[0]!.length).toBe(0x14);
  });
});

describe("catalog empty slot", () => {
  it("treats occupancy 0xffffffff as empty", () => {
    // type + name(12) + occ u32 + size u32
    const name = new TextEncoder().encode("Test 004\0\0\0\0");
    const body = new Uint8Array(20);
    body.set(name.subarray(0, 12), 0);
    const view = new DataView(body.buffer);
    view.setUint32(12, EMPTY_OCCUPANCY, true);
    view.setUint32(16, 1616, true);

    const payload = new Uint8Array(2 + body.length);
    payload[0] = 0x01;
    payload[1] = 0x00;
    payload.set(body, 2);

    const raw = new Uint8Array(8 + payload.length);
    const rv = new DataView(raw.buffer);
    rv.setUint16(0, 0x0002, true);
    rv.setUint16(2, raw.length, true);
    rv.setUint16(4, 0, true);
    rv.setUint16(6, 0x2010, true);
    raw.set(payload, 8);

    const header = parseLogHeader(3, finalizeFrame(raw));
    expect(header.occupied).toBe(false);
    expect(header.name).toBe("Test 004");
  });

  it("marks occupied when occupancy != 0xffffffff", () => {
    const body = new Uint8Array(20);
    body.set(new TextEncoder().encode("Test 001"), 0);
    const view = new DataView(body.buffer);
    view.setUint32(12, 0x0006a2ec, true);
    view.setUint32(16, 997, true);
    const payload = new Uint8Array(2 + body.length);
    payload[0] = 0x01;
    payload.set(body, 2);
    const raw = new Uint8Array(8 + payload.length);
    const rv = new DataView(raw.buffer);
    rv.setUint16(0, 2, true);
    rv.setUint16(2, raw.length, true);
    rv.setUint16(6, 0x2010, true);
    raw.set(payload, 8);
    const header = parseLogHeader(0, finalizeFrame(raw));
    expect(header.occupied).toBe(true);
    expect(header.occupancyId).toBe(0x0006a2ec);
  });
});

describe("channels + csv", () => {
  it("skips sentinel floats and maps known flags", () => {
    const body = new Uint8Array(512);
    const view = new DataView(body.buffer);
    // sentinel pair
    view.setUint32(0, SENTINEL_F32_BITS, true);
    view.setUint32(4, 0, true);
    // CO2-like
    view.setFloat32(8, 907.68, true);
    view.setUint32(12, 0x00010202, true);
    // temp F
    view.setFloat32(16, 74.94, true);
    view.setUint32(20, 0x00010102, true);

    const sample = decodeRecordBody(body);
    expect(sample.co2Ppm).toBeCloseTo(907.68, 2);
    expect(sample.tempF).toBeCloseTo(74.94, 2);
  });

  it("builds per-log CSV filenames and provenance columns", () => {
    const name = buildLogCsvFilename({
      deviceModel: "7545",
      serial: "T75452405006",
      logIndex: 0,
      logName: "Test 001",
      batchAt: new Date("2026-12-06T02:00:00Z"),
    });
    expect(name).toMatch(/^7545_T75452405006_log00_Test_001_/);

    const downloads: DownloadedLog[] = [
      {
        header: {
          logIndex: 0,
          name: "Test 001",
          occupied: true,
          occupancyId: 1,
          sizeLike: 997,
          rawBody: new Uint8Array(),
        },
        records: [
          {
            logIndex: 0,
            recordIndex: 0,
            body: new Uint8Array(512),
            channels: { co2Ppm: 900, extras: [] },
          },
        ],
        partial: false,
        stopReason: "end",
      },
    ];
    const files = logsToCsvFiles(
      { model: "7545", serial: "T75452405006", firmware: "V4.04.1.2" },
      downloads,
    );
    expect(files).toHaveLength(1);
    expect(files[0]!.text.split("\n")[0]).toContain("device_model,serial,log_index,started_at");
    expect(files[0]!.text).toContain("7545,T75452405006,0,");
    expect(files[0]!.rowCount).toBe(1);
  });
});
