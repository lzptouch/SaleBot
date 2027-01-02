import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useRouter } from "@tarojs/taro";
import { useState } from "react";

import { ApiError } from "@/shared/api/clients";
import { bindWechatAccount } from "@/shared/auth/wechat";
import { saveSession } from "@/shared/auth/session";
import "@/styles/auth.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function BindPage() {
  const router = useRouter();
  const bindToken = decode(router.params.bind_token);
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [mfaNeeded, setMfaNeeded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const submit = async () => {
    if (!bindToken) {
      setError("微信授权已过期，请返回登录页重新发起登录");
      return;
    }
    if (!identifier.trim() || !password) {
      setError("请输入已有的 SaleBot 账号和密码");
      return;
    }
    setError("");
    setLoading(true);
    try {
      const session = await bindWechatAccount(bindToken, identifier.trim(), password, mfaCode.trim());
      saveSession(session);
      void Taro.reLaunch({ url: "/pages/mall/index" });
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "AUTH_MFA_REQUIRED") {
        setMfaNeeded(true);
        setError("该账号已启用 MFA，请输入动态验证码后再次提交");
      } else {
        setError(cause instanceof Error ? cause.message : "绑定失败，请稍后重试");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <View className="auth-page">
      <Text className="auth-title">绑定你的 SaleBot 账号</Text>
      <Text className="auth-subtitle">微信尚未绑定账号。请验证已有账号后继续，绑定关系仅用于当前小程序的快捷登录与微信支付。</Text>
      <View className="auth-card card">
        <Text className="auth-card-title">已有账号验证</Text>
        <View className="auth-field">
          <Text className="field-label">账号 / 手机号 / 邮箱</Text>
          <Input className="field-input" value={identifier} placeholder="请输入账号" onInput={(event) => setIdentifier(event.detail.value)} />
        </View>
        <View className="auth-field">
          <Text className="field-label">密码</Text>
          <Input className="field-input" value={password} password placeholder="请输入密码" onInput={(event) => setPassword(event.detail.value)} />
        </View>
        {mfaNeeded ? (
          <View className="auth-field">
            <Text className="field-label">MFA 动态验证码</Text>
            <Input className="field-input" value={mfaCode} type="number" maxlength={6} placeholder="6 位动态验证码" onInput={(event) => setMfaCode(event.detail.value)} />
          </View>
        ) : null}
        <View className="auth-actions">
          <Button className="primary-button" loading={loading} disabled={loading || !bindToken} onClick={() => void submit()}>
            验证并绑定
          </Button>
          <Button className="ghost-button" onClick={() => void Taro.reLaunch({ url: "/pages/login/index" })}>
            返回登录
          </Button>
        </View>
        {error ? <Text className="error-text auth-error">{error}</Text> : null}
        <Text className="auth-note">绑定票据 5 分钟内有效且只能使用一次。密码与验证码不会保存在本地。</Text>
      </View>
    </View>
  );
}
