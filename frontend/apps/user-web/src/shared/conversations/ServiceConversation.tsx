import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Badge, Button, Card, ChatImageUploader, Empty, Spinner, Textarea } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import { api } from "@salebot/api-client";
import type { Message, ServiceSession } from "@salebot/types";
import { ErrorMessage, MessageItem, StatusBadge, SuccessMessage, errorText, formatTime, type AnyRecord } from "../message";
import { createDraftBinding } from "../draft";
import { accountDraftKey } from "../localData";
import { useUserRealtime } from "../realtime/UserRealtimeProvider";

export default function ServiceConversation({
  compact = false,
  embedded = false,
  hideList = false,
  initialSessionId = "",
  onUnreadChange,
}: {
  compact?: boolean;
  embedded?: boolean;
  hideList?: boolean;
  initialSessionId?: string;
  onUnreadChange?: () => void;
}) {
  const { account } = useAuth();
  const { subscribe, send: wsSend, status: wsStatus } = useUserRealtime();
  const [sessions, setSessions] = useState<ServiceSession[]>([]);
  const [selectedId, setSelectedId] = useState(initialSessionId);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const draftRef = useRef<ReturnType<typeof createDraftBinding> | null>(null);
  if (!draftRef.current) draftRef.current = createDraftBinding(setDraft);
  const [loading, setLoading] = useState(true);
  const [messageLoading, setMessageLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [typing, setTyping] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [streaming, setStreaming] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [csat, setCsat] = useState<AnyRecord | null>(null);
  const [csatSubmitted, setCsatSubmitted] = useState(false);
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [imageSending, setImageSending] = useState(false);
  const selectedIdRef = useRef(initialSessionId);
  const onUnreadChangeRef = useRef(onUnreadChange);
  onUnreadChangeRef.current = onUnreadChange;
  const selected = sessions.find((item) => item.id === selectedId);

  async function sendImage() {
    if (!selected || !imageFile || imageSending) return;
    setImageSending(true); setError("");
    try {
      await api.upload(`/user/service/sessions/${encodeURIComponent(selected.id)}/images`, imageFile, { text: draft });
      setImageFile(null); setDraft(""); draftRef.current?.clear();
      await loadMessages(selected.id);
    } catch (err) { setError(errorText(err, "图片发送失败")); }
    finally { setImageSending(false); }
  }
  const [score, setScore] = useState(5);
  const [comment, setComment] = useState("");

  const loadSessions = useCallback(async () => {
    try {
      const items = await api.get<ServiceSession[]>("/user/service/sessions");
      setSessions(items);
      setError("");
      if (!selectedIdRef.current && items.length && !hideList) {
        selectedIdRef.current = items[0].id;
        setSelectedId(items[0].id);
      }
    } catch (err) {
      setError(errorText(err, "客服会话加载失败"));
    } finally {
      setLoading(false);
    }
  }, [hideList]);

  const loadMessages = useCallback(async (sessionId: string) => {
    if (!sessionId) return;
    setMessageLoading(true);
    try {
      const items = await api.get<Message[]>(`/user/service/sessions/${sessionId}/messages`);
      if (selectedIdRef.current === sessionId) setMessages(items);
      await api.post(`/user/service/sessions/${sessionId}/read`, {}).catch(() => {});
      onUnreadChangeRef.current?.();
      void loadSessions();
    } catch (err) {
      setError(errorText(err, "消息加载失败"));
    } finally {
      setMessageLoading(false);
    }
  }, [loadSessions]);

  const loadCsat = useCallback(async (sessionId: string) => {
    try {
      const data = await api.get<AnyRecord>(`/user/service/sessions/${sessionId}/csat`);
      if (selectedIdRef.current === sessionId) setCsat(data);
    } catch (err) {
      setError(errorText(err, "评价信息加载失败"));
    }
  }, []);

  useEffect(() => { void loadSessions(); }, [loadSessions]);

  useEffect(() => {
    if (initialSessionId && initialSessionId !== selectedIdRef.current) {
      selectSession(initialSessionId);
    }
  }, [initialSessionId]);

  useEffect(() => {
    draftRef.current?.switchKey(account?.id && selectedId ? accountDraftKey(account.id, "service", selectedId) : "");
  }, [account?.id, selectedId]);

  useEffect(() => () => draftRef.current?.dispose(), []);

  useEffect(() => {
    selectedIdRef.current = selectedId;
    setMessages([]);
    setStreaming({});
    setTyping(false);
    setGenerating(false);
    setCsat(null);
    setCsatSubmitted(false);
    if (selectedId) void loadMessages(selectedId);
  }, [selectedId, loadMessages]);

  useEffect(() => {
    if (selectedId && selected?.status === "closed") void loadCsat(selectedId);
  }, [selectedId, selected?.status, loadCsat]);

  useEffect(() => {
    return subscribe((event) => {
      if (event.type === "typing" && event.ref?.session_id === selectedIdRef.current) {
        setTyping(true);
      } else if (event.type === "message.delta") {
        if (event.ref?.session_id !== selectedIdRef.current) return;
        const id = event.ref?.msg_id ?? "current";
        setTyping(false);
        setStreaming((current) => ({ ...current, [id]: `${current[id] ?? ""}${event.data?.content ?? ""}` }));
      } else if (event.type === "message.final") {
        const sessionId = event.ref?.session_id;
        if (sessionId !== selectedIdRef.current) {
          void loadSessions();
          return;
        }
        setTyping(false);
        setGenerating(false);
        setStreaming({});
        void loadMessages(sessionId);
      } else if (event.type === "message.replaced") {
        if (event.ref?.session_id !== selectedIdRef.current) return;
        setTyping(false);
        setGenerating(false);
        setStreaming({});
        void loadMessages(event.ref.session_id);
      } else if (event.type === "handoff.updated" || event.type === "session.closed") {
        void loadSessions();
      } else if (event.type === "error" && selectedIdRef.current) {
        setError(event.data?.message ?? "实时消息处理失败");
      }
    });
  }, [loadMessages, loadSessions, subscribe]);

  function selectSession(id: string) {
    selectedIdRef.current = id;
    setSelectedId(id);
    setError("");
    setNotice("");
  }

  async function createSession() {
    setError("");
    try {
      const session = await api.post<ServiceSession>("/user/service/sessions", {});
      setSessions((current) => [session, ...current.filter((item) => item.id !== session.id)]);
      selectSession(session.id);
      setNotice(session.status === "active" ? "客服会话已就绪，请描述您的问题" : "已打开客服会话");
    } catch (err) {
      setError(errorText(err, "创建会话失败"));
    }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!selected || !text || sending || selected.status === "closed") return;
    const sessionId = selected.id;
    setSending(true);
    setError("");
    setDraft("");
    draftRef.current?.clear();
    setMessages((current) => [...current, { id: `local_${Date.now()}`, sender_role: "user", content: text, created_at: new Date().toISOString() }]);
    try {
      setGenerating(true);
      const sent = wsSend("message.send", "service", { text }, { session_id: sessionId, request_message_id: `req_${crypto.randomUUID()}` });
      if (!sent) await api.post(`/user/service/sessions/${sessionId}/messages`, { text });
      if (!sent) { setGenerating(false); await loadMessages(sessionId); }
    } catch (err) {
      setGenerating(false);
      setDraft(text);
      setMessages((current) => current.filter((item) => !item.id?.startsWith("local_")));
      setError(errorText(err, "消息发送失败"));
    } finally {
      setSending(false);
    }
  }

  async function handoff(cancel = false) {
    if (!selected) return;
    setError(""); setNotice("");
    try {
      await api.post(`/user/service/sessions/${selected.id}/handoff${cancel ? "/cancel" : ""}`, {});
      setNotice(cancel ? "已取消转人工，继续由智能客服为您服务" : "已进入人工客服队列，请耐心等待");
      await loadSessions();
    } catch (err) {
      setError(errorText(err, cancel ? "取消转人工失败" : "转人工失败"));
    }
  }

  async function closeSession() {
    if (!selected) return;
    setError(""); setNotice("");
    try {
      await api.post(`/user/service/sessions/${selected.id}/close`, { reason: "用户主动结束" });
      setSessions((current) => current.map((item) => item.id === selected.id ? { ...item, status: "closed", stage: "closing" } : item));
      setNotice("会话已结束，欢迎为本次服务评分");
    } catch (err) {
      setError(errorText(err, "结束会话失败"));
    }
  }

  async function submitCsat(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setError("");
    try {
      await api.post(`/user/service/sessions/${selected.id}/csat`, { score, comment });
      setCsatSubmitted(true);
      setNotice("评价提交成功，感谢您的反馈");
    } catch (err) {
      setError(errorText(err, "评价提交失败"));
    }
  }

  return (
    <div>
      {!compact && (
        <div className="app-page-title"><div><h1>在线客服</h1><p>智能客服即时响应，复杂问题可随时转接人工。</p></div><Button onClick={() => void createSession()}>新建会话</Button></div>
      )}
      {compact && !embedded && (
        <div className="app-actions">
          <Button variant="secondary" onClick={() => void createSession()}>新建会话</Button>
        </div>
      )}
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      <div className={hideList ? "" : "chat-layout"}>
        {!hideList && (
          <Card title="我的会话">
            {loading ? <Spinner /> : <div className="conversation-list app-stack">
              {sessions.map((session) => (
                <button type="button" className={`conversation-item ${selectedId === session.id ? "active" : ""}`} key={session.id} onClick={() => selectSession(session.id)}>
                  <div className="conversation-item-top">
                    <strong>售后会话 {session.id.slice(-6)}</strong>
                    <StatusBadge value={session.status === "closed" ? "closed" : session.stage} />
                  </div>
                  {session.last_message ? <p>{session.last_message}</p> : null}
                  <div className="conversation-item-top">
                    <span className="app-small app-muted">{formatTime(session.last_message_at ?? session.last_active)}</span>
                    {(session.unread_count ?? 0) > 0 ? <Badge tone="orange">{session.unread_count}</Badge> : null}
                  </div>
                </button>
              ))}
              {!sessions.length && <Empty>暂无会话，点击“新建会话”开始</Empty>}
            </div>}
          </Card>
        )}
        <Card title={selected ? `客服会话 ${selected.id.slice(-6)}` : "售后客服"} actions={selected && <div className="app-actions">{selected.status !== "closed" && (selected.stage === "transferring" ? <Button variant="secondary" onClick={() => void handoff(true)}>取消转人工</Button> : <Button variant="secondary" onClick={() => void handoff()}>转人工</Button>)}{selected.status !== "closed" && <Button variant="danger" onClick={() => void closeSession()}>结束会话</Button>}</div>}>
          {!selected ? <Empty>{wsStatus === "offline" ? "实时连接已断开，正在重连…" : "请选择或新建一个客服会话"}</Empty> : <>
            {messageLoading && !messages.length ? <Spinner label="正在加载消息…" /> : <div className="message-list">
              {messages.length ? messages.map((message, index) => <MessageItem key={message.id ?? message.msg_id ?? index} message={message} />) : <Empty>请描述订单、物流或售后问题</Empty>}
              {Object.entries(streaming).map(([id, content]) => <MessageItem key={id} message={{ id, sender_role: "bot", content }} />)}
            </div>}
            {typing && <div className="typing"><span className="typing-dot" />智能客服正在输入…</div>}
            {selected.status !== "closed" ? <form className="message-composer" onSubmit={send}><Textarea value={draft} onChange={(event) => { const value = event.target.value; setDraft(value); draftRef.current?.update(value); }} placeholder="请输入您的问题，发送后智能客服将立即处理" maxLength={2000} /><div className="composer-foot"><ChatImageUploader file={imageFile} onFileChange={setImageFile} onSend={sendImage} sending={imageSending} />{(generating || typing) && <Button type="button" variant="danger" onClick={() => { if (selected) wsSend("message.abort", "service", {}, { session_id: selected.id }); setGenerating(false); setTyping(false); }}>停止生成</Button>}<Button type="submit" disabled={sending || generating || !draft.trim()}>{sending || generating ? "生成中…" : "发送"}</Button></div></form> : <div className="message-composer">
              <h3>服务满意度评价</h3>
              {csatSubmitted ? <SuccessMessage>本次会话已评价，感谢您的支持</SuccessMessage> : csat ? <form onSubmit={submitCsat}><p className="app-muted">{csat.title ?? "请为本次服务打分"}</p><div className="score-buttons">{[1, 2, 3, 4, 5].map((value) => <button type="button" className={score === value ? "selected" : ""} key={value} onClick={() => setScore(value)} aria-label={`${value} 分`}>{value}</button>)}</div><Textarea value={comment} onChange={(event) => setComment(event.target.value)} placeholder="补充您的意见（选填）" /><Button type="submit">提交评价</Button></form> : <Spinner label="正在获取评价邀请…" />}
            </div>}
          </>}
        </Card>
      </div>
    </div>
  );
}
