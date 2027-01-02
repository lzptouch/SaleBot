import Taro from "@tarojs/taro";

import { STORAGE_KEYS } from "../config";
import type { SessionPayload, StoredSession } from "../api/types";

export function readSession(): StoredSession | null {
  try {
    const raw = Taro.getStorageSync(STORAGE_KEYS.session);
    if (!raw) return null;
    const session = JSON.parse(String(raw)) as StoredSession;
    if (!session.accessToken || !session.refreshToken || !session.account?.id) return null;
    if (session.refreshExpiresAt <= Date.now()) {
      clearSession();
      return null;
    }
    return session;
  } catch {
    clearSession();
    return null;
  }
}

export function saveSession(payload: SessionPayload): StoredSession {
  const session: StoredSession = {
    accessToken: payload.access_token,
    refreshToken: payload.refresh_token,
    refreshExpiresAt: Date.now() + Math.max(0, payload.refresh_expires_in) * 1000,
    account: payload.account,
    permissions: payload.permissions,
  };
  Taro.setStorageSync(STORAGE_KEYS.session, JSON.stringify(session));
  return session;
}

export function clearSession(): void {
  try {
    Taro.removeStorageSync(STORAGE_KEYS.session);
  } catch {
    // 本地清理失败不能阻塞退出流程。
  }
}

export function hasSession(): boolean {
  return readSession() !== null;
}
