import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Badge, Button, Card, ChatImageUploader, Empty, Field, Input, Spinner, Textarea } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import { api } from "@salebot/api-client";
import type { Message } from "@salebot/types";
import { ErrorMessage, MessageItem, SuccessMessage, errorText, formatTime, type AnyRecord, type MessageCard } from "../message";
import { createDraftBinding } from "../draft";
import { accountDraftKey } from "../localData";
import { useUserRealtime } from "../realtime/UserRealtimeProvider";
import { mallApi } from "../../features/mall/api";

export default function SalesConversation({
  compact = false,
  embedded = false,
  onUnreadChange,
}: {
  compact?: boolean;
  embedded?: boolean;
  onUnreadChange?: () => void;
}) {
  const { account } = useAuth();
  const { subscribe } = useUserRealtime();
  const threadId = `customer:${account?.id ?? ""}`;
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const draftRef = useRef<ReturnType<typeof createDraftBinding> | null>(null);
  if (!draftRef.current) draftRef.current = createDraftBinding(setDraft);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [pendingReview, setPendingReview] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [feedbackKey, setFeedbackKey] = useState("");
  const [phaseInfo, setPhaseInfo] = useState<AnyRecord | null>(null);
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [imageSending, setImageSending] = useState(false);
  const [buyTarget, setBuyTarget] = useState<MessageCard | null>(null);
  const [buyQuantity, setBuyQuantity] = useState(1);
  const [buyAddresses, setBuyAddresses] = useState<AnyRecord[]>([]);
  const [buyAddressId, setBuyAddressId] = useState("");
  const [buying, setBuying] = useState(false);

  async function openBuy(card: MessageCard) {
    setBuyTarget(card);
    setBuyQuantity(1);
    setBuyAddressId("");
    setBuyAddresses([]);
    if (card.delivery_type === "physical") {
      try {
        const res = await mallApi.addresses();
        const rows = res.items ?? [];
        setBuyAddresses(rows);
        setBuyAddressId((rows.find((a) => a.is_default) ?? rows[0])?.id ?? "");
      } catch { /* 地址加载失败时保持空，提交后由后端校验 */ }
    }
  }

  async function confirmBuy() {
    if (!buyTarget || buying) return;
    if (buyTarget.delivery_type === "physical" && !buyAddressId) {
      setError("实物商品需要选择收货地址");
      return;
    }
    setBuying(true);
    setError("");
    try {
      const result = await api.post<AnyRecord>(
        `/user/sales/threads/${encodeURIComponent(threadId)}/quick-order`,
        {
          product_id: buyTarget.id,
          quantity: buyQuantity,
          address_id: buyAddressId || undefined,
          request_id: `qko_${crypto.randomUUID()}`,
        },
      );
      setNotice(result.idempotent ? "该订单已创建过，已为你打开原订单" : `订单 ${result.order?.order_no ?? ""} 已创建，请完成支付`);
      setBuyTarget(null);
      await loadMessages();
    } catch (err) {
      setError(errorText(err, "下单失败"));
    } finally {
      setBuying(false);
    }
  }

  async function sendImage() {
    if (!imageFile || imageSending) return;
    setImageSending(true); setError("");
    try {
      await api.upload(`/user/sales/threads/${encodeURIComponent(threadId)}/images`, imageFile, { text: draft, request_message_id: `img_${crypto.randomUUID()}` });
      setImageFile(null); setDraft(""); draftRef.current?.clear();
      await loadMessages();
    } catch (err) { setError(errorText(err, "图片发送失败")); }
    finally { setImageSending(false); }
  }

  const loadMessages = useCallback(async () => {
    if (!account?.id) return;
    try {
      setMessages(await api.get<Message[]>(`/user/sales/threads/${encodeURIComponent(threadId)}/messages`));
      setPhaseInfo(await api.get<AnyRecord>(`/user/sales/threads/${encodeURIComponent(threadId)}/state`));
      setError("");
      await api.post(`/user/sales/threads/${encodeURIComponent(threadId)}/read`, {}).catch(() => {});
      onUnreadChange?.();
    } catch (err) {
      setError(errorText(err, "销售会话加载失败"));
    } finally {
      setLoading(false);
    }
  }, [account?.id, threadId, onUnreadChange]);

  useEffect(() => { void loadMessages(); }, [loadMessages]);

  useEffect(() => {
    if (!account?.id) return;
    const binding = draftRef.current!;
    binding.switchKey(accountDraftKey(account.id, "sales", threadId));
    return () => binding.dispose();
  }, [account?.id, threadId]);

  useEffect(() => {
    if (!account?.id) return;
    return subscribe((event) => {
      if (event.type === "message.final" && event.domain === "sales") {
        setPendingReview(false);
        void loadMessages();
      } else if (event.type === "message.recalled" || event.type === "phase.changed") {
        void loadMessages();
      } else if (event.type === "candidate.pending") {
        setPendingReview(true);
      } else if (event.type === "agent.assigned") {
        setNotice("人工销售顾问已接入会话");
      }
    });
  }, [account?.id, loadMessages, subscribe]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || sending) return;
    setSending(true);
    setError("");
    setNotice("");
    setDraft("");
    draftRef.current?.clear();
    const requestMessageId = `req_${crypto.randomUUID()}`;
    try {
      const result = await api.post<AnyRecord>(`/user/sales/threads/${encodeURIComponent(threadId)}/messages`, { text, request_message_id: requestMessageId });
      setPendingReview(result.candidate?.status === "pending" || result.candidate?.status === "claimed" || result.status === "pending_review");
      await loadMessages();
    } catch (err) {
      setDraft(text);
      setError(errorText(err, "消息发送失败"));
    } finally {
      setSending(false);
    }
  }

  async function handoff() {
    setError("");
    setNotice("");
    try {
      await api.post(`/user/sales/threads/${encodeURIComponent(threadId)}/handoff`, {});
      setNotice("已提交转人工申请，请等待销售顾问接入");
    } catch (err) {
      setError(errorText(err, "转人工失败"));
    }
  }

  async function feedback(message: Message, rating: "up" | "down") {
    const key = `${message.msg_id ?? message.id}:${rating}`;
    setFeedbackKey(key);
    setError("");
    try {
      await api.post("/user/feedback", { message_id: message.msg_id ?? message.id, thread_id: threadId, rating });
      setNotice(rating === "up" ? "感谢您的肯定" : "已收到反馈，我们会持续改进");
    } catch (err) {
      setError(errorText(err, "反馈提交失败"));
    } finally {
      setFeedbackKey("");
    }
  }

  return (
    <div>
      {!compact && (
        <div className="app-page-title">
          <div><h1>销售顾问</h1><p>告诉我您的需求、预算或使用场景，我会为您推荐合适的商品。</p></div>
          {phaseInfo && <Badge tone="green">{String(phaseInfo.phase_label ?? phaseInfo.phase ?? "ACQUISITION")}</Badge>}
          <Button variant="secondary" onClick={() => void handoff()}>转人工</Button>
        </div>
      )}
      {compact && (
        <div className="app-actions">
          {phaseInfo && <Badge tone="green">{String(phaseInfo.phase_label ?? phaseInfo.phase ?? "ACQUISITION")}</Badge>}
          <Button variant="secondary" onClick={() => void handoff()}>转人工</Button>
        </div>
      )}
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      <Card title={embedded ? undefined : compact ? "专属销售会话" : undefined} actions={!embedded && compact ? <span className="app-small app-muted">会话编号 {threadId}</span> : undefined}>
        {loading ? <Spinner label="正在加载会话…" /> : <div className="message-list">
          {messages.length ? messages.map((message, index) => {
            const canFeedback = message.type === "ai_sent" || message.type === "human_sent";
            return <MessageItem key={message.msg_id ?? message.id ?? index} message={message} onQuickBuy={openBuy} extra={canFeedback && !message.recalled ? <div className="feedback-actions"><button type="button" disabled={!!feedbackKey} onClick={() => void feedback(message, "up")}>有帮助</button><button type="button" disabled={!!feedbackKey} onClick={() => void feedback(message, "down")}>需改进</button></div> : undefined} />;
          }) : <Empty>还没有咨询记录，请发送您的第一个问题</Empty>}
        </div>}
        {pendingReview && <div className="typing"><span className="typing-dot" />正在准备回复，审核通过后将自动发送</div>}
        <form className="message-composer" onSubmit={send}>
          <Textarea value={draft} onChange={(event) => { const value = event.target.value; setDraft(value); draftRef.current?.update(value); }} placeholder="例如：我想找一款适合通勤的耳机，预算 1000 元以内" maxLength={2000} />
          <div className="composer-foot"><ChatImageUploader file={imageFile} onFileChange={setImageFile} onSend={sendImage} sending={imageSending} hint="Enter 换行 · 支持图片 OCR 与视觉理解" /><Button type="submit" disabled={sending || !draft.trim()}>{sending ? "发送中…" : "发送"}</Button></div>
        </form>
      </Card>
      <SalesActionsPanel />
      {buyTarget ? (
        <div className="modal-backdrop" onClick={() => !buying && setBuyTarget(null)}>
          <div className="modal-card" onClick={(event) => event.stopPropagation()}>
            <h3>确认订单</h3>
            <p><strong>{buyTarget.title}</strong></p>
            <p className="app-muted">单价 ¥{typeof buyTarget.price === "number" ? buyTarget.price.toFixed(2) : buyTarget.price} · 库存 {buyTarget.stock ?? "-"}</p>
            <Field label="数量">
              <Input type="number" min={1} max={99} value={buyQuantity} onChange={(e) => setBuyQuantity(Math.max(1, Math.min(99, Number(e.target.value) || 1)))} />
            </Field>
            {buyTarget.delivery_type === "physical" ? (
              <Field label="收货地址">
                {buyAddresses.length ? (
                  <select className="sb-input" value={buyAddressId} onChange={(e) => setBuyAddressId(e.target.value)}>
                    {buyAddresses.map((addr) => (
                      <option key={addr.id} value={addr.id}>{addr.receiver_name} · {addr.receiver_phone} · {addr.region}{addr.detail}</option>
                    ))}
                  </select>
                ) : (
                  <p className="app-muted">还没有收货地址，请先到商城「结算页」添加地址后再购买。</p>
                )}
              </Field>
            ) : null}
            <div className="app-actions">
              <Button type="button" variant="secondary" onClick={() => setBuyTarget(null)}>取消</Button>
              <Button type="button" disabled={buying || buyTarget.delivery_type === "physical" && !buyAddressId} onClick={() => void confirmBuy()}>{buying ? "下单中…" : "确认下单"}</Button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function SalesActionsPanel() {
  const [data, setData] = useState<AnyRecord>({ quotes: [], followups: [], appointments: [] });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setData(await api.get<AnyRecord>("/user/sales/actions")); } catch (err) { setError(errorText(err, "方案与预约加载失败")); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function accept(id: string) {
    try { await api.post(`/user/sales/quotes/${encodeURIComponent(id)}/accept`, {}); setNotice("报价已确认，销售顾问将尽快与您联系"); await load(); }
    catch (err) { setError(errorText(err, "确认报价失败")); }
  }
  if (!data.quotes?.length && !data.appointments?.length && !data.followups?.length) return null;
  return (
    <Card title="方案与预约">
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      <div className="app-grid-3">
        <div><h3>方案报价</h3>{data.quotes.map((q: AnyRecord) => <div className="app-list-item" key={q.id}><div><strong>{q.title}</strong><p>¥{q.total_amount} · {q.quote_no}</p></div>{q.status === "sent" ? <Button onClick={() => void accept(q.id)}>确认报价</Button> : <Badge tone="green">已确认</Badge>}</div>)}</div>
        <div><h3>预约演示</h3>{data.appointments.map((a: AnyRecord) => <div className="app-list-item" key={a.id}><div><strong>{a.title}</strong><p>{formatTime(a.start_at)} · {a.duration_minutes} 分钟</p></div><Badge>{a.status}</Badge></div>)}</div>
        <div><h3>跟进安排</h3>{data.followups.map((f: AnyRecord) => <div className="app-list-item" key={f.id}><div><strong>{f.title}</strong><p>{f.due_at ? formatTime(f.due_at) : "待安排"}</p></div><Badge>{f.status}</Badge></div>)}</div>
      </div>
    </Card>
  );
}
