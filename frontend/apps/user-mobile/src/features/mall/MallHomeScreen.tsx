import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { MallBanner, MallCart, MallCategory, MallProduct } from "@salebot/types";
import { useFocusEffect, useRouter } from "expo-router";
import {
  Image,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { bannerImageSource } from "../../shared/media";
import { ErrorBanner, LoadingView } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { ProductCard } from "./components/ProductCard";

type PagedProducts = { items: MallProduct[]; total: number; page: number; page_size: number };
type MallHomeData = {
  banners: MallBanner[];
  categories: MallCategory[];
  products: MallProduct[];
  cart: MallCart | null;
};

function pairs<T>(items: T[]): T[][] {
  const result: T[][] = [];
  for (let index = 0; index < items.length; index += 2) result.push(items.slice(index, index + 2));
  return result;
}

export function MallHomeScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { width } = useWindowDimensions();
  const bannerWidth = Math.min(360, width - 40);

  const home = useQuery({
    queryKey: ["mall", "home"],
    queryFn: async (): Promise<MallHomeData> => {
      const [banners, categories, products, cart] = await Promise.all([
        apiClient.get<{ items: MallBanner[] }>("/api/v1/mall/banners"),
        apiClient.get<{ items: MallCategory[] }>("/api/v1/mall/categories"),
        apiClient.get<PagedProducts>("/api/v1/mall/products?sort=sales&page=1&page_size=6"),
        apiClient.get<MallCart>("/api/v1/mall/cart").catch(() => null),
      ]);
      return {
        banners: banners.items ?? [],
        categories: categories.items ?? [],
        products: products.items ?? [],
        cart,
      };
    },
  });

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["mall", "home"] });
    }, [queryClient]),
  );

  const data = home.data;
  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={home.isRefetching}
            onRefresh={() => void home.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        <View style={styles.header}>
          <View style={styles.headerTop}>
            <View style={styles.headerTitle}>
              <Text style={styles.eyebrow}>SALEBOT MALL</Text>
              <Text style={styles.title}>商城</Text>
            </View>
            <View style={styles.headerActions}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="我的订单"
                onPress={() => router.push("/orders")}
                style={styles.headerButton}
              >
                <Text style={styles.headerButtonText}>订单</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`购物车，${data?.cart?.total ?? 0} 件商品`}
                onPress={() => router.push("/mall/cart")}
                style={styles.cartButton}
              >
                <Text style={styles.headerButtonText}>购物车</Text>
                {(data?.cart?.total ?? 0) > 0 ? (
                  <View style={styles.cartBadge}>
                    <Text style={styles.cartBadgeText}>{data!.cart!.total > 99 ? "99+" : data!.cart!.total}</Text>
                  </View>
                ) : null}
              </Pressable>
            </View>
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="搜索商品"
            onPress={() => router.push("/mall/search")}
            style={styles.searchBox}
          >
            <Text style={styles.searchIcon}>⌕</Text>
            <Text style={styles.searchPlaceholder}>搜索商品、品牌或关键词</Text>
          </Pressable>
          <View style={styles.quickRow}>
            {[
              { tab: "articles", label: "文章资讯" },
              { tab: "activities", label: "活动专区" },
              { tab: "live", label: "直播间" },
              { tab: "shops", label: "自提门店" },
            ].map((item) => (
              <Pressable
                key={item.tab}
                accessibilityRole="button"
                accessibilityLabel={`发现 ${item.label}`}
                onPress={() => router.push({ pathname: "/content", params: { tab: item.tab } })}
                style={styles.quickChip}
              >
                <Text style={styles.quickChipText}>{item.label}</Text>
              </Pressable>
            ))}
          </View>
        </View>

        {home.isPending ? (
          <LoadingView message="正在加载商城…" />
        ) : home.isError && !data ? (
          <ErrorBanner
            message={home.error instanceof Error ? home.error.message : "商城加载失败"}
            onRetry={() => void home.refetch()}
          />
        ) : data ? (
          <>
            {home.isError ? (
              <ErrorBanner message="部分内容刷新失败，当前展示上次结果。" onRetry={() => void home.refetch()} />
            ) : null}

            {data.banners.length ? (
              <ScrollView
                horizontal
                showsHorizontalScrollIndicator={false}
                contentContainerStyle={styles.bannerContent}
                snapToInterval={bannerWidth + spacing.md}
                decelerationRate="fast"
              >
                {data.banners.map((banner) => {
                  const source = bannerImageSource(banner.image_url);
                  return (
                    <Pressable
                      key={banner.id}
                      accessibilityRole="button"
                      accessibilityLabel={banner.title || "商城活动"}
                      onPress={() => {
                        if (banner.link_type === "product") {
                          router.push(`/mall/product/${encodeURIComponent(banner.link_value)}`);
                        } else if (banner.link_type === "category") {
                          router.push(`/mall/search?category=${encodeURIComponent(banner.link_value)}`);
                        }
                      }}
                      style={[styles.banner, { width: bannerWidth }]}
                    >
                      {source ? (
                        <Image source={source} style={styles.bannerImage} resizeMode="cover" />
                      ) : (
                        <>
                          <View style={styles.bannerFallback}><Text style={styles.bannerFallbackText}>SaleBot</Text></View>
                          <View style={styles.bannerCaption}>
                            <Text style={styles.bannerTitle} numberOfLines={1}>{banner.title}</Text>
                          </View>
                        </>
                      )}
                    </Pressable>
                  );
                })}
              </ScrollView>
            ) : null}

            {data.categories.length ? (
              <View>
                <View style={styles.sectionHead}>
                  <Text style={styles.sectionTitle}>商品分类</Text>
                  <Pressable accessibilityRole="button" accessibilityLabel="查看全部商品" onPress={() => router.push("/mall/search")}>
                    <Text style={styles.sectionLink}>全部商品 ›</Text>
                  </Pressable>
                </View>
                <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.categoryContent}>
                  {data.categories.map((category) => (
                    <Pressable
                      key={category.category}
                      accessibilityRole="button"
                      accessibilityLabel={`分类 ${category.category}`}
                      onPress={() => router.push(`/mall/search?category=${encodeURIComponent(category.category)}`)}
                      style={styles.categoryChip}
                    >
                      <View style={styles.categoryIcon}>
                        <Text style={styles.categoryIconText}>{category.category.slice(0, 1)}</Text>
                      </View>
                      <Text style={styles.categoryText} numberOfLines={1}>{category.category}</Text>
                      <Text style={styles.categoryCount}>{category.count} 件</Text>
                    </Pressable>
                  ))}
                </ScrollView>
              </View>
            ) : null}

            <View>
              <View style={styles.sectionHead}>
                <Text style={styles.sectionTitle}>热销推荐</Text>
                <Pressable accessibilityRole="button" accessibilityLabel="打开商品搜索" onPress={() => router.push("/mall/search")}>
                  <Text style={styles.sectionLink}>查看全部 ›</Text>
                </Pressable>
              </View>
              {data.products.length ? (
                <View style={styles.grid}>
                  {pairs(data.products).map((row, index) => (
                    <View key={index} style={styles.gridRow}>
                      {row.map((product) => (
                        <ProductCard
                          key={product.id}
                          product={product}
                          onPress={() => router.push(`/mall/product/${encodeURIComponent(product.id)}`)}
                          style={styles.gridCard}
                        />
                      ))}
                      {row.length === 1 ? <View style={styles.gridCard} /> : null}
                    </View>
                  ))}
                </View>
              ) : (
                <Text style={styles.empty}>暂无商品，稍后再来看看。</Text>
              )}
            </View>
          </>
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  content: {
    paddingBottom: spacing.xxl,
    gap: spacing.lg,
  },
  header: {
    paddingHorizontal: spacing.xl,
    paddingTop: spacing.lg,
    gap: spacing.md,
  },
  headerTop: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  headerTitle: {
    gap: 2,
  },
  eyebrow: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "800",
    letterSpacing: 1.1,
  },
  title: {
    color: colors.text,
    fontSize: 28,
    fontWeight: "800",
    lineHeight: 36,
  },
  headerActions: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  headerButton: {
    minHeight: 34,
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    alignItems: "center",
    justifyContent: "center",
  },
  cartButton: {
    minHeight: 34,
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    backgroundColor: colors.primarySoft,
    alignItems: "center",
    justifyContent: "center",
  },
  headerButtonText: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "700",
  },
  cartBadge: {
    position: "absolute",
    right: -5,
    top: -7,
    minWidth: 18,
    height: 18,
    paddingHorizontal: 4,
    borderRadius: 9,
    backgroundColor: colors.danger,
    alignItems: "center",
    justifyContent: "center",
  },
  cartBadgeText: {
    color: colors.white,
    fontSize: 9,
    fontWeight: "800",
  },
  searchBox: {
    minHeight: 44,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  searchIcon: {
    color: colors.muted,
    fontSize: 21,
    lineHeight: 22,
  },
  searchPlaceholder: {
    color: "#98A2B3",
    fontSize: 14,
  },
  quickRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  quickChip: {
    minHeight: 34,
    paddingHorizontal: spacing.md,
    justifyContent: "center",
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  quickChipText: {
    color: colors.text,
    fontSize: 12,
    fontWeight: "600",
  },
  bannerContent: {
    paddingHorizontal: spacing.xl,
    gap: spacing.md,
  },
  banner: {
    aspectRatio: 3,
    borderRadius: radii.lg,
    overflow: "hidden",
    backgroundColor: colors.subtle,
  },
  bannerImage: {
    width: "100%",
    height: "100%",
  },
  bannerFallback: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  bannerFallbackText: {
    color: colors.muted,
    fontSize: 18,
    fontWeight: "700",
  },
  bannerCaption: {
    position: "absolute",
    left: spacing.md,
    bottom: spacing.md,
    borderRadius: radii.sm,
    backgroundColor: "rgba(16,24,40,0.58)",
    paddingHorizontal: spacing.sm,
    paddingVertical: 4,
    maxWidth: "80%",
  },
  bannerTitle: {
    color: colors.white,
    fontSize: 12,
    fontWeight: "600",
  },
  sectionHead: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: spacing.xl,
    marginBottom: spacing.md,
  },
  sectionTitle: {
    color: colors.text,
    fontSize: 18,
    fontWeight: "800",
  },
  sectionLink: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "600",
  },
  categoryContent: {
    paddingHorizontal: spacing.xl,
    gap: spacing.md,
  },
  categoryChip: {
    minWidth: 92,
    alignItems: "center",
    gap: 5,
    padding: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  categoryIcon: {
    width: 36,
    height: 36,
    borderRadius: 12,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.primarySoft,
  },
  categoryIconText: {
    color: colors.primary,
    fontSize: 15,
    fontWeight: "800",
  },
  categoryText: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "600",
    maxWidth: 92,
  },
  categoryCount: {
    color: colors.muted,
    fontSize: 10,
  },
  grid: {
    paddingHorizontal: spacing.xl,
    gap: spacing.md,
  },
  gridRow: {
    flexDirection: "row",
    gap: spacing.md,
  },
  gridCard: {
    flex: 1,
  },
  empty: {
    color: colors.muted,
    textAlign: "center",
    paddingVertical: spacing.xxl,
  },
});
