import { useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { AppButton, Badge, EmptyHint, ErrorBanner, LoadingView, PageHeader, TextField } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type { HelpArticlePage } from "./types";

export function HelpScreen() {
  const router = useRouter();
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");

  const articles = useInfiniteQuery({
    queryKey: ["help", query],
    initialPageParam: 1,
    queryFn: ({ pageParam }) =>
      apiClient.get<HelpArticlePage>(
        `/api/v1/user/help/articles?q=${encodeURIComponent(query)}&page=${pageParam}&page_size=20`,
      ),
    getNextPageParam: (lastPage) =>
      lastPage.page * lastPage.page_size < lastPage.total ? lastPage.page + 1 : undefined,
  });
  const items = articles.data?.pages.flatMap((page) => page.items) ?? [];
  const total = articles.data?.pages[0]?.total ?? 0;

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/profile");
  }

  function search() {
    setQuery(input.trim());
    if (input.trim() === query) void articles.refetch();
  }

  function clearSearch() {
    setInput("");
    setQuery("");
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="帮助中心"
        subtitle={total ? `共 ${total} 篇指南` : "自助解决常见问题"}
        onBack={back}
      />
      <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView
          contentContainerStyle={styles.content}
          keyboardShouldPersistTaps="handled"
          refreshControl={
            <RefreshControl
              refreshing={articles.isRefetching && !articles.isFetchingNextPage}
              onRefresh={() => void articles.refetch()}
              tintColor={colors.primary}
              colors={[colors.primary]}
            />
          }
        >
          <View style={styles.searchCard}>
            <TextField
              label="搜索帮助"
              onChangeText={setInput}
              onSubmitEditing={search}
              placeholder="例如：物流、退货、价格、转人工"
              returnKeyType="search"
              value={input}
            />
            <View style={styles.searchActions}>
              <View style={styles.flex}>
                <AppButton title="搜索" onPress={search} />
              </View>
              <View style={styles.flex}>
                <AppButton title="清空" variant="secondary" onPress={clearSearch} />
              </View>
            </View>
          </View>

          {articles.isPending ? (
            <LoadingView message="正在加载帮助文章…" />
          ) : articles.isError && !articles.data ? (
            <ErrorBanner
              message={articles.error instanceof Error ? articles.error.message : "帮助文章加载失败"}
              onRetry={() => void articles.refetch()}
            />
          ) : items.length ? (
            items.map((article) => (
              <Pressable
                key={article.id}
                accessibilityRole="button"
                accessibilityLabel={`打开帮助文章 ${article.title}`}
                onPress={() => router.push(`/support/help/${encodeURIComponent(article.slug)}`)}
                style={({ pressed }) => [styles.card, pressed && styles.cardPressed]}
              >
                <View style={styles.cardTop}>
                  <Text style={styles.cardTitle} numberOfLines={2}>{article.title}</Text>
                  <Badge label={article.category || "通用"} />
                </View>
                <Text style={styles.cardSummary} numberOfLines={2}>
                  {article.summary || "点击查看完整指引"}
                </Text>
              </Pressable>
            ))
          ) : (
            <View style={styles.empty}>
              <EmptyHint>{query ? "没有找到相关帮助文章，可以换个关键词或转人工客服。" : "暂时没有帮助文章。"}</EmptyHint>
            </View>
          )}

          {articles.hasNextPage ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="加载更多帮助文章"
              disabled={articles.isFetchingNextPage}
              onPress={() => void articles.fetchNextPage()}
              style={styles.moreButton}
            >
              {articles.isFetchingNextPage ? (
                <ActivityIndicator size="small" color={colors.primary} />
              ) : (
                <Text style={styles.moreText}>加载更多</Text>
              )}
            </Pressable>
          ) : null}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  flex: {
    flex: 1,
  },
  content: {
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xxl,
    gap: spacing.md,
  },
  searchCard: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  searchActions: {
    flexDirection: "row",
    gap: spacing.md,
  },
  card: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  cardPressed: {
    backgroundColor: colors.primarySoft,
  },
  cardTop: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  cardTitle: {
    flex: 1,
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
    lineHeight: 22,
  },
  cardSummary: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 20,
  },
  empty: {
    paddingVertical: spacing.xxl,
    alignItems: "center",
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
