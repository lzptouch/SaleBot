import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import {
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
import { useAuth } from "../../shared/auth/AuthProvider";
import { useRealtime } from "../../shared/realtime/RealtimeProvider";
import { ErrorBanner, PageHeader, SuccessBanner, Badge } from "../../shared/ui/components";
import { colors, spacing } from "../../shared/ui/theme";
import { ChatComposer } from "./components/ChatComposer";
import { ChatMessageList } from "./components/ChatMessageList";
import { pickChatImage } from "./pickChatImage";
import type { ChatImageAsset, ChatMessage, FeedbackRating } from "./types";

type PhaseInfo = { phase?: string; phase_label?: string };

type SalesSendResult = {
  candidate?: { status?: string };
  status?: string;
};

function pendingFromResult(result: SalesSendResult): boolean {
  return result.candidate?.status === "pending"
    || result.candidate?.status === "claimed"
    || result.status === "pending_review"
    || result.status === "pending";
}

export function SalesChatScreen() {
  const router = useRouter();
  const { account } = useAuth();
  const queryClient = useQueryClient();
  const { subscribe, status: wsStatus } = useRealtime();
  const previousSocketStatus = useRef(wsStatus);
  const loadToken = useRef(0);
  const threadId = account?.id ? `customer:${account.id}` : "";

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [phase, setPhase] = useState<PhaseInfo | null>(null);
  const [draft, setDraft] = useState("");
  const [image, setImage] = useState<ChatImageAsset | null>(null);
  const [imageBusy, setImageBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [pendingReview, setPendingReview] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/messages");
  }

  const loadMessages = useCallback(async (initial = false) => {
    if (!threadId) return;
    const token = ++loadToken.current;
    try {
      const encoded = encodeURIComponent(threadId);
      const [rows, state] = await Promise.all([
        apiClient.get<ChatMessage[]>(`/api/v1/user/sales/threads/${encoded}/messages`),
        apiClient.get<PhaseInfo>(`/api/v1/user/sales/threads/${encoded}/state`).catch(() => null),
      ]);
      if (token !== loadToken.current) return;
      setMessages(rows);
      setPhase(state);
      setError("");
      await apiClient.post(`/api/v1/user/sales/threads/${encoded}/read`, {}).catch(() => undefined);
      void queryClient.invalidateQueries({ queryKey: ["messages", "summary"] });
    } catch (caught) {
      if (token !== loadToken.current) return;
      setError(caught instanceof Error ? caught.message : "销售会话加载失败");
    } finally {
      if (token === loadToken.current) setLoading(false);
    }
  }, [queryClient, threadId]);

  useEffect(() => {
    if (!threadId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setMessages([]);
    setError("");
    setNotice("");
    setPendingReview(false);
    let cancelled = false;
    (async () => {
      try {
        await apiClient.post("/api/v1/user/sales/threads", {});
      } catch {
        // 会话懒创建失败时仍尝试读取已有消息，错误由后续请求给出。
      }
      if (!cancelled) await loadMessages(true);
    })();
    return () => {
      cancelled = true;
    };
  }, [loadMessages, threadId]);

  useEffect(() => {
    if (!threadId) return;
    return subscribe((event) => {
      const refThread = event.ref?.thread_id;
      if (refThread && refThread !== threadId) return;
      if (!refThread && event.domain !== "sales") return;

      if (event.type === "message.final") {
        setPendingReview(false);
        void loadMessages();
      } else if (event.type === "message.recalled" || event.type === "phase.changed") {
        void loadMessages();
      } else if (event.type === "candidate.pending") {
        setPendingReview(true);
      } else if (event.type === "agent.assigned") {
        setNotice("人工销售顾问已接入会话");
      } else if (event.type === "error") {
        setPendingReview(false);
        setError(String(event.data?.message ?? "实时消息处理失败"));
      }
    });
  }, [loadMessages, subscribe, threadId]);

  useEffect(() => {
    if (!threadId) return;
    if (wsStatus === "online" && previousSocketStatus.current !== "online") {
      void loadMessages();
    }
    previousSocketStatus.current = wsStatus;
  }, [loadMessages, threadId, wsStatus]);

  async function chooseImage(source: "library" | "camera") {
    if (imageBusy || sending) return;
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
    if (!threadId || sending || imageBusy) return;
    const text = draft.trim();
    if (!text && !image) return;
    const requestId = `req_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const pendingImage = image;
    const optimistic: ChatMessage = {
      id: `local_${requestId}`,
      type: pendingImage ? "image_message" : "user_message",
      content: text,
      created_at: new Date().toISOString(),
      ...(pendingImage ? { attachments: [{ url: pendingImage.uri, mime: pendingImage.type }] } : {}),
    };
    setMessages((current) => [...current, optimistic]);
    setDraft("");
    setImage(null);
    setSending(true);
    setError("");
    setNotice("");

    try {
      const encoded = encodeURIComponent(threadId);
      let result: SalesSendResult;
      if (pendingImage) {
        const form = await buildUploadForm(pendingImage, { text, request_message_id: requestId });
        result = await apiClient.postForm<SalesSendResult>(
          `/api/v1/user/sales/threads/${encoded}/images`,
          form,
          { timeoutMs: 120_000 },
        );
      } else {
        result = await apiClient.post<SalesSendResult>(
          `/api/v1/user/sales/threads/${encoded}/messages`,
          { text, request_message_id: requestId },
          { timeoutMs: 120_000 },
        );
      }
      setPendingReview(pendingFromResult(result));
      await loadMessages();
    } catch (caught) {
      setDraft(text);
      setImage(pendingImage);
      setError(caught instanceof Error ? caught.message : "消息发送失败");
      void loadMessages();
    } finally {
      setSending(false);
    }
  }

  async function handoff() {
    if (!threadId) return;
    setError("");
    setNotice("");
    try {
      await apiClient.post(`/api/v1/user/sales/threads/${encodeURIComponent(threadId)}/handoff`, {});
      setNotice("已提交转人工申请，请等待销售顾问接入");
      void queryClient.invalidateQueries({ queryKey: ["messages", "summary"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "转人工失败");
    }
  }

  async function submitFeedback(message: ChatMessage, rating: FeedbackRating) {
    const messageId = message.msg_id ?? message.id;
    if (!messageId || !threadId) return;
    try {
      await apiClient.post("/api/v1/user/feedback", {
        message_id: messageId,
        thread_id: threadId,
        rating,
      });
      setNotice(rating === "up" ? "感谢您的肯定" : "已收到反馈，我们会持续改进");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "反馈提交失败");
      throw caught;
    }
  }

  function retryLoad() {
    setLoading(true);
    setError("");
    void loadMessages(true);
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <PageHeader
        title="专属销售顾问"
        subtitle="商品比较、方案咨询与购买建议"
        onBack={back}
      />
      <View style={styles.statusBar}>
        <Badge label={String(phase?.phase_label ?? "了解需求")} tone="primary" />
        {wsStatus !== "online" ? <Text style={styles.offlineText}>实时连接恢复中，回复可能延迟</Text> : null}
        <View style={styles.spacer} />
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="转人工"
          onPress={() => void handoff()}
          style={styles.actionButton}
        >
          <Text style={styles.actionText}>转人工</Text>
        </Pressable>
      </View>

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
          loading={loading}
          emptyText="说说你的需求、预算或使用场景，例如：想找一款适合通勤的耳机。"
          allowFeedback
          onFeedback={submitFeedback}
          footerText={pendingReview
            ? "正在准备回复，审核通过后将自动发送"
            : sending
              ? "正在生成回复，请稍候…"
              : ""}
        />
        <ChatComposer
          value={draft}
          onChangeText={setDraft}
          onSend={() => void sendMessage()}
          canSend={!!(draft.trim() || image)}
          sending={sending}
          imageUri={image?.uri}
          imageBusy={imageBusy}
          onPickImage={(source) => void chooseImage(source)}
          onRemoveImage={() => setImage(null)}
          placeholder="例如：想找一款适合通勤的耳机，预算 1000 元以内"
        />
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
  bannerArea: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    gap: spacing.sm,
  },
});
