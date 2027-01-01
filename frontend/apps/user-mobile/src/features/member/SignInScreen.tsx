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
import type { SignCalendar, SignResult } from "./types";

export function SignInScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [signing, setSigning] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const signQuery = useQuery({
    queryKey: ["member", "sign"],
    queryFn: () => apiClient.get<SignCalendar>("/api/v1/mall/sign/calendar"),
  });
  const calendar = signQuery.data;
  const records = [...(calendar?.records ?? [])].reverse();

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/member");
  }

  async function sign() {
    if (!calendar || calendar.signed_today || signing) return;
    setSigning(true);
    setError("");
    setNotice("");
    try {
      const result = await apiClient.post<SignResult>("/api/v1/mall/sign", {});
      setNotice(
        result.already_signed
          ? "今日已签到"
          : `签到成功：第 ${result.days} 天，获得 ${result.reward_integral} 积分、${result.reward_growth} 成长值`,
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["member", "sign"] }),
        queryClient.invalidateQueries({ queryKey: ["member", "center"] }),
        queryClient.invalidateQueries({ queryKey: ["points", "account"] }),
        queryClient.invalidateQueries({ queryKey: ["points", "flows"] }),
      ]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "签到失败");
    } finally {
      setSigning(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="每日签到" subtitle="连续签到奖励更丰厚，断签后从第 1 天重新开始" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={signQuery.isRefetching}
            onRefresh={() => void signQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}
        {signQuery.isLoading ? (
          <LoadingView message="正在加载签到日历…" />
        ) : signQuery.isError || !calendar ? (
          <ErrorBanner
            message={signQuery.error instanceof Error ? signQuery.error.message : "签到信息加载失败"}
            onRetry={() => void signQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.heroCard}>
              <View style={styles.heroTop}>
                <View style={styles.flex}>
                  <Text style={styles.heroEyebrow}>今日签到</Text>
                  <Text style={styles.heroTitle}>{calendar.today}</Text>
                </View>
                <Badge
                  label={calendar.signed_today ? "今日已签" : "今日未签"}
                  tone={calendar.signed_today ? "success" : "warning"}
                />
              </View>
              <View style={styles.metrics}>
                <View style={styles.metric}>
                  <Text style={styles.metricValue}>{calendar.continuous_days}</Text>
                  <Text style={styles.metricLabel}>连续签到（天）</Text>
                </View>
                <View style={styles.metric}>
                  <Text style={styles.metricValue}>{calendar.total_days}</Text>
                  <Text style={styles.metricLabel}>累计签到（天）</Text>
                </View>
              </View>
              <AppButton
                title={calendar.signed_today ? "今日已签到" : "立即签到"}
                loading={signing}
                disabled={calendar.signed_today || signing}
                onPress={() => void sign()}
              />
            </View>

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>连续签到奖励</Text>
            </View>
            {calendar.rules.length ? (
              calendar.rules.map((rule) => (
                <View key={rule.id} style={styles.ruleCard}>
                  <View style={styles.flex}>
                    <Text style={styles.ruleTitle}>第 {rule.days} 天</Text>
                    <Text style={styles.muted}>
                      积分 +{rule.reward_integral} · 成长值 +{rule.reward_growth}
                      {rule.is_cycle ? " · 可循环" : ""}
                    </Text>
                  </View>
                  {rule.is_cycle && calendar.continuous_days >= rule.days ? (
                    <Badge label="已解锁" tone="success" />
                  ) : null}
                </View>
              ))
            ) : (
              <EmptyHint>暂未配置签到规则。</EmptyHint>
            )}

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>{calendar.month} 签到记录</Text>
              <Badge label={`${calendar.records.length} 次`} />
            </View>
            {records.length ? (
              records.map((record) => (
                <View key={record.id} style={styles.recordCard}>
                  <View style={styles.flex}>
                    <Text style={styles.recordTitle}>
                      {record.sign_date} · 连续第 {record.days} 天
                    </Text>
                    <Text style={styles.muted}>
                      积分 +{record.reward_integral} · 成长值 +{record.reward_growth} ·{" "}
                      {formatDateTime(record.created_at) || "—"}
                    </Text>
                  </View>
                </View>
              ))
            ) : (
              <EmptyHint>本月还没有签到记录。</EmptyHint>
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
    gap: spacing.lg,
  },
  heroTop: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  heroEyebrow: { color: colors.muted, fontSize: 12, fontWeight: "700" },
  heroTitle: { color: colors.text, fontSize: 26, fontWeight: "800", marginTop: 3 },
  metrics: { flexDirection: "row", gap: spacing.md },
  metric: {
    flex: 1,
    backgroundColor: colors.primarySoft,
    borderRadius: radii.md,
    padding: spacing.md,
    gap: 3,
  },
  metricValue: { color: colors.primary, fontSize: 24, fontWeight: "800" },
  metricLabel: { color: colors.muted, fontSize: 11 },
  sectionHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginTop: spacing.sm,
  },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  ruleCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  ruleTitle: { color: colors.text, fontSize: 14, fontWeight: "700", marginBottom: 3 },
  recordCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  recordTitle: { color: colors.text, fontSize: 14, fontWeight: "700", marginBottom: 4 },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
});
