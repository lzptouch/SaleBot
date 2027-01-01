import { useCallback, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useFocusEffect, useRouter } from "expo-router";
import { Image, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import { productImageSource } from "../../shared/media";
import {
  AppButton,
  Badge,
  EmptyHint,
  ErrorBanner,
  LoadingView,
  PageHeader,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "../mall/format";
import {
  BARGAIN_LAUNCH_LABELS,
  bargainStatusTone,
  effectiveBargainStatus,
  type BargainActivity,
  type BargainLaunch,
} from "./types";

type BargainOverview = {
  activities: BargainActivity[];
  mine: BargainLaunch[];
};

function requestId(): string {
  return `bargain-sponsor-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function BargainScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const overviewQuery = useQuery({
    queryKey: ["bargain", "overview"],
    queryFn: async (): Promise<BargainOverview> => {
      const [activities, mine] = await Promise.all([
        apiClient.get<{ items: BargainActivity[] }>("/api/v1/mall/bargain/activities"),
        apiClient.get<{ items: BargainLaunch[] }>("/api/v1/mall/bargain/my?page=1&page_size=20"),
      ]);
      return { activities: activities.items ?? [], mine: mine.items ?? [] };
    },
  });
  const data = overviewQuery.data;

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["bargain", "overview"] });
    }, [queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/profile");
  }

  async function sponsor(activity: BargainActivity) {
    if (busy) return;
    setBusy(activity.id);
    setError("");
    try {
      const launch = await apiClient.post<BargainLaunch>("/api/v1/mall/bargain/sponsor", {
        activity_id: activity.id,
        request_id: requestId(),
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["bargain", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["bargain", "launch", launch.id] }),
      ]);
      router.push({ pathname: "/bargain/launch/[launchId]", params: { launchId: launch.id } });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "发起砍价失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="砍价活动" subtitle="发起后邀请好友助力，砍到底价即可下单" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={overviewQuery.isRefetching}
            onRefresh={() => void overviewQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {overviewQuery.isLoading ? (
          <LoadingView message="正在加载砍价活动…" />
        ) : overviewQuery.isError || !data ? (
          <ErrorBanner
            message={overviewQuery.error instanceof Error ? overviewQuery.error.message : "砍价活动加载失败"}
            onRetry={() => void overviewQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>进行中的砍价</Text>
              <Badge label={`${data.activities.length} 个活动`} />
            </View>
            {data.activities.length ? (
              data.activities.map((activity) => {
                const title = activity.product?.title ?? "砍价商品";
                const imageSource = productImageSource(activity.product?.image_url);
                return (
                  <View key={activity.id} style={styles.activityCard}>
                    <View style={styles.activityTop}>
                      {imageSource ? (
                        <Image source={imageSource} style={styles.productImage} />
                      ) : (
                        <View style={[styles.productImage, styles.placeholder]}>
                          <Text style={styles.placeholderText}>砍</Text>
                        </View>
                      )}
                      <View style={styles.flex}>
                        <View style={styles.titleRow}>
                          <Text style={styles.activityTitle}>{title}</Text>
                          {!activity.live ? <Badge label="未开始/已结束" /> : null}
                        </View>
                        <Text style={styles.priceLine}>
                          起始价 ¥{formatMoney(activity.start_price)} · 底价 ¥{formatMoney(activity.floor_price)}
                        </Text>
                        <Text style={styles.muted}>
                          单次可砍 ¥{formatMoney(activity.knife_min_amount)}~¥{formatMoney(activity.knife_max_amount)}
                        </Text>
                        <Text style={styles.muted}>活动至 {formatDateTime(activity.ends_at) || "—"}</Text>
                      </View>
                    </View>
                    <View style={styles.actionRow}>
                      <View style={styles.flex}>
                        <AppButton
                          title="查看详情"
                          variant="secondary"
                          accessibilityLabel={`查看砍价详情 ${title}`}
                          onPress={() =>
                            router.push({
                              pathname: "/bargain/activity/[bargainId]",
                              params: { bargainId: activity.id },
                            })
                          }
                        />
                      </View>
                      <View style={styles.flex}>
                        <AppButton
                          title="发起砍价"
                          accessibilityLabel={`发起砍价 ${title}`}
                          loading={busy === activity.id}
                          disabled={!!busy || !activity.live}
                          onPress={() => void sponsor(activity)}
                        />
                      </View>
                    </View>
                  </View>
                );
              })
            ) : (
              <EmptyHint>暂无进行中的砍价活动。</EmptyHint>
            )}

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>我的砍价</Text>
            </View>
            {data.mine.length ? (
              data.mine.map((launch) => {
                const status = effectiveBargainStatus(launch);
                return (
                  <Pressable
                    key={launch.id}
                    accessibilityRole="button"
                    accessibilityLabel={`查看砍价进度 ${launch.id}`}
                    onPress={() =>
                      router.push({ pathname: "/bargain/launch/[launchId]", params: { launchId: launch.id } })
                    }
                    style={({ pressed }) => [styles.mineCard, pressed && styles.cardPressed]}
                  >
                    <View style={styles.flex}>
                      <View style={styles.titleRow}>
                        <Text style={styles.mineTitle}>
                          {launch.bargain?.product?.title ?? "砍价"} · 当前 ¥{formatMoney(launch.current_price)}
                        </Text>
                        <Badge label={BARGAIN_LAUNCH_LABELS[status] ?? status} tone={bargainStatusTone(status)} />
                      </View>
                      <Text style={styles.muted}>
                        底价 ¥{formatMoney(launch.bargain?.floor_price ?? 0)} · 已助力 {launch.knife_count ?? 0} 人 · 截止{" "}
                        {formatDateTime(launch.expire_at) || "—"}
                      </Text>
                      <Text style={styles.linkText}>查看进度 ›</Text>
                    </View>
                  </Pressable>
                );
              })
            ) : (
              <EmptyHint>还没有发起砍价。</EmptyHint>
            )}
          </>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  flex: { flex: 1 },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  sectionHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginTop: spacing.xs,
  },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  activityCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.md,
  },
  activityTop: { flexDirection: "row", gap: spacing.md },
  productImage: { width: 68, height: 68, borderRadius: radii.md, backgroundColor: colors.subtle },
  placeholder: { alignItems: "center", justifyContent: "center" },
  placeholderText: { color: colors.muted, fontSize: 20, fontWeight: "700" },
  titleRow: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: spacing.sm },
  activityTitle: { color: colors.text, fontSize: 15, fontWeight: "700", flex: 1 },
  priceLine: { color: colors.primary, fontSize: 13, fontWeight: "800", marginTop: 3, lineHeight: 19 },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  actionRow: { flexDirection: "row", gap: spacing.md },
  mineCard: {
    flexDirection: "row",
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  cardPressed: { backgroundColor: colors.primarySoft },
  mineTitle: { color: colors.text, fontSize: 14, fontWeight: "700", flex: 1 },
  linkText: { color: colors.primary, fontSize: 13, fontWeight: "700", marginTop: spacing.sm },
});
