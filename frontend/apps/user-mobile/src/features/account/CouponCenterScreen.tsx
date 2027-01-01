import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { MallCoupon, MallUserCoupon } from "@salebot/types";
import { useRouter } from "expo-router";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import {
  AppButton,
  Badge,
  EmptyHint,
  ErrorBanner,
  LoadingView,
  PageHeader,
  SuccessBanner,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

type CouponTab = "available" | "unused" | "used" | "expired";

const TABS: Array<{ value: CouponTab; label: string }> = [
  { value: "available", label: "领券中心" },
  { value: "unused", label: "待使用" },
  { value: "used", label: "已使用" },
  { value: "expired", label: "已过期" },
];

const MINE_STATUS_LABELS: Record<string, string> = {
  unused: "可使用",
  locked: "订单锁定中",
  used: "已使用",
  expired: "已过期",
};

function couponValue(coupon: MallCoupon): string {
  if (coupon.type === "cash") return `¥${Number(coupon.discount_amount ?? 0).toFixed(0)}`;
  return `${(Number(coupon.discount_rate ?? 0) * 10).toFixed(1)}折`;
}

function couponCondition(coupon: MallCoupon): string {
  const threshold = Number(coupon.threshold_amount ?? 0);
  return threshold > 0 ? `满 ¥${threshold.toFixed(2)} 可用` : "无门槛";
}

function couponScope(coupon: MallCoupon): string {
  if (coupon.scope_type === "product") return "指定商品";
  if (coupon.scope_type === "category") return "指定类目";
  return "全场通用";
}

function couponValidity(coupon: MallCoupon): string {
  if (coupon.valid_type === "relative") return `领后 ${coupon.valid_days} 天内有效`;
  return `有效期至 ${formatDateTime(coupon.ends_at) || "—"}`;
}

export function CouponCenterScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<CouponTab>("available");
  const [claimingId, setClaimingId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const availableQuery = useQuery({
    queryKey: ["coupons", "available"],
    queryFn: () => apiClient.get<{ items: MallCoupon[] }>("/api/v1/mall/coupons"),
  });
  const mineQuery = useQuery({
    queryKey: ["coupons", "mine", tab],
    queryFn: () =>
      apiClient.get<{ items: MallUserCoupon[] }>(
        `/api/v1/mall/coupons/mine?status=${encodeURIComponent(tab)}`,
      ),
    enabled: tab !== "available",
  });

  const available = availableQuery.data?.items ?? [];
  const mine = mineQuery.data?.items ?? [];
  const loading = tab === "available" ? availableQuery.isLoading : mineQuery.isLoading;
  const queryError = tab === "available" ? availableQuery.error : mineQuery.error;
  const refreshing = tab === "available" ? availableQuery.isRefetching : mineQuery.isRefetching;

  async function refresh() {
    if (tab === "available") {
      await availableQuery.refetch();
    } else {
      await mineQuery.refetch();
    }
  }

  async function claim(coupon: MallCoupon) {
    if (claimingId) return;
    setError("");
    setNotice("");
    setClaimingId(coupon.id);
    try {
      await apiClient.post(`/api/v1/mall/coupons/${encodeURIComponent(coupon.id)}/claim`, {});
      setNotice("领券成功，已放入「我的优惠券」");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["coupons", "available"] }),
        queryClient.invalidateQueries({ queryKey: ["coupons", "mine"] }),
      ]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "领取优惠券失败");
    } finally {
      setClaimingId("");
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="优惠券"
        subtitle="领券后下单结算时选择使用"
        onBack={() => {
          if (router.canGoBack()) router.back();
          else router.replace("/(tabs)/profile");
        }}
      />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => void refresh()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        <View style={styles.tabs}>
          {TABS.map((item) => (
            <Pressable
              key={item.value}
              accessibilityRole="tab"
              accessibilityLabel={item.label}
              accessibilityState={{ selected: tab === item.value }}
              onPress={() => {
                setTab(item.value);
                setError("");
                setNotice("");
              }}
              style={[styles.tab, tab === item.value && styles.tabActive]}
            >
              <Text style={[styles.tabText, tab === item.value && styles.tabTextActive]}>{item.label}</Text>
            </Pressable>
          ))}
        </View>

        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}
        {queryError ? (
          <ErrorBanner
            message={queryError instanceof Error ? queryError.message : "优惠券加载失败"}
            onRetry={() => void refresh()}
          />
        ) : null}

        {loading ? (
          <LoadingView message="正在加载优惠券…" />
        ) : tab === "available" ? (
          available.length ? (
            available.map((coupon) => {
              const remaining = Math.max(0, Number(coupon.total_quantity ?? 0) - Number(coupon.claimed_quantity ?? 0));
              return (
                <View key={coupon.id} style={styles.couponCard}>
                  <View style={styles.couponValue}>
                    <Text style={styles.couponValueText}>{couponValue(coupon)}</Text>
                  </View>
                  <View style={styles.couponMain}>
                    <Text style={styles.couponTitle}>{coupon.title}</Text>
                    <Text style={styles.couponMeta}>
                      {couponCondition(coupon)} · {couponScope(coupon)}
                    </Text>
                    <Text style={styles.couponMeta}>{couponValidity(coupon)}</Text>
                    <Text style={styles.couponMeta}>
                      {coupon.total_quantity > 0 ? `剩余 ${remaining} 张` : "不限量"}
                      {coupon.per_user_limit > 0 ? ` · 每人限领 ${coupon.per_user_limit} 张` : ""}
                    </Text>
                  </View>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`领取优惠券 ${coupon.title}`}
                    accessibilityState={{ disabled: !coupon.can_claim || !!claimingId }}
                    disabled={!coupon.can_claim || !!claimingId}
                    onPress={() => void claim(coupon)}
                    style={[styles.claimButton, (!coupon.can_claim || !!claimingId) && styles.claimDisabled]}
                  >
                    <Text style={styles.claimText}>
                      {claimingId === coupon.id
                        ? "领取中…"
                        : coupon.sold_out
                          ? "已抢完"
                          : coupon.can_claim
                            ? "立即领取"
                            : "已达限领"}
                    </Text>
                  </Pressable>
                </View>
              );
            })
          ) : (
            <EmptyHint>暂无可领取优惠券</EmptyHint>
          )
        ) : mine.length ? (
          mine.map((item) => {
            const coupon = item.coupon;
            return (
              <View key={item.id} style={styles.couponCard}>
                <View style={styles.couponValue}>
                  <Text style={styles.couponValueText}>{coupon ? couponValue(coupon) : "券"}</Text>
                </View>
                <View style={styles.couponMain}>
                  <Text style={styles.couponTitle}>{coupon?.title ?? "优惠券"}</Text>
                  <Text style={styles.couponMeta}>
                    {coupon ? `${couponCondition(coupon)} · ${couponScope(coupon)}` : "优惠券"}
                  </Text>
                  <Text style={styles.couponMeta}>
                    有效期至 {formatDateTime(item.expire_at) || "—"}
                  </Text>
                  <Badge
                    label={MINE_STATUS_LABELS[item.status] ?? item.status}
                    tone={item.status === "unused" ? "success" : "default"}
                  />
                </View>
              </View>
            );
          })
        ) : (
          <EmptyHint>该状态下暂无优惠券</EmptyHint>
        )}

        {tab === "unused" ? (
          <AppButton
            title="去商城使用优惠券"
            variant="secondary"
            onPress={() => router.push("/(tabs)/mall")}
          />
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  tabs: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  tab: {
    minHeight: 40,
    paddingHorizontal: spacing.lg,
    justifyContent: "center",
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
  },
  tabActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  tabText: { color: colors.muted, fontSize: 13, fontWeight: "600" },
  tabTextActive: { color: colors.white },
  couponCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  couponValue: {
    minWidth: 62,
    minHeight: 64,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: radii.md,
    backgroundColor: colors.primarySoft,
    paddingHorizontal: spacing.xs,
  },
  couponValueText: { color: colors.primary, fontSize: 20, fontWeight: "800" },
  couponMain: { flex: 1, gap: 4 },
  couponTitle: { color: colors.text, fontSize: 14, fontWeight: "700" },
  couponMeta: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  claimButton: {
    minHeight: 38,
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  claimDisabled: { backgroundColor: colors.subtle },
  claimText: { color: colors.white, fontSize: 12, fontWeight: "700" },
});
