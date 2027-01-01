import { useState } from "react";
import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import type { MallOrder } from "@salebot/types";
import { useFocusEffect, useRouter } from "expo-router";
import { useCallback } from "react";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime, statusLabel } from "../../shared/format";
import { Badge, EmptyHint, ErrorBanner, LoadingView, PageHeader } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

type OrderPage = { items: MallOrder[]; total: number; page: number; page_size: number };

const FILTERS = [
  { value: "", label: "全部" },
  { value: "created", label: "待支付" },
  { value: "paid", label: "已支付" },
  { value: "shipped", label: "已发货" },
  { value: "completed", label: "已完成" },
  { value: "cancelled", label: "已取消" },
  { value: "refunded", label: "已退款" },
];

function tone(status: string): "default" | "primary" | "success" | "danger" | "warning" {
  if (status === "completed") return "success";
  if (status === "cancelled" || status === "refunded") return "danger";
  if (status === "created") return "warning";
  return "primary";
}

export function OrderListScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [status, setStatus] = useState("");
  const orders = useInfiniteQuery({
    queryKey: ["orders", status],
    initialPageParam: 1,
    queryFn: ({ pageParam }) =>
      apiClient.get<OrderPage>(
        `/api/v1/mall/orders?status=${encodeURIComponent(status)}&page=${pageParam}&page_size=10`,
      ),
    getNextPageParam: (lastPage) =>
      lastPage.page * lastPage.page_size < lastPage.total ? lastPage.page + 1 : undefined,
  });
  const items = orders.data?.pages.flatMap((page) => page.items) ?? [];
  const total = orders.data?.pages[0]?.total ?? 0;

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["orders"] });
    }, [queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/profile");
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="我的订单" subtitle={total ? `共 ${total} 笔订单` : "查看订单与物流信息"} onBack={back} />
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        style={styles.filterBar}
        contentContainerStyle={styles.filterContent}
      >
        {FILTERS.map((filter) => (
          <Pressable
            key={filter.value || "all"}
            accessibilityRole="button"
            accessibilityLabel={`筛选${filter.label}订单`}
            accessibilityState={{ selected: status === filter.value }}
            onPress={() => setStatus(filter.value)}
            style={[styles.filterChip, status === filter.value && styles.filterChipActive]}
          >
            <Text style={[styles.filterText, status === filter.value && styles.filterTextActive]}>{filter.label}</Text>
          </Pressable>
        ))}
      </ScrollView>
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={orders.isRefetching && !orders.isFetchingNextPage}
            onRefresh={() => void orders.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {orders.isPending ? (
          <LoadingView message="正在加载订单…" />
        ) : orders.isError && !orders.data ? (
          <ErrorBanner
            message={orders.error instanceof Error ? orders.error.message : "订单加载失败"}
            onRetry={() => void orders.refetch()}
          />
        ) : items.length ? (
          items.map((order) => (
            <Pressable
              key={order.id}
              accessibilityRole="button"
              accessibilityLabel={`订单 ${order.order_no}，${statusLabel(order.status)}`}
              onPress={() => router.push(`/orders/${encodeURIComponent(order.id)}`)}
              style={({ pressed }) => [styles.card, pressed && styles.cardPressed]}
            >
              <View style={styles.cardTop}>
                <Text style={styles.orderNo}>{order.order_no}</Text>
                <Badge label={order.status_label || statusLabel(order.status)} tone={tone(order.status)} />
              </View>
              <Text style={styles.amount}>实付 ¥{Number(order.pay_amount ?? 0).toFixed(2)}</Text>
              <View style={styles.metaRow}>
                <Text style={styles.metaText}>{formatDateTime(order.created_at)}</Text>
                <Text style={styles.metaText}>
                  {order.logistics_no ? `物流 ${order.logistics_no}` : order.pay_method ? `支付方式 ${order.pay_method}` : "查看详情"}
                </Text>
              </View>
            </Pressable>
          ))
        ) : (
          <View style={styles.empty}>
            <EmptyHint>还没有{status ? FILTERS.find((item) => item.value === status)?.label : ""}订单。</EmptyHint>
          </View>
        )}
        {orders.hasNextPage ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="加载更多订单"
            disabled={orders.isFetchingNextPage}
            onPress={() => void orders.fetchNextPage()}
            style={styles.moreButton}
          >
            {orders.isFetchingNextPage ? (
              <ActivityIndicator size="small" color={colors.primary} />
            ) : (
              <Text style={styles.moreText}>加载更多</Text>
            )}
          </Pressable>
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
  filterBar: {
    flexGrow: 0,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  filterContent: {
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
    gap: spacing.sm,
  },
  filterChip: {
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  filterChipActive: {
    backgroundColor: colors.primary,
    borderColor: colors.primary,
  },
  filterText: {
    color: colors.muted,
    fontSize: 13,
    fontWeight: "600",
  },
  filterTextActive: {
    color: colors.white,
  },
  content: {
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.xxl,
    gap: spacing.md,
  },
  card: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  cardPressed: {
    backgroundColor: colors.primarySoft,
  },
  cardTop: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    gap: spacing.sm,
  },
  orderNo: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
    flexShrink: 1,
  },
  amount: {
    color: colors.text,
    fontSize: 20,
    fontWeight: "800",
  },
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  metaText: {
    color: colors.muted,
    fontSize: 11,
    flexShrink: 1,
  },
  empty: {
    alignItems: "center",
    paddingVertical: spacing.xxl,
  },
  moreButton: {
    minHeight: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  moreText: {
    color: colors.primary,
    fontSize: 14,
    fontWeight: "700",
  },
});
