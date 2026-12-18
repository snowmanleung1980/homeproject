/**
 * USB transport boundary for TSI 7545.
 *
 * Pass 3 (field): phone confirmed build 7545-inarm-20261207c — OUT of
 * `0200080000000700` (pcap RD 0x0007) succeeds; IN waits return **zero bytes**.
 * Pcap order: RD7 is the first app command (no POLL/SEL before it). So this is
 * not a wrong-opcode bug — Android host is not delivering bulk IN for vendor
 * 0894:0008. We now probe several open/handshake variants and surface which
 * one (if any) first yields IN bytes.
 */

import {
  EP_IN,
  EP_OUT,
  MAX_PACKET,
  TSI7545_PID,
  TSI7545_VID,
} from "./types";
import {
  FrameReassembler,
  encodePoll,
  encodeReadRegister,
  type Frame,
  isShortAck,
} from "./framing";
import {
  NativeUsbUnavailableError,
  tryOpenNativeTransport,
  type NativeBulkTransport,
} from "./native-bridge";
import { REG_SERIAL } from "./types";

/** Visible on phone status so we know which bundle is running. */
export const TSI7545_BUILD_ID = "7545-pass3-20261207d";

export type UsbDebugFn = (line: string) => void;

export type RequestMode = "prearm" | "post";

export interface RequestFrameOpts {
  timeoutMs?: number;
  acceptAck?: boolean;
  mode?: RequestMode;
  clearHaltBefore?: boolean;
  pollFirst?: boolean;
  /** transferIn length; default packet size (64). Try 512 on some Android stacks. */
  inLength?: number;
}

export interface OpenTransportOpts {
  resetDevice?: boolean;
  forceSelectConfiguration?: boolean;
  clearHaltOnOpen?: boolean;
  settleMs?: number;
  inLength?: number;
}

