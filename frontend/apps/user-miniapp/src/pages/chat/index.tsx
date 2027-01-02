import { Button, Image, Input, ScrollView, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  createServiceSession,
  ensureSalesThread,
  getSalesMessages,
  getSalesState,
  getServiceMessages,
  getServiceSessions,
  readSalesThread,
  readServiceSession,
  requestSalesHandoff,
  requestServiceHandoff,
  sendSalesMessage,
  sendServiceMessage,
  submitServiceCsat,
} from "@/shared/api";
import { uploadMultipart } from "@/shared/api/upload";
import type { ChatMessage } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { readSession } from "@/shared/auth/session";
import { openChatSocket, type ChatSocketStatus } from "@/shared/chatSocket";
import { resolveAssetUrl } from "@/shared/format";
import "@/styles/chat.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

function isUserMessage(message: ChatMessage): boolean {
  return message.type === "user_message" || message.type === "image_message" || message.sender_role === "user";
}

function isSystemMessage(message: ChatMessage): boolean {
  return message.type === "system" || message.sender_role === "system";
}

function roleLabel(message: ChatMessage): string {
  if (isUserMessage(message)) return "我";
  if (isSystemMessage(message)) return "系统";
  if (message.type === "human_sent" || message.sender_role === "agent") return "人工顾问";
  return "AI 顾问";
}

