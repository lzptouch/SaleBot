import { useCallback, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import * as Linking from "expo-linking";
import { useFocusEffect, useLocalSearchParams, useRouter } from "expo-router";
import { Image, RefreshControl, ScrollView, Share, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { useAuth } from "../../shared/auth/AuthProvider";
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
  TEAM_FOLLOW_STATUS_LABELS,
  TEAM_STATUS_LABELS,
  teamFollowTone,
  teamStatusTone,
  type TeamFound,
  type TeamOrderResult,
} from "./types";

function requestId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function TeamFoundScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { account } = useAuth();
  const params = useLocalSearchParams<{ foundId?: string | string[] }>();
  const foundId = Array.isArray(params.foundId) ? params.foundId[0] : params.foundId ?? "";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const foundQuery = useQuery({
    queryKey: ["team", "found", foundId],
    queryFn: () => apiClient.get<TeamFound>(`/api/v1/mall/team/found/${encodeURIComponent(foundId)}`),
    enabled: !!foundId,
  });
  const found = foundQuery.data;
  const myFollow =
    found?.follows?.find((follow) => follow.account_id === account?.id) ??
    found?.my_follow ??
    null;
  const activity = found?.activity;
  const productSource = productImageSource(activity?.product?.image_url);
  const inviteLink = useMemo(() => {
    try {
      return Linking.createURL(`/team/found/${foundId}`);
    } catch {
      return `/team/found/${foundId}`;
    }
  }, [foundId]);

  useFocusEffect(
    useCallback(() => {
      if (foundId) {
        void queryClient.invalidateQueries({ queryKey: ["team", "found", foundId] });
        void queryClient.invalidateQueries({ queryKey: ["team", "overview"] });
      }
    }, [foundId, queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/team");
  }

  async function joinTeam() {
    if (!found || !activity || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const addressId =
        activity.product?.delivery_type === "physical" ? await resolveDefaultAddressId() : "";
      await apiClient.post<TeamOrderResult>("/api/v1/mall/team/orders", {
        mode: "join",
        found_id: found.id,
        request_id: requestId("team-join"),
        ...(addressId ? { address_id: addressId } : {}),
      });
      setNotice("参团成功，请在订单中完成支付");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["team", "found", foundId] }),
        queryClient.invalidateQueries({ queryKey: ["team", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["orders"] }),
      ]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "参团失败");
      void queryClient.invalidateQueries({ queryKey: ["team", "found", foundId] });
      void queryClient.invalidateQueries({ queryKey: ["team", "overview"] });
    } finally {
      setBusy(false);
    }
  }

  async function shareTeam() {
    if (!found || !activity) return;
    setError("");
    setNotice("");
    try {
      await Share.share({
        message: `我正在拼团「${activity.product?.title ?? "SaleBot 商品"}」，还差 ${found.remaining ?? 0} 人，点击加入：${inviteLink}`,
      });
      setNotice("已打开系统分享");
    } catch {
      setError("无法调起系统分享，可复制下方邀请链接发送给好友");
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="拼团进度" subtitle="人满成团，未成团自动退款" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={foundQuery.isRefetching}
            onRefresh={() => void foundQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}
        {foundQuery.isLoading ? (
          <LoadingView message="正在加载拼团进度…" />
        ) : foundQuery.isError || !found ? (
          <ErrorBanner
            message={foundQuery.error instanceof Error ? foundQuery.error.message : "拼团详情加载失败"}
            onRetry={() => void foundQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.heroCard}>
              <View style={styles.productRow}>
                {productSource ? (
                  <Image source={productSource} style={styles.productImage} />
                ) : (
                  <View style={[styles.productImage, styles.placeholder]}>
                    <Text style={styles.placeholderText}>团</Text>
                  </View>
                )}
                <View style={styles.flex}>
                  <Text style={styles.productTitle}>{activity?.product?.title ?? "拼团详情"}</Text>
                  <Text style={styles.muted}>{activity?.sku?.spec_text || "默认规格"}</Text>
                  <Text style={styles.price}>拼团价 ¥{formatMoney(activity?.team_price)}</Text>
                </View>
              </View>
              <View style={styles.titleRow}>
                <Text style={styles.statusLabel}>当前状态</Text>
                <Badge
                  label={TEAM_STATUS_LABELS[found.status] ?? found.status}
                  tone={teamStatusTone(found.status)}
                />
              </View>
              <Text style={styles.muted}>
                已支付 {found.paid_count ?? 0}/{found.need} 人 · 还差 {found.remaining ?? 0} 人
              </Text>
              <Text style={styles.muted}>截止时间：{formatDateTime(found.expire_at) || "—"}</Text>
              {myFollow?.status === "pending" && myFollow.order_id ? (
                <>
                  <Text style={styles.warning}>我已占位，订单待支付</Text>
                  <AppButton
                    title="去支付订单"
                    onPress={() =>
                      router.push({ pathname: "/orders/[orderId]", params: { orderId: myFollow.order_id } })
                    }
                  />
                </>
              ) : null}
              {myFollow?.status === "joined" ? <Badge label="我已参团" tone="success" /> : null}
              {found.status === "open" && !myFollow ? (
                <AppButton title="我要参团" loading={busy} disabled={busy} onPress={() => void joinTeam()} />
              ) : null}
              {found.status === "open" && myFollow ? (
                <View style={styles.inviteBox}>
                  <Text style={styles.inviteTitle}>邀请好友参团</Text>
                  <Text style={styles.muted}>好友登录后打开链接即可参团。</Text>
                  <Text style={styles.inviteLink} selectable>{inviteLink}</Text>
                  <AppButton title="分享给好友" variant="secondary" onPress={() => void shareTeam()} />
                </View>
              ) : null}
              {found.status === "success" ? (
                <Text style={styles.successText}>拼团成功，商家将按订单安排履约。</Text>
              ) : null}
              {found.status === "failed" ? (
                <Text style={styles.warning}>未成团，系统将按规则为已支付成员退款。</Text>
              ) : null}
            </View>

            <Text style={styles.sectionTitle}>参团成员</Text>
            {(found.follows ?? []).length ? (
              found.follows?.map((follow) => (
                <View key={follow.id} style={styles.memberCard}>
                  <View style={styles.flex}>
                    <Text style={styles.memberTitle}>
                      {follow.is_leader ? "团长" : "团员"} · {follow.account_id.slice(-6)}
                    </Text>
                    <Text style={styles.muted}>订单 {follow.order_id ? follow.order_id.slice(-8) : "待创建"}</Text>
                  </View>
                  <Badge
                    label={TEAM_FOLLOW_STATUS_LABELS[follow.status] ?? follow.status}
                    tone={teamFollowTone(follow.status)}
                  />
                </View>
              ))
            ) : (
              <EmptyHint>暂无参团成员。</EmptyHint>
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
  heroCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.md,
  },
  productRow: { flexDirection: "row", gap: spacing.md },
  productImage: { width: 78, height: 78, borderRadius: radii.md, backgroundColor: colors.subtle },
  placeholder: { alignItems: "center", justifyContent: "center" },
  placeholderText: { color: colors.muted, fontSize: 20, fontWeight: "700" },
  productTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  price: { color: colors.primary, fontSize: 21, fontWeight: "800", marginTop: spacing.xs },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  titleRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: spacing.md },
  statusLabel: { color: colors.text, fontSize: 15, fontWeight: "800" },
  warning: { color: colors.danger, fontSize: 13, fontWeight: "700" },
  successText: { color: colors.success, fontSize: 13, fontWeight: "700" },
  inviteBox: {
    gap: spacing.sm,
    backgroundColor: colors.primarySoft,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  inviteTitle: { color: colors.text, fontSize: 14, fontWeight: "800" },
  inviteLink: { color: colors.primary, fontSize: 12, lineHeight: 18 },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800", marginTop: spacing.xs },
  memberCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  memberTitle: { color: colors.text, fontSize: 14, fontWeight: "700", marginBottom: 3 },
});
