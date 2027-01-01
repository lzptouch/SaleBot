import { useCallback, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ServiceSession } from "@salebot/types";
import { useFocusEffect, useRouter } from "expo-router";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { AppButton, Badge, EmptyHint, ErrorBanner, LoadingView, PageHeader } from "../../shared/ui/components";
import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime, statusLabel } from "../../shared/format";
import { colors, radii, spacing } from "../../shared/ui/theme";

type SessionWithCsat = ServiceSession & { csat_response_id?: string | null };

function stageLabel(session: SessionWithCsat): string {
  if (session.status === "closed") return "已关闭";
  if (session.stage === "transferring") return "等待人工";
  if (session.stage === "team") return "人工服务";
  return statusLabel(session.stage || "bot");
}

function stageTone(session: SessionWithCsat): "default" | "success" | "warning" | "primary" {
  if (session.status === "closed") return "default";
  if (session.stage === "team") return "success";
  if (session.stage === "transferring") return "warning";
  return "primary";
}

export function ServiceSessionsScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");

  const sessions = useQuery({
    queryKey: ["service-sessions"],
    queryFn: () => apiClient.get<SessionWithCsat[]>("/api/v1/user/service/sessions"),
  });

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["service-sessions"] });
      void queryClient.invalidateQueries({ queryKey: ["messages", "summary"] });
    }, [queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/messages");
  }

  async function createSession() {
    if (creating) return;
    setCreating(true);
    setError("");
    try {
      const session = await apiClient.post<SessionWithCsat>("/api/v1/user/service/sessions", {});
      await queryClient.invalidateQueries({ queryKey: ["service-sessions"] });
      router.push(`/chat/service/${encodeURIComponent(session.id)}`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "创建会话失败");
    } finally {
      setCreating(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="售后客服"
        subtitle="智能客服即时响应，复杂问题可转人工"
        onBack={back}
        right={
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="新建咨询"
            disabled={creating}
            hitSlop={8}
            onPress={() => void createSession()}
            style={styles.newButton}
          >
            {creating ? <ActivityIndicator size="small" color={colors.primary} /> : <Text style={styles.newButtonText}>新建咨询</Text>}
          </Pressable>
        }
      />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={sessions.isRefetching}
            onRefresh={() => void sessions.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {sessions.isPending ? (
          <LoadingView message="正在加载客服会话…" />
        ) : sessions.isError && !sessions.data ? (
          <ErrorBanner
            message={sessions.error instanceof Error ? sessions.error.message : "客服会话加载失败"}
            onRetry={() => void sessions.refetch()}
          />
        ) : sessions.data?.length ? (
          sessions.data.map((session) => (
            <Pressable
              key={session.id}
              accessibilityRole="button"
              accessibilityLabel={`售后会话 ${session.id.slice(-6)}，${stageLabel(session)}`}
              onPress={() => router.push(`/chat/service/${encodeURIComponent(session.id)}`)}
              style={({ pressed }) => [styles.card, pressed && styles.cardPressed]}
            >
              <View style={styles.cardTop}>
                <View style={styles.cardTitleRow}>
                  <View style={styles.avatar}>
                    <Text style={styles.avatarText}>服</Text>
                  </View>
                  <View style={styles.cardTitleText}>
                    <Text style={styles.cardTitle}>售后会话 {session.id.slice(-6)}</Text>
                    <Text style={styles.cardTime}>{formatDateTime(session.last_message_at ?? session.last_active)}</Text>
                  </View>
                </View>
                <Badge label={stageLabel(session)} tone={stageTone(session)} />
              </View>
              <Text style={styles.cardMessage} numberOfLines={2}>
                {session.last_message || "请描述订单、物流或售后问题"}
              </Text>
              <View style={styles.cardBottom}>
                <Text style={styles.cardHint}>{session.status === "closed" ? "会话已结束" : "点击继续咨询"}</Text>
                {!!session.unread_count && session.unread_count > 0 ? (
                  <View style={styles.unreadBadge}>
                    <Text style={styles.unreadText}>{session.unread_count > 99 ? "99+" : session.unread_count}</Text>
                  </View>
                ) : null}
              </View>
            </Pressable>
          ))
        ) : (
          <View style={styles.empty}>
            <Text style={styles.emptyTitle}>还没有客服会话</Text>
            <EmptyHint>创建会话后，可以发送文字或图片咨询订单、物流与售后问题。</EmptyHint>
            <AppButton title="开始咨询" loading={creating} onPress={() => void createSession()} />
          </View>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  newButton: {
    minWidth: 72,
    minHeight: 36,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: spacing.sm,
  },
  newButtonText: {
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
  card: {
    padding: spacing.lg,
    gap: spacing.md,
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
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
  cardTitleRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    flex: 1,
    minWidth: 0,
  },
  avatar: {
    width: 38,
    height: 38,
    borderRadius: 13,
    backgroundColor: colors.primarySoft,
    alignItems: "center",
    justifyContent: "center",
  },
  avatarText: {
    color: colors.primary,
    fontSize: 15,
    fontWeight: "800",
  },
  cardTitleText: {
    flex: 1,
    gap: 2,
    minWidth: 0,
  },
  cardTitle: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
  },
  cardTime: {
    color: colors.muted,
    fontSize: 12,
  },
  cardMessage: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 21,
  },
  cardBottom: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  cardHint: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "600",
  },
  unreadBadge: {
    minWidth: 22,
    height: 22,
    paddingHorizontal: 7,
    borderRadius: radii.pill,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  unreadText: {
    color: colors.white,
    fontSize: 11,
    fontWeight: "700",
  },
  empty: {
    alignItems: "center",
    paddingVertical: spacing.xxl,
    gap: spacing.md,
  },
  emptyTitle: {
    color: colors.text,
    fontSize: 18,
    fontWeight: "700",
  },
});
