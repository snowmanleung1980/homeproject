/**
 * Partial decode of 512-byte `0x2020` record bodies.
 * Full channel→engineering-unit map is NOT complete (pcap medium/low).
 * Sentinel float ≈1e21 (hex 19 d7 58 62) = unused channel.
 */

import type { ChannelSample } from "./types";

/** IEEE754 float32 bits for ≈1e21 unused sentinel (pcap). */
export const SENTINEL_F32_BITS = 0x6258d719;
export const SENTINEL_APPROX = 1e21;

export function isSentinelFloat(bits: number): boolean {
  return bits === SENTINEL_F32_BITS;
}

export function decodeRecordBody(body: Uint8Array): ChannelSample {
  if (body.length < 512) {
    // Still attempt partial decode on shorter buffers in tests.
  }
  const view = new DataView(body.buffer, body.byteOffset, body.byteLength);
  const pairs: Array<{ value: number; flag: number; offset: number }> = [];

  // Dense (float32, u32 flag) pairs — walk as far as buffer allows.
  for (let offset = 0; offset + 8 <= body.length; offset += 8) {
    const bits = view.getUint32(offset, true);
    const flag = view.getUint32(offset + 4, true);
    if (isSentinelFloat(bits) && flag === 0) continue;
    const value = view.getFloat32(offset, true);
    // Skip near-sentinel magnitudes even if bits differ slightly
    if (!Number.isFinite(value) || Math.abs(value) >= SENTINEL_APPROX * 0.5) continue;
    pairs.push({ value, flag, offset });
  }

  // Heuristic from first record of log 0 in pcap analysis:
  // CO₂-like ~907, Temp°F-like ~74.9, humidity-like ~0.618 — order not guaranteed
  // across firmware; expose named fields only when flags match observed values.
  const sample: ChannelSample = { extras: [] };
  for (const p of pairs) {
    if (p.flag === 0x00010202 && sample.co2Ppm === undefined) {
      sample.co2Ppm = p.value;
    } else if (p.flag === 0x00010102 && sample.tempF === undefined) {
      sample.tempF = p.value;
    } else if (p.flag === 0x00010002 && sample.humidityLike === undefined) {
      sample.humidityLike = p.value;
    } else {
      sample.extras.push(p);
    }
  }
  return sample;
}
