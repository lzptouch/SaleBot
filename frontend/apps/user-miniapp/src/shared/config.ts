export const API_BASE_URL = (process.env.TARO_APP_API_BASE_URL || "http://127.0.0.1:8100").replace(/\/+$/, "");

export const STORAGE_KEYS = {
  session: "salebot.miniapp.session",
  device: "salebot.miniapp.device_id",
  privacy: "salebot.miniapp.privacy_version",
} as const;

export const PRIVACY_VERSION = "2027-01";
