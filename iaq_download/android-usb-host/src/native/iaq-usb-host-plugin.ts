/**
 * Capacitor TypeScript bindings for Kotlin IaqUsbHostPlugin.
 * Transport-only; protocol stays in @iaq/* modules.
 */

import { registerPlugin } from "@capacitor/core";

export interface UsbDeviceSummary {
  vendorId: number;
  productId: number;
  deviceName: string;
  productName?: string;
  hasPermission: boolean;
}

export interface OpenDeviceResult {
  handleId: string;
  vendorId: number;
  productId: number;
  productName?: string;
  interfaceNumber: number;
  endpointOut: number;
  endpointIn: number;
  maxPacket: number;
}

export interface IaqUsbHostPlugin {
  listDevices(): Promise<{ devices: UsbDeviceSummary[] }>;
  openDevice(opts: {
    vendorId: number;
    productId: number;
  }): Promise<OpenDeviceResult>;
  controlTransfer(opts: {
    handleId?: string;
    requestType: number;
    request: number;
    value: number;
    index: number;
    dataBase64?: string;
    timeoutMs?: number;
  }): Promise<{ bytesTransferred: number }>;
  bulkOut(opts: {
    handleId?: string;
    endpoint: number;
    dataBase64: string;
    timeoutMs?: number;
  }): Promise<{ bytesTransferred: number }>;
  bulkIn(opts: {
    handleId?: string;
    endpoint: number;
    maxLength: number;
    timeoutMs: number;
  }): Promise<{ dataBase64: string; bytesRead: number }>;
  clearHalt(opts: { handleId?: string; endpoint: number }): Promise<void>;
  close(opts?: { handleId?: string }): Promise<void>;
}

export const IaqUsbHost = registerPlugin<IaqUsbHostPlugin>("IaqUsbHost");

export function bytesToBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]!);
  return btoa(s);
}

export function base64ToBytes(b64: string): Uint8Array {
  const s = atob(b64);
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

/** FTDI vendor host-to-device bmRequestType (0x40). */
export const FTDI_BM_REQUEST_TYPE = 0x40;

export const FTDI_REQ = {
  RESET: 0,
  MODEM_CTRL: 1,
  FLOW_CTRL: 2,
  BAUD: 3,
  DATA: 4,
  LATENCY: 9,
} as const;

export const AM520_VID = 0x0403;
export const AM520_PID = 0x6001;
export const TSI7545_VID = 0x0894;
export const TSI7545_PID = 0x0008;
