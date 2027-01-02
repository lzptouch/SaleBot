import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter, useShareAppMessage } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { createTeamOrder, getTeamFound } from "@/shared/api";
import type { TeamFound } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { resolveDefaultAddressId } from "@/shared/address";
import { requireLogin } from "@/shared/auth/guard";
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
  open: "拼团中",
  success: "已成团",
  failed: "未成团（已退款）",
  closed: "已关闭",
};

export default function TeamFoundPage() {
  const router = useRouter();
  const foundId = decode(router.params.id);
  const [found, setFound] = useState<TeamFound | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useShareAppMessage(() => ({
    title: `${found?.activity?.product?.title || "拼团商品"} · 差 ${found?.remaining ?? "几"} 人成团`,
    path: `/pages/team/found/index?id=${encodeURIComponent(foundId)}`,
  }));

  const load = useCallback(async () => {
    if (!foundId) {
      setError("缺少拼团编号");
      setLoading(false);
      return;
    }
    try {
      setFound(await getTeamFound(foundId));
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "拼团信息加载失败");
    } finally {
      setLoading(false);
    }
  }, [foundId]);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const join = async () => {
    if (!found || busy) return;
    setBusy("join");
    setError("");
    try {
      const activity = found.activity;
      const addressId = activity?.product?.delivery_type === "physical" ? await resolveDefaultAddressId() : "";
      const result = await createTeamOrder({
        mode: "join",
        found_id: found.id,
        request_id: `mini-team-join-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        ...(addressId ? { address_id: addressId } : {}),
      });
      await Taro.navigateTo({ url: `/pages/order/index?id=${encodeURIComponent(result.order.id)}` });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "参团失败");
    } finally {
      setBusy("");
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载拼团信息…</Text></View>;
  if (!found) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "拼团不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  const activity = found.activity;
  const myFollow = found.my_follow;
  const canJoin = found.status === "open" && !myFollow && (found.remaining ?? found.need - found.joined) > 0;
  const payOrderId = myFollow?.order_id || "";
  const remaining = found.remaining ?? Math.max(0, found.need - found.joined);

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">TEAM DETAIL</Text>
      <Text className="shop-title">{STATUS_LABELS[found.status] || found.status}</Text>
      <Text className="commerce-subtitle">{activity?.product?.title || "拼团商品"} · {activity?.sku?.spec_text || "标准规格"}</Text>
      <View className="member-hero">
        <Text className="member-level">还差 {remaining} 人成团</Text>
        <Text className="member-growth">{found.joined}/{found.need}</Text>
        <Text className="member-next">拼团价 {formatPrice(activity?.team_price || 0)} · 截止 {found.expire_at?.slice(0, 16).replace("T", " ") || "—"}</Text>
        <Text className="member-next">已支付 {found.paid_count ?? 0} 人 · 待支付 {found.pending_count ?? 0} 人</Text>
      </View>
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <View className="card row-card">
        <Text className="profile-section-title" style={{ marginBottom: "12px" }}>参团成员</Text>
        {(found.follows || []).length ? (found.follows || []).map((follow, index) => (
          <View key={follow.id} className="summary-line">
            <Text>{follow.is_leader ? "团长" : `团员 ${index + 1}`}</Text>
            <Text className="inline-link">{follow.status === "joined" ? "已参团" : follow.status === "pending" ? "待支付" : follow.status}</Text>
          </View>
        )) : <Text className="address-text">还没有成员</Text>}
      </View>
      <View className="profile-actions">
        {canJoin ? (
          <Button className="primary-button" loading={busy === "join"} disabled={Boolean(busy)} onClick={() => void join()}>参与拼团</Button>
        ) : null}
        {myFollow && myFollow.status === "pending" && payOrderId ? (
          <Button className="primary-button" onClick={() => void Taro.navigateTo({ url: `/pages/order/index?id=${encodeURIComponent(payOrderId)}` })}>去支付</Button>
        ) : null}
        {!myFollow ? <Button className="primary-button" openType="share">邀请好友参团</Button> : null}
        <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: "/pages/team/index" })}>拼团活动</Button>
      </View>
      <Text className="profile-footer">拼团未在有效期内达到人数时，订单将按平台规则处理，具体以订单状态为准。</Text>
    </View>
  );
}
