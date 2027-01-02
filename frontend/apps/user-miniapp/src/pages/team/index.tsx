import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { createTeamOrder, getMyTeams, getTeamActivities } from "@/shared/api";
import type { TeamActivity, TeamFound } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { resolveDefaultAddressId } from "@/shared/address";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";

const STATUS_LABELS: Record<string, string> = {
  open: "拼团中",
  success: "已成团",
  failed: "未成团（已退款）",
  closed: "已关闭",
};

export default function TeamPage() {
  const [activities, setActivities] = useState<TeamActivity[]>([]);
  const [mine, setMine] = useState<TeamFound[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [a, m] = await Promise.all([getTeamActivities(), getMyTeams()]);
      setActivities(a.items || []);
      setMine(m.items || []);
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "拼团活动加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const openTeam = async (activity: TeamActivity) => {
    if (busy) return;
    setBusy(activity.id);
    setError("");
    try {
      const addressId = activity.product?.delivery_type === "physical" ? await resolveDefaultAddressId() : "";
      const result = await createTeamOrder({
        mode: "open",
        activity_id: activity.id,
        request_id: `mini-team-open-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        ...(addressId ? { address_id: addressId } : {}),
      });
      if (result.found?.id) {
        await Taro.navigateTo({ url: `/pages/team/found/index?id=${encodeURIComponent(result.found.id)}` });
      } else {
        await Taro.navigateTo({ url: `/pages/order/index?id=${encodeURIComponent(result.order.id)}` });
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "发起拼团失败");
    } finally {
      setBusy("");
    }
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">TEAM BUY</Text>
      <Text className="shop-title">拼团活动</Text>
      <Text className="commerce-subtitle">开团后邀请好友参团，人数达到即可成团</Text>
      {loading ? (
        <View className="loading-box"><Text>正在加载拼团…</Text></View>
      ) : (
        <>
          {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
          <Text className="section-caption">可开团活动</Text>
          {activities.length ? activities.map((activity) => (
            <View key={activity.id} className="card row-card">
              <View className="order-head">
                <Text className="order-no">{activity.status === "on" && activity.live ? "进行中" : "未开始/已结束"}</Text>
                <Text className="order-status">{activity.people_num} 人团</Text>
              </View>
              <Text className="profile-section-title" style={{ marginTop: "16px", marginBottom: "8px" }}>{activity.product?.title || "拼团商品"}</Text>
              <Text className="address-text">{activity.sku?.spec_text || "标准规格"} · 剩余 {activity.remaining_stock} 份</Text>
              <View className="order-actions">
                <Text className="detail-price" style={{ fontSize: "32px" }}>{formatPrice(activity.team_price)}</Text>
                <Button
                  className="mini-button is-primary"
                  loading={busy === activity.id}
                  disabled={Boolean(busy) || !activity.live || activity.remaining_stock <= 0}
                  onClick={() => void openTeam(activity)}
                >
                  发起拼团
                </Button>
              </View>
            </View>
          )) : <Text className="address-text">暂无进行中的拼团活动</Text>}

          <Text className="section-caption">我的拼团</Text>
          {mine.length ? mine.map((found) => (
            <View key={found.id} className="card row-card" onClick={() => void Taro.navigateTo({ url: `/pages/team/found/index?id=${encodeURIComponent(found.id)}` })}>
              <View className="order-head">
                <Text className="order-no">{found.activity?.product?.title || "拼团订单"}</Text>
                <Text className="order-status">{STATUS_LABELS[found.status] || found.status}</Text>
              </View>
              <Text className="address-text">已参团 {found.joined}/{found.need} 人 · 剩余 {found.remaining ?? Math.max(0, found.need - found.joined)} 人</Text>
              <View className="order-actions"><Text className="inline-link">查看拼团 ›</Text></View>
            </View>
          )) : <Text className="address-text">你还没有参与拼团</Text>}
        </>
      )}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
