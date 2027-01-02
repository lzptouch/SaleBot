import Taro from "@tarojs/taro";

import { publicRequest } from "../api/clients";
import type { SessionPayload, WechatLoginResponse } from "../api/types";
import { saveSession } from "./session";
import { getDeviceId } from "./device";

export async function startWechatLogin(): Promise<WechatLoginResponse> {
  const { code } = await Taro.login();
  if (!code) throw new Error("未获取到微信登录凭证，请重试");
  return publicRequest<WechatLoginResponse>("/api/v1/auth/wechat/mini/login", {
    method: "POST",
    data: { code, device_id: getDeviceId() },
  });
}

export async function bindWechatAccount(
  bindToken: string,
  identifier: string,
  password: string,
  mfaCode = "",
): Promise<SessionPayload> {
  return publicRequest<SessionPayload>("/api/v1/auth/wechat/mini/bind", {
    method: "POST",
    data: {
      bind_token: bindToken,
      identifier,
      password,
      device_id: getDeviceId(),
      ...(mfaCode ? { mfa_code: mfaCode } : {}),
    },
  });
}

export async function verifyWechatMfa(mfaToken: string, mfaCode: string): Promise<SessionPayload> {
  return publicRequest<SessionPayload>("/api/v1/auth/wechat/mini/mfa", {
    method: "POST",
    data: { mfa_token: mfaToken, mfa_code: mfaCode, device_id: getDeviceId() },
  });
}

export async function acceptWechatSession(payload: SessionPayload): Promise<void> {
  saveSession(payload);
}
