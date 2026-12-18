import type { DeviceIdentity, Transport } from "./types";
import { isErrorReply, parseEchoValue, parseIntField } from "./framing";

const DEFAULT_LINE_TIMEOUT_MS = 2000;

export async function sendExpect(
  transport: Transport,
  cmd: string,
  timeoutMs = DEFAULT_LINE_TIMEOUT_MS,
): Promise<string> {
  await transport.writeLine(cmd);
  return transport.readLine(timeoutMs);
}

/**
 * RDMN with one retry after ERROR (pcap wake-fail pattern).
 */
export async function rdmnWithRetry(transport: Transport): Promise<string> {
  let reply = await sendExpect(transport, "RDMN");
  if (isErrorReply(reply)) {
    reply = await sendExpect(transport, "RDMN");
  }
  return reply;
}

export async function identifyDevice(transport: Transport): Promise<DeviceIdentity> {
  const rdmn = await rdmnWithRetry(transport);
  const modelFromRdmn = parseEchoValue(rdmn, "RDMN")?.trim() || "AM520";

  const rdsn = await sendExpect(transport, "RDSN");
  const serial = parseEchoValue(rdsn, "RDSN")?.trim() || "UNKNOWN";

  const qfLine = await sendExpect(transport, "QF");
  const qeLine = await sendExpect(transport, "QE");
  const qcLine = await sendExpect(transport, "QC");
  const qoLine = await sendExpect(transport, "QO");

  const identifyLine = await sendExpect(transport, "IDENTIFY");
  const identify = identifyLine.trim() || "AM520-USBVCOM";

  const qoRaw = parseEchoValue(qoLine, "QO");
  const qo = parseIntField(qoRaw);

  return {
    model: modelFromRdmn.includes("AM520") ? "AM520" : modelFromRdmn,
    serial,
    identify,
    qo,
    qf: parseEchoValue(qfLine, "QF"),
    qe: parseEchoValue(qeLine, "QE"),
    qc: parseEchoValue(qcLine, "QC"),
  };
}

/**
 * Pure helper: QO NaN guard (C2).
 * Invalid / ERROR QO → minProbe = 0 so 3-ERROR fuse still works.
 */
export function qoToMinProbe(qo: number | null | undefined): number {
  return Number.isFinite(qo as number) ? (qo as number) : 0;
}

/**
 * Catalog stop decision (C2): stop when ll > minProbe AND consecutiveErrors >= 3,
 * or when ll > hardCap (99).
 */
export function shouldStopCatalog(opts: {
  nextLl: number;
  minProbe: number;
  consecutiveErrors: number;
  hardCap?: number;
}): boolean {
  const hardCap = opts.hardCap ?? 99;
  if (opts.nextLl > hardCap) return true;
  if (opts.nextLl > opts.minProbe && opts.consecutiveErrors >= 3) return true;
  return false;
}
