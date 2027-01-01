import { useQuery } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import { Image, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import { productImageSource } from "../../shared/media";
import {
  Badge,
  ErrorBanner,
  LoadingView,
  PageHeader,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type { ContentArticle } from "./types";

export function ArticleDetailScreen() {
  const router = useRouter();
  const params = useLocalSearchParams<{ articleId?: string | string[] }>();
  const articleId = Array.isArray(params.articleId) ? params.articleId[0] : params.articleId ?? "";

  const articleQuery = useQuery({
    queryKey: ["content", "article", articleId],
    enabled: !!articleId,
    queryFn: () => apiClient.get<ContentArticle>(`/api/v1/mall/articles/${encodeURIComponent(articleId)}`),
  });
  const article = articleQuery.data;
  const cover = productImageSource(article?.cover_url);

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/content");
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="文章详情" subtitle={article?.category} onBack={back} />
      <ScrollView contentContainerStyle={styles.content}>
        {articleQuery.isPending ? (
          <LoadingView message="正在加载文章…" />
        ) : articleQuery.isError || !article ? (
          <ErrorBanner
            message={articleQuery.error instanceof Error ? articleQuery.error.message : "文章不存在或已下线"}
            onRetry={() => void articleQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.card}>
              <Text style={styles.title}>{article.title}</Text>
              <View style={styles.metaRow}>
                <Badge label={article.category || "资讯"} tone="primary" />
                <Text style={styles.meta}>{formatDateTime(article.published_at)}</Text>
              </View>
              {article.summary ? <Text style={styles.summary}>{article.summary}</Text> : null}
            </View>
            {cover ? <Image source={cover} style={styles.cover} resizeMode="cover" /> : null}
            <View style={styles.card}>
              <Text style={styles.contentText} selectable>{article.content || "暂无正文内容。"}</Text>
            </View>
          </>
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
  title: { color: colors.text, fontSize: 20, fontWeight: "800", lineHeight: 28 },
  metaRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  meta: { color: colors.muted, fontSize: 12 },
  summary: { color: colors.muted, fontSize: 13, lineHeight: 20 },
  cover: { width: "100%", height: 190, borderRadius: radii.lg, backgroundColor: colors.subtle },
  contentText: { color: colors.text, fontSize: 14, lineHeight: 24 },
});
