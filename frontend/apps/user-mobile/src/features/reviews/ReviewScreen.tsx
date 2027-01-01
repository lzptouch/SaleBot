import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { MallOrder } from "@salebot/types";
import { useLocalSearchParams, useRouter } from "expo-router";
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { buildUploadForm } from "../../shared/api/upload";
import { productImageSource } from "../../shared/media";
import {
  AppButton,
  ErrorBanner,
  LoadingView,
  PageHeader,
  SuccessBanner,
  TextField,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { pickChatImage } from "../chat/pickChatImage";
import { formatMoney } from "../mall/format";

export function ReviewScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useLocalSearchParams<{
    orderId?: string | string[];
    itemId?: string | string[];
  }>();
  const orderId = Array.isArray(params.orderId) ? params.orderId[0] : params.orderId ?? "";
  const itemId = Array.isArray(params.itemId) ? params.itemId[0] : params.itemId ?? "";
  const [rating, setRating] = useState(5);
  const [content, setContent] = useState("");
  const [images, setImages] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const orderQuery = useQuery({
    queryKey: ["order", orderId],
    queryFn: () => apiClient.get<MallOrder>(`/api/v1/mall/orders/${encodeURIComponent(orderId)}`),
    enabled: !!orderId,
  });
  const order = orderQuery.data;
  const item = (order?.items ?? []).find((row) => row.id === itemId);

  function backToOrder() {
    if (orderId) {
      router.replace({
        pathname: "/orders/[orderId]",
        params: { orderId },
      });
    } else {
      router.back();
    }
  }

  async function uploadImage() {
    if (uploading || images.length >= 9 || submitted) return;
    setError("");
    setNotice("");
    setUploading(true);
    try {
      const asset = await pickChatImage("library");
      if (!asset) return;
      const uploaded = await apiClient.postForm<{ url: string }>(
        "/api/v1/mall/review-images/upload",
        await buildUploadForm(asset),
        { timeoutMs: 120_000 },
      );
      if (!uploaded.url) throw new Error("图片上传未返回地址");
      setImages((current) => [...current, uploaded.url].slice(0, 9));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "评价图片上传失败");
    } finally {
      setUploading(false);
    }
  }

  async function submit() {
    if (submitting || submitted) return;
    setError("");
    setNotice("");
    const text = content.trim();
    if (!text) {
      setError("请填写评价内容");
      return;
    }
    if (text.length > 1000) {
      setError("评价内容不能超过 1000 字");
      return;
    }
    setSubmitting(true);
    try {
      const created = await apiClient.post<{ status?: string }>(
        `/api/v1/mall/orders/${encodeURIComponent(orderId)}/reviews`,
        { order_item_id: itemId, rating, content: text, images },
      );
      setSubmitted(true);
      setNotice(
        created.status === "pending"
          ? "评价已提交，将在审核通过后展示"
          : "评价发布成功，感谢反馈",
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["mall", "product", item?.product_id] }),
        queryClient.invalidateQueries({ queryKey: ["orders"] }),
        queryClient.invalidateQueries({ queryKey: ["order", orderId] }),
      ]);
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "评价提交失败";
      setError(message.includes("已评价过") ? "该商品已评价过，不能重复提交。" : message);
    } finally {
      setSubmitting(false);
    }
  }

  if (orderQuery.isLoading) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="评价商品" onBack={backToOrder} />
        <LoadingView message="正在加载订单商品…" />
      </SafeAreaView>
    );
  }
  if (orderQuery.isError || !order || !item) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="评价商品" onBack={backToOrder} />
        <View style={styles.content}>
          <ErrorBanner
            message={orderQuery.error instanceof Error ? orderQuery.error.message : "未找到订单商品"}
            onRetry={() => void orderQuery.refetch()}
          />
          <AppButton title="返回订单" variant="secondary" onPress={backToOrder} />
        </View>
      </SafeAreaView>
    );
  }

  const imageSource = productImageSource(item.image_url);
  const reviewable = order.status === "completed" && !submitted;

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="评价商品" subtitle={order.order_no} onBack={backToOrder} />
      <ScrollView contentContainerStyle={styles.content}>
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}

        <View style={styles.itemCard}>
          {imageSource ? (
            <Image source={imageSource} style={styles.itemImage} />
          ) : (
            <View style={[styles.itemImage, styles.placeholder]}>
              <Text style={styles.placeholderText}>商</Text>
            </View>
          )}
          <View style={styles.itemMain}>
            <Text style={styles.itemTitle}>{item.title}</Text>
            <Text style={styles.itemMeta}>{item.sku_title || "默认规格"}</Text>
            <Text style={styles.itemMeta}>¥{formatMoney(item.price)} · 数量 {item.quantity}</Text>
          </View>
        </View>

        {order.status !== "completed" ? (
          <ErrorBanner message="订单完成后才能评价，请确认收货后再来。" />
        ) : null}

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>综合评分</Text>
          <View style={styles.stars} accessibilityRole="radiogroup">
            {[1, 2, 3, 4, 5].map((value) => (
              <Pressable
                key={value}
                accessibilityRole="radio"
                accessibilityLabel={`${value} 星`}
                accessibilityState={{ selected: rating === value, disabled: !reviewable }}
                disabled={!reviewable}
                hitSlop={6}
                onPress={() => setRating(value)}
                style={styles.starButton}
              >
                <Text style={[styles.star, value <= rating && styles.starActive]}>
                  {value <= rating ? "★" : "☆"}
                </Text>
              </Pressable>
            ))}
          </View>
          <Text style={styles.ratingText}>{rating} 分 · {rating >= 4 ? "推荐" : rating >= 3 ? "一般" : "不推荐"}</Text>
        </View>

        <View style={styles.card}>
          <TextField
            label="评价内容"
            hint={`分享商品质量、使用体验或售后感受（必填，${content.length}/1000）`}
            placeholder="说说这件商品的使用感受…"
            multiline
            maxLength={1000}
            editable={reviewable}
            value={content}
            onChangeText={setContent}
          />
        </View>

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>评价图片</Text>
          <Text style={styles.muted}>最多上传 9 张，上传后随评价一起提交。</Text>
          {images.length ? (
            <View style={styles.imageRow}>
              {images.map((url, index) => {
                const source = productImageSource(url);
                return (
                  <View key={`${url}-${index}`} style={styles.imageWrapper}>
                    {source ? <Image source={source} style={styles.reviewImage} /> : null}
                    {reviewable ? (
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={`移除评价图片 ${index + 1}`}
                        disabled={uploading}
                        onPress={() => setImages((current) => current.filter((_, position) => position !== index))}
                        style={styles.removeImage}
                      >
                        <Text style={styles.removeImageText}>×</Text>
                      </Pressable>
                    ) : null}
                  </View>
                );
              })}
            </View>
          ) : null}
          {reviewable ? (
            <AppButton
              title={uploading ? "图片上传中…" : images.length >= 9 ? "已上传 9 张" : "＋ 上传评价图片"}
              variant="secondary"
              loading={uploading}
              disabled={uploading || images.length >= 9}
              onPress={() => void uploadImage()}
            />
          ) : null}
        </View>

        {submitted ? (
          <AppButton title="返回订单" onPress={backToOrder} />
        ) : (
          <AppButton
            title="提交评价"
            loading={submitting}
            disabled={!reviewable || submitting || uploading || !content.trim()}
            onPress={() => void submit()}
          />
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  itemCard: {
    flexDirection: "row",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  itemImage: { width: 72, height: 72, borderRadius: radii.md, backgroundColor: colors.subtle },
  placeholder: { alignItems: "center", justifyContent: "center" },
  placeholderText: { color: colors.muted, fontSize: 20, fontWeight: "700" },
  itemMain: { flex: 1, gap: 4 },
  itemTitle: { color: colors.text, fontSize: 15, fontWeight: "700" },
  itemMeta: { color: colors.muted, fontSize: 12 },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.md,
  },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  stars: { flexDirection: "row", gap: spacing.sm },
  starButton: { minWidth: 38, minHeight: 40, alignItems: "center", justifyContent: "center" },
  star: { fontSize: 32, lineHeight: 36, color: "#C4C8D0" },
  starActive: { color: "#F79009" },
  ratingText: { color: colors.muted, fontSize: 13 },
  imageRow: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  imageWrapper: { width: 78, height: 78, borderRadius: radii.md, overflow: "hidden" },
  reviewImage: { width: 78, height: 78, backgroundColor: colors.subtle },
  removeImage: {
    position: "absolute",
    top: 4,
    right: 4,
    width: 22,
    height: 22,
    borderRadius: 11,
    backgroundColor: "rgba(16, 24, 40, 0.75)",
    alignItems: "center",
    justifyContent: "center",
  },
  removeImageText: { color: colors.white, fontSize: 16, fontWeight: "700", lineHeight: 18 },
});
