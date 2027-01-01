import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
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
  SuccessBanner,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { luckdrawResultMessage } from "./helpers";
import type {
  LuckdrawConfig,
  LuckdrawPrize,
  LuckdrawRecord,
  LuckdrawResult,
  LuckdrawWinner,
} from "./types";

type PagedRecords = { items: LuckdrawRecord[]; total: number; page: number; page_size: number };
type PrizeResponse = { items: LuckdrawPrize[]; config: LuckdrawConfig };
type PointsBalance = { balance: number };
type LuckDrawData = {
  prizes: LuckdrawPrize[];
  config: LuckdrawConfig;
  records: LuckdrawRecord[];
  winners: LuckdrawWinner[];
  points: PointsBalance;
};

const RESULT_LABELS: Record<string, string> = {
  won: "已中奖",
  pending_fulfillment: "待发货",
  none: "谢谢参与",
};

function requestId(): string {
  return `luckdraw-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function LuckDrawScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [drawing, setDrawing] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const drawQuery = useQuery({
    queryKey: ["member", "luckdraw"],
    queryFn: async (): Promise<LuckDrawData> => {
      const [prizeData, recordData, winnerData, points] = await Promise.all([
        apiClient.get<PrizeResponse>("/api/v1/mall/luckdraw/prizes"),
        apiClient.get<PagedRecords>("/api/v1/mall/luckdraw/records?page=1&page_size=20"),
        apiClient.get<{ items: LuckdrawWinner[] }>("/api/v1/mall/luckdraw/winners?limit=20"),
        apiClient.get<PointsBalance>("/api/v1/mall/points"),
      ]);
      return {
        prizes: prizeData.items ?? [],
        config: prizeData.config,
        records: recordData.items ?? [],
        winners: winnerData.items ?? [],
        points,
      };
    },
  });
  const data = drawQuery.data;
  const config = data?.config;
  const availablePrizes = (data?.prizes ?? []).filter((prize) => prize.available);
  const cost = Number(config?.cost_integral ?? 0);
  const canAfford = Number(data?.points.balance ?? 0) >= cost;
  const canDraw = !!config?.enabled && availablePrizes.length > 0 && canAfford;

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/member");
  }

  async function draw() {
    if (!data || !canDraw || drawing) return;
    setDrawing(true);
    setError("");
    setNotice("");
    try {
      const result = await apiClient.post<LuckdrawResult>("/api/v1/mall/luckdraw/draw", {
        request_id: requestId(),
      });
      setNotice(luckdrawResultMessage(result.record));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["member", "luckdraw"] }),
        queryClient.invalidateQueries({ queryKey: ["points", "account"] }),
        queryClient.invalidateQueries({ queryKey: ["points", "flows"] }),
        queryClient.invalidateQueries({ queryKey: ["coupons"] }),
      ]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "抽奖失败");
    } finally {
      setDrawing(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="积分抽奖" subtitle="消耗积分参与，奖品数量有限先到先得" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={drawQuery.isRefetching}
            onRefresh={() => void drawQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}
        {drawQuery.isLoading ? (
          <LoadingView message="正在加载抽奖活动…" />
        ) : drawQuery.isError || !data || !config ? (
          <ErrorBanner
            message={drawQuery.error instanceof Error ? drawQuery.error.message : "抽奖信息加载失败"}
            onRetry={() => void drawQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.heroCard}>
              <View style={styles.heroTop}>
                <View style={styles.flex}>
                  <Text style={styles.heroEyebrow}>可用积分</Text>
                  <Text style={styles.points}>{data.points.balance}</Text>
                </View>
                <Badge
                  label={config.enabled ? `每次消耗 ${cost} 积分` : "活动已关闭"}
                  tone={config.enabled ? "primary" : "default"}
                />
              </View>
              <Text style={styles.heroMeta}>
                {config.daily_limit > 0 ? `每日限 ${config.daily_limit} 次` : "每日次数不限"}
                {" · "}
                {config.total_limit > 0 ? `累计限 ${config.total_limit} 次` : "累计次数不限"}
              </Text>
              {!canAfford ? (
                <Text style={styles.warning}>积分不足，还差 {cost - Number(data.points.balance ?? 0)} 积分。</Text>
              ) : null}
              {!availablePrizes.length ? <Text style={styles.warning}>当前没有可抽取的奖品。</Text> : null}
              <AppButton
                title={
                  config.enabled
                    ? cost > 0
                      ? `消耗 ${cost} 积分抽一次`
                      : "免费抽一次"
                    : "抽奖活动已关闭"
                }
                loading={drawing}
                disabled={!canDraw || drawing}
                onPress={() => void draw()}
              />
            </View>

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>奖品池</Text>
              <Badge label={`${availablePrizes.length} 个可抽`} />
            </View>
            {data.prizes.length ? (
              data.prizes.map((prize) => (
                <View key={prize.id} style={styles.prizeCard}>
                  <View style={styles.flex}>
                    <Text style={styles.prizeName}>{prize.name}</Text>
                    <Text style={styles.muted}>
                      {prize.stock === -1 ? "不限量" : `剩余 ${prize.stock}`}
                      {prize.prize_type === "product" ? " · 实物奖品需人工发货" : ""}
                    </Text>
                  </View>
                  <Badge
                    label={prize.available ? "可抽取" : prize.stock === 0 ? "已抽完" : "未上架"}
                    tone={prize.available ? "success" : "default"}
                  />
                </View>
              ))
            ) : (
              <EmptyHint>暂未配置奖品。</EmptyHint>
            )}

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>我的抽奖记录</Text>
              <Badge label={`${data.records.length} 条`} />
            </View>
            {data.records.length ? (
              data.records.map((record) => (
                <View key={record.id} style={styles.recordCard}>
                  <View style={styles.flex}>
                    <Text style={styles.recordTitle}>{record.prize_name || "谢谢参与"}</Text>
                    <Text style={styles.muted}>
                      消耗 {record.cost_integral} 积分 · {formatDateTime(record.created_at) || "—"}
                    </Text>
                  </View>
                  <Badge
                    label={RESULT_LABELS[record.result] ?? record.result}
                    tone={record.result === "none" ? "default" : "success"}
                  />
                </View>
              ))
            ) : (
              <EmptyHint>还没有抽奖记录。</EmptyHint>
            )}

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>最近中奖</Text>
            </View>
            {data.winners.length ? (
              data.winners.map((winner) => (
                <View key={winner.id} style={styles.recordCard}>
                  <View style={styles.flex}>
                    <Text style={styles.recordTitle}>
                      {winner.account_hint} 抽中 {winner.prize_name}
                    </Text>
                    <Text style={styles.muted}>{formatDateTime(winner.created_at) || "—"}</Text>
                  </View>
                  <Badge label={RESULT_LABELS[winner.result] ?? winner.result} tone="success" />
                </View>
              ))
            ) : (
              <EmptyHint>暂无中奖记录。</EmptyHint>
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
    padding: spacing.xl,
    gap: spacing.md,
  },
  heroTop: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  heroEyebrow: { color: colors.muted, fontSize: 12, fontWeight: "700" },
  points: { color: colors.primary, fontSize: 30, fontWeight: "800", marginTop: 2 },
  heroMeta: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  warning: { color: colors.danger, fontSize: 13, lineHeight: 20 },
  sectionHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginTop: spacing.sm,
  },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  prizeCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  prizeName: { color: colors.text, fontSize: 14, fontWeight: "700", marginBottom: 3 },
  recordCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  recordTitle: { color: colors.text, fontSize: 14, fontWeight: "700", marginBottom: 3 },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
});
