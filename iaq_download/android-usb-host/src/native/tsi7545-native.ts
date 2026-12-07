/**
 * Bind Capacitor IaqUsbHost into the web native-bridge contract and
 * open a BulkTransport that uses discovered EP addresses (not hardcoded-only).
 */

import {
  FrameReassembler,
  isShortAck,
  type Frame,
} from "@iaq/tsi7545/framing";
import {
  TSI7545_BUILD_ID,
  type BulkTransport,
  type RequestFrameOpts,
} from "@iaq/tsi7545/transport";
import type { CapacitorUsbPlugin, NativeBulkTransport } from "@iaq/tsi7545/native-bridge";
import {
  IaqUsbHost,
  TSI7545_PID,
  TSI7545_VID,
  base64ToBytes,
  bytesToBase64,
  type OpenDeviceResult,
} from "./iaq-usb-host-plugin";

let lastOpen: OpenDeviceResult | null = null;

/** Inject window.__IAQ_NATIVE_USB__ for aliased tryOpenNativeTransport. */
export function installNativeUsbBridge(): void {
  const plugin: CapacitorUsbPlugin = {
    async openDevice(opts) {
      const opened = await IaqUsbHost.openDevice(opts);
      lastOpen = opened;
      return { productName: opened.productName };
    },
    async bulkOut(opts) {
      await IaqUsbHost.bulkOut({
        handleId: lastOpen?.handleId,
        endpoint: opts.endpoint,
        dataBase64: opts.dataBase64,
      });
    },
    async bulkIn(opts) {
      const res = await IaqUsbHost.bulkIn({
        handleId: lastOpen?.handleId,
        endpoint: opts.endpoint,
        maxLength: opts.maxLength,
        timeoutMs: opts.timeoutMs,
      });
      return { dataBase64: res.dataBase64 };
    },
    async close() {
      await IaqUsbHost.close({ handleId: lastOpen?.handleId });
      lastOpen = null;
    },
  };
  window.__IAQ_NATIVE_USB__ = plugin;
}

export async function openNative7545Transport(): Promise<BulkTransport> {
  const opened = await IaqUsbHost.openDevice({
    vendorId: TSI7545_VID,
    productId: TSI7545_PID,
  });
  lastOpen = opened;

  const native: NativeBulkTransport = {
    productName: opened.productName ?? "TSI 7545 (native)",
    async bulkTransferOut(endpoint, data) {
      await IaqUsbHost.bulkOut({
        handleId: opened.handleId,
        endpoint,
        dataBase64: bytesToBase64(data),
      });
    },
    async bulkTransferIn(endpoint, maxLength, timeoutMs) {
      const res = await IaqUsbHost.bulkIn({
        handleId: opened.handleId,
        endpoint,
        maxLength,
        timeoutMs,
      });
      return base64ToBytes(res.dataBase64);
    },
    async close() {
      await IaqUsbHost.close({ handleId: opened.handleId });
      if (lastOpen?.handleId === opened.handleId) lastOpen = null;
    },
  };

  return wrapWithDiscoveredEps(native, opened);
}

function wrapWithDiscoveredEps(
  native: NativeBulkTransport,
  opened: OpenDeviceResult,
): BulkTransport {
  const epOut = opened.endpointOut;
  const epIn = opened.endpointIn;
  const maxPacket = opened.maxPacket || 64;
  const reassembler = new FrameReassembler();

  const transferInFrame = async (opts: RequestFrameOpts = {}): Promise<Frame> => {
    const timeoutMs = opts.timeoutMs ?? 8000;
    const acceptAck = opts.acceptAck ?? false;
    const deadline = Date.now() + timeoutMs;
    reassembler.reset();
    while (Date.now() < deadline) {
      const chunk = await native.bulkTransferIn(
        epIn,
        opts.inLength ?? maxPacket,
        Math.max(50, deadline - Date.now()),
      );
      const frames = reassembler.push(chunk);
      for (const frame of frames) {
        if (isShortAck(frame.raw) && !acceptAck) continue;
        return frame;
      }
    }
    throw new Error("native bulk IN framed 逾時");
  };

  return {
    kind: "native",
    productName: native.productName,
    buildId: TSI7545_BUILD_ID,
    transferOut: (data) => native.bulkTransferOut(epOut, data),
    async requestFrame(out, opts = {}) {
      await native.bulkTransferOut(epOut, out);
      return transferInFrame(opts);
    },
    transferInFrame,
    close: () => native.close(),
  };
}
