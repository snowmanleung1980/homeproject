/**
 * USB transport boundary for TSI 7545.
 *
 * Prefer pure WebUSB (Chrome Android + OTG). If claim/transfer fails or
 * WebUSB is unavailable for vendor bulk, fall through to the Capacitor /
 * native USB Host stub in `native-bridge.ts`.
 *
 * Field note (HP phone Chrome): request/response transferIn-after-OUT hung with
 * `bulk IN timeout` on identify. AM520 on the same phone works because it keeps a
 * background transferIn pump always armed. Mirror that here, and select the
 * bulk endpoints from the claimed alternate (pcap: OUT 0x02 / IN 0x82).
 */

import {
  EP_IN,
  EP_OUT,
  MAX_PACKET,
  TSI7545_PID,
  TSI7545_VID,
} from "./types";
import { FrameReassembler, type Frame, isShortAck } from "./framing";
import {
  NativeUsbUnavailableError,
  tryOpenNativeTransport,
  type NativeBulkTransport,
} from "./native-bridge";

export interface BulkTransport {
  readonly kind: "webusb" | "native";
  readonly productName?: string;
  transferOut(data: Uint8Array): Promise<void>;
  /** Read until a non-ACK frame with expected length (or any data frame) completes. */
  transferInFrame(opts?: {
    timeoutMs?: number;
    acceptAck?: boolean;
  }): Promise<Frame>;
  close(): Promise<void>;
}

export class WebUsbUnavailableError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "WebUsbUnavailableError";
  }
}

function requireWebUsb(): USB {
  if (typeof navigator === "undefined" || !navigator.usb) {
    throw new WebUsbUnavailableError(
      "navigator.usb 不可用（需 Chrome/Edge Android + HTTPS Secure Context）",
    );
  }
  return navigator.usb;
}

export async function requestTsi7545Device(): Promise<USBDevice> {
  const usb = requireWebUsb();
  return usb.requestDevice({
    filters: [{ vendorId: TSI7545_VID, productId: TSI7545_PID }],
  });
}

interface ResolvedBulkEndpoints {
  iface: number;
  alternateSetting: number;
  outEp: number;
  inEp: number;
  packetSize: number;
}

/**
 * Resolve vendor bulk endpoints from the active configuration.
 * Prefers descriptor values; falls back to pcap OUT 0x02 / IN 0x82.
 */
export function resolveBulkEndpoints(device: USBDevice): ResolvedBulkEndpoints {
  const cfg = device.configuration;
  if (!cfg || !cfg.interfaces.length) {
    return {
      iface: 0,
      alternateSetting: 0,
      outEp: EP_OUT & 0x7f,
      inEp: EP_IN & 0x7f,
      packetSize: MAX_PACKET,
    };
  }

  for (const iface of cfg.interfaces) {
    for (const alt of iface.alternates) {
      if (alt.interfaceClass !== 0xff && alt.interfaceClass !== 0x00) continue;
      const out = alt.endpoints.find((e) => e.type === "bulk" && e.direction === "out");
      const inn = alt.endpoints.find((e) => e.type === "bulk" && e.direction === "in");
      if (out && inn) {
        return {
          iface: iface.interfaceNumber,
          alternateSetting: alt.alternateSetting,
          outEp: out.endpointNumber,
          inEp: inn.endpointNumber,
          packetSize: Math.max(out.packetSize, inn.packetSize, MAX_PACKET),
        };
      }
    }
  }

  // Last resort: first interface, pcap endpoint numbers
  const iface0 = cfg.interfaces[0]!;
  const alt0 = iface0.alternates[0];
  return {
    iface: iface0.interfaceNumber,
    alternateSetting: alt0?.alternateSetting ?? 0,
    outEp: EP_OUT & 0x7f,
    inEp: EP_IN & 0x7f,
    packetSize: MAX_PACKET,
  };
}

