import type { Transport } from "./types";
import { LineBuffer, encodeCommand, stripFtdiStatus } from "./framing";
import { decideReadEnd } from "./download";

export const FTDI_VID = 0x0403;
export const FTDI_PID = 0x6001;

/** FTDI vendor request codes (from pcap / FT232). */
const FTDI_REQ = {
  RESET: 0,
  MODEM_CTRL: 1,
  FLOW_CTRL: 2,
  BAUD: 3,
  DATA: 4,
  LATENCY: 9,
} as const;

const BM_HOST_TO_DEVICE = 0x40;

export interface FtdiPortOptions {
  baud?: number;
  latencyMs?: number;
  interfaceNumber?: number;
  bulkOutEndpoint?: number;
  bulkInEndpoint?: number;
}

export function isWebUsbAvailable(): boolean {
  return typeof navigator !== "undefined" && !!navigator.usb;
}

export async function requestAm520Device(): Promise<USBDevice> {
  if (!isWebUsbAvailable() || !navigator.usb) {
    throw new Error("WebUSB 不可用：請用 Chrome/Edge Android，並以 HTTPS Secure Context 開啟。");
  }
  return navigator.usb.requestDevice({
    filters: [{ vendorId: FTDI_VID, productId: FTDI_PID }],
  });
}

async function ftdiControl(
  device: USBDevice,
  request: number,
  value: number,
  index = 0,
): Promise<void> {
  const result = await device.controlTransferOut({
    requestType: "vendor",
    recipient: "device",
    request,
    value,
    index,
  });
  if (result.status !== "ok") {
    throw new Error(`FTDI control bRequest=${request} failed: ${result.status}`);
  }
}

/**
 * Open FTDI, claim interface, set ~115200 8N1, latency 16, assert DTR/RTS.
 */
export async function openFtdiPort(
  device: USBDevice,
  options: FtdiPortOptions = {},
): Promise<{ device: USBDevice; iface: number; outEp: number; inEp: number }> {
  const iface = options.interfaceNumber ?? 0;
  const outEp = options.bulkOutEndpoint ?? 2;
  const inEp = options.bulkInEndpoint ?? 1; // WebUSB uses endpoint number without direction bit
  const baud = options.baud ?? 115200;
  const latency = options.latencyMs ?? 16;

  if (!device.opened) await device.open();
  if (device.configuration == null) await device.selectConfiguration(1);

  try {
    await device.claimInterface(iface);
  } catch (err) {
    throw new Error(
      `無法 claim interface ${iface}（可能被系統驅動佔用）: ${err instanceof Error ? err.message : err}`,
    );
  }

  // Reset SIO
  await ftdiControl(device, FTDI_REQ.RESET, 0, iface);

  // Baud: FT232R clock 3e6; divisor for 115200 ≈ 26 (0x001A). High byte encoding per FTDI.
  const divisor = baudDivisor(baud);
  await ftdiControl(device, FTDI_REQ.BAUD, divisor, iface);

  // 8N1
  await ftdiControl(device, FTDI_REQ.DATA, 0x0008, iface);

  // No flow control
  await ftdiControl(device, FTDI_REQ.FLOW_CTRL, 0, iface);

  // Latency timer
  await ftdiControl(device, FTDI_REQ.LATENCY, latency, iface);

  // DTR | RTS on (value bit0 DTR, bit1 RTS; high byte 0x01/0x02 enable masks — simplified)
  // Common sequence: value = 0x0101 | 0x0202 = DTR+RTS assert
  await ftdiControl(device, FTDI_REQ.MODEM_CTRL, 0x0101 | 0x0202, iface);

  void BM_HOST_TO_DEVICE; // documented for readers; WebUSB uses requestType string
  return { device, iface, outEp, inEp };
}

/** FT232 divisor for common baud rates (3 MHz base). */
export function baudDivisor(baud: number): number {
  if (baud === 1200) return 0x09c4;
  if (baud === 115200) return 0x001a;
  const div = Math.round(3_000_000 / baud);
  return div & 0xffff;
}

export async function closeFtdiPort(device: USBDevice, iface = 0): Promise<void> {
  try {
    if (device.opened) {
      try {
        await device.releaseInterface(iface);
      } catch {
        // ignore
      }
      await device.close();
    }
  } catch {
    // ignore
  }
}

/**
 * WebUSB Transport: CRLF lines over FTDI bulk, status header stripped.
 */
export class FtdiTransport implements Transport {
  private lineBuf = new LineBuffer();
  private pendingLines: string[] = [];
  private readLoopActive = false;
  private closed = false;
  private device: USBDevice;
  private outEp: number;
  private inEp: number;

  constructor(device: USBDevice, outEp: number, inEp: number) {
    this.device = device;
    this.outEp = outEp;
    this.inEp = inEp;
  }

  static async connect(device?: USBDevice): Promise<FtdiTransport> {
    const dev = device ?? (await requestAm520Device());
    const { outEp, inEp } = await openFtdiPort(dev);
    const t = new FtdiTransport(dev, outEp, inEp);
    t.startBackgroundRead();
    return t;
  }

  private startBackgroundRead(): void {
    if (this.readLoopActive) return;
    this.readLoopActive = true;
    const pump = async () => {
      while (!this.closed && this.device.opened) {
        try {
          const result = await this.device.transferIn(this.inEp, 64);
          if (result.status === "ok" && result.data) {
            const raw = new Uint8Array(result.data.buffer, result.data.byteOffset, result.data.byteLength);
            const payload = stripFtdiStatus(raw);
            if (payload.byteLength) {
              const text = new TextDecoder().decode(payload);
              const lines = this.lineBuf.push(text);
              this.pendingLines.push(...lines);
            }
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
    const data = new Uint8Array(encoded); // fresh ArrayBuffer for WebUSB BufferSource typing
    const result = await this.device.transferOut(this.outEp, data);
    if (result.status !== "ok") {
      throw new Error(`bulk OUT failed: ${result.status}`);
    }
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
    // Drain pending lines as synthetic chunks first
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
    await closeFtdiPort(this.device);
  }

  get usbDevice(): USBDevice {
    return this.device;
  }
}

function delay(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}
