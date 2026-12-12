/**
 * USB transport boundary for TSI 7545.
 *
 * Prefer pure WebUSB (Chrome Android + OTG). If claim/transfer fails or
 * WebUSB is unavailable for vendor bulk, fall through to the Capacitor /
 * native USB Host stub in `native-bridge.ts`.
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

export async function openWebUsbTransport(device?: USBDevice): Promise<BulkTransport> {
  const usb = requireWebUsb();
  const dev =
    device ??
    (await usb.requestDevice({
      filters: [{ vendorId: TSI7545_VID, productId: TSI7545_PID }],
    }));

  await dev.open();
  if (dev.configuration === null) {
    await dev.selectConfiguration(1);
  }

  // Vendor-specific single interface (pcap: interface class 0xff).
  const iface = dev.configuration?.interfaces[0]?.interfaceNumber ?? 0;
  try {
    await dev.claimInterface(iface);
  } catch (err) {
    await safeCloseDevice(dev);
    throw new WebUsbUnavailableError(
      `claimInterface(${iface}) 失敗 — vendor bulk 在此瀏覽器可能不可用: ${String(err)}`,
    );
  }

  const reassembler = new FrameReassembler();

  const transport: BulkTransport = {
    kind: "webusb",
    productName: dev.productName || "TSI 7545",
    async transferOut(data: Uint8Array) {
      // Chunk to wMaxPacketSize=64 if needed
      let offset = 0;
      while (offset < data.length) {
        const slice = data.subarray(offset, offset + MAX_PACKET);
        // Copy into a standalone ArrayBuffer for DOM BufferSource typing
        const copy = new Uint8Array(slice.byteLength);
        copy.set(slice);
        const result = await dev.transferOut(EP_OUT, copy);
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

      while (Date.now() < deadline) {
        const remaining = Math.max(50, deadline - Date.now());
        const result = await withTimeout(
          dev.transferIn(EP_IN & 0x7f, MAX_PACKET),
          remaining,
          "bulk IN timeout",
        );
        if (result.status !== "ok" || !result.data) {
          throw new Error(`bulk IN status=${result.status}`);
        }
        const chunk = new Uint8Array(result.data.buffer, result.data.byteOffset, result.data.byteLength);
        const frames = reassembler.push(chunk);
        for (const frame of frames) {
          if (isShortAck(frame.raw) && !acceptAck) continue;
          return frame;
        }
      }
      throw new Error("等待 framed 回應逾時");
    },
    async close() {
      try {
        await dev.releaseInterface(iface);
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

function withTimeout<T>(promise: Promise<T>, ms: number, message: string): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const t = setTimeout(() => reject(new Error(message)), ms);
    promise.then(
      (v) => {
        clearTimeout(t);
        resolve(v);
      },
      (e) => {
        clearTimeout(t);
        reject(e);
      },
    );
  });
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
        const chunk = await native.bulkTransferIn(EP_IN, MAX_PACKET, Math.max(50, deadline - Date.now()));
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
