/**
 * Capacitor / Android USB Host boundary for TSI 7545.
 *
 * Pure WebUSB may work for vendor bulk on Chrome Android — try that first
 * (`transport.ts`). If claimInterface / transferIn is unstable on the field
 * phone, wire this stub to a Capacitor plugin that calls UsbManager +
 * bulkTransfer.
 *
 * This module intentionally throws until a native plugin is bound, so the
 * field path fails loudly with a clear next step instead of silent no-ops.
 */

export interface NativeBulkTransport {
  readonly productName?: string;
  bulkTransferOut(endpoint: number, data: Uint8Array): Promise<void>;
  bulkTransferIn(endpoint: number, maxLength: number, timeoutMs: number): Promise<Uint8Array>;
  close(): Promise<void>;
}

export class NativeUsbUnavailableError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "NativeUsbUnavailableError";
  }
}

export interface CapacitorUsbPlugin {
  /** Request permission + open VID:PID 0894:0008. */
  openDevice(opts: { vendorId: number; productId: number }): Promise<{ productName?: string }>;
  bulkOut(opts: { endpoint: number; dataBase64: string }): Promise<void>;
  bulkIn(opts: {
    endpoint: number;
    maxLength: number;
    timeoutMs: number;
  }): Promise<{ dataBase64: string }>;
  close(): Promise<void>;
}

declare global {
  interface Window {
    /** Injected by future Capacitor shell / Custom Tabs helper. */
    __IAQ_NATIVE_USB__?: CapacitorUsbPlugin;
  }
}

function bytesToBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]!);
  return btoa(s);
}

function base64ToBytes(b64: string): Uint8Array {
  const s = atob(b64);
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

/**
 * Attempt to open native USB Host via injected plugin.
 * Returns a transport compatible with `transport.wrapNative`.
 */
export async function tryOpenNativeTransport(): Promise<NativeBulkTransport> {
  const plugin =
    (typeof window !== "undefined" ? window.__IAQ_NATIVE_USB__ : undefined) ??
    undefined;

  if (!plugin) {
    throw new NativeUsbUnavailableError(
      "原生 USB Host 未綁定。請用 WebUSB，或在 Capacitor 注入 window.__IAQ_NATIVE_USB__（UsbManager bulk）。",
    );
  }

  const opened = await plugin.openDevice({ vendorId: 0x0894, productId: 0x0008 });

  return {
    productName: opened.productName ?? "TSI 7545 (native)",
    async bulkTransferOut(endpoint, data) {
      await plugin.bulkOut({ endpoint, dataBase64: bytesToBase64(data) });
    },
    async bulkTransferIn(endpoint, maxLength, timeoutMs) {
      const res = await plugin.bulkIn({ endpoint, maxLength, timeoutMs });
      return base64ToBytes(res.dataBase64);
    },
    async close() {
      await plugin.close();
    },
  };
}

/**
 * Merge / Capacitor checklist (field APK path):
 * 1. Add `@capacitor/android` shell around this Vite app.
 * 2. Implement plugin methods above with Android `UsbManager` + `UsbDeviceConnection.bulkTransfer`.
 * 3. Assign `window.__IAQ_NATIVE_USB__ = plugin` before UI connect.
 * 4. Keep protocol modules (`framing` / `catalog` / `download` / `csv`) unchanged.
 */
export const NATIVE_BRIDGE_CONTRACT = {
  globalName: "__IAQ_NATIVE_USB__",
  vid: 0x0894,
  pid: 0x0008,
  endpoints: { out: 0x02, in: 0x82, maxPacket: 64 },
} as const;
