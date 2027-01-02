import Taro from "@tarojs/taro";

import { STORAGE_KEYS } from "../config";

export function getDeviceId(): string {
  try {
    const existing = String(Taro.getStorageSync(STORAGE_KEYS.device) || "");
    if (existing.length >= 8) return existing;
  } catch {
    // 继续生成新的安装标识。
  }
  const generated = `mnp-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
  try {
    Taro.setStorageSync(STORAGE_KEYS.device, generated);
  } catch {
    // 存储不可用时仍返回本次会话内可用的标识。
  }
  return generated;
}
