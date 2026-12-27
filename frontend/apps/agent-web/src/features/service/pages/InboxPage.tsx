import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Badge, Button, Card, Empty, Field, Input, Spinner, Textarea } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import { api } from "@salebot/api-client";
import type { HandoffTask, Message, Product, ServiceSession } from "@salebot/types";
import { ErrorMessage, MessageItem, StatusBadge, SuccessMessage, errorText, formatTime, type AnyRecord } from "../../../shared/message";

type AgentTask = HandoffTask & { session?: ServiceSession | null; messages?: Message[] };
type Tab = "waiting" | "active" | "history";

export default function InboxPage() {
  const { account } = useAuth();
  const [tasks, setTasks] = useState<AgentTask[]>([]);
  const [selected, setSelected] = useState<AgentTask | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [tab, setTab] = useState<Tab>("waiting");
  const [domain, setDomain] = useState("");
  const [loading, setLoading] = useState(true);
  const [taskLoading, setTaskLoading] = useState(false);
  const [messageLoading, setMessageLoading] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [quickReplies, setQuickReplies] = useState<string[]>([]);
  const [agents, setAgents] = useState<AnyRecord[]>([]);
  const [targetId, setTargetId] = useState("");
  const [resolution, setResolution] = useState("");
  const [customer, setCustomer] = useState<AnyRecord | null>(null);

  const loadInbox = useCallback(async () => {
    try {
      setTasks(await api.get<AgentTask[]>("/agent/inbox"));
      setError("");
    } catch (err) {
      setError(errorText(err, "工作台加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);


  const loadConversation = useCallback(async (task: AgentTask) => {
    if (task.status !== "accepted") {
      setMessages(task.messages ?? []);
      return;
    }
    setMessageLoading(true);
    try {
      const path = task.domain === "service" ? `/agent/sessions/${task.ref_id}/messages` : `/agent/sales/threads/${encodeURIComponent(task.ref_id)}/messages`;
      setMessages(await api.get<Message[]>(path));
    } catch (err) {
      setError(errorText(err, "会话消息加载失败"));
    } finally {
      setMessageLoading(false);
    }
  }, []);

  useEffect(() => {
    const onAgentEvent = () => {
      void loadInbox();
      if (selected?.status === "accepted") void loadConversation(selected);
    };
    const onWsStatus = (e: Event) => {
      if ((e as CustomEvent<string>).detail === "online") void loadInbox();
    };
    window.addEventListener("salebot:agent-event", onAgentEvent);
    window.addEventListener("salebot:ws-status", onWsStatus);
    return () => {
      window.removeEventListener("salebot:agent-event", onAgentEvent);
      window.removeEventListener("salebot:ws-status", onWsStatus);
    };
  }, [loadInbox, loadConversation, selected]);

  const selectTask = useCallback(async (id: string) => {
    setTaskLoading(true); setError(""); setNotice("");
    try {
      const task = await api.get<AgentTask>(`/agent/tasks/${id}`);
      setSelected(task);
      setResolution(task.resolution ?? "");
      await loadConversation(task);
    } catch (err) {
      setError(errorText(err, "任务详情加载失败"));
    } finally {
      setTaskLoading(false);
    }
  }, [loadConversation]);

  useEffect(() => {
    void loadInbox();
    void api.get<string[]>("/agent/quick-replies").then(setQuickReplies).catch(() => setQuickReplies([]));
    void api.get<AnyRecord[]>("/agent/online-agents").then(setAgents).catch(() => setAgents([]));
  }, [loadInbox]);

  useEffect(() => {
    if (!selected?.account_id) { setCustomer(null); return; }
    let active = true;
    setCustomer(null);
    void api.get<AnyRecord>(`/agent/customers/${selected.account_id}`).then((data) => { if (active) setCustomer(data); }).catch((err) => { if (active) setError(errorText(err, "客户资料加载失败")); });
    return () => { active = false; };
  }, [selected?.account_id]);

  const filteredTasks = tasks.filter((task) => {
    const inTab = tab === "waiting" ? ["pending", "queued", "assigned"].includes(task.status) : tab === "active" ? task.status === "accepted" : !["pending", "queued", "assigned", "accepted"].includes(task.status);
    return inTab && (!domain || task.domain === domain);
  });
  const canSend = selected?.status === "accepted" && selected.assignee_id === account?.id;
  const isServiceSession = selected?.domain === "service";
  const [suggestion, setSuggestion] = useState<AnyRecord | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  const [showCitations, setShowCitations] = useState(false);
  const [ticketDraft, setTicketDraft] = useState<AnyRecord | null>(null);
  const [ticketDraftEditing, setTicketDraftEditing] = useState<AnyRecord | null>(null);
  const [ticketMessage, setTicketMessage] = useState("");

  async function requestSuggestion() {
    if (!selected || !isServiceSession || !canSend || suggesting) return;
    setSuggesting(true);
    setSuggestion(null);
    setShowCitations(false);
    try {
      await api.post(`/agent/sessions/${selected.ref_id}/suggest`, {});
      // 轮询直至生成完成（generating → ok/error），最长约 30 秒
      for (let attempt = 0; attempt < 15; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        const state = await api.get<AnyRecord>(`/agent/sessions/${selected.ref_id}/suggest`);
        if (state?.status && state.status !== "generating") {
          setSuggestion(state);
          break;
        }
        if (attempt === 14) setSuggestion({ status: "error", message: "建议生成超时，请重试" });
      }
    } catch (err) {
      setSuggestion({ status: "error", message: errorText(err, "建议生成失败") });
    } finally {
      setSuggesting(false);
    }
  }

  async function makeTicketDraft() {
    if (!selected || !isServiceSession) return;
    setTicketMessage("");
    try {
      const draft = await api.post<AnyRecord>(`/agent/sessions/${selected.ref_id}/ticket-draft`, {});
      setTicketDraft(draft);
      setTicketDraftEditing({ title: draft.title, content: draft.content });
    } catch (err) {
      setTicketMessage(errorText(err, "工单草稿生成失败"));
    }
  }

  async function submitTicket() {
    if (!selected || !ticketDraftEditing) return;
    setTicketMessage("");
    try {
      const created = await api.post<AnyRecord>("/agent/tickets", {
        domain: "service",
        ref_id: selected.ref_id,
        title: ticketDraftEditing.title,
        content: ticketDraftEditing.content,
        priority: "normal",
      });
      setTicketMessage(`工单已创建：${created.title}`);
      setTicketDraft(null);
      setTicketDraftEditing(null);
    } catch (err) {
      setTicketMessage(errorText(err, "工单创建失败"));
    }
  }

  function insertSuggestion() {
    if (!suggestion?.text) return;
    setDraft((prev) => (prev.trim() ? `${prev.trim()}\n${suggestion.text}` : suggestion.text));
  }

  async function accept() {
    if (!selected) return;
    setError(""); setNotice("");
    try {
      await api.post(`/agent/tasks/${selected.id}/accept`, {});
      const task = await api.get<AgentTask>(`/agent/tasks/${selected.id}`);
      setSelected(task);
      setTab("active");
      await Promise.all([loadConversation(task), loadInbox()]);
      setNotice("接入成功，现在可以回复客户");
    } catch (err) {
      setError(errorText(err, "任务接入失败"));
    }
  }

  async function sendText(text: string) {
    const content = text.trim();
    if (!selected || !content || !canSend || sending) return;
    setSending(true); setError("");
    try {
      const path = selected.domain === "service" ? `/agent/sessions/${selected.ref_id}/messages` : `/agent/sales/threads/${encodeURIComponent(selected.ref_id)}/messages`;
      await api.post(path, { text: content });
      setDraft("");
      await loadConversation(selected);
    } catch (err) {
      setError(errorText(err, "回复发送失败"));
    } finally {
      setSending(false);
    }
  }

  function submitMessage(event: FormEvent) {
    event.preventDefault();
    void sendText(draft);
  }

  async function transfer() {
    if (!selected || !targetId) return;
    setError(""); setNotice("");
    try {
      await api.post(`/agent/tasks/${selected.id}/transfer`, { target_id: targetId });
      setNotice("任务已转接给其他客服");
      setSelected(null); setMessages([]); setTargetId("");
      await loadInbox();
    } catch (err) {
      setError(errorText(err, "任务转接失败"));
    }
  }

  async function resolve() {
    if (!selected || !resolution.trim()) { setError("请填写结束结论"); return; }
    setError(""); setNotice("");
    try {
      await api.post(`/agent/tasks/${selected.id}/resolve`, { resolution });
      setNotice("任务已结束");
      setTab("history");
      await Promise.all([selectTask(selected.id), loadInbox()]);
    } catch (err) {
      setError(errorText(err, "结束任务失败"));
    }
  }

  return (
    <div>
      <div className="app-page-title"><div><h1>会话工作台</h1><p>统一处理在线客服与销售顾问转接任务。</p></div><Button variant="secondary" onClick={() => void loadInbox()}>刷新任务</Button></div>
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      <div className="inbox-layout">
        <Card title="任务列表">
          <div className="app-tabs">{(["waiting", "active", "history"] as Tab[]).map((value) => <button type="button" key={value} className={tab === value ? "active" : ""} onClick={() => setTab(value)}>{value === "waiting" ? "待接入" : value === "active" ? "进行中" : "历史"}</button>)}</div>
          <div className="app-filter"><select className="sb-input" aria-label="业务类型" value={domain} onChange={(event) => setDomain(event.target.value)}><option value="">全部业务</option><option value="service">在线客服</option><option value="sales">销售顾问</option></select></div>
          <div className="task-list app-stack">
            {loading ? <Spinner /> : <>{filteredTasks.map((task) => <button type="button" key={task.id} className={`task-item ${selected?.id === task.id ? "active" : ""}`} onClick={() => void selectTask(task.id)}><div className="task-item-top"><Badge tone={task.domain === "sales" ? "default" : "green"}>{task.domain === "sales" ? "销售" : "客服"}</Badge><StatusBadge value={task.status} /></div><strong>{task.id}</strong><p>客户 {task.account_id}</p><p>{task.reason || "客户申请人工服务"} · {formatTime(task.created_at)}</p></button>)}{!filteredTasks.length && <Empty>当前分类暂无任务</Empty>}</>}
          </div>
        </Card>
        <Card title={selected ? `${selected.domain === "sales" ? "销售" : "客服"}会话 · ${selected.id.slice(-8)}` : "会话处理"} actions={selected && <div className="app-actions"><StatusBadge value={selected.status} />{["pending", "queued", "assigned"].includes(selected.status) && <Button onClick={() => void accept()}>接入任务</Button>}</div>}>
          {!selected ? <div className="empty-chat"><div><strong>选择一个任务开始处理</strong>接入后可查看完整消息并回复客户</div></div> : taskLoading ? <Spinner label="正在加载任务…" /> : <>
            <div className="app-small app-muted">业务编号：{selected.ref_id}　客户：{selected.account_id}</div>
            {(() => {
              const prechat = (selected.session as AnyRecord | null)?.meta?.prechat as AnyRecord | undefined;
              return prechat ? <div className="app-small" style={{ background: "#f0f9ff", border: "1px solid #bae6fd", borderRadius: 8, padding: "6px 10px", margin: "6px 0" }}>访客资料（pre-chat）：{prechat.name ?? "匿名"}{prechat.contact ? ` · ${prechat.contact}` : ""}{prechat.topic ? ` · 咨询主题：${prechat.topic}` : ""}</div> : null;
            })()}
            {messageLoading ? <Spinner label="正在加载消息…" /> : <div className="message-list">{messages.length ? messages.map((message, index) => <MessageItem key={message.id ?? message.msg_id ?? index} message={message} />) : <Empty>暂无会话消息</Empty>}</div>}
            {canSend ? <div className="message-composer">
              {isServiceSession && <div className="copilot-bar" style={{ border: "1px solid #e2e8f0", borderRadius: 8, padding: "8px 10px", marginBottom: 8, background: "#f8fafc" }}>
                {suggesting && <span className="app-small app-muted"><Spinner /> 正在生成建议…</span>}
                {!suggesting && suggestion?.status === "ok" && <>
                  <div className="app-small" style={{ marginBottom: 4 }}><strong>智能建议</strong>（可编辑后发送）</div>
                  <div style={{ lineHeight: 1.6 }}>{suggestion.text}</div>
                  {!!(suggestion.citations ?? []).length && <div style={{ marginTop: 4 }}>
                    <button type="button" className="app-link" onClick={() => setShowCitations((v) => !v)}>{showCitations ? "收起引用" : `引用来源（${suggestion.citations.length}）`}</button>
                    {showCitations && <ul className="app-small app-muted" style={{ margin: "4px 0 0", paddingLeft: 18 }}>{suggestion.citations.map((c: AnyRecord, i: number) => <li key={i}>{c.title ?? `资料 ${i + 1}`}</li>)}</ul>}
                  </div>}
                  <div className="app-actions" style={{ marginTop: 6 }}>
                    <Button variant="secondary" onClick={insertSuggestion}>插入输入框</Button>
                    <Button variant="secondary" onClick={() => void requestSuggestion()}>重新生成</Button>
                  </div>
                </>}
                {!suggesting && suggestion?.status === "error" && <>
                  <span className="app-small" style={{ color: "#b45309" }}>{suggestion.message ?? "建议暂不可用"}</span>
                  <Button variant="secondary" onClick={() => void requestSuggestion()}>重试</Button>
                </>}
                {!suggesting && !suggestion && <Button variant="secondary" onClick={() => void requestSuggestion()}>生成智能建议</Button>}
              </div>}
              {isServiceSession && <>
                {!ticketDraft && <div style={{ marginBottom: 8 }}><Button variant="secondary" onClick={() => void makeTicketDraft()}>生成工单草稿</Button>{ticketMessage ? <span className="app-small" style={{ marginLeft: 8, color: ticketMessage.startsWith("工单已创建") ? "#15803d" : "#b45309" }}>{ticketMessage}</span> : null}</div>}
                {ticketDraft && ticketDraftEditing && <div style={{ border: "1px solid #e2e8f0", borderRadius: 8, padding: "8px 10px", marginBottom: 8, background: "#fffbeb" }}>
                  <div className="app-small" style={{ marginBottom: 4 }}><strong>工单草稿</strong>（AI 摘要生成，可编辑后提交）</div>
                  <Input value={String(ticketDraftEditing.title ?? "")} onChange={(e) => setTicketDraftEditing({ ...ticketDraftEditing, title: e.target.value })} placeholder="工单标题" style={{ marginBottom: 6 }} aria-label="工单标题" />
                  <Textarea value={String(ticketDraftEditing.content ?? "")} onChange={(e) => setTicketDraftEditing({ ...ticketDraftEditing, content: e.target.value })} style={{ minHeight: 80 }} aria-label="工单内容" />
                  <div className="app-actions" style={{ marginTop: 6 }}>
                    <Button onClick={() => void submitTicket()}>创建工单</Button>
                    <Button variant="secondary" onClick={() => { setTicketDraft(null); setTicketDraftEditing(null); }}>取消</Button>
                  </div>
                </div>}
              </>}
              <div className="quick-replies">{quickReplies.map((reply) => <button type="button" key={reply} disabled={sending} onClick={() => void sendText(reply)}>{reply}</button>)}</div><form onSubmit={submitMessage}><Textarea value={draft} onChange={(event) => setDraft(event.target.value)} placeholder="输入回复内容，或点击上方快捷回复直接发送" maxLength={2000} /><div className="composer-foot"><span className="app-small app-muted">回复将实时发送给客户</span><Button type="submit" disabled={sending || !draft.trim()}>{sending ? "发送中…" : "发送回复"}</Button></div></form></div> : <div className="message-composer app-muted">{["pending", "queued", "assigned"].includes(selected.status) ? "请先接入任务，再回复客户。" : "该任务已结束，仅供查看。"}</div>}
            {canSend && <div className="app-grid-2">
              <div><Field label="转接给在线客服"><select className="sb-input" value={targetId} onChange={(event) => setTargetId(event.target.value)}><option value="">选择客服</option>{agents.filter((agent) => agent.presence === "online" && agent.id !== account?.id).map((agent) => <option key={agent.id} value={agent.id}>{agent.display_name}（当前 {agent.current_load} 个）</option>)}</select></Field><Button variant="secondary" disabled={!targetId} onClick={() => void transfer()}>确认转接</Button></div>
              <div><Field label="结束结论"><Input value={resolution} onChange={(event) => setResolution(event.target.value)} placeholder="例如：订单问题已解决" /></Field><Button variant="danger" disabled={!resolution.trim()} onClick={() => void resolve()}>结束任务</Button></div>
            </div>}
          </>}
        </Card>
        <div className="customer-panel app-stack">
          <Card title="客户资料">{!selected ? <Empty>选择任务后显示客户资料</Empty> : !customer ? <Spinner label="加载客户资料…" /> : <><div className="customer-section"><h3>{customer.account?.display_name ?? "客户"}</h3><div className="detail-line"><span>账号</span><span>{customer.account?.username}</span></div><div className="detail-line"><span>会员等级</span><span>VIP {customer.profile?.vip_level ?? 0}</span></div><div className="detail-line"><span>客户标签</span><span>{customer.profile?.tags?.join("、") || "无"}</span></div><div className="detail-line"><span>备注</span><span>{customer.profile?.remark || "无"}</span></div></div><div className="customer-section"><h3>最近订单（{customer.orders?.length ?? 0}）</h3>{customer.orders?.slice(0, 3).map((order: AnyRecord) => <div className="detail-line" key={order.id}><span>{order.id}</span><span>{order.status} · ¥{order.total_amount ?? order.amount ?? 0}</span></div>)}{!customer.orders?.length && <span className="app-muted">暂无订单</span>}</div><div className="customer-section"><h3>购物车（{customer.cart?.length ?? 0}）</h3>{customer.cart?.slice(0, 3).map((item: AnyRecord) => <div className="detail-line" key={item.id}><span>{item.product_id}</span><span>× {item.quantity}</span></div>)}{!customer.cart?.length && <span className="app-muted">购物车为空</span>}</div></>}</Card>
          {selected && <ProductSearch onInsert={(text) => setDraft((current) => `${current}${current ? "\n" : ""}${text}`)} />}
        </div>
      </div>
    </div>
  );
}

function ProductSearch({ onInsert }: { onInsert: (text: string) => void }) {
  const [query, setQuery] = useState("");
  const [products, setProducts] = useState<Product[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function search(event?: FormEvent) {
    event?.preventDefault();
    setLoading(true); setError("");
    try {
      setProducts(await api.get<Product[]>(`/agent/products/search?q=${encodeURIComponent(query)}`));
    } catch (err) {
      setError(errorText(err, "商品搜索失败"));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void search(); }, []);

  return <Card title="商品搜索"><form className="app-actions" onSubmit={search}><Input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="商品名 / SKU / 分类" /><Button type="submit" variant="secondary" disabled={loading}>搜索</Button></form><ErrorMessage>{error}</ErrorMessage>{loading ? <Spinner /> : <div>{products.slice(0, 6).map((product) => <div className="product-item" key={product.id}><strong>{product.title}</strong><p>{product.sku} · ¥{product.price} · 库存 {product.stock}</p><button type="button" className="sb-link" onClick={() => onInsert(`为您推荐 ${product.title}（${product.sku}），价格 ¥${product.price}，当前库存 ${product.stock}。`)}>插入回复</button></div>)}{!products.length && <Empty>未找到相关商品</Empty>}</div>}</Card>;
}
