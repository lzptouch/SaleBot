import { useCallback, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import {
  Image,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { ApiError } from "../../shared/api/client";
import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import { productImageSource } from "../../shared/media";
import {
  Badge,
  EmptyHint,
  ErrorBanner,
  LoadingView,
  PageHeader,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type {
  ArticlePage,
  ContentActivityArea,
  ContentPolicy,
  LiveRoom,
  SelffetchShop,
} from "./types";

const TABS = [
  { key: "articles", label: "文章资讯" },
  { key: "activities", label: "活动专区" },
  { key: "live", label: "直播间" },
  { key: "policies", label: "服务政策" },
  { key: "shops", label: "自提门店" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

const POLICY_TABS = [
  { key: "service", label: "服务条款" },
  { key: "privacy", label: "隐私政策" },
  { key: "after_sale", label: "售后政策" },
] as const;

type PolicyKey = (typeof POLICY_TABS)[number]["key"];

function isTabKey(value: string): value is TabKey {
  return TABS.some((item) => item.key === value);
}

function timeRange(start?: string, end?: string): string {
  const startText = formatDateTime(start);
  const endText = formatDateTime(end);
  if (startText && endText) return `${startText} ~ ${endText}`;
  return startText || endText || "时间待定";
}

export function DiscoverScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useLocalSearchParams<{ tab?: string | string[] }>();
  const initialTab = Array.isArray(params.tab) ? params.tab[0] : params.tab;
  const [tab, setTab] = useState<TabKey>(initialTab && isTabKey(initialTab) ? initialTab : "articles");
  const [policyType, setPolicyType] = useState<PolicyKey>("service");
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    if (initialTab && isTabKey(initialTab)) setTab(initialTab);
  }, [initialTab]);

  const articlesQuery = useQuery({
    queryKey: ["content", "articles"],
    enabled: tab === "articles",
    queryFn: () => apiClient.get<ArticlePage>("/api/v1/mall/articles?page=1&page_size=50"),
  });
  const activitiesQuery = useQuery({
    queryKey: ["content", "activities"],
    enabled: tab === "activities",
    queryFn: () => apiClient.get<{ items: ContentActivityArea[] }>("/api/v1/mall/activity-areas"),
  });
  const liveQuery = useQuery({
    queryKey: ["content", "live-rooms"],
    enabled: tab === "live",
    queryFn: () => apiClient.get<{ items: LiveRoom[] }>("/api/v1/mall/live/rooms"),
  });
  const policyQuery = useQuery({
    queryKey: ["content", "policy", policyType],
    enabled: tab === "policies",
    queryFn: async (): Promise<ContentPolicy | null> => {
      try {
        return await apiClient.get<ContentPolicy>(`/api/v1/mall/policies/${policyType}`);
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 404) return null;
        throw caught;
      }
    },
  });
  const shopsQuery = useQuery({
    queryKey: ["content", "selffetch-shops"],
    enabled: tab === "shops",
    queryFn: () =>
      apiClient.get<{ enabled: boolean; items: SelffetchShop[] }>("/api/v1/mall/selffetch/shops"),
  });

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/mall");
  }

  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await queryClient.invalidateQueries({ queryKey: ["content"] });
    } finally {
      setRefreshing(false);
    }
  }, [queryClient]);

  function openProduct(productId: string) {
    router.push({ pathname: "/mall/product/[productId]", params: { productId } });
  }

  function renderArticles() {
    if (articlesQuery.isPending) return <LoadingView message="正在加载文章…" />;
    if (articlesQuery.isError || !articlesQuery.data) {
      return (
        <ErrorBanner
          message={articlesQuery.error instanceof Error ? articlesQuery.error.message : "文章加载失败"}
          onRetry={() => void articlesQuery.refetch()}
        />
      );
    }
    const items = articlesQuery.data.items ?? [];
    if (!items.length) return <EmptyHint>暂无文章资讯。</EmptyHint>;
    return (
      <>
        {items.map((article) => {
          const cover = productImageSource(article.cover_url);
          return (
            <Pressable
              key={article.id}
              accessibilityRole="button"
              accessibilityLabel={`文章 ${article.title}`}
              onPress={() =>
                router.push({
                  pathname: "/content/articles/[articleId]",
                  params: { articleId: article.id },
                })
              }
              style={({ pressed }) => [styles.listCard, pressed && styles.pressed]}
            >
              {cover ? <Image source={cover} style={styles.cover} resizeMode="cover" /> : null}
              <View style={styles.flex}>
                <Text style={styles.itemTitle}>{article.title}</Text>
                {article.summary ? (
                  <Text style={styles.muted} numberOfLines={2}>{article.summary}</Text>
                ) : null}
                <View style={styles.metaRow}>
                  <Badge label={article.category || "资讯"} tone="primary" />
                  <Text style={styles.metaText}>{formatDateTime(article.published_at)}</Text>
                </View>
              </View>
              <Text style={styles.linkText}>›</Text>
            </Pressable>
          );
        })}
      </>
    );
  }

  function renderActivities() {
    if (activitiesQuery.isPending) return <LoadingView message="正在加载活动专区…" />;
    if (activitiesQuery.isError || !activitiesQuery.data) {
      return (
        <ErrorBanner
          message={activitiesQuery.error instanceof Error ? activitiesQuery.error.message : "活动加载失败"}
          onRetry={() => void activitiesQuery.refetch()}
        />
      );
    }
    const items = activitiesQuery.data.items ?? [];
    if (!items.length) return <EmptyHint>暂无进行中的活动专区。</EmptyHint>;
    return (
      <>
        {items.map((area) => (
          <View key={area.id} style={styles.card}>
            <View style={styles.rowBetween}>
              <Text style={styles.cardTitle}>{area.title}</Text>
              <Badge label={area.active ? "进行中" : "未开始或已结束"} tone={area.active ? "success" : "default"} />
            </View>
            {area.subtitle ? <Text style={styles.muted}>{area.subtitle}</Text> : null}
            <Text style={styles.muted}>活动时间 {timeRange(area.starts_at, area.ends_at)}</Text>
            {area.products.length ? (
              area.products.map((product) => {
                const cover = productImageSource(product.image_url);
                return (
                  <Pressable
                    key={product.id}
                    accessibilityRole="button"
                    accessibilityLabel={`活动商品 ${product.title}`}
                    onPress={() => openProduct(product.id)}
                    style={({ pressed }) => [styles.productRow, pressed && styles.pressed]}
                  >
                    {cover ? (
                      <Image source={cover} style={styles.productImage} resizeMode="cover" />
                    ) : (
                      <View style={[styles.productImage, styles.placeholder]}>
                        <Text style={styles.placeholderText}>商</Text>
                      </View>
                    )}
                    <View style={styles.flex}>
                      <Text style={styles.itemTitle} numberOfLines={2}>{product.title}</Text>
                      <Text style={styles.price}>¥{Number(product.price ?? 0).toFixed(2)}</Text>
                    </View>
                    <Text style={styles.linkText}>查看 ›</Text>
                  </Pressable>
                );
              })
            ) : (
              <Text style={styles.muted}>该活动暂未配置商品。</Text>
            )}
          </View>
        ))}
      </>
    );
  }

  function renderLive() {
    if (liveQuery.isPending) return <LoadingView message="正在加载直播间…" />;
    if (liveQuery.isError || !liveQuery.data) {
      return (
        <ErrorBanner
          message={liveQuery.error instanceof Error ? liveQuery.error.message : "直播间加载失败"}
          onRetry={() => void liveQuery.refetch()}
        />
      );
    }
    const rooms = liveQuery.data.items ?? [];
    if (!rooms.length) return <EmptyHint>暂无直播间。</EmptyHint>;
    return (
      <>
        {rooms.map((room) => {
          const cover = productImageSource(room.cover_url);
          return (
            <Pressable
              key={room.id}
              accessibilityRole="button"
              accessibilityLabel={`直播间 ${room.title}`}
              onPress={() =>
                router.push({ pathname: "/content/live/[roomId]", params: { roomId: room.id } })
              }
              style={({ pressed }) => [styles.liveCard, pressed && styles.pressed]}
            >
              {cover ? (
                <Image source={cover} style={styles.liveCover} resizeMode="cover" />
              ) : (
                <View style={[styles.liveCover, styles.placeholder]}>
                  <Text style={styles.liveFallback}>LIVE</Text>
                </View>
              )}
              <View style={styles.liveBody}>
                <View style={styles.rowBetween}>
                  <Text style={styles.cardTitle}>{room.title}</Text>
                  <Badge label={room.anchor_name || "主播"} tone="warning" />
                </View>
                <Text style={styles.muted}>直播时间 {timeRange(room.starts_at, room.ends_at)}</Text>
                <Text style={styles.muted}>
                  {room.products.length ? `${room.products.length} 件直播商品` : "暂未配置直播商品"}
                  {room.room_url ? " · 可打开外部直播间" : " · 站内商品展示"}
                </Text>
              </View>
            </Pressable>
          );
        })}
      </>
    );
  }

  function renderPolicies() {
    return (
      <>
        <View style={styles.chipRow}>
          {POLICY_TABS.map((item) => (
            <Pressable
              key={item.key}
              accessibilityRole="button"
              accessibilityLabel={`政策 ${item.label}`}
              accessibilityState={{ selected: policyType === item.key }}
              onPress={() => setPolicyType(item.key)}
              style={[styles.chip, policyType === item.key && styles.chipActive]}
            >
              <Text style={[styles.chipText, policyType === item.key && styles.chipTextActive]}>
                {item.label}
              </Text>
            </Pressable>
          ))}
        </View>
        {policyQuery.isPending ? (
          <LoadingView message="正在加载服务政策…" />
        ) : policyQuery.isError ? (
          <ErrorBanner
            message={policyQuery.error instanceof Error ? policyQuery.error.message : "政策加载失败"}
            onRetry={() => void policyQuery.refetch()}
          />
        ) : policyQuery.data ? (
          <View style={styles.card}>
            <Text style={styles.cardTitle}>{policyQuery.data.title}</Text>
            <Text style={styles.policyContent} selectable>{policyQuery.data.content}</Text>
          </View>
        ) : (
          <EmptyHint>暂未配置该类服务政策。</EmptyHint>
        )}
      </>
    );
  }

  function renderShops() {
    if (shopsQuery.isPending) return <LoadingView message="正在加载自提门店…" />;
    if (shopsQuery.isError || !shopsQuery.data) {
      return (
        <ErrorBanner
          message={shopsQuery.error instanceof Error ? shopsQuery.error.message : "门店加载失败"}
          onRetry={() => void shopsQuery.refetch()}
        />
      );
    }
    if (!shopsQuery.data.enabled) {
      return <EmptyHint>自提功能暂未开启，请在管理后台启用后查看门店。</EmptyHint>;
    }
    const shops = shopsQuery.data.items ?? [];
    if (!shops.length) return <EmptyHint>暂无可用的自提门店。</EmptyHint>;
    return (
      <>
        {shops.map((shop) => (
          <View key={shop.id} style={styles.card}>
            <View style={styles.rowBetween}>
              <Text style={styles.cardTitle}>{shop.name}</Text>
              <Badge label={shop.status === "on" ? "营业中" : "已停用"} tone={shop.status === "on" ? "success" : "danger"} />
            </View>
            <Text style={styles.muted}>地址：{shop.address || "—"}</Text>
            <Text style={styles.muted}>电话：{shop.phone || "—"}</Text>
            <Text style={styles.muted}>营业时间：{shop.business_hours || "—"}</Text>
          </View>
        ))}
        <Text style={styles.muted}>下单时选择「门店自提」后，可在订单详情查看自提码。</Text>
      </>
    );
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="发现与内容"
        subtitle="文章资讯、活动专区、直播间与服务政策"
        onBack={back}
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
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.tabRow}
        >
          {TABS.map((item) => (
            <Pressable
              key={item.key}
              accessibilityRole="tab"
              accessibilityLabel={item.label}
              accessibilityState={{ selected: tab === item.key }}
              onPress={() => setTab(item.key)}
              style={[styles.tab, tab === item.key && styles.tabActive]}
            >
              <Text style={[styles.tabText, tab === item.key && styles.tabTextActive]}>
                {item.label}
              </Text>
            </Pressable>
          ))}
        </ScrollView>

        {tab === "articles"
          ? renderArticles()
          : tab === "activities"
            ? renderActivities()
            : tab === "live"
              ? renderLive()
              : tab === "policies"
                ? renderPolicies()
                : renderShops()}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  flex: { flex: 1 },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  tabRow: { gap: spacing.sm, paddingBottom: spacing.xs },
  tab: {
    minHeight: 38,
    paddingHorizontal: spacing.md,
    justifyContent: "center",
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
  },
  tabActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  tabText: { color: colors.muted, fontSize: 12, fontWeight: "600" },
  tabTextActive: { color: colors.white },
  chipRow: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  chip: {
    minHeight: 36,
    paddingHorizontal: spacing.md,
    justifyContent: "center",
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  chipText: { color: colors.muted, fontSize: 12, fontWeight: "600" },
  chipTextActive: { color: colors.white },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  listCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  pressed: { opacity: 0.75 },
  cover: { width: 72, height: 72, borderRadius: radii.md, backgroundColor: colors.subtle },
  itemTitle: { color: colors.text, fontSize: 14, fontWeight: "700", lineHeight: 20 },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  metaRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm, marginTop: spacing.xs },
  metaText: { color: colors.muted, fontSize: 11 },
  linkText: { color: colors.primary, fontSize: 13, fontWeight: "700" },
  rowBetween: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: spacing.md },
  cardTitle: { color: colors.text, fontSize: 15, fontWeight: "800", flex: 1, lineHeight: 21 },
  productRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingTop: spacing.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  productImage: { width: 48, height: 48, borderRadius: radii.sm, backgroundColor: colors.subtle },
  placeholder: { alignItems: "center", justifyContent: "center" },
  placeholderText: { color: colors.muted, fontSize: 16, fontWeight: "800" },
  price: { color: colors.primary, fontSize: 14, fontWeight: "800", marginTop: 2 },
  liveCard: {
    overflow: "hidden",
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  liveCover: { width: "100%", height: 150, backgroundColor: colors.subtle },
  liveBody: { padding: spacing.lg, gap: spacing.sm },
  liveFallback: { color: colors.muted, fontSize: 22, fontWeight: "900", letterSpacing: 2, alignSelf: "center", marginTop: 60 },
  policyContent: { color: colors.text, fontSize: 13, lineHeight: 22 },
});
