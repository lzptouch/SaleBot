import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { ServiceSession } from "@salebot/types";
import { useLocalSearchParams, useRouter } from "expo-router";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { buildUploadForm } from "../../shared/api/upload";
import { statusLabel } from "../../shared/format";
import { ChatComposer } from "./components/ChatComposer";
import { ChatMessageList } from "./components/ChatMessageList";
import { pickChatImage } from "./pickChatImage";
import { useRealtime } from "../../shared/realtime/RealtimeProvider";
import {
  AppButton,
  Badge,
  ErrorBanner,
  LoadingView,
  PageHeader,
  SuccessBanner,
  TextField,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type { ChatImageAsset, ChatMessage } from "./types";

type ServiceSessionWithCsat = ServiceSession & { csat_response_id?: string | null };
type CsatInvite = { survey_id: string; title: string };

function sessionIdFrom(params: { sessionId?: string | string[] }): string {
  const value = params.sessionId;
  return Array.isArray(value) ? value[0] ?? "" : value ?? "";
}

function stageText(session: ServiceSessionWithCsat | null): string {
  if (!session) return "会话加载中";
  if (session.status === "closed") return "已关闭";
  if (session.stage === "transferring") return "等待人工";
  if (session.stage === "team") return "人工服务";
  return statusLabel(session.stage || "bot");
}

function stageTone(session: ServiceSessionWithCsat | null): "default" | "primary" | "success" | "warning" {
  if (!session) return "default";
  if (session.status === "closed") return "default";
  if (session.stage === "team") return "success";
  if (session.stage === "transferring") return "warning";
  return "primary";
}

export function ServiceChatScreen() {
  const router = useRouter();
  const params = useLocalSearchParams<{ sessionId?: string | string[] }>();
  const sessionId = sessionIdFrom(params);
  const queryClient = useQueryClient();
  const { subscribe, send: wsSend, status: wsStatus } = useRealtime();
  const previousSocketStatus = useRef(wsStatus);
  const loadSequence = useRef(0);

  const [session, setSession] = useState<ServiceSessionWithCsat | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [image, setImage] = useState<ChatImageAsset | null>(null);
  const [imageBusy, setImageBusy] = useState(false);
  const [messageLoading, setMessageLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [typing, setTyping] = useState(false);
  const [streaming, setStreaming] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmClose, setConfirmClose] = useState(false);
  const [csat, setCsat] = useState<CsatInvite | null>(null);
  const [csatScore, setCsatScore] = useState(5);
  const [csatComment, setCsatComment] = useState("");
  const [csatSubmitted, setCsatSubmitted] = useState(false);
  const [csatBusy, setCsatBusy] = useState(false);

  const active = !!session && session.status !== "closed";
  const rated = csatSubmitted || !!session?.csat_response_id;

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/messages/service");
  }

  const loadSessions = useCallback(async () => {
    try {
      const rows = await apiClient.get<ServiceSessionWithCsat[]>("/api/v1/user/service/sessions");
      const current = rows.find((item) => item.id === sessionId) ?? null;
      setSession(current);
      if (current?.csat_response_id) setCsatSubmitted(true);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "客服会话加载失败");
    }
  }, [sessionId]);

  const loadMessages = useCallback(async (initial = false) => {
    if (!sessionId) return;
    const sequence = ++loadSequence.current;
    try {
      const rows = await apiClient.get<ChatMessage[]>(
        `/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/messages`,
      );
      if (sequence !== loadSequence.current) return;
      setMessages(rows);
      setError("");
      await apiClient.post(
        `/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/read`,
        {},
      ).catch(() => undefined);
      void queryClient.invalidateQueries({ queryKey: ["messages", "summary"] });
      void queryClient.invalidateQueries({ queryKey: ["service-sessions"] });
    } catch (caught) {
      if (sequence !== loadSequence.current) return;
      setError(caught instanceof Error ? caught.message : "消息加载失败");
    } finally {
      if (sequence === loadSequence.current) setMessageLoading(false);
    }
  }, [queryClient, sessionId]);

  const loadCsat = useCallback(async () => {
    if (!sessionId) return;
    try {
      const invite = await apiClient.get<CsatInvite>(
        `/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/csat`,
      );
      setCsat(invite);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "评价信息加载失败");
    }
  }, [sessionId]);

  useEffect(() => {
    setMessageLoading(true);
    setError("");
    setNotice("");
    setStreaming("");
    setTyping(false);
    setGenerating(false);
    setConfirmClose(false);
    setCsat(null);
    setCsatSubmitted(false);
    setMessages([]);
    if (!sessionId) {
      setMessageLoading(false);
      setError("会话不存在，请返回重新选择。");
      return;
    }
    void loadSessions();
    void loadMessages(true);
  }, [loadMessages, loadSessions, sessionId]);

  useEffect(() => {
    if (!sessionId) return;
    return subscribe((event) => {
      const refSession = event.ref?.session_id;
      if (refSession && refSession !== sessionId) return;
      if (!refSession && event.domain !== "service") return;

      if (event.type === "typing") {
        setTyping(true);
        setGenerating(true);
      } else if (event.type === "message.delta") {
        setTyping(false);
        setStreaming((current) => `${current}${String(event.data?.content ?? "")}`);
      } else if (event.type === "message.final") {
        setTyping(false);
        setGenerating(false);
        setStreaming("");
        void loadMessages();
        void loadSessions();
      } else if (event.type === "message.replaced") {
        setTyping(false);
        setGenerating(false);
        setStreaming("");
        void loadMessages();
      } else if (event.type === "ack") {
        // 人工已接入或正在排队时，服务端只回 ack 而不生成 AI 回复；
        // 此处必须结束 generating，否则用户会一直停留在“正在回复”。
        setTyping(false);
        setGenerating(false);
        setStreaming("");
        const status = String(event.data?.status ?? "");
        if (status === "queued") setNotice("已进入人工客服队列，请稍候");
        if (status === "agent_connected") setNotice("人工客服已接入，消息已发送");
        void loadMessages();
      } else if (event.type === "handoff.updated") {
        const taskStatus = String(event.data?.status ?? "");
        setNotice(
          taskStatus === "accepted" || taskStatus === "assigned"
            ? "人工客服已接入"
            : taskStatus === "queued" || taskStatus === "pending"
              ? "已进入人工客服队列"
              : "转人工状态已更新",
        );
        void loadSessions();
      } else if (event.type === "handoff.cancelled") {
        setNotice("已取消转人工，继续由智能客服为您服务");
        setGenerating(false);
        setTyping(false);
        void loadSessions();
      } else if (event.type === "session.closed") {
        setNotice("会话已结束");
        setGenerating(false);
        setTyping(false);
        void loadSessions();
      } else if (event.type === "agent.assigned") {
        setNotice("人工客服已接入");
        void loadSessions();
      } else if (event.type === "error") {
        setError(String(event.data?.message ?? "实时消息处理失败"));
        setGenerating(false);
        setTyping(false);
        setStreaming("");
      }
    });
  }, [loadMessages, loadSessions, sessionId, subscribe]);

  useEffect(() => {
    if (wsStatus !== "online") {
      setTyping(false);
      setGenerating(false);
      setStreaming("");
    }
    if (wsStatus === "online" && previousSocketStatus.current !== "online") {
      void loadMessages();
      void loadSessions();
    }
    previousSocketStatus.current = wsStatus;
  }, [loadMessages, loadSessions, wsStatus]);

  useEffect(() => {
    if (!sessionId || !session) return;
    if (session.status === "closed") {
      if (rated) return;
      void loadCsat();
    } else {
      setCsat(null);
    }
  }, [loadCsat, rated, session, sessionId]);

  function retryLoad() {
    setMessageLoading(true);
    setError("");
    void loadSessions();
    void loadMessages(true);
  }

  async function chooseImage(source: "library" | "camera") {
    if (imageBusy || sending || generating) return;
    setImageBusy(true);
    setError("");
    try {
      const picked = await pickChatImage(source);
      if (picked) setImage(picked);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "选择图片失败");
    } finally {
      setImageBusy(false);
    }
  }

  async function sendMessage() {
    if (!sessionId || !active || sending || generating || imageBusy) return;
    const text = draft.trim();
    if (!text && !image) return;
    const requestId = `req_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const pendingImage = image;
    const optimistic: ChatMessage = {
      id: `local_${requestId}`,
      sender_role: "user",
      content: text,
      created_at: new Date().toISOString(),
      ...(pendingImage ? { cards: [{ kind: "image", url: pendingImage.uri }] } : {}),
    };
    setMessages((current) => [...current, optimistic]);
    setDraft("");
    setImage(null);
    setSending(true);
    setError("");
    setNotice("");

    if (pendingImage) {
      try {
        const form = await buildUploadForm(pendingImage, { text });
        await apiClient.postForm(
          `/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/images`,
          form,
          { timeoutMs: 120_000 },
        );
        await loadMessages();
        await loadSessions();
      } catch (caught) {
        setDraft(text);
        setImage(pendingImage);
        setError(caught instanceof Error ? caught.message : "图片发送失败");
        void loadMessages();
      } finally {
        setSending(false);
      }
      return;
    }

    setGenerating(true);
    const sent = wsSend(
      "message.send",
      "service",
      { text },
      { session_id: sessionId, request_message_id: requestId },
    );
    if (!sent) {
      try {
        await apiClient.post(
          `/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/messages`,
          { text },
          { timeoutMs: 120_000 },
        );
        setGenerating(false);
        await loadMessages();
        await loadSessions();
      } catch (caught) {
        setDraft(text);
        setGenerating(false);
        setError(caught instanceof Error ? caught.message : "消息发送失败");
        void loadMessages();
      }
    }
    setSending(false);
  }

  function stopGenerating() {
    if (!generating || !sessionId) return;
    wsSend("message.abort", "service", {}, { session_id: sessionId });
    setGenerating(false);
    setTyping(false);
    setStreaming("");
    setNotice("已停止生成");
    void loadMessages();
  }

  async function handoff() {
    if (!session || !active) return;
    const cancelling = session.stage === "transferring";
    setError("");
    setNotice("");
    try {
      await apiClient.post(
        `/api/v1/user/service/sessions/${encodeURIComponent(session.id)}/handoff${cancelling ? "/cancel" : ""}`,
        {},
      );
      setNotice(cancelling ? "已取消转人工，继续由智能客服为您服务" : "已进入人工客服队列，请留意消息");
      await loadSessions();
      void queryClient.invalidateQueries({ queryKey: ["messages", "summary"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "转人工操作失败");
    }
  }

  async function closeSession() {
    if (!session || !active) return;
    setConfirmClose(false);
    setError("");
    setNotice("");
    try {
      await apiClient.post(
        `/api/v1/user/service/sessions/${encodeURIComponent(session.id)}/close`,
        { reason: "用户主动结束" },
      );
      setNotice("会话已结束，欢迎为本次服务评分");
      await loadSessions();
      void queryClient.invalidateQueries({ queryKey: ["messages", "summary"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "结束会话失败");
    }
  }

  async function submitCsat() {
    if (!sessionId || csatBusy || rated) return;
    setCsatBusy(true);
    setError("");
    try {
      await apiClient.post(
        `/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/csat`,
        { score: csatScore, comment: csatComment },
      );
      setCsatSubmitted(true);
      setNotice("评价提交成功，感谢您的反馈");
      await loadSessions();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "评价提交失败");
    } finally {
      setCsatBusy(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <PageHeader
        title="售后客服"
        subtitle={session ? `会话 ${session.id.slice(-6)}` : "会话加载中"}
        onBack={back}
      />
      <View style={styles.statusBar}>
        <Badge label={stageText(session)} tone={stageTone(session)} />
        {wsStatus !== "online" ? <Text style={styles.offlineText}>实时连接恢复中，发送会自动降级</Text> : null}
        <View style={styles.spacer} />
        {active ? (
          <>
            {session?.stage === "transferring" || session?.stage === "bot" || !session?.stage ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={session?.stage === "transferring" ? "取消转人工" : "转人工"}
                onPress={() => void handoff()}
                style={styles.actionButton}
              >
                <Text style={styles.actionText}>{session?.stage === "transferring" ? "取消转人工" : "转人工"}</Text>
              </Pressable>
            ) : null}
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="结束会话"
              onPress={() => setConfirmClose(true)}
              style={styles.actionButton}
            >
              <Text style={styles.dangerText}>结束会话</Text>
            </Pressable>
          </>
        ) : null}
      </View>

      {confirmClose ? (
        <View style={styles.confirmBar}>
          <Text style={styles.confirmText}>确认结束本次服务会话？结束中可以随时查看历史消息。</Text>
          <View style={styles.confirmActions}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="确认结束"
              onPress={() => void closeSession()}
              style={styles.confirmDangerButton}
            >
              <Text style={styles.confirmDangerText}>确认结束</Text>
            </Pressable>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="取消结束"
              onPress={() => setConfirmClose(false)}
              style={styles.confirmCancelButton}
            >
              <Text style={styles.confirmCancelText}>再想想</Text>
            </Pressable>
          </View>
        </View>
      ) : null}

      {(error || notice) ? (
        <View style={styles.bannerArea}>
          {error ? <ErrorBanner message={error} onRetry={messages.length ? undefined : retryLoad} /> : null}
          {notice ? <SuccessBanner message={notice} /> : null}
        </View>
      ) : null}

      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : Platform.OS === "android" ? "height" : undefined}
      >
        <ChatMessageList
          messages={messages}
          streaming={streaming}
          typing={typing}
          loading={messageLoading}
          emptyText="请描述订单、物流或售后问题，也可以发送图片。"
        />
        {session?.status === "closed" ? (
          <View style={styles.csatCard}>
            {rated ? (
              <Text style={styles.csatDone}>本次服务已评价，感谢您的反馈。</Text>
            ) : csat ? (
              <>
                <Text style={styles.csatTitle}>{csat.title || "请为本次服务评分"}</Text>
                <View style={styles.scoreRow}>
                  {[1, 2, 3, 4, 5].map((value) => (
                    <Pressable
                      key={value}
                      accessibilityRole="button"
                      accessibilityLabel={`${value} 分`}
                      onPress={() => setCsatScore(value)}
                      style={[styles.scoreButton, csatScore === value && styles.scoreButtonActive]}
                    >
                      <Text style={[styles.scoreText, csatScore === value && styles.scoreTextActive]}>{value}</Text>
                    </Pressable>
                  ))}
                </View>
                <TextField
                  label="补充意见（选填）"
                  multiline
                  onChangeText={setCsatComment}
                  placeholder="告诉我们哪里做得好，或哪里需要改进"
                  value={csatComment}
                />
                <AppButton title="提交评价" loading={csatBusy} onPress={() => void submitCsat()} />
              </>
            ) : (
              <View style={styles.csatLoading}>
                <ActivityIndicator color={colors.primary} />
                <Text style={styles.csatDone}>正在获取评价邀请…</Text>
              </View>
            )}
          </View>
        ) : (
          <ChatComposer
            value={draft}
            onChangeText={setDraft}
            onSend={() => void sendMessage()}
            onStop={stopGenerating}
            canSend={!!(draft.trim() || image) && active}
            sending={sending}
            generating={generating}
            imageUri={image?.uri}
            imageBusy={imageBusy}
            onPickImage={(source) => void chooseImage(source)}
            onRemoveImage={() => setImage(null)}
            placeholder="请输入订单、物流或售后问题"
          />
        )}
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
  statusBar: {
    minHeight: 42,
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: spacing.sm,
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.sm,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  offlineText: {
    color: colors.muted,
    fontSize: 11,
  },
  spacer: {
    flex: 1,
  },
  actionButton: {
    paddingHorizontal: 7,
    paddingVertical: 4,
  },
  actionText: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "700",
  },
  dangerText: {
    color: colors.danger,
    fontSize: 12,
    fontWeight: "700",
  },
  confirmBar: {
    marginHorizontal: spacing.md,
    marginTop: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    backgroundColor: "#FFFAEB",
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#FEDF89",
    gap: spacing.sm,
  },
  confirmText: {
    color: "#B54708",
    fontSize: 13,
    lineHeight: 19,
  },
  confirmActions: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  confirmDangerButton: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.sm,
    backgroundColor: colors.danger,
  },
  confirmDangerText: {
    color: colors.white,
    fontSize: 12,
    fontWeight: "700",
  },
  confirmCancelButton: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.sm,
    backgroundColor: colors.surface,
  },
  confirmCancelText: {
    color: colors.muted,
    fontSize: 12,
    fontWeight: "700",
  },
  bannerArea: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    gap: spacing.sm,
  },
  csatCard: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  csatTitle: {
    color: colors.text,
    fontSize: 16,
    fontWeight: "700",
  },
  csatDone: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 21,
  },
  csatLoading: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  scoreRow: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  scoreButton: {
    width: 42,
    height: 42,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surface,
  },
  scoreButtonActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primary,
  },
  scoreText: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
  },
  scoreTextActive: {
    color: colors.white,
  },
});