function delay(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

export async function openWebUsbTransport(device?: USBDevice): Promise<BulkTransport> {
  const usb = requireWebUsb();
  const dev =
    device ??
    (await usb.requestDevice({
      filters: [{ vendorId: TSI7545_VID, productId: TSI7545_PID }],
    }));

  if (!dev.opened) await dev.open();
  if (dev.configuration === null) {
    await dev.selectConfiguration(1);
  }

  const eps = resolveBulkEndpoints(dev);
  try {
    await dev.claimInterface(eps.iface);
  } catch (err) {
    await safeCloseDevice(dev);
    throw new WebUsbUnavailableError(
      `claimInterface(${eps.iface}) 失敗 — vendor bulk 在此瀏覽器可能不可用: ${String(err)}`,
    );
  }

  // Ensure the alternate that carries bulk EP02/EP82 is selected (pcap: single alt).
  try {
    if (typeof dev.selectAlternateInterface === "function") {
      await dev.selectAlternateInterface(eps.iface, eps.alternateSetting);
    }
  } catch (err) {
    // Some stacks already sit on alt 0 after claim — non-fatal if endpoints work.
    console.warn("selectAlternateInterface skipped:", err);
  }

  // Clear any leftover halt from a previous failed session (best-effort).
  try {
    if (typeof dev.clearHalt === "function") {
      await dev.clearHalt("out", eps.outEp);
      await dev.clearHalt("in", eps.inEp);
    }
  } catch {
    /* ignore */
  }

  const reassembler = new FrameReassembler();
  const pendingChunks: Uint8Array[] = [];
  const waiters: Array<() => void> = [];
  let closed = false;
  let readLoopActive = false;

  const wake = () => {
    const q = waiters.splice(0);
    for (const w of q) w();
  };

  const startBackgroundRead = () => {
    if (readLoopActive) return;
    readLoopActive = true;
    const pump = async () => {
      while (!closed && dev.opened) {
        try {
          const result = await dev.transferIn(eps.inEp, eps.packetSize);
          if (result.status === "ok" && result.data && result.data.byteLength) {
            const chunk = new Uint8Array(
              result.data.buffer,
              result.data.byteOffset,
              result.data.byteLength,
            );
            pendingChunks.push(chunk.slice());
            wake();
          } else if (result.status === "stall") {
            try {
              if (typeof dev.clearHalt === "function") {
                await dev.clearHalt("in", eps.inEp);
              }
            } catch {
              /* ignore */
            }
            await delay(20);
          }
        } catch {
          if (closed) break;
          await delay(20);
        }
      }
      readLoopActive = false;
    };
    void pump();
  };

  startBackgroundRead();
  // Give the first IN URB a tick to arm before identify OUT (phone Chrome).
  await delay(30);

  const transport: BulkTransport = {
    kind: "webusb",
    productName: dev.productName || "TSI 7545",
    async transferOut(data: Uint8Array) {
      let offset = 0;
      while (offset < data.length) {
        const slice = data.subarray(offset, offset + eps.packetSize);
        const copy = new Uint8Array(slice.byteLength);
        copy.set(slice);
        const result = await dev.transferOut(eps.outEp, copy);
        if (result.status !== "ok") {
          throw new Error(`bulk OUT status=${result.status}`);
        }
        offset += slice.length;
      }
    },
    async transferInFrame(opts = {}) {
      const timeoutMs = opts.timeoutMs ?? 8000;
      const acceptAck = opts.acceptAck ?? false;
      const deadline = Date.now() + timeoutMs;
      reassembler.reset();

      const waitForChunk = (ms: number): Promise<boolean> => {
        if (pendingChunks.length) return Promise.resolve(true);
        return new Promise((resolve) => {
          const timer = setTimeout(() => {
            const idx = waiters.indexOf(onWake);
            if (idx >= 0) waiters.splice(idx, 1);
            resolve(false);
          }, ms);
          const onWake = () => {
            clearTimeout(timer);
            resolve(true);
          };
          waiters.push(onWake);
        });
      };

      while (Date.now() < deadline) {
        while (pendingChunks.length) {
          const chunk = pendingChunks.shift()!;
          const frames = reassembler.push(chunk);
          for (const frame of frames) {
            if (isShortAck(frame.raw) && !acceptAck) continue;
            return frame;
          }
        }
        const remaining = deadline - Date.now();
        if (remaining <= 0) break;
        await waitForChunk(Math.min(100, remaining));
      }
      throw new Error("bulk IN timeout");
    },
    async close() {
      closed = true;
      wake();
      try {
        await dev.releaseInterface(eps.iface);
      } catch {
        /* ignore */
      }
      await safeCloseDevice(dev);
    },
  };

  return transport;
}

async function safeCloseDevice(dev: USBDevice): Promise<void> {
  try {
    await dev.close();
  } catch {
    /* ignore */
  }
}

/**
 * Open transport: try WebUSB first, then native stub.
 * Field phones: WebUSB may work for vendor bulk on Chrome Android — verify tomorrow.
 */
export async function openTsi7545Transport(options?: {
  preferNative?: boolean;
  device?: USBDevice;
}): Promise<BulkTransport> {
  if (options?.preferNative) {
    return wrapNative(await tryOpenNativeTransport());
  }

  try {
    return await openWebUsbTransport(options?.device);
  } catch (webErr) {
    // Fall through to native boundary for Capacitor / field APK path.
    try {
      return wrapNative(await tryOpenNativeTransport());
    } catch (nativeErr) {
      if (nativeErr instanceof NativeUsbUnavailableError) {
        throw webErr;
      }
      throw nativeErr;
    }
  }
}

function wrapNative(native: NativeBulkTransport): BulkTransport {
  const reassembler = new FrameReassembler();
  return {
    kind: "native",
    productName: native.productName,
    transferOut: (data) => native.bulkTransferOut(EP_OUT, data),
    async transferInFrame(opts = {}) {
      const timeoutMs = opts.timeoutMs ?? 8000;
      const acceptAck = opts.acceptAck ?? false;
      const deadline = Date.now() + timeoutMs;
      reassembler.reset();
      while (Date.now() < deadline) {
        const chunk = await native.bulkTransferIn(
          EP_IN,
          MAX_PACKET,
          Math.max(50, deadline - Date.now()),
        );
        const frames = reassembler.push(chunk);
        for (const frame of frames) {
          if (isShortAck(frame.raw) && !acceptAck) continue;
          return frame;
        }
      }
      throw new Error("native bulk IN framed 逾時");
    },
    close: () => native.close(),
  };
}
