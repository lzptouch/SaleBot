import * as Crypto from "expo-crypto";

import type { StoredSession, TokenStore } from "../auth/types";
import { readSecureValue, removeSecureValue, writeSecureValue } from "./secureValue";

const SESSION_KEY = "salebot.mobile.session";
const DEVICE_KEY = "salebot.mobile.device_id";
let deviceIdPromise: Promise<string> | null = null;

export function getDeviceId(): Promise<string> {
  if (!deviceIdPromise) {
    deviceIdPromise = readSecureValue(DEVICE_KEY).then(async (existing) => {
      if (existing) return existing;
      const generated = Crypto.randomUUID();
      await writeSecureValue(DEVICE_KEY, generated);
      return generated;
    });
  }
  return deviceIdPromise;
}

/**
 * 原生端令牌只进 Keychain/Keystore。
 * Web 端仅用于本地预览，使用 localStorage；正式上架形态不依赖浏览器存储。
 */
export const tokenStore: TokenStore = {
  async get() {
    const raw = await readSecureValue(SESSION_KEY);
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw) as StoredSession;
      if (!parsed.accessToken || !parsed.refreshToken) return null;
      return parsed;
    } catch {
      await removeSecureValue(SESSION_KEY);
      return null;
    }
  },
  async set(session) {
    await writeSecureValue(SESSION_KEY, JSON.stringify(session));
  },
  async clear() {
    await removeSecureValue(SESSION_KEY);
  },
};
