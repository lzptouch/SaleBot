import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useState } from "react";

import { getMemberLevels, getMemberProfile } from "@/shared/api";
import type { MemberLevel, MemberProfile } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

export default function MemberPage() {
  const [profile, setProfile] = useState<MemberProfile | null>(null);
  const [levels, setLevels] = useState<MemberLevel[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useLoad(async () => {
    if (!requireLogin()) return;
    try {
      const [member, allLevels] = await Promise.all([getMemberProfile(), getMemberLevels()]);
      setProfile(member);
      setLevels(allLevels.items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "会员信息加载失败");
    } finally {
      setLoading(false);
    }
  });

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载会员信息…</Text></View>;
  if (!profile) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "会员信息不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  const currentThreshold = profile.level?.growth_threshold || 0;
  const nextThreshold = profile.next_level?.growth_threshold || 0;
  const progress = nextThreshold > 0
    ? Math.max(0, Math.min(100, ((profile.growth_value - currentThreshold) / Math.max(1, nextThreshold - currentThreshold)) * 100))
    : 100;

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">MEMBERSHIP</Text>
      <Text className="shop-title">会员中心</Text>
      <Text className="commerce-subtitle">成长值、等级权益与消费累计</Text>
      <View className="member-hero">
        <Text className="member-level">{profile.level?.name || "普通会员"}</Text>
        <Text className="member-growth">{profile.growth_value} 成长值</Text>
        <View className="member-progress"><View className="member-progress__bar" style={{ width: `${progress}%` }} /></View>
        <Text className="member-next">
          {profile.next_level ? `距 ${profile.next_level.name} 还需 ${profile.next_level.gap} 成长值` : "已达到当前最高等级"}
        </Text>
        <Text className="member-next">累计消费 {formatPrice(profile.total_consume)} · 折扣 {Number(profile.level?.discount_rate || 1).toFixed(2)}</Text>
      </View>

      <View className="cart-entry-row">
        <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/member/sign/index" })}>每日签到</View>
        <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/account/points/index" })}>积分明细</View>
      </View>
      <View className="cart-entry-row">
        <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/account/coupons/index" })}>优惠券中心</View>
        <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/mall/index" })}>继续逛逛</View>
      </View>
      <View className="cart-entry-row">
        <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/member/luckdraw/index" })}>积分抽奖</View>
        <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/member/sign/index" })}>签到记录</View>
      </View>

      <Text className="section-caption">等级权益</Text>
      {(levels.length ? levels : profile.level ? [profile.level] : []).map((level) => (
        <View key={level.id} className="profile-section card" style={{ marginTop: "14px" }}>
          <View className="order-head" style={{ paddingBottom: "0", borderBottom: "0" }}>
            <Text className="profile-section-title" style={{ marginBottom: 0 }}>{level.name}</Text>
            <Text className="inline-link">成长值 {level.growth_threshold}</Text>
          </View>
          <Text className="address-text">折扣 {Number(level.discount_rate || 1).toFixed(2)}{level.id === profile.level?.id ? " · 当前等级" : ""}</Text>
          {level.benefits?.length ? <Text className="address-text">{level.benefits.join(" · ")}</Text> : null}
        </View>
      ))}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
