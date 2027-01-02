import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { claimCoupon, getCoupons, getMyCoupons } from "@/shared/api";
import type { MallCoupon, MyCoupon } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

type Tab = "available" | "unused" | "used" | "expired";

const TABS: Array<{ key: Tab; label: string }> = [
  { key: "available", label: "可领取" },
  { key: "unused", label: "待使用" },
  { key: "used", label: "已使用" },
  { key: "expired", label: "已过期" },
];

const STATUS_LABELS: Record<string, string> = { unused: "待使用", used: "已使用", expired: "已过期", locked: "已锁定" };

function couponValue(coupon: MallCoupon): string {
  return coupon.type === "cash" ? formatPrice(coupon.discount_amount) : `${Number(coupon.discount_rate || 0).toFixed(2)}折`;
}

export default function CouponsPage() {
  const [tab, setTab] = useState<Tab>("available");
  const [available, setAvailable] = useState<MallCoupon[]>([]);
  const [mine, setMine] = useState<MyCoupon[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async (target = tab) => {
    setError("");
    try {
      if (target === "available") {
        setAvailable((await getCoupons()).items || []);
      } else {
        setMine((await getMyCoupons(target)).items || []);
      }
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "优惠券加载失败");
    } finally {
      setLoading(false);
    }
  }, [tab]);

  useLoad(() => {
    if (requireLogin()) void load("available");
  });

  const switchTab = (next: Tab) => {
    setTab(next);
    setLoading(true);
    void load(next);
  };

  const claim = async (coupon: MallCoupon) => {
    if (busyId) return;
    setBusyId(coupon.id);
    setError("");
    try {
      await claimCoupon(coupon.id);
      void Taro.showToast({ title: "领取成功", icon: "success" });
      await load("available");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "领取失败");
    } finally {
      setBusyId("");
    }
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">COUPONS</Text>
      <Text className="shop-title">优惠券</Text>
      <Text className="commerce-subtitle">领取后可在结算页使用，具体门槛与有效期以券面为准</Text>
      <View className="spec-list" style={{ marginTop: "24px" }}>
        {TABS.map((item) => (
          <Text key={item.key} className={`spec-chip ${tab === item.key ? "is-active" : ""}`} onClick={() => switchTab(item.key)}>{item.label}</Text>
        ))}
      </View>
      {loading ? (
        <View className="loading-box"><Text>正在加载优惠券…</Text></View>
      ) : tab === "available" ? (
        available.length ? available.map((coupon) => (
          <View key={coupon.id} className="card coupon-card">
            <View className="coupon-value">
              <Text className="coupon-value__main">{couponValue(coupon)}</Text>
              <Text className="coupon-value__hint">{Number(coupon.threshold_amount || 0) > 0 ? `满${Number(coupon.threshold_amount)}可用` : "无门槛"}</Text>
            </View>
            <View className="coupon-main">
              <Text className="coupon-title">{coupon.title}</Text>
              <Text className="coupon-desc">{coupon.valid_type === "relative" ? `领取后 ${coupon.valid_days} 天内有效` : `有效期至 ${coupon.ends_at?.slice(0, 10) || "—"}`}</Text>
              <Text className="coupon-desc">每人限领 {coupon.per_user_limit} 张{coupon.claimed_by_me ? ` · 已领 ${coupon.claimed_by_me}` : ""}</Text>
            </View>
            <Button
              className="mini-button is-primary"
              loading={busyId === coupon.id}
              disabled={Boolean(busyId) || coupon.sold_out || coupon.can_claim === false}
              onClick={() => void claim(coupon)}
            >
              {coupon.sold_out ? "已领完" : coupon.can_claim === false ? "不可领" : "领取"}
            </Button>
          </View>
        )) : <View className="card empty-box" style={{ marginTop: "24px" }}><Text>暂无可领取优惠券</Text></View>
      ) : (
        mine.length ? mine.map((item) => (
          <View key={item.id} className="card coupon-card">
            <View className="coupon-value">
              <Text className="coupon-value__main">{item.coupon ? couponValue(item.coupon) : "券"}</Text>
              <Text className="coupon-value__hint">{STATUS_LABELS[item.status] || item.status}</Text>
            </View>
            <View className="coupon-main">
              <Text className="coupon-title">{item.coupon?.title || "优惠券"}</Text>
              <Text className="coupon-desc">有效期至 {item.expire_at?.slice(0, 10) || "—"}</Text>
            </View>
          </View>
        )) : <View className="card empty-box" style={{ marginTop: "24px" }}><Text>这个分类下暂无优惠券</Text></View>
      )}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
