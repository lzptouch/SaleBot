import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter, useShareAppMessage } from "@tarojs/taro";
import { useCallback, useState } from "react";

import {
  closeBargain,
  createBargainOrder,
  getBargainLaunch,
  knifeBargain,
} from "@/shared/api";
import type { BargainLaunch } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { resolveDefaultAddressId } from "@/shared/address";
import { requireLogin } from "@/shared/auth/guard";
import { readSession } from "@/shared/auth/session";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

const STATUS_LABELS: Record<string, string> = {
  ongoing: "砍价中",
  success: "已砍到底价",
  expired: "已过期",
  closed: "已关闭",
};

export default function BargainLaunchPage() {
  const router = useRouter();
  const launchId = decode(router.params.id);
  const [launch, setLaunch] = useState<BargainLaunch | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useShareAppMessage(() => ({
    title: `帮我砍一刀：${launch?.bargain?.product?.title || "砍价商品"}`,
    path: `/pages/bargain/launch/index?id=${encodeURIComponent(launchId)}`,
  }));

  const load = useCallback(async () => {
    if (!launchId) {
      setError("缺少砍价编号");
      setLoading(false);
      return;
    }
    try {
      setLaunch(await getBargainLaunch(launchId));
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "砍价信息加载失败");
    } finally {
      setLoading(false);
    }
  }, [launchId]);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const knife = async () => {
    if (!launch || busy) return;
    setBusy("knife");
    setError("");
    try {
      const result = await knifeBargain(launch.id);
      setLaunch(result);
      void Taro.showToast({ title: `助力成功，砍掉 ${formatPrice(result.cut_amount || 0)}`, icon: "none" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "助力失败");
    } finally {
      setBusy("");
    }
  };

  const close = async () => {
    if (!launch || busy) return;
    const result = await Taro.showModal({ title: "关闭砍价", content: "确认关闭本次砍价吗？", confirmText: "关闭" });
    if (!result.confirm) return;
    setBusy("close");
    try {
      setLaunch(await closeBargain(launch.id));
      void Taro.showToast({ title: "已关闭砍价", icon: "success" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "关闭失败");
    } finally {
      setBusy("");
    }
  };

  const order = async () => {
    if (!launch || busy) return;
    setBusy("order");
    setError("");
    try {
      const addressId = launch.bargain?.product?.delivery_type === "physical" ? await resolveDefaultAddressId() : "";
      const created = await createBargainOrder(
        launch.id,
        `mini-bargain-order-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        addressId,
      );
      await Taro.navigateTo({ url: `/pages/order/index?id=${encodeURIComponent(created.order.id)}` });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "砍价下单失败");
    } finally {
      setBusy("");
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载砍价进度…</Text></View>;
  if (!launch) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "砍价记录不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  const isOwner = readSession()?.account.id === launch.account_id;
  const isOngoing = launch.status === "ongoing" && !launch.expired;
  const product = launch.bargain?.product;
  const remaining = launch.remaining_amount ?? Math.max(0, (launch.bargain?.floor_price || 0) - launch.current_price);

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">BARGAIN DETAIL</Text>
      <Text className="shop-title">{STATUS_LABELS[launch.status] || launch.status}</Text>
      <Text className="commerce-subtitle">{product?.title || "砍价商品"} · {launch.bargain?.sku?.spec_text || "标准规格"}</Text>
      <View className="member-hero">
        <Text className="member-level">当前价</Text>
        <Text className="member-growth">{formatPrice(launch.current_price)}</Text>
        <Text className="member-next">底价 {formatPrice(launch.bargain?.floor_price || 0)} · 还差 {formatPrice(remaining)}</Text>
        <Text className="member-next">已有 {launch.knife_count ?? launch.knives?.length ?? 0} 位好友助力 · 截止 {launch.expire_at?.slice(0, 16).replace("T", " ") || "—"}</Text>
      </View>
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <View className="card row-card">
        <Text className="profile-section-title" style={{ marginBottom: "12px" }}>助力记录</Text>
        {(launch.knives || []).length ? (launch.knives || []).map((knife) => (
          <View key={knife.id} className="summary-line">
            <Text>好友助力</Text>
            <Text style={{ color: "#059669", fontWeight: "700" }}>-{formatPrice(knife.amount)}</Text>
          </View>
        )) : <Text className="address-text">还没有好友助力，邀请好友来砍价吧</Text>}
      </View>
      <View className="profile-actions">
        {isOngoing && !isOwner ? (
          <Button className="primary-button" loading={busy === "knife"} disabled={Boolean(busy)} onClick={() => void knife()}>帮 TA 砍一刀</Button>
        ) : null}
        {isOngoing && isOwner ? <Button className="primary-button" openType="share">邀请好友助力</Button> : null}
        {launch.status === "success" && isOwner ? (
          <Button className="primary-button" loading={busy === "order"} disabled={Boolean(busy)} onClick={() => void order()}>按底价下单</Button>
        ) : null}
        {isOngoing && isOwner ? (
          <Button className="ghost-button" loading={busy === "close"} disabled={Boolean(busy)} onClick={() => void close()}>关闭砍价</Button>
        ) : null}
        <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/bargain/index" })}>砍价活动</Button>
      </View>
      <Text className="profile-footer">砍价订单需在有效期内完成支付；奖励与助力次数以服务端规则为准。</Text>
    </View>
  );
}