export default function ChatPage() {
  const router = useRouter();
  const mode = decode(router.params.mode) === "service" ? "service" : "sales";
  const initialSessionId = decode(router.params.session_id);
  const [target, setTarget] = useState<{ threadId?: string; sessionId?: string } | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [socketStatus, setSocketStatus] = useState<ChatSocketStatus>("connecting");
  const [phaseLabel, setPhaseLabel] = useState("了解需求");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [scrollTarget, setScrollTarget] = useState("");
  const [streaming, setStreaming] = useState("");
  const [generating, setGenerating] = useState(false);
  const [csatScore, setCsatScore] = useState(5);
  const [csatComment, setCsatComment] = useState("");
  const [csatRated, setCsatRated] = useState(false);
  const [csatBusy, setCsatBusy] = useState(false);
  const sendingRef = useRef(false);
  const loadSequence = useRef(0);
  const socketRef = useRef<ReturnType<typeof openChatSocket> | null>(null);

  useLoad(async () => {
    if (!requireLogin()) return;
    try {
      if (mode === "sales") {
        const session = readSession();
        if (!session) throw new Error("登录状态已过期");
        await ensureSalesThread();
        setTarget({ threadId: `customer:${session.account.id}` });
      } else {
        let sessionId = initialSessionId;
        if (!sessionId) {
          const sessions = await getServiceSessions();
          const active = sessions.find((item) => item.status !== "closed");
          sessionId = active?.id || (await createServiceSession()).id;
        }
        setTarget({ sessionId });
      }
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 401)) {
        setError(cause instanceof Error ? cause.message : "会话初始化失败");
      }
      setLoading(false);
    }
  });

  const loadMessages = useCallback(async () => {
    if (!target) return;
    const sequence = ++loadSequence.current;
    try {
      const rows = mode === "sales"
        ? await getSalesMessages(target.threadId || "")
        : await getServiceMessages(target.sessionId || "");
      if (sequence !== loadSequence.current) return;
      setMessages(rows || []);
      setScrollTarget(rows?.length ? `msg-${rows.length - 1}` : "");
      setError("");
      if (mode === "sales" && target.threadId) {
        void readSalesThread(target.threadId).catch(() => undefined);
        try {
          const state = await getSalesState(target.threadId);
          setPhaseLabel(state.phase_label || "了解需求");
        } catch {
          // 阶段信息失败不影响消息收发。
        }
      } else if (target.sessionId) {
        void readServiceSession(target.sessionId).catch(() => undefined);
      }
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 401)) {
        setError(cause instanceof Error ? cause.message : "消息加载失败");
      }
    } finally {
      if (sequence === loadSequence.current) setLoading(false);
    }
  }, [mode, target]);

  useEffect(() => {
    if (!target) return;
    void loadMessages();
    const timer = setInterval(() => {
      if (!sendingRef.current) void loadMessages();
    }, 4000);
    const socket = openChatSocket((event) => {
      if (!event.type) return;
      const ref = event.ref || {};
      if (mode === "sales" && ref.thread_id && ref.thread_id !== target.threadId) return;
      if (mode === "service" && ref.session_id && ref.session_id !== target.sessionId) return;
      if (event.type === "typing") {
        setGenerating(true);
        return;
      }
      if (event.type === "message.delta") {
        setGenerating(true);
        setStreaming((current) => `${current}${String(event.data?.content ?? "")}`);
        return;
      }
      if (event.type === "ack") {
        setGenerating(false);
        const status = String(event.data?.status ?? "");
        if (status === "queued") setNotice("已进入人工客服队列，请稍候");
        if (status === "agent_connected") setNotice("人工客服已接入，消息已发送");
        return;
      }
      if (event.type === "error") {
        setGenerating(false);
        setStreaming("");
        setError(String(event.data?.message ?? "实时消息处理失败"));
        return;
      }
      if (event.type === "message.final" || event.type === "message.replaced") {
        setGenerating(false);
        setStreaming("");
      }
      if (["message.final", "message.replaced", "message.recalled", "handoff.updated", "handoff.cancelled", "session.closed", "agent.assigned"].includes(event.type)) {
        if (event.type === "agent.assigned") setNotice("人工顾问已接入会话");
        void loadMessages();
      }
    }, setSocketStatus);
    socketRef.current = socket;
    return () => {
      clearInterval(timer);
      socketRef.current = null;
      socket.close();
    };
  }, [loadMessages, mode, target]);

  useEffect(() => {
    if (mode !== "service" || !target?.sessionId) return;
    void getServiceSessions()
      .then((sessions) => setCsatRated(Boolean(sessions.find((item) => item.id === target.sessionId)?.csat_response_id)))
      .catch(() => undefined);
  }, [mode, target?.sessionId]);

  const send = async () => {
    if (!target || sending || sendingRef.current) return;
    const text = draft.trim();
    if (!text) return;
    setSending(true);
    sendingRef.current = true;
    setError("");
    setNotice("");
    setDraft("");
    try {
      if (mode === "sales") {
        await sendSalesMessage(target.threadId || "", text, `mini_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`);
      } else {
        await sendServiceMessage(target.sessionId || "", text);
      }
      await loadMessages();
    } catch (cause) {
      setDraft(text);
      setError(cause instanceof Error ? cause.message : "消息发送失败");
    } finally {
      setSending(false);
      sendingRef.current = false;
    }
  };

  const handoff = async () => {
    if (!target) return;
    setNotice("");
    setError("");
    try {
      if (mode === "sales") await requestSalesHandoff(target.threadId || "");
      else await requestServiceHandoff(target.sessionId || "");
      setNotice("已提交转人工申请，请等待人工顾问接入");
      await loadMessages();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "转人工失败");
    }
  };

  const chooseImage = async () => {
    if (!target || sending || sendingRef.current) return;
    setSending(true);
    sendingRef.current = true;
    setError("");
    try {
      const picked = await Taro.chooseMedia({
        count: 1,
        mediaType: ["image"],
        sourceType: ["album", "camera"],
        sizeType: ["compressed"],
      });
      const file = picked.tempFiles?.[0];
      if (!file?.tempFilePath) throw new Error("未选择图片");
      const requestId = `mini-img-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      if (mode === "sales") {
        await uploadMultipart(
          `/api/v1/user/sales/threads/${encodeURIComponent(target.threadId || "")}/images`,
          file.tempFilePath,
          { text: draft.trim(), request_message_id: requestId },
        );
      } else {
        await uploadMultipart(
          `/api/v1/user/service/sessions/${encodeURIComponent(target.sessionId || "")}/images`,
          file.tempFilePath,
          { text: draft.trim() },
        );
      }
      setDraft("");
      await loadMessages();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "图片发送失败，请稍后重试");
    } finally {
      setSending(false);
      sendingRef.current = false;
    }
  };

  const submitCsat = async () => {
    if (!target?.sessionId || csatBusy || csatRated) return;
    setCsatBusy(true);
    setError("");
    try {
      await submitServiceCsat(target.sessionId, csatScore, csatComment.trim());
      setCsatRated(true);
      setCsatComment("");
      void Taro.showToast({ title: "感谢您的评价", icon: "success" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "评价提交失败");
    } finally {
      setCsatBusy(false);
    }
  };

  const stopGenerating = () => {
    if (!generating) return;
    const sent = socketRef.current?.send(
      "message.abort",
      {},
      mode === "service" ? { session_id: target?.sessionId || "" } : { thread_id: target?.threadId || "" },
      mode,
    );
    setGenerating(false);
    setStreaming("");
    if (!sent) void Taro.showToast({ title: "实时连接不可用，请稍后重试", icon: "none" });
  };

  const online = socketStatus === "online";

  return (
    <View className="chat-page">
      <View className="chat-top">
        <View className="chat-top-main">
          <Text className="chat-title">{mode === "sales" ? "专属销售顾问" : "AI 售后客服"}</Text>
          <Text className="chat-subtitle">
            {mode === "sales" ? `${phaseLabel} · 商品比较、方案咨询与购买建议` : "订单、配送与售后问题"}
          </Text>
        </View>
        <Text className="chat-action" onClick={() => void handoff()}>转人工</Text>
      </View>
      <View className="chat-state">
        <View className={`chat-state-dot ${online ? "is-online" : ""}`} />
        <Text>{online ? "实时连接正常" : "实时连接恢复中，消息每 4 秒自动同步"}</Text>
      </View>
      {error ? <Text className="error-text chat-error">{error}</Text> : null}
      <ScrollView className="chat-scroll" scrollY enhanced showScrollbar={false} scrollIntoView={scrollTarget}>
        {loading ? (
          <View className="chat-state"><Text>正在加载会话…</Text></View>
        ) : messages.length ? (
          messages.map((message, index) => (
            <View
              key={`${message.msg_id || message.id || "msg"}-${index}`}
              id={`msg-${index}`}
              className={`chat-message ${isUserMessage(message) ? "is-user" : isSystemMessage(message) ? "is-system" : "is-assistant"}`}
            >
              <Text className="chat-role">{roleLabel(message)}</Text>
              <View className="chat-bubble">
                <Text>{message.display_text || message.content || ""}</Text>
                {(message.attachments || []).map((attachment, attachmentIndex) => (
                  attachment.url ? (
                    <Image
                      key={`${attachment.url}-${attachmentIndex}`}
                      className="chat-image"
                      src={resolveAssetUrl(attachment.url)}
                      mode="widthFix"
                    />
                  ) : null
                ))}
              </View>
            </View>
          ))
        ) : (
          <View className="chat-card card" style={{ padding: "30px", textAlign: "center" }}>
            <Text className="shop-subtitle">还没有消息</Text>
            <Text className="shop-subtitle">直接输入你的问题，AI 顾问会结合商品、订单和知识库尝试回答。</Text>
          </View>
        )}
        {sending ? <View className="chat-state"><Text>AI 正在思考，请稍候…</Text></View> : null}
        {notice ? <View className="chat-state"><Text>{notice}</Text></View> : null}
        {(generating || streaming) && mode === "service" ? (
          <View className="chat-message is-assistant">
            <Text className="chat-role">AI 顾问</Text>
            <View className="chat-bubble">
              <Text>{streaming || "正在思考…"}</Text>
            </View>
          </View>
        ) : null}
        {mode === "service" && target?.sessionId ? (
          <View className="row-card card" style={{ marginTop: "20px" }}>
            <Text className="profile-section-title" style={{ marginBottom: "12px" }}>服务评价</Text>
            {csatRated ? (
              <Text className="chat-state">本次服务已评价，感谢您的反馈。</Text>
            ) : (
              <>
                <View className="spec-list">
                  {[1, 2, 3, 4, 5].map((score) => (
                    <Text key={score} className={`spec-chip ${csatScore === score ? "is-active" : ""}`} onClick={() => setCsatScore(score)}>{score} 分</Text>
                  ))}
                </View>
                <Input className="field-input" style={{ marginTop: "16px" }} value={csatComment} placeholder="补充评价（可选）" onInput={(event) => setCsatComment(event.detail.value)} />
                <Button className="secondary-button" style={{ marginTop: "16px" }} loading={csatBusy} disabled={csatBusy} onClick={() => void submitCsat()}>提交服务评价</Button>
              </>
            )}
          </View>
        ) : null}
      </ScrollView>
      <View className="chat-composer">
        <Button className="chat-image-pick" disabled={sending} onClick={() => void chooseImage()}>图片</Button>
        <Input
          className="chat-input"
          value={draft}
          placeholder="输入问题，例如：这个商品适合我吗？"
          confirmType="send"
          onInput={(event) => setDraft(event.detail.value)}
          onConfirm={() => void send()}
        />
        {generating && mode === "service" ? (
          <Button className="chat-send" onClick={stopGenerating}>停止</Button>
        ) : (
          <Button className="chat-send" loading={sending} disabled={sending || !draft.trim()} onClick={() => void send()}>
            发送
          </Button>
        )}
      </View>
    </View>
  );
}
