import { Platform } from "react-native";

import { apiClient } from "../auth/authClient";
import { getDeviceId } from "../storage/tokenStore";
import { getPrivacyConsent } from "./consent";

/**
 * 登录/会话恢复后把本机已经同意过的隐私政策版本同步到服务端回执。
 * 本地同意记录仍是启动门禁的事实来源；同步失败不阻断登录，下次恢复会重试。
 */
export async function syncPrivacyConsent(): Promise<void> {
  const consent = await getPrivacyConsent();
  if (!consent) return;
  const installId = await getDeviceId();
  await apiClient.post("/api/v1/mobile/privacy-consent", {
    install_id: installId,
    version: consent.version,
    accepted_at: consent.acceptedAt,
    source: Platform.OS === "ios" || Platform.OS === "android" ? "mobile" : Platform.OS,
  });
}
