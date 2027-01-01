import { useQuery } from "@tanstack/react-query";
import type { ServiceSession } from "@salebot/types";
import { useRouter } from "expo-router";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import { Card, EmptyHint, ErrorBanner, LoadingView, SectionTitle } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { useAuth } from "../../shared/auth/AuthProvider";

type SalesThreadSummary = {
  thread_id: string;
  last_message?: string;
  last_message_at?: string;
  updated_at?: string;
  status?: string;
  unread_count?: number;
};

type NoticeSummary = {
  id: string;
  title: string;
  content: string;
  level?: string;
  published_at?: string;
  created_at?: string;
};

type UserOverview = {
  sales_threads: SalesThreadSummary[];
  service_sessions: ServiceSession[];
  notices: NoticeSummary[];
  unread_messages: number;
};

type ConversationRow = {
  key: string;
  badge: string;
  title: string;
  preview: string;
  time?: string;
  unread: number;
  href: string;
};

export function HomeScreen() {
  const { account } = useAuth();
  const router = useRouter();
  const overview = useQuery({
    queryKey: ["user", "overview"],
    queryFn: () => apiClient.get<UserOverview>("/api/v1/user/overview"),
  });

  const data = overview.data;
  const activeSales = (data?.sales_threads ?? []).filter((thread) => thread.status !== "closed");
  const activeService = (data?.service_sessions ?? []).filter((session) => session.status === "active");
  const conversationCount = activeSales.length + activeService.length;
  const conversations: ConversationRow[] = [
    ...activeSales.map((thread) => ({
      key: `sales-${thread.thread_id}`,
      badge: "销",
      title: "专属销售顾问",
      preview: thread.last_message || "继续咨询商品与购买方案",
      time: thread.last_message_at ?? thread.updated_at,
      unread: thread.unread_count ?? 0,
      href: "/chat/sales",
    })),
    ...activeService.map((session) => ({
      key: `service-${session.id}`,
      badge: "服",
      title: "售后客服",
      preview: session.last_message || "智能客服为你服务",
      time: session.last_message_at ?? session.last_active,
      unread: session.unread_count ?? 0,
      href: `/chat/service/${encodeURIComponent(session.id)}`,
    })),
  ].slice(0, 3);

  const displayName = account?.display_name || account?.username || "用户";

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={overview.isRefetching}
            onRefresh={() => void overview.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        <View style={styles.header}>
          <Text style={styles.eyebrow}>SALEBOT 用户中心</Text>
          <Text style={styles.greeting}>你好，{displayName}</Text>
          <Text style={styles.subtitle}>你的咨询、订单与服务消息，都在这里。</Text>
        </View>

        {overview.isPending ? (
          <LoadingView message="正在加载你的服务概览…" />
        ) : overview.isError && !data ? (
          <ErrorBanner
            message={overview.error instanceof Error ? overview.error.message : "服务概览加载失败"}
            onRetry={() => void overview.refetch()}
          />
        ) : data ? (
          <>
            <Card style={styles.summaryCard}>
              <View style={styles.summaryItem}>
                <Text style={styles.summaryNumber}>{data.unread_messages}</Text>
                <Text style={styles.summaryLabel}>未读站内信</Text>
              </View>
              <View style={styles.summaryDivider} />
              <View style={styles.summaryItem}>
                <Text style={styles.summaryNumber}>{conversationCount}</Text>
                <Text style={styles.summaryLabel}>进行中的会话</Text>
              </View>
            </Card>

            {overview.isError ? (
              <ErrorBanner
                message="刷新失败，当前展示的是上次结果。"
                onRetry={() => void overview.refetch()}
              />
            ) : null}

            <View style={styles.section}>
              <SectionTitle title="进行中的会话" />
              <Card>
                {conversations.length ? (
                  conversations.map((item, index) => (
                    <Pressable
                      key={item.key}
                      accessibilityRole="button"
                      accessibilityLabel={`打开${item.title}会话`}
                      onPress={() => router.push(item.href)}
                      style={({ pressed }) => [styles.row, index > 0 && styles.rowBorder, pressed && styles.rowPressed]}
                    >
                      <View style={styles.rowBadge}>
                        <Text style={styles.rowBadgeText}>{item.badge}</Text>
                      </View>
                      <View style={styles.rowMain}>
                        <View style={styles.rowTitleLine}>
                          <Text style={styles.rowTitle}>{item.title}</Text>
                          {item.unread > 0 ? (
                            <View style={styles.unreadBadge}>
                              <Text style={styles.unreadBadgeText}>{item.unread > 99 ? "99+" : item.unread}</Text>
                            </View>
                          ) : null}
                        </View>
                        <Text style={styles.rowPreview} numberOfLines={1}>{item.preview}</Text>
                      </View>
                      <Text style={styles.rowTime}>{formatDateTime(item.time)}</Text>
                      <Text style={styles.chevron}>›</Text>
                    </Pressable>
                  ))
                ) : (
                  <EmptyHint>暂时没有进行中的会话。</EmptyHint>
                )}
                {conversationCount > conversations.length ? (
                  <Text style={styles.moreHint}>当前展示前 {conversations.length} 条，完整会话将在消息中心开放。</Text>
                ) : null}
              </Card>
            </View>

            <View style={styles.section}>
              <SectionTitle title="最新公告" />
              <Card>
                {data.notices.length ? (
                  data.notices.slice(0, 3).map((notice, index) => (
                    <View key={notice.id} style={[styles.notice, index > 0 && styles.rowBorder]}>
                      <View style={styles.noticeTitleLine}>
                        <Text style={styles.noticeTitle}>{notice.title}</Text>
                        {notice.level === "important" ? (
                          <View style={styles.importantBadge}>
                            <Text style={styles.importantBadgeText}>重要</Text>
                          </View>
                        ) : null}
                      </View>
                      <Text style={styles.noticeContent} numberOfLines={2}>{notice.content}</Text>
                      <Text style={styles.noticeTime}>{formatDateTime(notice.published_at ?? notice.created_at)}</Text>
                    </View>
                  ))
                ) : (
                  <EmptyHint>暂无公告。</EmptyHint>
                )}
              </Card>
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
    paddingHorizontal: spacing.xl,
    paddingTop: spacing.lg,
    paddingBottom: spacing.xxl,
    gap: spacing.lg,
  },
  header: {
    gap: spacing.xs,
  },
  eyebrow: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "800",
    letterSpacing: 1.2,
  },
  greeting: {
    color: colors.text,
    fontSize: 28,
    fontWeight: "800",
    lineHeight: 36,
  },
  subtitle: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 21,
  },
  summaryCard: {
    flexDirection: "row",
    alignItems: "center",
    paddingVertical: spacing.xl,
    backgroundColor: colors.primarySoft,
    borderColor: "#D6E4FF",
  },
  summaryItem: {
    flex: 1,
    alignItems: "center",
    gap: spacing.xs,
  },
  summaryNumber: {
    color: colors.primary,
    fontSize: 30,
    fontWeight: "800",
  },
  summaryLabel: {
    color: colors.muted,
    fontSize: 13,
  },
  summaryDivider: {
    width: StyleSheet.hairlineWidth,
    height: 42,
    backgroundColor: "#C7D7FE",
  },
  section: {
    gap: 0,
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingVertical: spacing.md,
  },
  rowBorder: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  rowPressed: {
    opacity: 0.65,
  },
  rowBadge: {
    width: 40,
    height: 40,
    borderRadius: 14,
    backgroundColor: colors.primarySoft,
    alignItems: "center",
    justifyContent: "center",
  },
  rowBadgeText: {
    color: colors.primary,
    fontSize: 16,
    fontWeight: "800",
  },
  rowMain: {
    flex: 1,
    gap: 4,
    minWidth: 0,
  },
  rowTitleLine: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  rowTitle: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
  },
  rowPreview: {
    color: colors.muted,
    fontSize: 13,
  },
  rowTime: {
    color: colors.muted,
    fontSize: 11,
  },
  chevron: {
    color: colors.muted,
    fontSize: 20,
    lineHeight: 20,
  },
  unreadBadge: {
    minWidth: 20,
    height: 20,
    borderRadius: radii.pill,
    paddingHorizontal: 6,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  unreadBadgeText: {
    color: colors.white,
    fontSize: 11,
    fontWeight: "700",
  },
  notice: {
    paddingVertical: spacing.md,
    gap: 5,
  },
  moreHint: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
    paddingTop: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  noticeTitleLine: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  noticeTitle: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
    flexShrink: 1,
  },
  noticeContent: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 20,
  },
  noticeTime: {
    color: colors.muted,
    fontSize: 11,
    marginTop: 2,
  },
  importantBadge: {
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: 5,
    backgroundColor: colors.dangerSoft,
  },
  importantBadgeText: {
    color: colors.danger,
    fontSize: 10,
    fontWeight: "700",
  },
});
