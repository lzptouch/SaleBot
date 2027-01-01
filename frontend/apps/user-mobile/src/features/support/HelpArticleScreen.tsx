import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import { RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { AppButton, Badge, ErrorBanner, LoadingView, PageHeader, SuccessBanner } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type { HelpArticleDetail } from "./types";

export function HelpArticleScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useLocalSearchParams<{ slug?: string | string[] }>();
  const slug = Array.isArray(params.slug) ? params.slug[0] : params.slug ?? "";
  const [feedback, setFeedback] = useState("");
  const [feedbackError, setFeedbackError] = useState("");
  const [busy, setBusy] = useState(false);

  const article = useQuery({
    queryKey: ["help", "article", slug],
    queryFn: () => apiClient.get<HelpArticleDetail>(`/api/v1/user/help/articles/${encodeURIComponent(slug)}`),
    enabled: !!slug,
  });

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/support/help");
  }

  async function sendFeedback(helpful: boolean) {
    if (!slug || busy) return;
    setBusy(true);
    setFeedback("");
    setFeedbackError("");
    try {
      await apiClient.post(`/api/v1/user/help/articles/${encodeURIComponent(slug)}/feedback`, { helpful });
      setFeedback(helpful ? "感谢反馈，很高兴帮到您。" : "已收到反馈，我们会继续完善。");
      await queryClient.invalidateQueries({ queryKey: ["help", "article", slug] });
    } catch (caught) {
      setFeedbackError(caught instanceof Error ? caught.message : "反馈提交失败");
    } finally {
      setBusy(false);
    }
  }

  const data = article.data;
  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="帮助文章" subtitle={data?.category || "使用指引"} onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={article.isRefetching}
            onRefresh={() => void article.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {article.isPending ? (
          <LoadingView message="正在加载文章…" />
        ) : article.isError && !data ? (
          <ErrorBanner
            message={article.error instanceof Error ? article.error.message : "文章加载失败"}
            onRetry={() => void article.refetch()}
          />
        ) : data ? (
          <>
            {feedbackError ? <ErrorBanner message={feedbackError} /> : null}
            {feedback ? <SuccessBanner message={feedback} /> : null}
            <View style={styles.card}>
              <View style={styles.badgeRow}>
                <Badge label={data.category || "通用"} tone="primary" />
                <Badge label={`阅读 ${data.view_count ?? 0}`} />
                <Badge label={`${data.helpful_count ?? 0} 人觉得有帮助`} tone="success" />
              </View>
              <Text style={styles.title}>{data.title}</Text>
              {data.summary ? <Text style={styles.summary}>{data.summary}</Text> : null}
              <View style={styles.divider} />
              <Text style={styles.body} selectable>{data.content}</Text>
            </View>
            <View style={styles.feedbackCard}>
              <Text style={styles.feedbackTitle}>这篇文章解决你的问题了吗？</Text>
              <View style={styles.feedbackActions}>
                <View style={styles.flex}>
                  <AppButton title="有帮助" loading={busy} onPress={() => void sendFeedback(true)} />
                </View>
                <View style={styles.flex}>
                  <AppButton title="没解决" variant="secondary" disabled={busy} onPress={() => void sendFeedback(false)} />
                </View>
              </View>
              <Text style={styles.feedbackHint}>如果仍未解决，可以前往售后客服继续咨询。</Text>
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
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xxl,
    gap: spacing.md,
  },
  card: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.xl,
    gap: spacing.md,
  },
  badgeRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  title: {
    color: colors.text,
    fontSize: 22,
    fontWeight: "800",
    lineHeight: 30,
  },
  summary: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 22,
  },
  divider: {
    height: StyleSheet.hairlineWidth,
    backgroundColor: colors.border,
  },
  body: {
    color: colors.text,
    fontSize: 15,
    lineHeight: 26,
  },
  feedbackCard: {
    borderRadius: radii.lg,
    backgroundColor: colors.primarySoft,
    borderColor: "#D6E4FF",
    borderWidth: StyleSheet.hairlineWidth,
    padding: spacing.lg,
    gap: spacing.md,
  },
  feedbackTitle: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
  },
  feedbackActions: {
    flexDirection: "row",
    gap: spacing.md,
  },
  flex: {
    flex: 1,
  },
  feedbackHint: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
  },
});
