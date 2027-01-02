import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useRouter } from "@tarojs/taro";
import { useState } from "react";

import { saveSession } from "@/shared/auth/session";
import { verifyWechatMfa } from "@/shared/auth/wechat";
import "@/styles/auth.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function MfaPage() {
  const router = useRouter();
  const mfaToken = decode(router.params.mfa_token);
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const submit = async () => {
    if (!mfaToken) {
      setError("MFA 授权已过期，请返回登录页重新发起");
      return;
    }
    if (!/^\d{6}$/.test(code.trim())) {
      setError("请输入 6 位 MFA 动态验证码");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const session = await verifyWechatMfa(mfaToken, code.trim());
      saveSession(session);
      void Taro.reLaunch({ url: "/pages/mall/index" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "MFA 验证失败，请重新发起登录");
    } finally {
      setLoading(false);
    }
  };

  return (
    <View className="auth-page">
      <Text className="auth-title">完成 MFA 验证</Text>
      <Text className="auth-subtitle">该账号已启用多因素认证。输入身份验证器中的 6 位动态验证码，验证成功后才会签发登录会话。</Text>
      <View className="auth-card card">
        <View className="auth-field">
          <Text className="field-label">MFA 动态验证码</Text>
          <Input className="field-input" value={code} type="number" maxlength={6} placeholder="6 位动态验证码" onInput={(event) => setCode(event.detail.value)} />
        </View>
        <View className="auth-actions">
          <Button className="primary-button" loading={loading} disabled={loading || !mfaToken} onClick={() => void submit()}>
            验证并登录
          </Button>
          <Button className="ghost-button" onClick={() => void Taro.reLaunch({ url: "/pages/login/index" })}>
            返回登录
          </Button>
        </View>
        {error ? <Text className="error-text auth-error">{error}</Text> : null}
        <Text className="auth-note">验证票据一次性使用，5 分钟内有效。验证码错误后需要重新发起微信登录。</Text>
      </View>
    </View>
  );
}
