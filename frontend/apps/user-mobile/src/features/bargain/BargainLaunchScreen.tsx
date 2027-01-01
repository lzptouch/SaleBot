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
  BARGAIN_LAUNCH_LABELS,
  bargainStatusTone,
  effectiveBargainStatus,
  type BargainLaunch,
  type BargainOrderResult,
} from "./types";

function requestId(): string {
  return `bargain-order-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function BargainLaunchScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { account } = useAuth();
  const params = useLocalSearchParams<{ launchId?: string | string[] }>();
  const launchId = Array.isArray(params.launchId) ? params.launchId[0] : params.launchId ?? "";
  const [busy, setBusy] = useState("");
  const [confirmClose, setConfirmClose] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const launchQuery = useQuery({
    queryKey: ["bargain", "launch", launchId],
    queryFn: () => apiClient.get<BargainLaunch>(`/api/v1/mall/bargain/launch/${encodeURIComponent(launchId)}`),
    enabled: !!launchId,
  });
  const launch = launchQuery.data;
  const status = launch ? effectiveBargainStatus(launch) : "";
  const mine = !!launch && launch.account_id === account?.id;
  const imageSource = productImageSource(launch?.bargain?.product?.image_url);
  const inviteLink = useMemo(() => {
    try {
      return Linking.createURL(`/bargain/launch/${launchId}`);
    } catch {
      return `/bargain/launch/${launchId}`;
    }
  }, [launchId]);

  useFocusEffect(
    useCallback(() => {
      if (launchId) {
        void queryClient.invalidateQueries({ queryKey: ["bargain", "launch", launchId] });
        void queryClient.invalidateQueries({ queryKey: ["bargain", "overview"] });
      }
    }, [launchId, queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/bargain");
  }

  async function knife() {
    if (!launch || busy) return;
    setBusy("knife");
    setError("");
    setNotice("");
    try {
      const result = await apiClient.post<BargainLaunch>(
        `/api/v1/mall/bargain/launch/${encodeURIComponent(launch.id)}/knife`,
        {},
      );
      queryClient.setQueryData(["bargain", "launch", launchId], result);
      setNotice(`助力成功，砍掉 ¥${formatMoney(result.cut_amount ?? 0)}`);
      await queryClient.invalidateQueries({ queryKey: ["bargain", "overview"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "助力失败");
    } finally {
      setBusy("");
    }
  }

  async function closeLaunch() {
    if (!launch || busy) return;
    setBusy("close");
    setError("");
    setNotice("");
    try {
      const result = await apiClient.post<BargainLaunch>(
        `/api/v1/mall/bargain/launch/${encodeURIComponent(launch.id)}/close`,
        {},
      );
      queryClient.setQueryData(["bargain", "launch", launchId], result);
      setConfirmClose(false);
      setNotice("已关闭本次砍价");
      await queryClient.invalidateQueries({ queryKey: ["bargain", "overview"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "关闭砍价失败");
    } finally {
      setBusy("");
    }
  }

  async function order() {
    if (!launch || busy || status !== "success") return;
    setBusy("order");
    setError("");
    setNotice("");
    try {
      const addressId =
        launch.bargain?.product?.delivery_type === "physical" ? await resolveDefaultAddressId() : "";
      const result = await apiClient.post<BargainOrderResult>("/api/v1/mall/bargain/orders", {
        launch_id: launch.id,
        request_id: requestId(),
        ...(addressId ? { address_id: addressId } : {}),
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["bargain", "launch", launchId] }),
        queryClient.invalidateQueries({ queryKey: ["bargain", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["orders"] }),
      ]);
      router.push({ pathname: "/orders/[orderId]", params: { orderId: result.order.id } });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "砍价下单失败");
    } finally {
      setBusy("");
    }
  }

  async function shareLaunch() {
    if (!launch) return;
    setError("");
    setNotice("");
    try {
      await Share.share({
        message: `我正在砍价「${launch.bargain?.product?.title ?? "SaleBot 商品"}」，当前 ¥${formatMoney(launch.current_price)}，快来帮我砍一刀：${inviteLink}`,
      });
      setNotice("已打开系统分享");
    } catch {
      setError("无法调起系统分享，可复制下方邀请链接发送给好友");
    }
  }

  const startPrice = Number(launch?.bargain?.start_price ?? 0);
  const floorPrice = Number(launch?.bargain?.floor_price ?? 0);
  const currentPrice = Number(launch?.current_price ?? 0);
  const progress =
    startPrice > floorPrice
      ? Math.max(0, Math.min(1, (startPrice - currentPrice) / (startPrice - floorPrice)))
      : 1;

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="砍价进度" subtitle="邀请好友助力，砍到底价后即可下单" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={launchQuery.isRefetching}
            onRefresh={() => void launchQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}
        {launchQuery.isLoading ? (
          <LoadingView message="正在加载砍价进度…" />
        ) : launchQuery.isError || !launch ? (
          <ErrorBanner
            message={launchQuery.error instanceof Error ? launchQuery.error.message : "砍价进度加载失败"}
            onRetry={() => void launchQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.heroCard}>
              <View style={styles.productRow}>
                {imageSource ? (
                  <Image source={imageSource} style={styles.productImage} />
                ) : (
                  <View style={[styles.productImage, styles.placeholder]}>
                    <Text style={styles.placeholderText}>砍</Text>
                  </View>
                )}
                <View style={styles.flex}>
                  <Text style={styles.productTitle}>{launch.bargain?.product?.title ?? "砍价商品"}</Text>
                  <Text style={styles.muted}>{launch.bargain?.sku?.spec_text || "默认规格"}</Text>
                  <View style={styles.titleRow}>
                    <Text style={styles.muted}>当前价</Text>
                    <Badge label={BARGAIN_LAUNCH_LABELS[status] ?? status} tone={bargainStatusTone(status)} />
                  </View>
                </View>
              </View>
              <Text style={styles.currentPrice}>¥{formatMoney(currentPrice)}</Text>
              <Text style={styles.muted}>
                起始价 ¥{formatMoney(startPrice)} · 底价 ¥{formatMoney(floorPrice)} · 还差 ¥
                {formatMoney(launch.remaining_amount ?? Math.max(0, currentPrice - floorPrice))}
              </Text>
              <View style={styles.progressTrack}>
                <View style={[styles.progressFill, { width: `${Math.round(progress * 100)}%` as `${number}%` }]} />
              </View>
              <Text style={styles.muted}>
                已助力 {launch.knife_count ?? 0} 人 · 截止 {formatDateTime(launch.expire_at) || "—"}
              </Text>
              {status === "success" && !launch.order_id ? (
                <Text style={styles.successText}>
                  {mine ? "已砍到底价，可按当前价格下单。" : "已砍到底价，等待发起人下单。"}
                </Text>
              ) : null}
              {status === "closed" ? <Text style={styles.warning}>本次砍价已关闭。</Text> : null}
              {status === "expired" ? <Text style={styles.warning}>本次砍价已过期或活动已结束。</Text> : null}

              {!mine && status === "ongoing" ? (
                <AppButton
                  title="帮 TA 砍一刀"
                  loading={busy === "knife"}
                  disabled={!!busy}
                  onPress={() => void knife()}
                />
              ) : null}
              {mine && status === "ongoing" && !confirmClose ? (
                <AppButton
                  title="关闭砍价"
                  variant="secondary"
                  loading={busy === "close"}
                  disabled={!!busy}
                  onPress={() => setConfirmClose(true)}
                />
              ) : null}
              {mine && confirmClose ? (
                <View style={styles.confirmBox}>
                  <Text style={styles.confirmTitle}>确认关闭本次砍价？</Text>
                  <Text style={styles.muted}>关闭后好友不能再助力，当前进度不会保留为可下单状态。</Text>
                  <View style={styles.formActions}>
                    <View style={styles.flex}>
                      <AppButton
                        title="确认关闭"
                        loading={busy === "close"}
                        disabled={!!busy}
                        onPress={() => void closeLaunch()}
                      />
                    </View>
                    <View style={styles.flex}>
                      <AppButton
                        title="暂不关闭"
                        variant="secondary"
                        disabled={!!busy}
                        onPress={() => setConfirmClose(false)}
                      />
                    </View>
                  </View>
                </View>
              ) : null}
              {mine && status === "success" && !launch.order_id ? (
                <AppButton
                  title="按底价下单"
                  loading={busy === "order"}
                  disabled={!!busy}
                  onPress={() => void order()}
                />
              ) : null}
              {launch.order_id ? (
                <AppButton
                  title="查看订单"
                  variant="secondary"
                  onPress={() =>
                    router.push({ pathname: "/orders/[orderId]", params: { orderId: launch.order_id } })
                  }
                />
              ) : null}
            </View>

            {mine && status === "ongoing" ? (
              <View style={styles.inviteBox}>
                <Text style={styles.sectionTitle}>邀请好友砍价</Text>
                <Text style={styles.muted}>
                  同一好友只能助力一次。把链接发给好友，好友登录后打开即可帮 TA 砍一刀。
                </Text>
                <Text style={styles.inviteLink} selectable>{inviteLink}</Text>
                <AppButton title="分享给好友" variant="secondary" onPress={() => void shareLaunch()} />
              </View>
            ) : null}

            <Text style={styles.sectionTitle}>助力记录</Text>
            {(launch.knives ?? []).length ? (
              launch.knives?.map((item) => (
                <View key={item.id} style={styles.knifeCard}>
                  <View style={styles.flex}>
                    <Text style={styles.knifeTitle}>好友 {item.helper_account_id.slice(-6)}</Text>
                    <Text style={styles.muted}>{formatDateTime(item.created_at) || "—"}</Text>
                  </View>
                  <Badge label={`砍掉 ¥${formatMoney(item.amount)}`} tone="success" />
                </View>
              ))
            ) : (
              <EmptyHint>还没有好友助力，快邀请好友来砍价吧。</EmptyHint>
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
  currentPrice: { color: colors.primary, fontSize: 32, fontWeight: "800" },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  titleRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: spacing.md, marginTop: spacing.xs },
  progressTrack: {
    height: 8,
    borderRadius: radii.pill,
    backgroundColor: colors.subtle,
    overflow: "hidden",
  },
  progressFill: { height: 8, borderRadius: radii.pill, backgroundColor: colors.success },
  successText: { color: colors.success, fontSize: 13, fontWeight: "700" },
  warning: { color: colors.danger, fontSize: 13, fontWeight: "700" },
  confirmBox: { gap: spacing.sm, backgroundColor: colors.subtle, borderRadius: radii.md, padding: spacing.md },
  confirmTitle: { color: colors.text, fontSize: 14, fontWeight: "800" },
  formActions: { flexDirection: "row", gap: spacing.md },
  inviteBox: {
    backgroundColor: colors.primarySoft,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  sectionTitle: { color: colors.text, fontSize: 15, fontWeight: "800" },
  inviteLink: { color: colors.primary, fontSize: 12, lineHeight: 18 },
  knifeCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  knifeTitle: { color: colors.text, fontSize: 14, fontWeight: "700", marginBottom: 3 },
});
