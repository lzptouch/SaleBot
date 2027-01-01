import { useQuery } from "@tanstack/react-query";
import type { MessageSummary } from "@salebot/types";
import { useRouter } from "expo-router";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { useRealtime } from "../../shared/realtime/RealtimeProvider";
import { Badge, Card, ErrorBanner, LoadingView, SectionTitle } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatDateTime } from "../../shared/format";

type MessageRowProps = {
  glyph: string;
  title: string;
  preview: string;
  time?: string | null;
  unread: number;
  onPress: () => void;
};

function MessageRow({ glyph, title, preview, time, unread, onPress }: MessageRowProps) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${title}${unread > 0 ? `，${unread} 条未读` : ""}`}
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed && styles.rowPressed]}
    >
      <View style={styles.rowBadge}>
        <Text style={styles.rowBadgeText}>{glyph}</Text>
      </View>
      <View style={styles.rowMain}>
        <View style={styles.rowTitleLine}>
          <Text style={styles.rowTitle}>{title}</Text>
          {unread > 0 ? (
            <View style={styles.unreadBadge}>
              <Text style={styles.unreadBadgeText}>{unread > 99 ? "99+" : unread}</Text>
            </View>
          ) : null}
        </View>
        <Text style={styles.rowPreview} numberOfLines={1}>{preview || "暂无新消息"}</Text>
      </View>
      <View style={styles.rowTrailing}>
        <Text style={styles.rowTime}>{formatDateTime(time)}</Text>
        <Text style={styles.chevron}>›</Text>
      </View>
    </Pressable>
  );
}

export function MessagesScreen() {
  const router = useRouter();
  const { status: realtimeStatus } = useRealtime();
  const summary = useQuery({
    queryKey: ["messages", "summary"],
    queryFn: () => apiClient.get<MessageSummary>("/api/v1/user/messages/summary"),
  });
  const data = summary.data;

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={summary.isRefetching}
            onRefresh={() => void summary.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        <View style={styles.header}>
          <View style={styles.headerTitleRow}>
            <View style={styles.headerText}>
              <Text style={styles.eyebrow}>MESSAGE CENTER</Text>
              <Text style={styles.title}>消息</Text>
            </View>
            <Badge
              label={realtimeStatus === "online" ? "实时在线" : realtimeStatus === "connecting" ? "连接中" : "连接中断"}
              tone={realtimeStatus === "online" ? "success" : "default"}
            />
          </View>
          <Text style={styles.subtitle}>
            {data ? `${data.total_unread} 条未读 · 会话与通知统一管理` : "会话与通知统一管理"}
          </Text>
        </View>

        {summary.isPending ? (
          <LoadingView message="正在加载消息…" />
        ) : summary.isError && !data ? (
          <ErrorBanner
            message={summary.error instanceof Error ? summary.error.message : "消息加载失败"}
            onRetry={() => void summary.refetch()}
          />
        ) : data ? (
          <>
            {summary.isError ? (
              <ErrorBanner message="刷新失败，当前展示上次结果。" onRetry={() => void summary.refetch()} />
            ) : null}

            <View style={styles.section}>
              <SectionTitle title="通知" />
              <Card style={styles.cardNoPadding}>
                <MessageRow
                  glyph="系"
                  title="系统消息"
                  preview={data.previews.system?.last_text ?? "订单、发货、退款与平台公告"}
                  time={data.previews.system?.last_at}
                  unread={data.system_unread}
                  onPress={() => router.push("/messages/inbox/system")}
                />
                <View style={styles.divider} />
                <MessageRow
                  glyph="惠"
                  title="优惠活动"
                  preview={data.previews.promotion?.last_text ?? "热销推荐、优惠券与活动提醒"}
                  time={data.previews.promotion?.last_at}
                  unread={data.promotion_unread}
                  onPress={() => router.push("/messages/inbox/promotion")}
                />
              </Card>
            </View>

            <View style={styles.section}>
              <SectionTitle title="会话" />
              <Card style={styles.cardNoPadding}>
                <MessageRow
                  glyph="销"
                  title="专属销售顾问"
                  preview={data.previews.sales?.last_text ?? "了解商品、比较方案与购买建议"}
                  time={data.previews.sales?.last_at}
                  unread={data.sales_unread}
                  onPress={() => router.push("/chat/sales")}
                />
                <View style={styles.divider} />
                <MessageRow
                  glyph="服"
                  title="售后客服"
                  preview={data.previews.service?.last_text ?? "订单、物流、退款与售后咨询"}
                  time={data.previews.service?.last_at}
                  unread={data.service_unread}
                  onPress={() => router.push("/messages/service")}
                />
              </Card>
            </View>

            <Card style={styles.tipCard}>
              <Text style={styles.tipTitle}>图片也能问</Text>
              <Text style={styles.tipText}>在会话中发送商品、订单或故障照片，AI 会结合图片内容协助判断。</Text>
            </Card>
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
  headerTitleRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  headerText: {
    gap: 2,
  },
  eyebrow: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "800",
    letterSpacing: 1.1,
  },
  title: {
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
  section: {
    gap: 0,
  },
  cardNoPadding: {
    padding: 0,
    overflow: "hidden",
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.lg,
  },
  rowPressed: {
    backgroundColor: colors.primarySoft,
  },
  rowBadge: {
    width: 42,
    height: 42,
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
  rowTrailing: {
    alignItems: "flex-end",
    gap: 4,
  },
  rowTime: {
    color: colors.muted,
    fontSize: 11,
  },
  chevron: {
    color: colors.muted,
    fontSize: 22,
    lineHeight: 22,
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
  divider: {
    height: StyleSheet.hairlineWidth,
    backgroundColor: colors.border,
    marginLeft: 70,
  },
  tipCard: {
    backgroundColor: colors.primarySoft,
    borderColor: "#D6E4FF",
    gap: 4,
  },
  tipTitle: {
    color: colors.primary,
    fontSize: 14,
    fontWeight: "700",
  },
  tipText: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 20,
  },
});
