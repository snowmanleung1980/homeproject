/**
 * AM520 native USB transport: Kotlin plugin = raw bytes;
 * FTDI status strip + line framing stay in JS (plan §0 R1.5).
 */

import {
  baudDivisor,
  type Transport,
} from "@iaq/am520";
import { encodeCommand, LineBuffer, stripFtdiStatus } from "@iaq/am520/framing";
import { decideReadEnd } from "@iaq/am520/download";
import {
  AM520_PID,
  AM520_VID,
  FTDI_BM_REQUEST_TYPE,
  FTDI_REQ,
  IaqUsbHost,
  base64ToBytes,
  bytesToBase64,
  type OpenDeviceResult,
} from "./iaq-usb-host-plugin";

function delay(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

export class NativeAm520Transport implements Transport {
  private lineBuf = new LineBuffer();
  private pendingLines: string[] = [];
  private closed = false;
  private readLoopActive = false;
  readonly openInfo: OpenDeviceResult;

  private constructor(openInfo: OpenDeviceResult) {
    this.openInfo = openInfo;
  }

  static async connect(): Promise<NativeAm520Transport> {
    const opened = await IaqUsbHost.openDevice({
      vendorId: AM520_VID,
      productId: AM520_PID,
    });
    const t = new NativeAm520Transport(opened);
    await t.configureFtdi();
    t.startBackgroundRead();
    return t;
  }

  private async control(
    request: number,
    value: number,
    index = this.openInfo.interfaceNumber,
  ): Promise<void> {
    const res = await IaqUsbHost.controlTransfer({
      handleId: this.openInfo.handleId,
      requestType: FTDI_BM_REQUEST_TYPE,
      request,
      value,
      index,
      timeoutMs: 2000,
    });
    if (res.bytesTransferred < 0) {
      throw new Error(`FTDI control bRequest=${request} failed: ${res.bytesTransferred}`);
    }
  }

  private async configureFtdi(baud = 115200, latencyMs = 16): Promise<void> {
    const iface = this.openInfo.interfaceNumber;
    await this.control(FTDI_REQ.RESET, 0, iface);
    await this.control(FTDI_REQ.BAUD, baudDivisor(baud), iface);
    await this.control(FTDI_REQ.DATA, 0x0008, iface);
    await this.control(FTDI_REQ.FLOW_CTRL, 0, iface);
    await this.control(FTDI_REQ.LATENCY, latencyMs, iface);
    await this.control(FTDI_REQ.MODEM_CTRL, 0x0101 | 0x0202, iface);
  }

  private startBackgroundRead(): void {
    if (this.readLoopActive) return;
    this.readLoopActive = true;
    const pump = async () => {
      while (!this.closed) {
        try {
          const res = await IaqUsbHost.bulkIn({
            handleId: this.openInfo.handleId,
            endpoint: this.openInfo.endpointIn,
            maxLength: Math.max(64, this.openInfo.maxPacket),
            timeoutMs: 200,
          });
          const raw = base64ToBytes(res.dataBase64);
          // Status strip ONLY in JS Am520 driver (R1.5).
          const payload = stripFtdiStatus(raw);
          if (payload.byteLength) {
            const text = new TextDecoder().decode(payload);
            this.pendingLines.push(...this.lineBuf.push(text));
          }
        } catch {
          if (this.closed) break;
          await delay(20);
        }
      }
      this.readLoopActive = false;
    };
    void pump();
  }

  async writeLine(cmd: string): Promise<void> {
    const encoded = encodeCommand(cmd);
    await IaqUsbHost.bulkOut({
      handleId: this.openInfo.handleId,
      endpoint: this.openInfo.endpointOut,
      dataBase64: bytesToBase64(encoded),
      timeoutMs: 3000,
    });
  }

  async readLine(timeoutMs = 2000): Promise<string> {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (this.pendingLines.length) return this.pendingLines.shift()!;
      await delay(15);
    }
    throw new Error(`readLine timeout after ${timeoutMs}ms`);
  }

  async readUntil(
    onChunk: (text: string) => boolean | void,
    options: {
      idleMsAfterExpected?: number;
      hardStallMs: number;
      expectedReached: () => boolean;
    },
  ): Promise<"END" | "idle" | "hard-timeout"> {
    let lastByteAt = Date.now();
    const feedLine = (line: string): boolean => {
      lastByteAt = Date.now();
      return !!onChunk(`${line}\n`);
    };

    while (this.pendingLines.length) {
      if (feedLine(this.pendingLines.shift()!)) return "END";
    }

    for (;;) {
      if (this.pendingLines.length) {
        if (feedLine(this.pendingLines.shift()!)) return "END";
        continue;
      }
      const decision = decideReadEnd({
        sawEnd: false,
        msSinceLastByte: Date.now() - lastByteAt,
        expectedReached: options.expectedReached(),
        idleAfterExpectedMs: options.idleMsAfterExpected,
        hardStallMs: options.hardStallMs,
      });
      if (decision === "idle" || decision === "hard-timeout") return decision;
      await delay(25);
    }
  }

  async close(): Promise<void> {
    this.closed = true;
    try {
      await IaqUsbHost.close({ handleId: this.openInfo.handleId });
    } catch {
      /* ignore */
    }
  }
}
