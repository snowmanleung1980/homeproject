/**
 * USB transport boundary for TSI 7545.
 *
 * Prefer pure WebUSB (Chrome Android + OTG). If claim/transfer fails or
 * WebUSB is unavailable for vendor bulk, fall through to the Capacitor /
 * native USB Host stub in `native-bridge.ts`.
 *
 * Field (HP phone): continuous background transferIn + transferOut on the SAME
 * endpoint number (pcap IN/OUT both #2) still yielded `bulk IN timeout` even
 * though the rebuilt bundle was served. AM520 works with a background pump
 * because its FTDI IN=#1 and OUT=#2 differ. Here we arm one IN URB, then OUT,
 * then await that IN (and only arm further INs for multi-packet frames).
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

/** Visible on phone status so we know which bundle is running. */
export const TSI7545_BUILD_ID = "7545-inarm-20261207c";

export type UsbDebugFn = (line: string) => void;

export interface BulkTransport {
  readonly kind: "webusb" | "native";
  readonly productName?: string;
  readonly buildId?: string;
  transferOut(data: Uint8Array): Promise<void>;
  /**
   * Preferred identify/RD path: submit IN first, then OUT, then collect frame.
   * Avoids shared-EP# deadlock from a continuous IN pump.
   */
  requestFrame(
    out: Uint8Array,
    opts?: { timeoutMs?: number; acceptAck?: boolean },
  ): Promise<Frame>;
  /** Read-only collect (optional ACK drain). Prefer requestFrame after a command. */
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
  source: string;
}

function toHex(bytes: Uint8Array, max = 24): string {
  const slice = bytes.subarray(0, max);
  const hex = [...slice].map((b) => b.toString(16).padStart(2, "0")).join("");
  return bytes.length > max ? `${hex}…(${bytes.length}B)` : `${hex}(${bytes.length}B)`;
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
      source: "fallback-no-config",
    };
  }

  for (const iface of cfg.interfaces) {
    // Prefer currently selected alternate when browser exposes it.
    const preferred: USBAlternateInterface[] = [];
    if (iface.alternate) preferred.push(iface.alternate);
    for (const alt of iface.alternates) preferred.push(alt);

    for (const alt of preferred) {
      if (alt.interfaceClass !== 0xff && alt.interfaceClass !== 0x00) continue;
      const out = alt.endpoints.find((e) => e.type === "bulk" && e.direction === "out");
      const inn = alt.endpoints.find((e) => e.type === "bulk" && e.direction === "in");
      if (out && inn) {
        return {
          iface: iface.interfaceNumber,
          alternateSetting: alt.alternateSetting,
          outEp: out.endpointNumber & 0x7f,
          inEp: inn.endpointNumber & 0x7f,
          packetSize: Math.max(out.packetSize || 0, inn.packetSize || 0, MAX_PACKET),
          source: `iface${iface.interfaceNumber}/alt${alt.alternateSetting}/class=0x${alt.interfaceClass.toString(16)}`,
        };
      }
    }
  }

  const iface0 = cfg.interfaces[0]!;
  const alt0 = iface0.alternate ?? iface0.alternates[0];
  return {
    iface: iface0.interfaceNumber,
    alternateSetting: alt0?.alternateSetting ?? 0,
    outEp: EP_OUT & 0x7f,
    inEp: EP_IN & 0x7f,
    packetSize: MAX_PACKET,
    source: "fallback-pcap-02-82",
  };
}

