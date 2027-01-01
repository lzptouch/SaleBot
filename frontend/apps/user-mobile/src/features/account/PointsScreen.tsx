import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import {
  AppButton,
  Badge,
  EmptyHint,
  ErrorBanner,
  LoadingView,
  PageHeader,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

type PointAccount = {
  balance: number;
  total_earned: number;
  level: string;
  next_level?: { name: string; threshold: number; gap: number } | null;
  config: { earn_per_yuan?: number; points_per_yuan?: number; max_redeem_percent?: number };
};
type PointFlow = {
  id: string;
  change: number;
  balance_after: number;
  reason: string;
  ref_id?: string;
  created_at?: string;
};
type PagedFlows = { items: PointFlow[]; total: number; page: number; page_size: number };

const REASON_LABELS: Record<string, string> = {
  order_pay: "订单支付奖励",
  order_reward: "订单奖励",
  order_redeem: "下单积分抵扣",
  order_restore: "取消或退款返还",
  aftersale_restore: "售后退款积分返还",
  register: "注册奖励",
  invite: "邀请奖励",
  sign: "每日签到",
  recharge: "充值奖励",
  recharge_bonus: "充值赠送积分",
  luckdraw_cost: "抽奖消耗",
  luckdraw_prize: "抽奖奖品兑换",
  admin_adjust: "人工调整",
  test: "测试调整",
};

function reasonLabel(reason: string): string {
  return REASON_LABELS[reason] ?? reason;
}

export function PointsScreen() {
  const router = useRouter();
  const accountQuery = useQuery({
    queryKey: ["points", "account"],
    queryFn: () => apiClient.get<PointAccount>("/api/v1/mall/points"),
  });
  const flowsQuery = useInfiniteQuery({
    queryKey: ["points", "flows"],
    initialPageParam: 1,
    queryFn: ({ pageParam }) =>
      apiClient.get<PagedFlows>(`/api/v1/mall/points/flows?page=${pageParam}&page_size=20`),
    getNextPageParam: (last) =>
      last.page * last.page_size < last.total ? last.page + 1 : undefined,
  });

  const account = accountQuery.data;
  const flows = flowsQuery.data?.pages.flatMap((page) => page.items) ?? [];
  const loading = accountQuery.isLoading && flowsQuery.isLoading;
  const error = accountQuery.error ?? flowsQuery.error;
  const refreshing = accountQuery.isRefetching || flowsQuery.isRefetching;

  async function refresh() {
    await Promise.all([accountQuery.refetch(), flowsQuery.refetch()]);
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="积分"
        subtitle="余额与积分流水"
        onBack={() => {
          if (router.canGoBack()) router.back();
          else router.replace("/(tabs)/profile");
        }}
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
        {error ? (
          <ErrorBanner
            message={error instanceof Error ? error.message : "积分加载失败"}
            onRetry={() => void refresh()}
          />
        ) : null}
        {loading ? (
          <LoadingView message="正在加载积分…" />
        ) : account ? (
          <>
            <View style={styles.balanceCard}>
              <Text style={styles.balanceLabel}>可用积分</Text>
              <Text style={styles.balanceValue}>{account.balance}</Text>
              <View style={styles.levelRow}>
                <Badge label={account.level} tone="primary" />
                <Text style={styles.balanceMeta}>累计获得 {account.total_earned} 积分</Text>
              </View>
              {account.next_level ? (
                <Text style={styles.balanceMeta}>
                  距离 {account.next_level.name} 还差 {account.next_level.gap} 积分
                </Text>
              ) : (
                <Text style={styles.balanceMeta}>已达到当前最高会员等级</Text>
              )}
              <Text style={styles.balanceMeta}>
                结算时可使用积分抵扣，最高抵扣订单金额的{" "}
                {Number(account.config?.max_redeem_percent ?? 0) * 100}%
              </Text>
            </View>

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>积分流水</Text>
              <Badge label={`共 ${flowsQuery.data?.pages[0]?.total ?? 0} 条`} />
            </View>
            {flows.length ? (
              flows.map((flow) => (
                <View key={flow.id} style={styles.flowRow}>
                  <View style={styles.flowMain}>
                    <Text style={styles.flowReason}>{reasonLabel(flow.reason)}</Text>
                    <Text style={styles.flowMeta}>
                      {formatDateTime(flow.created_at) || "时间未知"} · 流水后余额 {flow.balance_after}
                    </Text>
                  </View>
                  <Text style={[styles.flowChange, flow.change < 0 && styles.flowNegative]}>
                    {flow.change > 0 ? "+" : ""}
                    {flow.change}
                  </Text>
                </View>
              ))
            ) : (
              <EmptyHint>暂无积分流水</EmptyHint>
            )}
            {flowsQuery.hasNextPage ? (
              <AppButton
                title={flowsQuery.isFetchingNextPage ? "加载中…" : "加载更多"}
                variant="secondary"
                loading={flowsQuery.isFetchingNextPage}
                onPress={() => void flowsQuery.fetchNextPage()}
              />
            ) : null}
          </>
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  balanceCard: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.lg,
    padding: spacing.xl,
    gap: spacing.sm,
  },
  balanceLabel: { color: colors.muted, fontSize: 13 },
  balanceValue: { color: colors.primary, fontSize: 40, fontWeight: "800", lineHeight: 46 },
  levelRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm, flexWrap: "wrap" },
  balanceMeta: { color: colors.muted, fontSize: 12, lineHeight: 19 },
  sectionHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginTop: spacing.sm,
  },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  flowRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  flowMain: { flex: 1, gap: 4 },
  flowReason: { color: colors.text, fontSize: 14, fontWeight: "700" },
  flowMeta: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  flowChange: { color: colors.success, fontSize: 18, fontWeight: "800" },
  flowNegative: { color: colors.danger },
});
