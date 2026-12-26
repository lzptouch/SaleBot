import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button, Card, Empty, Field, Input, Spinner, Textarea } from "@salebot/ui";
import { api } from "@salebot/api-client";
import type { Ticket } from "@salebot/types";
import { ErrorMessage, StatusBadge, SuccessMessage, errorText, formatTime, type AnyRecord } from "../../../shared/message";

export default function TicketsPage() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [detail, setDetail] = useState<{ ticket: Ticket; comments: AnyRecord[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [priority, setPriority] = useState("normal");
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const loadTickets = useCallback(async () => {
    try {
      setTickets(await api.get<Ticket[]>("/user/tickets"));
      setError("");
    } catch (err) {
      setError(errorText(err, "工单列表加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void loadTickets(); }, [loadTickets]);

  async function selectTicket(id: string) {
    setDetailLoading(true);
    setError(""); setNotice("");
    try {
      setDetail(await api.get(`/user/tickets/${id}`));
    } catch (err) {
      setError(errorText(err, "工单详情加载失败"));
    } finally {
      setDetailLoading(false);
    }
  }

  async function create(event: FormEvent) {
    event.preventDefault();
    if (!title.trim() || submitting) return;
    setSubmitting(true); setError(""); setNotice("");
    try {
      const ticket = await api.post<Ticket>("/user/tickets", { title, content, priority, domain: "service" });
      setTitle(""); setContent(""); setPriority("normal"); setShowCreate(false);
      await loadTickets();
      await selectTicket(ticket.id);
      setNotice("工单创建成功，我们会尽快处理");
    } catch (err) {
      setError(errorText(err, "工单创建失败"));
    } finally {
      setSubmitting(false);
    }
  }

  async function addComment(event: FormEvent) {
    event.preventDefault();
    if (!detail || !comment.trim() || submitting) return;
    setSubmitting(true); setError("");
    try {
      await api.post(`/user/tickets/${detail.ticket.id}/comments`, { content: comment });
      setComment("");
      await selectTicket(detail.ticket.id);
      setNotice("评论已提交");
    } catch (err) {
      setError(errorText(err, "评论提交失败"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <div className="app-page-title"><div><h1>我的工单</h1><p>跟踪问题处理进度，并通过评论补充信息。</p></div><Button onClick={() => setShowCreate((value) => !value)}>{showCreate ? "收起表单" : "新建工单"}</Button></div>
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      {showCreate && <Card title="新建工单"><form onSubmit={create}><Field label="问题标题"><Input required value={title} onChange={(event) => setTitle(event.target.value)} placeholder="简要描述需要协助的问题" /></Field><Field label="优先级"><select className="sb-input" value={priority} onChange={(event) => setPriority(event.target.value)}><option value="low">低</option><option value="normal">普通</option><option value="high">高</option><option value="urgent">紧急</option></select></Field><Field label="详细说明"><Textarea value={content} onChange={(event) => setContent(event.target.value)} placeholder="请提供订单号、问题现象及期望处理方式" /></Field><Button type="submit" disabled={submitting || !title.trim()}>{submitting ? "提交中…" : "提交工单"}</Button></form></Card>}
      <div className="chat-layout">
        <Card title={`工单列表（${tickets.length}）`}>
          {loading ? <Spinner /> : <div>{tickets.map((ticket) => <button type="button" className={`conversation-item ${detail?.ticket.id === ticket.id ? "active" : ""}`} key={ticket.id} onClick={() => void selectTicket(ticket.id)}><div className="conversation-item-top"><strong>{ticket.title}</strong><StatusBadge value={ticket.status} /></div><p>{ticket.id} · {formatTime(ticket.created_at)}</p></button>)}{!tickets.length && <Empty>暂无工单，点击“新建工单”提交问题</Empty>}</div>}
        </Card>
        <Card title={detail ? "工单详情" : "选择工单"}>
          {detailLoading ? <Spinner /> : detail ? <div>
            <div className="app-actions"><StatusBadge value={detail.ticket.status} /><StatusBadge value={detail.ticket.priority} /><span className="app-small app-muted">{detail.ticket.id}</span></div>
            <h2>{detail.ticket.title}</h2><div className="ticket-content">{detail.ticket.content || "未填写详细说明"}</div>
            {detail.ticket.resolution && <p><strong>处理结论：</strong>{detail.ticket.resolution}</p>}
            <h3>沟通记录</h3>
            {detail.comments.length ? detail.comments.map((item) => <div className="comment" key={item.id}><div className="comment-head"><span>{item.author_role === "user" ? "我" : item.author_role === "agent" ? "客服" : "工作人员"}</span><time>{formatTime(item.created_at)}</time></div>{item.content}</div>) : <Empty>暂无沟通记录</Empty>}
            <form className="app-stack" onSubmit={addComment}><Field label="补充评论"><Textarea value={comment} onChange={(event) => setComment(event.target.value)} placeholder="补充问题信息或回复工作人员" /></Field><Button type="submit" disabled={submitting || !comment.trim()}>提交评论</Button></form>
          </div> : <Empty>从左侧选择工单查看详情</Empty>}
        </Card>
      </div>
    </div>
  );
}
