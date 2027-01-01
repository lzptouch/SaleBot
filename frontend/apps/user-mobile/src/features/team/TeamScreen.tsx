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
  SuccessBanner,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "../mall/format";
import { resolveDefaultAddressId } from "../mall/resolveDefaultAddress";
import {
  TEAM_STATUS_LABELS,
  teamStatusTone,
  type TeamActivity,
  type TeamFound,
  type TeamOrderResult,
} from "./types";

type TeamOverview = {
  activities: TeamActivity[];
  mine: TeamFound[];
};

function requestId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function TeamScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const teamQuery = useQuery({
    queryKey: ["team", "overview"],
    queryFn: async (): Promise<TeamOverview> => {
      const [activities, mine] = await Promise.all([
        apiClient.get<{ items: TeamActivity[] }>("/api/v1/mall/team/activities"),
        apiClient.get<{ items: TeamFound[] }>("/api/v1/mall/team/my?page=1&page_size=20"),
      ]);
      return { activities: activities.items ?? [], mine: mine.items ?? [] };
    },
  });
  const data = teamQuery.data;

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["team", "overview"] });
    }, [queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/profile");
  }

  function goToFound(foundId: string, orderId?: string) {
    if (foundId) {
      router.push({ pathname: "/team/found/[foundId]", params: { foundId } });
    } else if (orderId) {
      router.push({ pathname: "/orders/[orderId]", params: { orderId } });
    }
  }

  async function openTeam(activity: TeamActivity) {
    if (busy) return;
    setError("");
    setNotice("");
    const actionKey = `open:${activity.id}`;
    setBusy(actionKey);
    try {
      const addressId = activity.product?.delivery_type === "physical" ? await resolveDefaultAddressId() : "";
      const result = await apiClient.post<TeamOrderResult>("/api/v1/mall/team/orders", {
        mode: "open",
        activity_id: activity.id,
        request_id: requestId("team-open"),
        ...(addressId ? { address_id: addressId } : {}),
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["team", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["orders"] }),
      ]);
      goToFound(result.found?.id ?? "", result.order.id);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "开团失败");
      void queryClient.invalidateQueries({ queryKey: ["team", "overview"] });
    } finally {
      setBusy("");
    }
  }

  async function joinTeam(found: TeamFound, activity: TeamActivity) {
    if (busy) return;
    setError("");
    setNotice("");
    const actionKey = `join:${found.id}`;
    setBusy(actionKey);
    try {
      const addressId = activity.product?.delivery_type === "physical" ? await resolveDefaultAddressId() : "";
      const result = await apiClient.post<TeamOrderResult>("/api/v1/mall/team/orders", {
        mode: "join",
        found_id: found.id,
        request_id: requestId("team-join"),
        ...(addressId ? { address_id: addressId } : {}),
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["team", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["orders"] }),
      ]);
      goToFound(result.found?.id ?? found.id, result.order.id);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "参团失败");
      void queryClient.invalidateQueries({ queryKey: ["team", "overview"] });
    } finally {
      setBusy("");
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="拼团活动" subtitle="人满即成团，未成团自动退款" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={teamQuery.isRefetching}
            onRefresh={() => void teamQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}
        {teamQuery.isLoading ? (
          <LoadingView message="正在加载拼团活动…" />
        ) : teamQuery.isError || !data ? (
          <ErrorBanner
            message={teamQuery.error instanceof Error ? teamQuery.error.message : "拼团活动加载失败"}
            onRetry={() => void teamQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>进行中的拼团</Text>
              <Badge label={`${data.activities.length} 个活动`} />
            </View>
            {data.activities.length ? (
              data.activities.map((activity) => {
                const title = activity.product?.title ?? "拼团商品";
                const imageSource = productImageSource(activity.product?.image_url);
                const openFounds = (activity.open_founds ?? []).filter((found) => found.joined < found.need);
                return (
                  <View key={activity.id} style={styles.activityCard}>
                    <View style={styles.activityTop}>
                      {imageSource ? (
                        <Image source={imageSource} style={styles.productImage} />
                      ) : (
                        <View style={[styles.productImage, styles.placeholder]}>
                          <Text style={styles.placeholderText}>团</Text>
                        </View>
                      )}
                      <View style={styles.flex}>
                        <View style={styles.titleRow}>
                          <Text style={styles.activityTitle}>{title}</Text>
                          {!activity.live ? <Badge label="未开始/已结束" /> : null}
                        </View>
                        <Text style={styles.price}>拼团价 ¥{formatMoney(activity.team_price)}</Text>
                        <Text style={styles.muted}>
                          {activity.people_num} 人成团 · 剩余 {activity.remaining_stock} 件
                        </Text>
                        <Text style={styles.muted}>活动至 {formatDateTime(activity.ends_at) || "—"}</Text>
                      </View>
                    </View>

                    {openFounds.length ? (
                      <View style={styles.openFoundList}>
                        {openFounds.slice(0, 4).map((found) => (
                          <View key={found.id} style={styles.openFoundRow}>
                            <View style={styles.flex}>
                              <Text style={styles.openFoundTitle}>好友开团 · 还差 {Math.max(0, found.need - found.joined)} 人</Text>
                              <Text style={styles.muted}>截止 {formatDateTime(found.expire_at) || "—"}</Text>
                            </View>
                            <Pressable
                              accessibilityRole="button"
                              accessibilityLabel={`参团 ${found.id}`}
                              disabled={!!busy || !activity.live}
                              onPress={() => void joinTeam(found, activity)}
                              style={[styles.joinButton, (!!busy || !activity.live) && styles.buttonDisabled]}
                            >
                              <Text style={styles.joinButtonText}>
                                {busy === `join:${found.id}` ? "参团中…" : "参团"}
                              </Text>
                            </Pressable>
                          </View>
                        ))}
                      </View>
                    ) : null}

                    <AppButton
                      title={activity.remaining_stock <= 0 ? "已抢完" : "我要开团"}
                      accessibilityLabel={`开团 ${title}`}
                      loading={busy === `open:${activity.id}`}
                      disabled={!!busy || !activity.live || activity.remaining_stock <= 0}
                      onPress={() => void openTeam(activity)}
                    />
                  </View>
                );
              })
            ) : (
              <EmptyHint>暂无进行中的拼团活动。</EmptyHint>
            )}

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>我的拼团</Text>
            </View>
            {data.mine.length ? (
              data.mine.map((found) => {
                const title = found.activity?.product?.title ?? "拼团";
                const status = TEAM_STATUS_LABELS[found.status] ?? found.status;
                return (
                  <Pressable
                    key={found.id}
                    accessibilityRole="button"
                    accessibilityLabel={`查看拼团进度 ${found.id}`}
                    onPress={() => goToFound(found.id)}
                    style={({ pressed }) => [styles.mineCard, pressed && styles.cardPressed]}
                  >
                    <View style={styles.flex}>
                      <View style={styles.titleRow}>
                        <Text style={styles.mineTitle}>{title} · 还差 {found.remaining ?? 0} 人</Text>
                        <Badge label={status} tone={teamStatusTone(found.status)} />
                      </View>
                      <Text style={styles.muted}>
                        已支付 {found.paid_count ?? 0}/{found.need} 人 · 截止 {formatDateTime(found.expire_at) || "—"}
                      </Text>
                      <Text style={styles.linkText}>查看进度 ›</Text>
                    </View>
                  </Pressable>
                );
              })
            ) : (
              <EmptyHint>还没有参与拼团。</EmptyHint>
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
  price: { color: colors.primary, fontSize: 18, fontWeight: "800", marginTop: 3 },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  openFoundList: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
    gap: spacing.sm,
  },
  openFoundRow: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  openFoundTitle: { color: colors.text, fontSize: 13, fontWeight: "700" },
  joinButton: {
    minHeight: 36,
    paddingHorizontal: spacing.lg,
    borderRadius: radii.pill,
    backgroundColor: colors.primarySoft,
    alignItems: "center",
    justifyContent: "center",
  },
  joinButtonText: { color: colors.primary, fontSize: 13, fontWeight: "700" },
  buttonDisabled: { opacity: 0.45 },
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
