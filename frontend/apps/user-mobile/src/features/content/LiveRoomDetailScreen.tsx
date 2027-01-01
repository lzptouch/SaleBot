import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import * as Linking from "expo-linking";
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
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type { LiveRoom } from "./types";

function timeRange(start?: string, end?: string): string {
  const startText = formatDateTime(start);
  const endText = formatDateTime(end);
  if (startText && endText) return `${startText} ~ ${endText}`;
  return startText || endText || "时间待定";
}

export function LiveRoomDetailScreen() {
  const router = useRouter();
  const params = useLocalSearchParams<{ roomId?: string | string[] }>();
  const roomId = Array.isArray(params.roomId) ? params.roomId[0] : params.roomId ?? "";
  const [error, setError] = useState("");

  const roomQuery = useQuery({
    queryKey: ["content", "live-room", roomId],
    enabled: !!roomId,
    queryFn: () => apiClient.get<LiveRoom>(`/api/v1/mall/live/rooms/${encodeURIComponent(roomId)}`),
  });
  const room = roomQuery.data;
  const cover = productImageSource(room?.cover_url);

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace({ pathname: "/content", params: { tab: "live" } });
  }

  async function openRoom() {
    if (!room?.room_url) return;
    setError("");
    try {
      await Linking.openURL(room.room_url);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "无法打开直播间链接");
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="直播间" subtitle={room?.anchor_name || "直播商品与回放"} onBack={back} />
      <ScrollView contentContainerStyle={styles.content}>
        {error ? <ErrorBanner message={error} /> : null}
        {roomQuery.isPending ? (
          <LoadingView message="正在加载直播间…" />
        ) : roomQuery.isError || !room ? (
          <ErrorBanner
            message={roomQuery.error instanceof Error ? roomQuery.error.message : "直播间不存在或已下线"}
            onRetry={() => void roomQuery.refetch()}
          />
        ) : (
          <>
            {cover ? (
              <Image source={cover} style={styles.cover} resizeMode="cover" />
            ) : (
              <View style={[styles.cover, styles.placeholder]}>
                <Text style={styles.placeholderText}>LIVE</Text>
              </View>
            )}
            <View style={styles.card}>
              <View style={styles.rowBetween}>
                <Text style={styles.title}>{room.title}</Text>
                <Badge label={room.anchor_name || "主播"} tone="warning" />
              </View>
              <Text style={styles.muted}>直播时间 {timeRange(room.starts_at, room.ends_at)}</Text>
              {room.room_url ? (
                <>
                  <Text style={styles.muted}>外部直播间地址：</Text>
                  <Text style={styles.linkValue} selectable>{room.room_url}</Text>
                  <AppButton title="打开直播间" onPress={() => void openRoom()} />
                  <Text style={styles.muted}>外部直播能力以配置的直播间为准，当前 App 不伪造直播流或开播结果。</Text>
                </>
              ) : (
                <Text style={styles.muted}>未配置外部直播间地址，当前展示直播商品列表。</Text>
              )}
            </View>

            <Text style={styles.sectionTitle}>直播商品</Text>
            {room.products.length ? (
              room.products.map((product) => {
                const source = productImageSource(product.image_url);
                return (
                  <Pressable
                    key={product.id}
                    accessibilityRole="button"
                    accessibilityLabel={`直播商品 ${product.title}`}
                    onPress={() =>
                      router.push({
                        pathname: "/mall/product/[productId]",
                        params: { productId: product.id },
                      })
                    }
                    style={({ pressed }) => [styles.productRow, pressed && styles.pressed]}
                  >
                    {source ? (
                      <Image source={source} style={styles.productImage} resizeMode="cover" />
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
              <Text style={styles.muted}>该直播间暂未配置商品。</Text>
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
  cover: { width: "100%", height: 190, borderRadius: radii.lg, backgroundColor: colors.subtle },
  placeholder: { alignItems: "center", justifyContent: "center" },
  placeholderText: { color: colors.muted, fontSize: 22, fontWeight: "900", letterSpacing: 2 },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  rowBetween: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: spacing.md },
  title: { color: colors.text, fontSize: 18, fontWeight: "800", flex: 1, lineHeight: 25 },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  linkValue: { color: colors.primary, fontSize: 12, lineHeight: 18 },
  sectionTitle: { color: colors.text, fontSize: 15, fontWeight: "800", marginTop: spacing.sm },
  productRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
  },
  pressed: { opacity: 0.75 },
  productImage: { width: 56, height: 56, borderRadius: radii.sm, backgroundColor: colors.subtle },
  itemTitle: { color: colors.text, fontSize: 14, fontWeight: "700", lineHeight: 20 },
  price: { color: colors.primary, fontSize: 14, fontWeight: "800", marginTop: 2 },
  linkText: { color: colors.primary, fontSize: 13, fontWeight: "700" },
});
