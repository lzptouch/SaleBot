import Constants from "expo-constants";
import { Platform } from "react-native";

import { ApiClient } from "../api/client";
import { getDeviceId, tokenStore } from "../storage/tokenStore";

const apiBaseUrl = (process.env.EXPO_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8100").replace(/\/+$/, "");
const wsBaseUrl = (process.env.EXPO_PUBLIC_WS_BASE_URL
  ?? apiBaseUrl.replace(/^https:/, "wss:").replace(/^http:/, "ws:")).replace(/\/+$/, "");

export const apiClient = new ApiClient({
  baseUrl: apiBaseUrl,
  tokenStore,
  getDeviceId,
  platform: Platform.OS,
  appVersion: Constants.expoConfig?.version ?? "0.1.0",
});

export const apiBaseUrlForDisplay = apiBaseUrl;

export function buildWsUrl(ticket: string): string {
  return `${wsBaseUrl}/ws?app=user&ticket=${encodeURIComponent(ticket)}`;
}

export function resolveApiUrl(url?: string | null): string {
  if (!url) return "";
  if (/^[a-z][a-z0-9+.-]*:/i.test(url)) return url;
  return `${apiBaseUrl}${url.startsWith("/") ? "" : "/"}${url}`;
}
