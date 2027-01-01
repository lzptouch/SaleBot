import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import type { MallProduct } from "@salebot/types";
import { useLocalSearchParams, useRouter } from "expo-router";
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import { productImageSource } from "../../shared/media";
import {
  AppButton,
  Badge,
  ErrorBanner,
  LoadingView,
  PageHeader,
  SuccessBanner,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "./format";
import { QuantityStepper } from "./components/QuantityStepper";

type ProductReview = {
  id: string;
  rating: number;
  content: string;
  reply?: string;
  helpful_count?: number;
  images?: string[];
  created_at?: string;
};
type ProductReviewPage = {
  items: ProductReview[];
  total: number;
  page: number;
  page_size: number;
  summary: { avg_rating: number; review_count: number; distribution: Record<string, number> };
};

function newViewToken(): string {
  return `vt-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export function ProductDetailScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useLocalSearchParams<{ productId?: string | string[] }>();
  const productId = Array.isArray(params.productId) ? params.productId[0] : params.productId ?? "";
  const viewToken = useRef(newViewToken());
  const [skuId, setSkuId] = useState("");
  const [quantity, setQuantity] = useState(1);
  const [activeImage, setActiveImage] = useState("");
  const [favorite, setFavorite] = useState(false);
  const [favoriteBusy, setFavoriteBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [helpfulBusy, setHelpfulBusy] = useState("");

  const detail = useQuery({
    queryKey: ["mall", "product", productId],
    queryFn: () => apiClient.get<MallProduct>(`/api/v1/mall/products/${encodeURIComponent(productId)}?view_token=${viewToken.current}`),
    enabled: !!productId,
  });
  const product = detail.data;
  const reviewsQuery = useInfiniteQuery({
    queryKey: ["mall", "product", "reviews", productId],
    enabled: !!productId,
    initialPageParam: 1,
    queryFn: ({ pageParam }) =>
      apiClient.get<ProductReviewPage>(
        `/api/v1/mall/products/${encodeURIComponent(productId)}/reviews?page=${pageParam}&page_size=10`,
      ),
    getNextPageParam: (lastPage) =>
      lastPage.page * lastPage.page_size < lastPage.total ? lastPage.page + 1 : undefined,
  });
  const reviews = reviewsQuery.data?.pages.flatMap((page) => page.items ?? []) ?? [];
  const reviewSummary = reviewsQuery.data?.pages[0]?.summary;
  const reviewTotal = reviewsQuery.data?.pages[0]?.total ?? 0;
  const skus = product?.skus ?? [];
  const selectedSku = skus.find((item) => item.id === skuId) ?? skus[0];
  const stock = selectedSku?.stock ?? product?.stock ?? 0;
  const soldOut = stock <= 0;
  const unitPrice = selectedSku?.price ?? product?.min_price ?? product?.price ?? 0;
  const gallery = Array.from(new Set([
    ...(product?.gallery ?? []),
    ...(product?.image_url ? [product.image_url] : []),
  ])).filter(Boolean);

  useEffect(() => {
    if (!product) return;
    const first = product.skus?.find((item) => item.stock > 0) ?? product.skus?.[0];
    setSkuId(first?.id ?? "");
    setQuantity(1);
    setFavorite(Boolean(product.favorited));
    setActiveImage(first?.image_url || product.image_url || product.gallery?.[0] || "");
    setError("");
    setNotice("");
  }, [product]);

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/mall");
  }

  async function toggleFavorite() {
    if (!product || favoriteBusy) return;
    setFavoriteBusy(true);
    setError("");
    setNotice("");
    try {
      const result = favorite
        ? await apiClient.delete<{ favorited: boolean }>(`/api/v1/mall/products/${encodeURIComponent(product.id)}/favorite`)
        : await apiClient.post<{ favorited: boolean }>(`/api/v1/mall/products/${encodeURIComponent(product.id)}/favorite`, {});
      setFavorite(result.favorited);
      setNotice(result.favorited ? "已收藏商品" : "已取消收藏");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "收藏操作失败");
    } finally {
      setFavoriteBusy(false);
    }
  }

  async function markHelpful(reviewId: string) {
    if (helpfulBusy) return;
    setHelpfulBusy(reviewId);
    setError("");
    setNotice("");
    try {
      await apiClient.post(`/api/v1/mall/reviews/${encodeURIComponent(reviewId)}/helpful`, {});
      setNotice("感谢反馈，已标记为有帮助");
      await reviewsQuery.refetch();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "操作失败，请稍后重试");
    } finally {
      setHelpfulBusy("");
    }
  }

  async function addToCart() {
    if (adding) return;
    setError("");
    setNotice("");
    if (!selectedSku) {
      setError("请先选择商品规格");
      return;
    }
    if (stock <= 0) {
      setError("当前规格已售罄");
      return;
    }
    setAdding(true);
    try {
      await apiClient.post("/api/v1/mall/cart", { sku_id: selectedSku.id, quantity });
      setNotice("已加入购物车");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["mall", "home"] }),
        queryClient.invalidateQueries({ queryKey: ["mall", "cart"] }),
      ]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "加入购物车失败");
    } finally {
      setAdding(false);
    }
  }

  function buyNow() {
    if (!product || !selectedSku) {
      setError("请先选择商品规格");
      return;
    }
    if (stock <= 0) {
      setError("当前规格已售罄");
      return;
    }
    router.push({
      pathname: "/mall/checkout",
      params: {
        mode: "buy_now",
        product_id: product.id,
        sku_id: selectedSku.id,
        quantity: String(quantity),
      },
    });
  }

  if (detail.isPending) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="商品详情" onBack={back} />
        <LoadingView message="正在加载商品…" />
      </SafeAreaView>
    );
  }

  if (!product) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="商品详情" onBack={back} />
        <View style={styles.content}>
          <ErrorBanner
            message={detail.error instanceof Error ? detail.error.message : "商品不存在或已下架"}
            onRetry={() => void detail.refetch()}
          />
        </View>
      </SafeAreaView>
    );
  }

  const activeSource = productImageSource(activeImage);
  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <PageHeader title="商品详情" subtitle={product.category} onBack={back} />
      {(error || notice) ? (
        <View style={styles.bannerArea}>
          {error ? <ErrorBanner message={error} /> : null}
          {notice ? <SuccessBanner message={notice} /> : null}
        </View>
      ) : null}
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.gallery}>
          {activeSource ? (
            <Image source={activeSource} style={styles.heroImage} resizeMode="cover" />
          ) : (
            <View style={styles.heroPlaceholder}><Text style={styles.heroPlaceholderText}>商</Text></View>
          )}
          {gallery.length > 1 ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.thumbRow}>
              {gallery.map((url) => {
                const source = productImageSource(url);
                return (
                  <Pressable
                    key={url}
                    accessibilityRole="button"
                    accessibilityLabel="查看商品图片"
                    onPress={() => setActiveImage(url)}
                    style={[styles.thumb, activeImage === url && styles.thumbActive]}
                  >
                    {source ? <Image source={source} style={styles.thumbImage} resizeMode="cover" /> : null}
                  </Pressable>
                );
              })}
            </ScrollView>
          ) : null}
        </View>

        <View style={styles.infoCard}>
          <Text style={styles.title}>{product.title}</Text>
          {product.subtitle ? <Text style={styles.subtitle}>{product.subtitle}</Text> : null}
          <View style={styles.priceRow}>
            <Text style={styles.price}>¥{formatMoney(unitPrice)}</Text>
            <Text style={styles.meta}>已售 {product.sales ?? 0} · 库存 {stock}</Text>
          </View>
          <View style={styles.badgeRow}>
            <Badge label={product.delivery_type === "physical" ? "实物发货" : "虚拟发货"} />
            {product.review_count ? <Badge label={`评分 ${Number(product.avg_rating ?? 0).toFixed(1)} · ${product.review_count} 条评价`} tone="success" /> : null}
            {product.is_best ? <Badge label="热销" tone="warning" /> : null}
          </View>
        </View>

        {skus.length ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>选择规格</Text>
            <View style={styles.skuRow}>
              {skus.map((sku) => {
                const disabled = sku.stock <= 0;
                const selected = selectedSku?.id === sku.id;
                return (
                  <Pressable
                    key={sku.id}
                    accessibilityRole="button"
                    accessibilityLabel={`规格 ${sku.spec_text || "默认"}${disabled ? "，已售罄" : ""}`}
                    accessibilityState={{ selected, disabled }}
                    disabled={disabled}
                    onPress={() => {
                      setSkuId(sku.id);
                      setQuantity(1);
                      if (sku.image_url) setActiveImage(sku.image_url);
                    }}
                    style={[
                      styles.skuChip,
                      selected && styles.skuChipActive,
                      disabled && styles.skuChipDisabled,
                    ]}
                  >
                    <Text style={[styles.skuText, selected && styles.skuTextActive]}>
                      {sku.spec_text || "默认"}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
            <View style={styles.quantityRow}>
              <Text style={styles.sectionTitle}>购买数量</Text>
              <QuantityStepper
                value={quantity}
                max={Math.max(1, stock)}
                disabled={!selectedSku || soldOut}
                onChange={setQuantity}
              />
            </View>
          </View>
        ) : null}

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>商品介绍</Text>
          <Text style={styles.description}>{product.description || "暂无商品描述。"}</Text>
          {product.detail ? <Text style={styles.detail} selectable>{product.detail}</Text> : null}
          {product.tags?.length ? (
            <View style={styles.tagRow}>
              {product.tags.map((tag) => <Badge key={tag} label={String(tag)} />)}
            </View>
          ) : null}
        </View>

        <View style={styles.card}>
          <View style={styles.reviewHead}>
            <Text style={styles.sectionTitle}>用户评价</Text>
            {reviewSummary ? (
              <Text style={styles.reviewSummary}>
                评分 {Number(reviewSummary.avg_rating ?? 0).toFixed(1)} · {reviewTotal} 条
              </Text>
            ) : null}
          </View>
          {reviewsQuery.isPending ? (
            <Text style={styles.reviewEmpty}>正在加载评价…</Text>
          ) : reviewsQuery.isError ? (
            <ErrorBanner
              message={reviewsQuery.error instanceof Error ? reviewsQuery.error.message : "评价加载失败"}
              onRetry={() => void reviewsQuery.refetch()}
            />
          ) : reviews.length ? (
            <>
              {reviews.map((review) => (
                <View key={review.id} style={styles.reviewRow}>
                  <View style={styles.reviewHead}>
                    <Text style={styles.reviewRating}>
                      {"★".repeat(Math.max(1, Math.min(5, Number(review.rating) || 1)))}
                    </Text>
                    <Text style={styles.reviewTime}>{formatDateTime(review.created_at)}</Text>
                  </View>
                  <Text style={styles.reviewContent}>{review.content}</Text>
                  {review.images?.length ? (
                    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.reviewImageRow}>
                      {review.images.map((url, index) => {
                        const source = productImageSource(url);
                        return source ? (
                          <Image key={`${url}-${index}`} source={source} style={styles.reviewImage} resizeMode="cover" />
                        ) : null;
                      })}
                    </ScrollView>
                  ) : null}
                  {review.reply ? (
                    <Text style={styles.reviewReply}>商家回复：{review.reply}</Text>
                  ) : null}
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`标记评价有帮助 ${review.id}`}
                    disabled={!!helpfulBusy}
                    onPress={() => void markHelpful(review.id)}
                    style={styles.helpfulButton}
                  >
                    <Text style={styles.helpfulText}>
                      {helpfulBusy === review.id ? "提交中…" : `有帮助 ${review.helpful_count ?? 0}`}
                    </Text>
                  </Pressable>
                </View>
              ))}
              {reviewsQuery.hasNextPage ? (
                <AppButton
                  title={reviewsQuery.isFetchingNextPage ? "加载中…" : "加载更多评价"}
                  variant="secondary"
                  disabled={reviewsQuery.isFetchingNextPage}
                  onPress={() => void reviewsQuery.fetchNextPage()}
                />
              ) : null}
            </>
          ) : (
            <Text style={styles.reviewEmpty}>暂无评价，购买并确认收货后可以评价商品。</Text>
          )}
        </View>
      </ScrollView>
      <View style={styles.bottomBar}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={favorite ? "取消收藏" : "收藏商品"}
          disabled={favoriteBusy}
          onPress={() => void toggleFavorite()}
          style={styles.favoriteButton}
        >
          <Text style={[styles.favoriteGlyph, favorite && styles.favoriteActive]}>{favorite ? "★" : "☆"}</Text>
          <Text style={styles.favoriteText}>{favorite ? "已收藏" : "收藏"}</Text>
        </Pressable>
        <View style={styles.actionFlex}>
          <AppButton
            title="加入购物车"
            variant="secondary"
            loading={adding}
            disabled={!selectedSku || soldOut}
            onPress={() => void addToCart()}
          />
        </View>
        <View style={styles.actionFlex}>
          <AppButton title="立即购买" disabled={!selectedSku || soldOut} onPress={buyNow} />
        </View>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  bannerArea: {
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.sm,
    gap: spacing.sm,
  },
  content: {
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xxl,
    gap: spacing.md,
  },
  gallery: {
    borderRadius: radii.lg,
    overflow: "hidden",
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  heroImage: {
    width: "100%",
    aspectRatio: 4 / 3,
    backgroundColor: colors.subtle,
  },
  heroPlaceholder: {
    width: "100%",
    aspectRatio: 4 / 3,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.subtle,
  },
  heroPlaceholderText: {
    color: colors.muted,
    fontSize: 36,
    fontWeight: "700",
  },
  thumbRow: {
    padding: spacing.md,
    gap: spacing.sm,
  },
  thumb: {
    width: 56,
    height: 56,
    borderRadius: radii.sm,
    overflow: "hidden",
    borderWidth: 1,
    borderColor: colors.border,
  },
  thumbActive: {
    borderColor: colors.primary,
  },
  thumbImage: {
    width: "100%",
    height: "100%",
  },
  infoCard: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  title: {
    color: colors.text,
    fontSize: 21,
    fontWeight: "800",
    lineHeight: 29,
  },
  subtitle: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 21,
  },
  priceRow: {
    flexDirection: "row",
    alignItems: "baseline",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  price: {
    color: colors.danger,
    fontSize: 28,
    fontWeight: "800",
  },
  meta: {
    color: colors.muted,
    fontSize: 12,
  },
  badgeRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  card: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  sectionTitle: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
  },
  reviewHead: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  reviewSummary: {
    color: colors.muted,
    fontSize: 12,
  },
  reviewEmpty: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 20,
  },
  reviewRow: {
    gap: spacing.sm,
    paddingTop: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  reviewRating: {
    color: "#F79009",
    fontSize: 14,
    letterSpacing: 1,
  },
  reviewTime: {
    color: colors.muted,
    fontSize: 11,
  },
  reviewContent: {
    color: colors.text,
    fontSize: 13,
    lineHeight: 21,
  },
  reviewImageRow: {
    gap: spacing.sm,
  },
  reviewImage: {
    width: 72,
    height: 72,
    borderRadius: radii.sm,
    backgroundColor: colors.subtle,
  },
  reviewReply: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
    backgroundColor: colors.subtle,
    borderRadius: radii.sm,
    padding: spacing.sm,
  },
  helpfulButton: {
    alignSelf: "flex-start",
    paddingHorizontal: spacing.md,
    paddingVertical: 6,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  helpfulText: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "600",
  },
  skuRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  skuChip: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  skuChipActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primarySoft,
  },
  skuChipDisabled: {
    opacity: 0.4,
  },
  skuText: {
    color: colors.text,
    fontSize: 13,
  },
  skuTextActive: {
    color: colors.primary,
    fontWeight: "700",
  },
  quantityRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  description: {
    color: colors.text,
    fontSize: 14,
    lineHeight: 23,
  },
  detail: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 22,
  },
  tagRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  bottomBar: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    backgroundColor: colors.surface,
  },
  favoriteButton: {
    alignItems: "center",
    justifyContent: "center",
    width: 42,
    gap: 0,
  },
  favoriteGlyph: {
    color: colors.muted,
    fontSize: 22,
    lineHeight: 24,
  },
  favoriteActive: {
    color: "#F79009",
  },
  favoriteText: {
    color: colors.muted,
    fontSize: 10,
  },
  actionFlex: {
    flex: 1,
  },
});
