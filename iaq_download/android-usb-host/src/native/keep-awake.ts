/**
 * KeepAwake during long downloads (plan §0 R3.2).
 */

import { KeepAwake } from "@capacitor-community/keep-awake";

export async function withKeepAwake<T>(fn: () => Promise<T>): Promise<T> {
  try {
    await KeepAwake.keepAwake();
  } catch {
    /* web preview / plugin missing — continue */
  }
  try {
    return await fn();
  } finally {
    try {
      await KeepAwake.allowSleep();
    } catch {
      /* ignore */
    }
  }
}
