import { useQuery } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import {
  Badge,
  EmptyHint,
  ErrorBanner,
  LoadingView,
  PageHeader,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "../mall/format";
import {
  AFTER_SALE_STATUS_LABELS,
  afterSaleStatusTone,
  refundTypeLabel,
  type AfterSaleRequest,
} from "./types";

type PagedAfterSales = {
  items: AfterSaleRequest[];
  total: number;
  page: number;
  page_size: number;
};

export function AfterSalesScreen() {
  const router = useRouter();
  const params = useLocalSearchParams<{ order_id?: string | string[] }>();
  const orderId = Array.isArray(params.order_id) ? params.order_id[0] : params.order_id ?? "";
  const query = useQuery({
    queryKey: ["refund-requests", orderId],
    queryFn: () =>
      apiClient.get<PagedAfterSales>(
        `/api/v1/mall/refund-requests?page=1&page_size=50${
          orderId ? `&order_id=${encodeURIComponent(orderId)}` : ""
        }`,
      ),
  });
  const items = query.data?.items ?? [];

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title={orderId ? "订单售后" : "退款与售后"}
        subtitle={`共 ${query.data?.total ?? 0} 条申请，点击查看进度与退货物流`}
        onBack={() => {
          if (router.canGoBack()) router.back();
          else router.replace("/(tabs)/profile");
        }}
      />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={query.isRefetching}
            onRefresh={() => void query.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {query.isLoading ? (
          <LoadingView message="正在加载售后记录…" />
        ) : query.isError ? (
          <ErrorBanner
            message={query.error instanceof Error ? query.error.message : "售后记录加载失败"}
            onRetry={() => void query.refetch()}
          />
        ) : items.length ? (
          items.map((item) => (
            <Pressable
              key={item.id}
              accessibilityRole="button"
              accessibilityLabel={`查看售后进度 ${item.refund_no}`}
              onPress={() =>
                router.push({
                  pathname: "/after-sales/[requestId]",
                  params: { requestId: item.id },
                })
              }
              style={({ pressed }) => [styles.card, pressed && styles.cardPressed]}
            >
              <View style={styles.topRow}>
                <Text style={styles.title}>
                  {refundTypeLabel(item.type)} · ¥{formatMoney(item.amount)}
                </Text>
                <Badge
                  label={AFTER_SALE_STATUS_LABELS[item.status] ?? item.status}
                  tone={afterSaleStatusTone(item.status)}
                />
              </View>
              <Text style={styles.meta}>
                {item.refund_no} · {formatDateTime(item.applied_at || item.created_at) || "时间未知"}
              </Text>
              <Text style={styles.reason}>{item.reason || "未填写原因"}</Text>
              {item.operator_note ? (
                <Text style={styles.meta}>商家备注：{item.operator_note}</Text>
              ) : null}
              {item.return_tracking_no ? (
                <Text style={styles.meta}>
                  退货物流：{item.return_company_code || "—"} / {item.return_tracking_no}
                </Text>
              ) : null}
              <View style={styles.footer}>
                <Text style={styles.orderLink}>订单 {item.order_id.slice(-8)}</Text>
                <Text style={styles.detailLink}>查看售后进度 ›</Text>
              </View>
            </Pressable>
          ))
        ) : (
          <EmptyHint>暂无售后记录，可在已完成或已支付的订单中申请售后。</EmptyHint>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  cardPressed: { backgroundColor: colors.primarySoft },
  topRow: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: spacing.md },
  title: { color: colors.text, fontSize: 15, fontWeight: "700", flex: 1 },
  meta: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  reason: { color: colors.text, fontSize: 14, lineHeight: 21 },
  footer: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
    marginTop: spacing.xs,
  },
  orderLink: { color: colors.muted, fontSize: 12 },
  detailLink: { color: colors.primary, fontSize: 13, fontWeight: "700" },
});
