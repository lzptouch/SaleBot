import { apiClient } from "../auth/authClient";
import { getDeviceId } from "../storage/tokenStore";

/**
 * 退出登录前解绑当前安装，避免账号切换后旧账号推送继续发到本设备。
 * 失败不阻断本地退出：下次登录会把同 install_id 的设备重新归属新账号。
 */
export async function unregisterCurrentInstall(): Promise<void> {
  try {
    const installId = await getDeviceId();
    await apiClient.delete(`/api/v1/mobile/devices/${encodeURIComponent(installId)}`);
  } catch {
    // 网络失败或会话已失效时仍允许本地退出。
  }
}
