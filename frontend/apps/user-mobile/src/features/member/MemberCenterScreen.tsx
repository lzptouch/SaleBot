import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import {
  AppButton,
  Badge,
  EmptyHint,
  ErrorBanner,
  LoadingView,
  PageHeader,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "../mall/format";
import { levelDiscountLabel, memberProgress } from "./helpers";
import type { MemberLevel, MemberPoints, MemberProfile } from "./types";

type MemberCenterData = {
  profile: MemberProfile;
  levels: MemberLevel[];
  points: MemberPoints;
};

export function MemberCenterScreen() {
  const router = useRouter();
  const centerQuery = useQuery({
    queryKey: ["member", "center"],
    queryFn: async (): Promise<MemberCenterData> => {
      const [profile, levels, points] = await Promise.all([
        apiClient.get<MemberProfile>("/api/v1/mall/member/profile"),
        apiClient.get<{ items: MemberLevel[] }>("/api/v1/mall/member/levels"),
        apiClient.get<MemberPoints>("/api/v1/mall/points"),
      ]);
      return { profile, levels: levels.items ?? [], points };
    },
  });
  const data = centerQuery.data;

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/profile");
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="会员中心" subtitle="等级、成长值与专享权益" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={centerQuery.isRefetching}
            onRefresh={() => void centerQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {centerQuery.isLoading ? (
          <LoadingView message="正在加载会员信息…" />
        ) : centerQuery.isError || !data ? (
          <ErrorBanner
            message={centerQuery.error instanceof Error ? centerQuery.error.message : "会员信息加载失败"}
            onRetry={() => void centerQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.heroCard}>
              <View style={styles.heroTop}>
                <View style={styles.flex}>
                  <Text style={styles.heroEyebrow}>当前等级</Text>
                  <Text style={styles.levelName}>{data.profile.level?.name ?? "普通会员"}</Text>
                </View>
                <View style={styles.heroBadge}>
                  <Text style={styles.heroBadgeText}>{levelDiscountLabel(data.profile.level?.discount_rate)}</Text>
                </View>
              </View>

              <View style={styles.metrics}>
                <View style={styles.metric}>
                  <Text style={styles.metricValue}>{data.profile.growth_value}</Text>
                  <Text style={styles.metricLabel}>成长值</Text>
                </View>
                <View style={styles.metric}>
                  <Text style={styles.metricValue}>¥{formatMoney(data.profile.total_consume)}</Text>
                  <Text style={styles.metricLabel}>累计消费</Text>
                </View>
                <View style={styles.metric}>
                  <Text style={styles.metricValue}>{data.points.balance}</Text>
                  <Text style={styles.metricLabel}>可用积分</Text>
                </View>
              </View>

              <View style={styles.progressHeader}>
                <Text style={styles.progressLabel}>
                  {data.profile.next_level ? `下一等级：${data.profile.next_level.name}` : "已是最高会员等级"}
                </Text>
                <Text style={styles.progressValue}>
                  {data.profile.next_level
                    ? `还差 ${data.profile.next_level.gap} 成长值`
                    : "保持当前等级"}
                </Text>
              </View>
              <View style={styles.progressTrack}>
                <View
                  style={[
                    styles.progressFill,
                    { width: `${Math.round(memberProgress(data.profile) * 100)}%` as `${number}%` },
                  ]}
                />
              </View>
              {(data.profile.level?.benefits ?? []).length ? (
                <View style={styles.benefits}>
                  {(data.profile.level?.benefits ?? []).map((benefit) => (
                    <View key={benefit} style={styles.benefitChip}>
                      <Text style={styles.benefitText}>{benefit}</Text>
                    </View>
                  ))}
                </View>
              ) : (
                <Text style={styles.muted}>当前等级暂无额外展示权益。</Text>
              )}
            </View>

            <View style={styles.actionRow}>
              <View style={styles.flex}>
                <AppButton
                  title="每日签到"
                  variant="secondary"
                  onPress={() => router.push("/member/sign")}
                />
              </View>
              <View style={styles.flex}>
                <AppButton
                  title="积分抽奖"
                  variant="secondary"
                  onPress={() => router.push("/member/luckdraw")}
                />
              </View>
            </View>
            <AppButton title="查看积分与流水" variant="secondary" onPress={() => router.push("/points")} />

            <View style={styles.sectionHeader}>
              <Text style={styles.sectionTitle}>会员等级与权益</Text>
              <Badge label={`${data.levels.length} 个等级`} />
            </View>
            {data.levels.length ? (
              data.levels.map((level) => {
                const current = data.profile.level?.id === level.id;
                return (
                  <View key={level.id} style={[styles.levelCard, current && styles.levelCardCurrent]}>
                    <View style={styles.levelTop}>
                      <Text style={styles.levelTitle}>{level.name}</Text>
                      {current ? <Badge label="当前等级" tone="primary" /> : null}
                    </View>
                    <Text style={styles.levelMeta}>
                      成长值 ≥ {level.growth_threshold} · {levelDiscountLabel(level.discount_rate)}
                      {level.status === "on" ? "" : " · 已停用"}
                    </Text>
                    {(level.benefits ?? []).length ? (
                      <View style={styles.benefits}>
                        {(level.benefits ?? []).map((benefit) => (
                          <View key={benefit} style={styles.benefitChipLight}>
                            <Text style={styles.benefitLightText}>{benefit}</Text>
                          </View>
                        ))}
                      </View>
                    ) : null}
                  </View>
                );
              })
            ) : (
              <EmptyHint>暂无会员等级配置。</EmptyHint>
            )}
            <Text style={styles.note}>
              成长值会随订单、签到和运营活动按相关规则发放，达到等级门槛后自动升级。
            </Text>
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
    backgroundColor: "#0B3B72",
    borderRadius: radii.lg,
    padding: spacing.xl,
    gap: spacing.lg,
  },
  heroTop: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  heroEyebrow: { color: "#B9D5FF", fontSize: 12, fontWeight: "600" },
  levelName: { color: colors.white, fontSize: 28, fontWeight: "800", marginTop: 2 },
  heroBadge: {
    borderRadius: radii.pill,
    backgroundColor: "rgba(255, 255, 255, 0.14)",
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  heroBadgeText: { color: colors.white, fontSize: 13, fontWeight: "700" },
  metrics: { flexDirection: "row", gap: spacing.md },
  metric: { flex: 1, gap: 3 },
  metricValue: { color: colors.white, fontSize: 17, fontWeight: "800" },
  metricLabel: { color: "#B9D5FF", fontSize: 11 },
  progressHeader: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: spacing.md },
  progressLabel: { color: colors.white, fontSize: 12, fontWeight: "700", flex: 1 },
  progressValue: { color: "#B9D5FF", fontSize: 11 },
  progressTrack: {
    height: 7,
    borderRadius: radii.pill,
    backgroundColor: "rgba(255, 255, 255, 0.18)",
    overflow: "hidden",
  },
  progressFill: { height: 7, borderRadius: radii.pill, backgroundColor: "#F79009" },
  benefits: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  benefitChip: {
    backgroundColor: "rgba(255, 255, 255, 0.14)",
    borderRadius: radii.pill,
    paddingHorizontal: spacing.md,
    paddingVertical: 5,
  },
  benefitText: { color: colors.white, fontSize: 11, fontWeight: "600" },
  actionRow: { flexDirection: "row", gap: spacing.md },
  sectionHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginTop: spacing.sm,
  },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  levelCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  levelCardCurrent: { borderColor: colors.primary },
  levelTop: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: spacing.md },
  levelTitle: { color: colors.text, fontSize: 15, fontWeight: "800", flex: 1 },
  levelMeta: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  benefitChipLight: {
    backgroundColor: colors.primarySoft,
    borderRadius: radii.pill,
    paddingHorizontal: spacing.md,
    paddingVertical: 4,
  },
  benefitLightText: { color: colors.primary, fontSize: 11, fontWeight: "600" },
  muted: { color: "#B9D5FF", fontSize: 12, lineHeight: 18 },
  note: { color: colors.muted, fontSize: 12, lineHeight: 19 },
});
