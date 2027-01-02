import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getBargainActivities, getMyBargains, sponsorBargain } from "@/shared/api";
import type { BargainActivity, BargainLaunch } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";

const STATUS_LABELS: Record<string, string> = {
  ongoing: "砍价中",
  success: "已砍到底价",
  expired: "已过期",
  closed: "已关闭",
};

export default function BargainPage() {
  const [activities, setActivities] = useState<BargainActivity[]>([]);
  const [mine, setMine] = useState<BargainLaunch[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [a, m] = await Promise.all([getBargainActivities(), getMyBargains()]);
      setActivities(a.items || []);
      setMine(m.items || []);
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "砍价活动加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const sponsor = async (activity: BargainActivity) => {
    if (busy) return;
    setBusy(activity.id);
    setError("");
    try {
      const launch = await sponsorBargain(activity.id, `mini-bargain-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);
      await Taro.navigateTo({ url: `/pages/bargain/launch/index?id=${encodeURIComponent(launch.id)}` });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "发起砍价失败");
    } finally {
      setBusy("");
    }
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">BARGAIN</Text>
      <Text className="shop-title">砍价活动</Text>
      <Text className="commerce-subtitle">发起后邀请好友助力，砍到底价即可下单</Text>
      {loading ? (
        <View className="loading-box"><Text>正在加载砍价活动…</Text></View>
      ) : (
        <>
          {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
          <Text className="section-caption">可发起活动</Text>
          {activities.length ? activities.map((activity) => (
            <View key={activity.id} className="card row-card">
              <View className="order-head">
                <Text className="order-no">{activity.live ? "进行中" : "未开始/已结束"}</Text>
                <Text className="order-status">底价 {formatPrice(activity.floor_price)}</Text>
              </View>
              <Text className="profile-section-title" style={{ marginTop: "16px", marginBottom: "8px" }}>{activity.product?.title || "砍价商品"}</Text>
              <Text className="address-text">{activity.sku?.spec_text || "标准规格"} · 起始价 {formatPrice(activity.start_price)} · 需 {activity.limit_count} 人助力</Text>
              <View className="order-actions">
                <Button className="mini-button is-primary" loading={busy === activity.id} disabled={Boolean(busy) || !activity.live} onClick={() => void sponsor(activity)}>发起砍价</Button>
              </View>
            </View>
          )) : <Text className="address-text">暂无进行中的砍价活动</Text>}

          <Text className="section-caption">我的砍价</Text>
          {mine.length ? mine.map((launch) => (
            <View key={launch.id} className="card row-card" onClick={() => void Taro.navigateTo({ url: `/pages/bargain/launch/index?id=${encodeURIComponent(launch.id)}` })}>
              <View className="order-head">
                <Text className="order-no">{launch.bargain?.product?.title || "砍价商品"}</Text>
                <Text className="order-status">{STATUS_LABELS[launch.status] || launch.status}</Text>
              </View>
              <Text className="address-text">当前价 {formatPrice(launch.current_price)} · 已砍 {launch.knife_count || 0} 刀</Text>
            </View>
          )) : <Text className="address-text">你还没有发起砍价</Text>}
        </>
      )}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
