import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import { Image, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import { productImageSource } from "../../shared/media";
import {
  AppButton,
  ErrorBanner,
  LoadingView,
  PageHeader,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "../mall/format";
import type { BargainActivity, BargainLaunch } from "./types";

function requestId(): string {
  return `bargain-sponsor-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function BargainActivityScreen() {
  const router = useRouter();
  const params = useLocalSearchParams<{ bargainId?: string | string[] }>();
  const bargainId = Array.isArray(params.bargainId) ? params.bargainId[0] : params.bargainId ?? "";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const activityQuery = useQuery({
    queryKey: ["bargain", "activity", bargainId],
    queryFn: () => apiClient.get<BargainActivity>(`/api/v1/mall/bargain/activities/${encodeURIComponent(bargainId)}`),
    enabled: !!bargainId,
  });
  const activity = activityQuery.data;
  const imageSource = productImageSource(activity?.product?.image_url);

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/bargain");
  }

  async function sponsor() {
    if (!activity || busy) return;
    setBusy(true);
    setError("");
    try {
      const launch = await apiClient.post<BargainLaunch>("/api/v1/mall/bargain/sponsor", {
        activity_id: activity.id,
        request_id: requestId(),
      });
      router.push({ pathname: "/bargain/launch/[launchId]", params: { launchId: launch.id } });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "发起砍价失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="砍价活动详情" subtitle="砍到底价后可按底价下单" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={activityQuery.isRefetching}
            onRefresh={() => void activityQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {activityQuery.isLoading ? (
          <LoadingView message="正在加载砍价活动…" />
        ) : activityQuery.isError || !activity ? (
          <ErrorBanner
            message={activityQuery.error instanceof Error ? activityQuery.error.message : "砍价活动加载失败"}
            onRetry={() => void activityQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.card}>
              <View style={styles.productRow}>
                {imageSource ? (
                  <Image source={imageSource} style={styles.productImage} />
                ) : (
                  <View style={[styles.productImage, styles.placeholder]}>
                    <Text style={styles.placeholderText}>砍</Text>
                  </View>
                )}
                <View style={styles.flex}>
                  <Text style={styles.productTitle}>{activity.product?.title ?? "砍价商品"}</Text>
                  <Text style={styles.muted}>{activity.sku?.spec_text || "默认规格"}</Text>
                  <Text style={styles.price}>
                    起始价 ¥{formatMoney(activity.start_price)} · 底价 ¥{formatMoney(activity.floor_price)}
                  </Text>
                </View>
              </View>
              <Text style={styles.bodyText}>
                单次助力可砍 ¥{formatMoney(activity.knife_min_amount)}~¥{formatMoney(activity.knife_max_amount)}
                {" · "}
                {activity.limit_count > 0 ? `每人最多发起 ${activity.limit_count} 次` : "发起次数不限"}
              </Text>
              <Text style={styles.bodyText}>
                活动时间：{formatDateTime(activity.starts_at) || "—"} 至 {formatDateTime(activity.ends_at) || "—"}
              </Text>
              <Text style={styles.muted}>已有 {activity.success_count ?? 0} 人成功砍到底价。</Text>
              <Text style={styles.muted}>同一好友对同一次砍价只能助力一次，达到底价后即可按当前价下单。</Text>
            </View>
            <AppButton
              title={activity.live ? "免费发起砍价" : "活动未开始或已结束"}
              loading={busy}
              disabled={!activity.live || busy}
              onPress={() => void sponsor()}
            />
          </>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  flex: { flex: 1 },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.lg },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.md,
  },
  productRow: { flexDirection: "row", gap: spacing.md },
  productImage: { width: 86, height: 86, borderRadius: radii.md, backgroundColor: colors.subtle },
  placeholder: { alignItems: "center", justifyContent: "center" },
  placeholderText: { color: colors.muted, fontSize: 22, fontWeight: "700" },
  productTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  price: { color: colors.primary, fontSize: 14, fontWeight: "800", marginTop: spacing.xs, lineHeight: 20 },
  bodyText: { color: colors.text, fontSize: 13, lineHeight: 21 },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 19 },
});
