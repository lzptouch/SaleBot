import { useState } from "react";
import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import type { UserMessage } from "@salebot/types";
import { useRouter } from "expo-router";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import { Badge, EmptyHint, ErrorBanner, LoadingView, PageHeader } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

type InboxPage = {
  items: UserMessage[];
  has_more: boolean;
  next_cursor: string;
};

const LABELS: Record<string, string> = {
  system: "系统消息",
  promotion: "优惠活动",
};

export function InboxScreen({ category }: { category: "system" | "promotion" }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [expandedId, setExpandedId] = useState("");
  const [markingAll, setMarkingAll] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const inbox = useInfiniteQuery({
    queryKey: ["messages", "inbox", category],
    initialPageParam: "",
    queryFn: ({ pageParam }) => {
      const cursor = pageParam ? `&before=${encodeURIComponent(pageParam)}` : "";
      return apiClient.get<InboxPage>(`/api/v1/user/messages?category=${category}&limit=20&paged=true${cursor}`);
    },
    getNextPageParam: (lastPage) => lastPage.has_more ? lastPage.next_cursor : undefined,
  });
  const items = inbox.data?.pages.flatMap((page) => page.items) ?? [];

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/messages");
  }

  async function openMessage(message: UserMessage) {
    setError("");
    setNotice("");
    setExpandedId((current) => current === message.id ? "" : message.id);
    if (message.read) return;
    try {
      await apiClient.post(`/api/v1/user/messages/${encodeURIComponent(message.id)}/read`, {});
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["messages", "inbox", category] }),
        queryClient.invalidateQueries({ queryKey: ["messages", "summary"] }),
      ]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "标记已读失败");
    }
  }

  async function markAllRead() {
    if (markingAll) return;
    setMarkingAll(true);
    setError("");
    setNotice("");
    try {
      const result = await apiClient.post<{ updated: number }>("/api/v1/user/messages/read-all", { category });
      setNotice(result.updated > 0 ? `已将 ${result.updated} 条消息标为已读` : "当前没有未读消息");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["messages", "inbox", category] }),
        queryClient.invalidateQueries({ queryKey: ["messages", "summary"] }),
      ]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "全部已读失败");
    } finally {
      setMarkingAll(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title={LABELS[category]}
        subtitle="下拉刷新，点击消息展开并标记已读"
        onBack={back}
        right={
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="全部标为已读"
            disabled={markingAll}
            hitSlop={8}
            onPress={() => void markAllRead()}
            style={styles.markAllButton}
          >
            {markingAll ? <ActivityIndicator size="small" color={colors.primary} /> : <Text style={styles.markAllText}>全部已读</Text>}
          </Pressable>
        }
      />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={inbox.isRefetching && !inbox.isFetchingNextPage}
            onRefresh={() => void inbox.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? (
          <View style={styles.notice}>
            <Text style={styles.noticeText}>{notice}</Text>
          </View>
        ) : null}

        {inbox.isPending ? (
          <LoadingView message="正在加载通知…" />
        ) : inbox.isError && !inbox.data ? (
          <ErrorBanner
            message={inbox.error instanceof Error ? inbox.error.message : "通知加载失败"}
            onRetry={() => void inbox.refetch()}
          />
        ) : items.length ? (
          items.map((message) => {
            const expanded = expandedId === message.id;
            return (
              <Pressable
                key={message.id}
                accessibilityRole="button"
                accessibilityLabel={`${message.title}${message.read ? "" : "，未读"}`}
                onPress={() => void openMessage(message)}
                style={[styles.card, !message.read && styles.cardUnread]}
              >
                <View style={styles.titleRow}>
                  <View style={styles.titleMain}>
                    {!message.read ? <View style={styles.dot} /> : null}
                    <Text style={[styles.title, !message.read && styles.titleUnread]} numberOfLines={expanded ? undefined : 2}>
                      {message.title}
                    </Text>
                  </View>
                  <Badge label={message.read ? "已读" : "未读"} tone={message.read ? "default" : "primary"} />
                </View>
                <Text
                  style={styles.body}
                  numberOfLines={expanded ? undefined : 3}
                  selectable={expanded}
                >
                  {message.content}
                </Text>
                <View style={styles.metaRow}>
                  <Text style={styles.time}>{formatDateTime(message.published_at ?? message.created_at)}</Text>
                  <Text style={styles.expand}>{expanded ? "收起" : "展开"}</Text>
                </View>
              </Pressable>
            );
          })
        ) : (
          <View style={styles.emptyCard}>
            <EmptyHint>这里暂时没有{LABELS[category]}。</EmptyHint>
          </View>
        )}

        {inbox.hasNextPage ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="加载更多通知"
            disabled={inbox.isFetchingNextPage}
            onPress={() => void inbox.fetchNextPage()}
            style={styles.moreButton}
          >
            {inbox.isFetchingNextPage ? (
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
  markAllButton: {
    minWidth: 70,
    minHeight: 36,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: spacing.sm,
  },
  markAllText: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "700",
  },
  content: {
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xxl,
    gap: spacing.md,
  },
  notice: {
    borderRadius: radii.sm,
    backgroundColor: colors.successSoft,
    padding: spacing.md,
  },
  noticeText: {
    color: colors.success,
    fontSize: 13,
    lineHeight: 20,
  },
  card: {
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    borderRadius: radii.lg,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  cardUnread: {
    borderColor: "#B2CCFF",
    backgroundColor: "#F8FAFF",
  },
  titleRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  titleMain: {
    flex: 1,
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: 4,
    backgroundColor: colors.primary,
    marginTop: 6,
  },
  title: {
    flex: 1,
    color: colors.text,
    fontSize: 15,
    fontWeight: "600",
    lineHeight: 22,
  },
  titleUnread: {
    fontWeight: "800",
  },
  body: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 22,
  },
  metaRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  time: {
    color: colors.muted,
    fontSize: 11,
  },
  expand: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "600",
  },
  emptyCard: {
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