export interface BulkTransport {
  readonly kind: "webusb" | "native";
  readonly productName?: string;
  readonly buildId?: string;
  readonly usbDevice?: USBDevice;
  transferOut(data: Uint8Array): Promise<void>;
  requestFrame(out: Uint8Array, opts?: RequestFrameOpts): Promise<Frame>;
  transferInFrame(opts?: RequestFrameOpts): Promise<Frame>;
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
  openOpts: OpenTransportOpts = {},
): Promise<BulkTransport> {
  const log: UsbDebugFn = (line) => {
    const msg = `[${TSI7545_BUILD_ID}] ${line}`;
    console.info(msg);
    try {
      onDebug?.(msg);
    } catch {
      /* ignore */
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

  if (openOpts.resetDevice && typeof dev.reset === "function") {
    try {
      await dev.reset();
      log("resetDevice ok — re-open/selectConfiguration required");
      if (!dev.opened) await dev.open();
    } catch (err) {
      log(`resetDevice skipped: ${String(err)}`);
    }
  }

  const cfgValue =
    dev.configurations?.[0]?.configurationValue ??
    dev.configuration?.configurationValue ??
    1;

  if (dev.configuration === null || openOpts.forceSelectConfiguration) {
    try {
      await dev.selectConfiguration(cfgValue);
      log(`selectConfiguration(${cfgValue}) ok`);
    } catch (err) {
      log(`selectConfiguration(${cfgValue}) skipped: ${String(err)}`);
    }
  } else {
    log(`configuration already=${dev.configuration.configurationValue}`);
  }

  let eps = resolveBulkEndpoints(dev);
  log(
    `pre-claim resolve ${eps.source} iface=${eps.iface} OUT=${eps.outEp} IN=${eps.inEp} pkt=${eps.packetSize}`,
  );

  try {
    await dev.claimInterface(eps.iface);
    log(
      `claimInterface(${eps.iface}) ok claimed=${dev.configuration?.interfaces[eps.iface]?.claimed}`,
    );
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

  eps = resolveBulkEndpoints(dev);
  log(
    `post-claim resolve ${eps.source} iface=${eps.iface} OUT=${eps.outEp} IN=${eps.inEp} pkt=${eps.packetSize}`,
  );

  if (openOpts.clearHaltOnOpen && typeof dev.clearHalt === "function") {
    try {
      await dev.clearHalt("out", eps.outEp);
      await dev.clearHalt("in", eps.inEp);
      log(`clearHalt out=${eps.outEp} in=${eps.inEp} ok`);
    } catch (err) {
      log(`clearHalt on open failed: ${String(err)}`);
    }
  }

  const settle = openOpts.settleMs ?? 80;
  if (settle > 0) {
    await delay(settle);
    log(`settle ${settle}ms`);
  }

  const defaultInLen = openOpts.inLength ?? eps.packetSize;
  const reassembler = new FrameReassembler();
  let closed = false;
  let inFlight: Promise<USBInTransferResult> | null = null;

  const armIn = (length: number): Promise<USBInTransferResult> => {
    if (closed) return Promise.reject(new Error("transport closed"));
    const p = dev.transferIn(eps.inEp, length);
    inFlight = p;
    return p;
  };

  const takeInFlight = (length: number): Promise<USBInTransferResult> => {
    if (inFlight) {
      const p = inFlight;
      inFlight = null;
      return p;
    }
    return armIn(length);
  };

  const maybeClearHalt = async (): Promise<void> => {
    if (typeof dev.clearHalt !== "function") return;
    try {
      await dev.clearHalt("out", eps.outEp);
      await dev.clearHalt("in", eps.inEp);
      log(`clearHalt before RD out=${eps.outEp} in=${eps.inEp}`);
    } catch (err) {
      log(`clearHalt before RD failed: ${String(err)}`);
    }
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

  const collectFrame = async (
    opts: RequestFrameOpts,
    alreadyArmed: boolean,
    inLen: number,
  ): Promise<Frame> => {
    const timeoutMs = opts.timeoutMs ?? 12_000;
    const acceptAck = opts.acceptAck ?? false;
    const deadline = Date.now() + timeoutMs;
    reassembler.reset();

    if (!alreadyArmed) {
      armIn(inLen);
      log(`IN armed (read-only) ep=${eps.inEp} len=${inLen}`);
    }

    while (Date.now() < deadline) {
      const remaining = Math.max(50, deadline - Date.now());
      let result: USBInTransferResult;
      try {
        result = await withTimeout(takeInFlight(inLen), remaining, "bulk IN timeout");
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
        armIn(inLen);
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
        armIn(inLen);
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
      armIn(inLen);
    }
    log("framed wait exhausted");
    throw new Error("bulk IN timeout");
  };

  const transport: BulkTransport = {
    kind: "webusb",
    productName: dev.productName || "TSI 7545",
    buildId: TSI7545_BUILD_ID,
    usbDevice: dev,
    async transferOut(data: Uint8Array) {
      log(`OUT(raw) ${toHex(data)}`);
      await transferOut(data);
      log("OUT(raw) ok");
    },
    async requestFrame(out, opts = {}) {
      const mode: RequestMode = opts.mode ?? "prearm";
      const inLen = opts.inLength ?? defaultInLen;

      if (opts.clearHaltBefore) await maybeClearHalt();

      if (opts.pollFirst) {
        // Not required by Windows pcap before RD7, but try as Android warmup.
        const poll = encodePoll();
        log(`POLL warmup ${toHex(poll)}`);
        try {
          if (mode === "prearm") {
            armIn(inLen);
            await delay(0);
            await transferOut(poll);
            try {
              await collectFrame({ timeoutMs: 400, acceptAck: true }, true, inLen);
              log("POLL got reply");
            } catch {
              log("POLL no reply (ok)");
              inFlight = null; // abandon; next arm is fresh after close/reopen in probe
            }
          } else {
            await transferOut(poll);
            try {
              await collectFrame({ timeoutMs: 400, acceptAck: true }, false, inLen);
              log("POLL got reply");
            } catch {
              log("POLL no reply (ok)");
              inFlight = null;
            }
          }
        } catch (err) {
          log(`POLL warmup error: ${String(err)}`);
          inFlight = null;
        }
        await delay(50);
      }

      if (mode === "prearm") {
        armIn(inLen);
        log(`IN armed before OUT ep=${eps.inEp} len=${inLen}`);
        await delay(0);
        log(`OUT ${toHex(out)}`);
        await transferOut(out);
        log("OUT ok — waiting IN frame");
        return collectFrame(opts, true, inLen);
      }

      // OUT then IN (no pre-arm)
      log(`OUT-then-IN OUT ${toHex(out)}`);
      await transferOut(out);
      log("OUT ok — arming IN after OUT");
      return collectFrame(opts, false, inLen);
    },
    async transferInFrame(opts = {}) {
      const inLen = opts.inLength ?? defaultInLen;
      return collectFrame(opts, false, inLen);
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

/** Identify handshake strategies for Android vendor-bulk IN failures. */
export interface IdentifyProbeStrategy {
  name: string;
  open: OpenTransportOpts;
  request: RequestFrameOpts;
}

export const IDENTIFY_PROBE_STRATEGIES: IdentifyProbeStrategy[] = [
  // Safer first — resetDevice can drop the WebUSB handle on some Android OEMs.
  {
    name: "out-then-in-15s",
    open: { forceSelectConfiguration: true, settleMs: 100, clearHaltOnOpen: false },
    request: { mode: "post", timeoutMs: 15_000 },
  },
  {
    name: "clearhalt-prearm-12s",
    open: { settleMs: 100, clearHaltOnOpen: true, forceSelectConfiguration: true },
    request: { mode: "prearm", timeoutMs: 12_000, clearHaltBefore: true },
  },
  {
    name: "poll-then-prearm",
    open: { settleMs: 100, clearHaltOnOpen: true },
    request: { mode: "prearm", timeoutMs: 12_000, pollFirst: true, clearHaltBefore: true },
  },
  {
    name: "out-then-in-inlen512",
    open: { settleMs: 100, inLength: 512, forceSelectConfiguration: true },
    request: { mode: "post", timeoutMs: 12_000, inLength: 512, clearHaltBefore: true },
  },
  {
    name: "reset+clear+prearm-12s",
    open: {
      resetDevice: true,
      forceSelectConfiguration: true,
      clearHaltOnOpen: true,
      settleMs: 200,
    },
    request: { mode: "prearm", timeoutMs: 12_000, clearHaltBefore: false },
  },
];

/**
 * Open + probe RD 0x0007 with several strategies. Returns transport that already
 * consumed the first successful serial frame (caller should continue identify
 * from model/fw, or re-read serial).
 */
export async function openAndProbeIdentify(options?: {
  device?: USBDevice;
  onDebug?: UsbDebugFn;
  strategies?: IdentifyProbeStrategy[];
}): Promise<{ transport: BulkTransport; serialFrame: Frame; strategy: string }> {
  const log = options?.onDebug ?? (() => undefined);
  const usb = requireWebUsb();
  const dev =
    options?.device ??
    (await usb.requestDevice({
      filters: [{ vendorId: TSI7545_VID, productId: TSI7545_PID }],
    }));

  const strategies = options?.strategies ?? IDENTIFY_PROBE_STRATEGIES;
  const errors: string[] = [];

  for (const strat of strategies) {
    log(`[${TSI7545_BUILD_ID}] probe strategy=${strat.name}`);
    let transport: BulkTransport | null = null;
    try {
      // Ensure closed before reopen
      if (dev.opened) {
        try {
          await dev.close();
        } catch {
          /* ignore */
        }
        await delay(120);
      }
      transport = await openWebUsbTransport(dev, options?.onDebug, strat.open);
      const serialFrame = await transport.requestFrame(
        encodeReadRegister(REG_SERIAL),
        strat.request,
      );
      log(`[${TSI7545_BUILD_ID}] strategy OK: ${strat.name}`);
      return { transport, serialFrame, strategy: strat.name };
    } catch (err) {
      const msg = `${strat.name}: ${String(err)}`;
      errors.push(msg);
      log(`[${TSI7545_BUILD_ID}] strategy FAIL ${msg}`);
      if (transport) {
        try {
          await transport.close();
        } catch {
          /* ignore */
        }
      } else if (dev.opened) {
        try {
          await dev.close();
        } catch {
          /* ignore */
        }
      }
      await delay(200);
    }
  }

  throw new Error(
    `all identify probes failed (pcap RD7 first/correct). Last: ${errors[errors.length - 1] || "none"}`,
  );
}

export async function openTsi7545Transport(options?: {
  preferNative?: boolean;
  device?: USBDevice;
  onDebug?: UsbDebugFn;
}): Promise<BulkTransport> {
  if (options?.preferNative) {
    return wrapNative(await tryOpenNativeTransport());
  }

  try {
    return await openWebUsbTransport(options?.device, options?.onDebug, {
      forceSelectConfiguration: true,
      settleMs: 100,
    });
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
  const transferInFrame = async (opts: RequestFrameOpts = {}): Promise<Frame> => {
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
