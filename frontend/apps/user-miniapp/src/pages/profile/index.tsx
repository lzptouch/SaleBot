import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { BottomNav } from "@/components/BottomNav";
import { getMe, getWechatBinding } from "@/shared/api";
import type { MeResponse, WechatBindingResponse } from "@/shared/api/types";
import { ApiError, logout } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/shop.scss";
import "@/styles/account.scss";

export default function ProfilePage() {
  const [me, setMe] = useState<MeResponse | null>(null);
  const [binding, setBinding] = useState<WechatBindingResponse["binding"]>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    setLoading(true);
    try {
      const [profile, wechat] = await Promise.all([getMe(), getWechatBinding()]);
      setMe(profile);
      setBinding(wechat.binding);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "账号信息加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const doLogout = async () => {
    const result = await Taro.showModal({
      title: "退出登录",
      content: "将清除本机小程序中的登录令牌，之后需要重新验证 SaleBot 账号。",
      confirmText: "退出",
    });
    if (!result.confirm) return;
    try {
      await logout();
    } catch {
      // logout 内部已经清理本地会话。
    }
    void Taro.reLaunch({ url: "/pages/login/index" });
  };

  return (
    <View className="page">
      <View className="shop-header">
        <View>
          <Text className="shop-eyebrow">ACCOUNT</Text>
          <Text className="shop-title">我的</Text>
          <Text className="shop-subtitle">账号、微信绑定与安全</Text>
        </View>
      </View>

      {loading && !me ? (
        <View className="loading-box"><Text>正在加载账号…</Text></View>
      ) : error && !me ? (
        <View className="card shop-notice">
          <Text className="error-text">{error}</Text>
          <Button className="secondary-button retry-button" onClick={() => void load()}>重新加载</Button>
        </View>
      ) : me ? (
        <>
          <View className="profile-hero card">
            <View className="profile-avatar"><Text>{(me.account.display_name || me.account.username || "S").slice(0, 1)}</Text></View>
            <View>
              <Text className="profile-name">{me.account.display_name || me.account.username}</Text>
              <Text className="profile-username">@{me.account.username}</Text>
            </View>
          </View>

          <View className="profile-section card">
            <Text className="profile-section-title">账号信息</Text>
            <View className="profile-line">
              <Text className="profile-line__label">手机号</Text>
              <Text className="profile-line__value">{me.account.phone || "未绑定"}</Text>
            </View>
            <View className="profile-line">
              <Text className="profile-line__label">邮箱</Text>
              <Text className="profile-line__value">{me.account.email || "未绑定"}</Text>
            </View>
            <View className="profile-line">
              <Text className="profile-line__label">账号角色</Text>
              <Text className="profile-line__value">{me.account.primary_role === "user" ? "普通用户" : me.account.primary_role}</Text>
            </View>
          </View>

          <View className="profile-section card">
            <Text className="profile-section-title">微信小程序</Text>
            <View className="profile-line">
              <Text className="profile-line__label">绑定状态</Text>
              <Text className="profile-line__value">{binding?.status === "on" ? "已绑定" : "未绑定"}</Text>
            </View>
            <View className="profile-line">
              <Text className="profile-line__label">微信身份</Text>
              <Text className="profile-line__value">{binding?.openid || "登录时绑定已有账号"}</Text>
            </View>
            <Text className="auth-note">为保护账号，解绑、注销与通知设置入口将在账户安全里程碑提供。</Text>
          </View>

          <View className="profile-actions">
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/member/index" })}>会员中心</Button>
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/orders/index" })}>我的订单</Button>
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/addresses/index" })}>收货地址</Button>
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/favorites/index" })}>我的收藏</Button>
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/seckill/index" })}>限时秒杀</Button>
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/after-sales/index" })}>我的售后</Button>
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/account/subscribe/index" })}>消息订阅</Button>
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/account/notifications/index" })}>通知设置</Button>
            <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: "/pages/account/security/index" })}>账号与安全</Button>
            <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/account/privacy/index" })}>隐私说明</Button>
            <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/help/index" })}>帮助中心</Button>
            <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/tickets/index" })}>我的工单</Button>
            <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/content/index" })}>发现与内容</Button>
            <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/team/index" })}>拼团活动</Button>
            <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/bargain/index" })}>砍价活动</Button>
            <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/distribution/index" })}>分销中心</Button>
            <Button className="ghost-button" onClick={() => void doLogout()}>退出登录</Button>
          </View>
          <Text className="profile-footer">SaleBot 小程序 M0 · 微信支付/退款后端已接入，客户端交易页面在后续里程碑补齐。</Text>
        </>
      ) : null}
      <BottomNav active="profile" />
    </View>
  );
}
