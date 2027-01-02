import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useState } from "react";

import { ApiError, loginWithPassword } from "@/shared/api/clients";
import { readSession, saveSession } from "@/shared/auth/session";
import { startWechatLogin } from "@/shared/auth/wechat";
import { PRIVACY_VERSION } from "@/shared/config";
import "@/styles/auth.scss";

export default function LoginPage() {
  const [agreed, setAgreed] = useState(false);
  const [loading, setLoading] = useState<"" | "wechat" | "password">("");
  const [error, setError] = useState("");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [mfaNeeded, setMfaNeeded] = useState(false);
  const [showPasswordLogin, setShowPasswordLogin] = useState(false);

  useLoad(() => {
    if (readSession()) {
      void Taro.reLaunch({ url: "/pages/mall/index" });
    }
  });

  const requireAgreement = (): boolean => {
    if (agreed) return true;
    setError("请先阅读并同意隐私说明后再继续");
    return false;
  };

  const rememberAgreement = () => {
    Taro.setStorageSync("salebot.miniapp.privacy_version", PRIVACY_VERSION);
  };

  const onWechatLogin = async () => {
    if (!requireAgreement() || loading) return;
    rememberAgreement();
    setError("");
    setLoading("wechat");
    try {
      const result = await startWechatLogin();
      if ("access_token" in result) {
        saveSession(result);
        void Taro.reLaunch({ url: "/pages/mall/index" });
        return;
      }
      if (result.status === "needs_binding") {
        void Taro.navigateTo({
          url: `/pages/bind/index?bind_token=${encodeURIComponent(result.bind_token)}`,
        });
        return;
      }
      void Taro.navigateTo({
        url: `/pages/mfa/index?mfa_token=${encodeURIComponent(result.mfa_token)}`,
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "微信登录失败，请稍后重试");
    } finally {
      setLoading("");
    }
  };

  const onPasswordLogin = async () => {
    if (!requireAgreement() || loading) return;
    if (!identifier.trim() || !password) {
      setError("请输入账号和密码");
      return;
    }
    rememberAgreement();
    setError("");
    setLoading("password");
    try {
      await loginWithPassword(identifier.trim(), password, mfaCode.trim());
      void Taro.reLaunch({ url: "/pages/mall/index" });
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "AUTH_MFA_REQUIRED") {
        setMfaNeeded(true);
        setError("该账号已启用 MFA，请输入动态验证码后重试");
      } else {
        setError(cause instanceof Error ? cause.message : "登录失败，请稍后重试");
      }
    } finally {
      setLoading("");
    }
  };

  const showPrivacy = () => {
    void Taro.showModal({
      title: "隐私说明",
      content:
        "SaleBot 仅在登录、咨询、下单和售后所必需的范围内收集账号、商品会话、订单与图片信息。微信身份仅用于登录绑定，服务端不会向客户端下发 session_key。可在“我的”中退出登录，后续版本将提供账号注销与隐私设置入口。",
      showCancel: false,
      confirmText: "我知道了",
    });
  };

  return (
    <View className="auth-page">
      <View className="auth-brand">
        <Text>SALEBOT</Text>
      </View>
      <Text className="auth-title">在微信里，继续你的 SaleBot 服务与购物</Text>
      <Text className="auth-subtitle">同一账号、同一订单、同一会话。当前为小程序首个可运行里程碑，交易与消息能力按阶段接入。</Text>

      <View className="auth-card card">
        <Text className="auth-card-title">登录 / 绑定账号</Text>
        <Button className="primary-button" loading={loading === "wechat"} disabled={!agreed || Boolean(loading)} onClick={() => void onWechatLogin()}>
          微信一键登录
        </Button>
        <Text className="auth-note">首次使用该微信会要求绑定已有 SaleBot 账号；不会自动创建新账号。</Text>

        <View className="auth-agreement" onClick={() => setAgreed((value) => !value)}>
          <View className={`auth-check ${agreed ? "is-checked" : ""}`}>
            <Text>{agreed ? "✓" : ""}</Text>
          </View>
          <Text>
            我已阅读并同意
            <Text className="privacy-link" onClick={(event) => { event.stopPropagation(); showPrivacy(); }}>《隐私说明》</Text>
            ，同意为登录与交易提供必要信息。
          </Text>
        </View>

        <View className="auth-divider">
          <Text>或</Text>
        </View>
        {!showPasswordLogin ? (
          <Button className="secondary-button" disabled={Boolean(loading)} onClick={() => setShowPasswordLogin(true)}>
            使用账号密码登录
          </Button>
        ) : (
          <>
            <View className="auth-field">
              <Text className="field-label">账号 / 手机号 / 邮箱</Text>
              <Input
                className="field-input"
                value={identifier}
                placeholder="请输入账号"
                onInput={(event) => setIdentifier(event.detail.value)}
              />
            </View>
            <View className="auth-field">
              <Text className="field-label">密码</Text>
              <Input
                className="field-input"
                value={password}
                password
                placeholder="请输入密码"
                onInput={(event) => setPassword(event.detail.value)}
              />
            </View>
            {mfaNeeded ? (
              <View className="auth-field">
                <Text className="field-label">MFA 动态验证码</Text>
                <Input
                  className="field-input"
                  value={mfaCode}
                  type="number"
                  maxlength={6}
                  placeholder="6 位动态验证码"
                  onInput={(event) => setMfaCode(event.detail.value)}
                />
              </View>
            ) : null}
            <View className="auth-actions">
              <Button className="primary-button" loading={loading === "password"} disabled={Boolean(loading)} onClick={() => void onPasswordLogin()}>
                账号密码登录
              </Button>
            </View>
          </>
        )}
        {error ? <Text className="error-text auth-error">{error}</Text> : null}
      </View>

      <Text className="auth-footer">当前为开发联调版本，真实支付与订阅消息需在完成微信商户/模板配置后启用。</Text>
    </View>
  );
}
