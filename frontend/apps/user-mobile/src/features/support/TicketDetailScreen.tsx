import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import { KeyboardAvoidingView, Platform, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime, statusLabel } from "../../shared/format";
import { AppButton, Badge, ErrorBanner, LoadingView, PageHeader, TextField } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type { TicketCommentItem, TicketDetail } from "./types";

function statusTone(status: string): "default" | "primary" | "success" | "warning" | "danger" {
  if (["resolved", "closed"].includes(status)) return "success";
  if (["cancelled"].includes(status)) return "default";
  return "primary";
}

function roleLabel(role?: string): string {
  if (role === "user") return "我";
  if (role === "agent") return "客服";
  return "工作人员";
}

export function TicketDetailScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useLocalSearchParams<{ ticketId?: string | string[] }>();
  const ticketId = Array.isArray(params.ticketId) ? params.ticketId[0] : params.ticketId ?? "";
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [actionError, setActionError] = useState("");

  const detail = useQuery({
    queryKey: ["ticket", ticketId],
    queryFn: () => apiClient.get<TicketDetail>(`/api/v1/user/tickets/${encodeURIComponent(ticketId)}`),
    enabled: !!ticketId,
    refetchInterval: 15_000,
  });

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/support/tickets");
  }

  async function addComment() {
    if (!ticketId || !comment.trim() || submitting) return;
    setSubmitting(true);
    setActionError("");
    try {
      await apiClient.post(`/api/v1/user/tickets/${encodeURIComponent(ticketId)}/comments`, {
        content: comment.trim(),
      });
      setComment("");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["ticket", ticketId] }),
        queryClient.invalidateQueries({ queryKey: ["tickets"] }),
      ]);
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "评论提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  const data = detail.data;
  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <PageHeader title="工单详情" subtitle={ticketId ? `工单 ${ticketId.slice(-8)}` : ""} onBack={back} />
      <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView
          contentContainerStyle={styles.content}
          keyboardShouldPersistTaps="handled"
          refreshControl={
            <RefreshControl
              refreshing={detail.isRefetching}
              onRefresh={() => void detail.refetch()}
              tintColor={colors.primary}
              colors={[colors.primary]}
            />
          }
        >
          {actionError ? <ErrorBanner message={actionError} /> : null}
          {detail.isPending ? (
            <LoadingView message="正在加载工单详情…" />
          ) : detail.isError && !data ? (
            <ErrorBanner
              message={detail.error instanceof Error ? detail.error.message : "工单详情加载失败"}
              onRetry={() => void detail.refetch()}
            />
          ) : data ? (
            <>
              <View style={styles.card}>
                <View style={styles.badgeRow}>
                  <Badge label={statusLabel(data.ticket.status)} tone={statusTone(data.ticket.status)} />
                  <Badge label={statusLabel(data.ticket.priority)} tone={data.ticket.priority === "urgent" ? "danger" : "default"} />
                </View>
                <Text style={styles.title}>{data.ticket.title}</Text>
                <Text style={styles.time}>提交于 {formatDateTime(data.ticket.created_at)}</Text>
                <Text style={styles.body}>{data.ticket.content || "未填写详细说明"}</Text>
                {data.ticket.resolution ? (
                  <View style={styles.resolution}>
                    <Text style={styles.resolutionLabel}>处理结论</Text>
                    <Text style={styles.body}>{data.ticket.resolution}</Text>
                  </View>
                ) : null}
              </View>

              <View style={styles.card}>
                <Text style={styles.sectionTitle}>沟通记录</Text>
                {data.comments.length ? (
                  data.comments.map((item, index) => (
                    <CommentItem key={item.id} item={item} last={index === data.comments.length - 1} />
                  ))
                ) : (
                  <Text style={styles.empty}>还没有沟通记录，可以在下方补充问题信息。</Text>
                )}
              </View>

              <View style={styles.card}>
                <TextField
                  label="补充信息"
                  multiline
                  onChangeText={setComment}
                  placeholder="补充问题信息或回复工作人员"
                  value={comment}
                />
                <AppButton
                  title="提交补充"
                  loading={submitting}
                  disabled={!comment.trim()}
                  onPress={() => void addComment()}
                />
              </View>
            </>
          ) : null}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

function CommentItem({ item, last }: { item: TicketCommentItem; last: boolean }) {
  return (
    <View style={[styles.comment, !last && styles.commentBorder]}>
      <View style={styles.commentHead}>
        <Text style={styles.commentAuthor}>{roleLabel(item.author_role)}</Text>
        <Text style={styles.commentTime}>{formatDateTime(item.created_at)}</Text>
      </View>
      <Text style={styles.commentContent} selectable>{item.content}</Text>
    </View>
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
  card: {
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    borderRadius: radii.lg,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  badgeRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  title: {
    color: colors.text,
    fontSize: 20,
    fontWeight: "800",
    lineHeight: 28,
  },
  time: {
    color: colors.muted,
    fontSize: 12,
  },
  body: {
    color: colors.text,
    fontSize: 14,
    lineHeight: 23,
  },
  resolution: {
    gap: spacing.xs,
    paddingTop: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  resolutionLabel: {
    color: colors.success,
    fontSize: 13,
    fontWeight: "700",
  },
  sectionTitle: {
    color: colors.text,
    fontSize: 16,
    fontWeight: "700",
  },
  empty: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 21,
  },
  comment: {
    paddingBottom: spacing.md,
    gap: spacing.xs,
  },
  commentBorder: {
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  commentHead: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
  commentAuthor: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "700",
  },
  commentTime: {
    color: colors.muted,
    fontSize: 11,
  },
  commentContent: {
    color: colors.text,
    fontSize: 14,
    lineHeight: 22,
  },
});