function delay(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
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

export async function openWebUsbTransport(
  device?: USBDevice,
  onDebug?: UsbDebugFn,
): Promise<BulkTransport> {
  const log: UsbDebugFn = (line) => {
    const msg = `[${TSI7545_BUILD_ID}] ${line}`;
    console.info(msg);
    try {
      onDebug?.(msg);
    } catch {
      /* ignore UI logger failures */
    }
  };

  const usb = requireWebUsb();
  const dev =
    device ??
    (await usb.requestDevice({
      filters: [{ vendorId: TSI7545_VID, productId: TSI7545_PID }],
    }));

  log(
    `open vid=${dev.vendorId.toString(16)} pid=${dev.productId.toString(16)} name=${dev.productName || "?"} opened=${dev.opened}`,
  );

  if (!dev.opened) await dev.open();
  if (dev.configuration === null) {
    await dev.selectConfiguration(1);
    log("selectConfiguration(1) ok");
  } else {
    log(`configuration already=${dev.configuration.configurationValue}`);
  }

  // Claim first (endpoints often only meaningful after claim on Android).
  let eps = resolveBulkEndpoints(dev);
  log(`pre-claim resolve ${eps.source} iface=${eps.iface} OUT=${eps.outEp} IN=${eps.inEp} pkt=${eps.packetSize}`);

  try {
    await dev.claimInterface(eps.iface);
    log(`claimInterface(${eps.iface}) ok claimed=${dev.configuration?.interfaces[eps.iface]?.claimed}`);
  } catch (err) {
    await safeCloseDevice(dev);
    throw new WebUsbUnavailableError(
      `claimInterface(${eps.iface}) 失敗 — vendor bulk 在此瀏覽器可能不可用: ${String(err)}`,
    );
  }

  try {
    if (typeof dev.selectAlternateInterface === "function") {
      await dev.selectAlternateInterface(eps.iface, eps.alternateSetting);
      log(`selectAlternateInterface(${eps.iface},${eps.alternateSetting}) ok`);
    } else {
      log("selectAlternateInterface not present");
    }
  } catch (err) {
    log(`selectAlternateInterface skipped: ${String(err)}`);
  }

  // Re-resolve AFTER claim/alt — use live alternate endpoints if exposed.
  eps = resolveBulkEndpoints(dev);
  log(`post-claim resolve ${eps.source} iface=${eps.iface} OUT=${eps.outEp} IN=${eps.inEp} pkt=${eps.packetSize}`);

  // Do NOT clearHalt on a fresh claim — field retry still timed out with clearHalt
  // and it can disturb some vendor stacks before the first RD.

  const reassembler = new FrameReassembler();
  let closed = false;
  /** At most one in-flight IN promise (shared EP# with OUT). */
  let inFlight: Promise<USBInTransferResult> | null = null;

  const armIn = (): Promise<USBInTransferResult> => {
    if (closed) return Promise.reject(new Error("transport closed"));
    const p = dev.transferIn(eps.inEp, eps.packetSize);
    inFlight = p;
    return p;
  };

  const takeInFlight = (): Promise<USBInTransferResult> => {
    if (inFlight) {
      const p = inFlight;
      inFlight = null;
      return p;
    }
    return armIn();
  };

  const collectFrame = async (
    opts: { timeoutMs?: number; acceptAck?: boolean },
    alreadyArmed: boolean,
  ): Promise<Frame> => {
    const timeoutMs = opts.timeoutMs ?? 8000;
    const acceptAck = opts.acceptAck ?? false;
    const deadline = Date.now() + timeoutMs;
    reassembler.reset();

    if (!alreadyArmed) {
      armIn();
      log(`IN armed (read-only) ep=${eps.inEp}`);
    }

    while (Date.now() < deadline) {
      const remaining = Math.max(50, deadline - Date.now());
      let result: USBInTransferResult;
      try {
        result = await withTimeout(takeInFlight(), remaining, "bulk IN timeout");
      } catch (err) {
        log(`IN wait failed: ${String(err)} (no bytes)`);
        throw err;
      }

      if (result.status === "stall") {
        log("IN stall — clearHalt(in) then re-arm");
        try {
          if (typeof dev.clearHalt === "function") await dev.clearHalt("in", eps.inEp);
        } catch (e) {
          log(`clearHalt(in) fail: ${String(e)}`);
        }
        armIn();
        continue;
      }

      if (result.status !== "ok" || !result.data) {
        throw new Error(`bulk IN status=${result.status}`);
      }

      const chunk = new Uint8Array(
        result.data.buffer,
        result.data.byteOffset,
        result.data.byteLength,
      );
      log(`IN bytes=${chunk.byteLength} ${toHex(chunk)}`);

      if (!chunk.byteLength) {
        // ZLP — arm again
        armIn();
        continue;
      }

      const frames = reassembler.push(chunk);
      for (const frame of frames) {
        if (isShortAck(frame.raw) && !acceptAck) {
          log(`skip short ACK len=${frame.length} status=${frame.status}`);
          continue;
        }
        log(
          `frame cmd=0x${frame.cmd.toString(16)} len=${frame.length} status=${frame.status} reg=${frame.reg !== undefined ? "0x" + frame.reg.toString(16) : "-"}`,
        );
        return frame;
      }

      // Need more URB packets for this frame — arm next IN only now.
      armIn();
    }
    log("framed wait exhausted");
    throw new Error("bulk IN timeout");
  };

  const transferOut = async (data: Uint8Array): Promise<void> => {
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
  };

  const transport: BulkTransport = {
    kind: "webusb",
    productName: dev.productName || "TSI 7545",
    buildId: TSI7545_BUILD_ID,
    async transferOut(data: Uint8Array) {
      log(`OUT(raw) ${toHex(data)}`);
      await transferOut(data);
      log("OUT(raw) ok");
    },
    async requestFrame(out, opts = {}) {
      // Arm IN first so shared EP#2 does not race; then OUT (pcap: RD then response).
      armIn();
      log(`IN armed before OUT ep=${eps.inEp}`);
      await delay(0);
      log(`OUT ${toHex(out)}`);
      await transferOut(out);
      log("OUT ok — waiting IN frame");
      return collectFrame(opts, true);
    },
    async transferInFrame(opts = {}) {
      return collectFrame(opts, false);
    },
    async close() {
      closed = true;
      inFlight = null;
      try {
        await dev.releaseInterface(eps.iface);
      } catch {
        /* ignore */
      }
      await safeCloseDevice(dev);
      log("closed");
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
 */
export async function openTsi7545Transport(options?: {
  preferNative?: boolean;
  device?: USBDevice;
  onDebug?: UsbDebugFn;
}): Promise<BulkTransport> {
  if (options?.preferNative) {
    return wrapNative(await tryOpenNativeTransport());
  }

  try {
    return await openWebUsbTransport(options?.device, options?.onDebug);
  } catch (webErr) {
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
  const transferInFrame = async (opts: {
    timeoutMs?: number;
    acceptAck?: boolean;
  } = {}): Promise<Frame> => {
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
  };

  return {
    kind: "native",
    productName: native.productName,
    buildId: TSI7545_BUILD_ID,
    transferOut: (data) => native.bulkTransferOut(EP_OUT, data),
    async requestFrame(out, opts = {}) {
      await native.bulkTransferOut(EP_OUT, out);
      return transferInFrame(opts);
    },
    transferInFrame,
    close: () => native.close(),
  };
}
