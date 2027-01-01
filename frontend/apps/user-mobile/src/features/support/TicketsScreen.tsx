import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useFocusEffect, useRouter } from "expo-router";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime, statusLabel } from "../../shared/format";
import { AppButton, Badge, EmptyHint, ErrorBanner, LoadingView, PageHeader } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type { TicketItem } from "./types";

function statusTone(status: string): "default" | "primary" | "success" | "warning" | "danger" {
  if (["resolved", "closed"].includes(status)) return "success";
  if (["cancelled"].includes(status)) return "default";
  if (["urgent", "high"].includes(status)) return "danger";
  return "primary";
}

function priorityTone(priority: string): "default" | "warning" | "danger" {
  if (priority === "urgent") return "danger";
  if (priority === "high") return "warning";
  return "default";
}

export function TicketsScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const tickets = useQuery({
    queryKey: ["tickets"],
    queryFn: () => apiClient.get<TicketItem[]>("/api/v1/user/tickets"),
  });

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["tickets"] });
    }, [queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/profile");
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="我的工单"
        subtitle="跟踪问题处理进度，并通过评论补充信息"
        onBack={back}
        right={
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="新建工单"
            onPress={() => router.push("/support/tickets/new")}
            style={styles.newButton}
          >
            <Text style={styles.newButtonText}>新建工单</Text>
          </Pressable>
        }
      />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={tickets.isRefetching}
            onRefresh={() => void tickets.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {tickets.isPending ? (
          <LoadingView message="正在加载工单…" />
        ) : tickets.isError && !tickets.data ? (
          <ErrorBanner
            message={tickets.error instanceof Error ? tickets.error.message : "工单加载失败"}
            onRetry={() => void tickets.refetch()}
          />
        ) : tickets.data?.length ? (
          tickets.data.map((ticket) => (
            <Pressable
              key={ticket.id}
              accessibilityRole="button"
              accessibilityLabel={`工单 ${ticket.title}，${statusLabel(ticket.status)}`}
              onPress={() => router.push(`/support/tickets/${encodeURIComponent(ticket.id)}`)}
              style={({ pressed }) => [styles.card, pressed && styles.cardPressed]}
            >
              <View style={styles.cardTop}>
                <Text style={styles.title} numberOfLines={2}>{ticket.title}</Text>
                <Badge label={statusLabel(ticket.status)} tone={statusTone(ticket.status)} />
              </View>
              <Text style={styles.contentPreview} numberOfLines={2}>
                {ticket.content || "未填写详细说明"}
              </Text>
              <View style={styles.metaRow}>
                <Badge label={statusLabel(ticket.priority)} tone={priorityTone(ticket.priority)} />
                <Text style={styles.metaText}>{formatDateTime(ticket.created_at)}</Text>
              </View>
            </Pressable>
          ))
        ) : (
          <View style={styles.empty}>
            <Text style={styles.emptyTitle}>还没有工单</Text>
            <EmptyHint>遇到需要持续跟进的问题，可以提交工单，后续通过评论补充信息。</EmptyHint>
            <AppButton title="新建工单" onPress={() => router.push("/support/tickets/new")} />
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
    minHeight: 36,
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
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  cardPressed: {
    backgroundColor: colors.primarySoft,
  },
  cardTop: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
    gap: spacing.md,
  },
  title: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
    lineHeight: 22,
    flex: 1,
  },
  contentPreview: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 20,
  },
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  metaText: {
    color: colors.muted,
    fontSize: 11,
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
