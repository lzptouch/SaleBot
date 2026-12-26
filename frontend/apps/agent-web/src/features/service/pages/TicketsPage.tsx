import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button, Card, Empty, Field, Spinner, Textarea } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import { api } from "@salebot/api-client";
import type { Ticket } from "@salebot/types";
import { ErrorMessage, StatusBadge, SuccessMessage, errorText, formatTime, type AnyRecord } from "../../../shared/message";

const transitions: Record<string, string[]> = {
  open: ["assigned", "in_progress", "cancelled"], assigned: ["in_progress", "cancelled"],
  in_progress: ["resolved", "cancelled"], resolved: ["closed", "reopened"],
  closed: ["reopened"], reopened: ["in_progress", "cancelled"], cancelled: [],
};

export default function TicketsPage() {
  const { account } = useAuth();
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [selected, setSelected] = useState<Ticket | null>(null);
  const [comments, setComments] = useState<AnyRecord[]>([]);
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("normal");
  const [resolution, setResolution] = useState("");
  const [comment, setComment] = useState("");
  const [visibility, setVisibility] = useState("internal");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTickets(await api.get<Ticket[]>("/agent/tickets"));
      setError("");
    } catch (err) {
      setError(errorText(err, "工单列表加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  function choose(ticket: Ticket) {
    setSelected(ticket); setStatus(ticket.status); setPriority(ticket.priority);
    setResolution(ticket.resolution ?? ""); setComments([]); setError(""); setNotice("");
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setSaving(true); setError(""); setNotice("");
    try {
      const payload: AnyRecord = { priority, resolution };
      if (status !== selected.status) payload.status = status;
      const updated = await api.patch<Ticket>(`/agent/tickets/${selected.id}`, payload);
      setSelected(updated); setStatus(updated.status); setTickets((current) => current.map((item) => item.id === updated.id ? updated : item));
      setNotice("工单已更新");
    } catch (err) {
      setError(errorText(err, "工单更新失败"));
    } finally {
      setSaving(false);
    }
  }

  async function claim() {
    if (!selected) return;
    setSaving(true); setError("");
    try {
      const updated = await api.patch<Ticket>(`/agent/tickets/${selected.id}`, { assignee_id: account?.id });
      choose(updated); setTickets((current) => current.map((item) => item.id === updated.id ? updated : item));
      setNotice("工单已认领");
    } catch (err) {
      setError(errorText(err, "工单认领失败"));
    } finally {
      setSaving(false);
    }
  }

  async function addComment(event: FormEvent) {
    event.preventDefault();
    if (!selected || !comment.trim()) return;
    setSaving(true); setError("");
    try {
      const created = await api.post<AnyRecord>(`/agent/tickets/${selected.id}/comments`, { content: comment, visibility });
      setComments((current) => [...current, created]); setComment("");
      setNotice("评论已提交");
    } catch (err) {
      setError(errorText(err, "评论提交失败"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div>
      <div className="app-page-title"><div><h1>工单处理</h1><p>更新处理状态与优先级，记录内部备注或回复客户。</p></div><Button variant="secondary" onClick={() => void load()}>刷新</Button></div>
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      <div className="ticket-layout">
        <Card title={`我的工单（${tickets.length}）`}>{loading ? <Spinner /> : <div>{tickets.map((ticket) => <button type="button" key={ticket.id} className={`ticket-select ${selected?.id === ticket.id ? "active" : ""}`} onClick={() => choose(ticket)}><div className="ticket-select-head"><strong>{ticket.title}</strong><StatusBadge value={ticket.status} /></div><p>{ticket.id} · {formatTime(ticket.created_at)}</p></button>)}{!tickets.length && <Empty>暂无分配给您或由您创建的工单</Empty>}</div>}</Card>
        <Card title={selected ? "处理工单" : "选择工单"} actions={selected && selected.assignee_id !== account?.id ? <Button variant="secondary" disabled={saving} onClick={() => void claim()}>认领工单</Button> : undefined}>
          {!selected ? <Empty>从左侧选择需要处理的工单</Empty> : <>
            <div className="app-actions"><StatusBadge value={selected.status} /><StatusBadge value={selected.priority} /><span className="app-small app-muted">客户 {selected.account_id}</span></div>
            <h2>{selected.title}</h2><div className="ticket-content">{selected.content || "未填写详细说明"}</div>
            <form onSubmit={save}><div className="form-row"><Field label="处理状态"><select className="sb-input" value={status} onChange={(event) => setStatus(event.target.value)}><option value={selected.status}>{selected.status}（当前）</option>{(transitions[selected.status] ?? []).map((value) => <option key={value} value={value}>{value}</option>)}</select></Field><Field label="优先级"><select className="sb-input" value={priority} onChange={(event) => setPriority(event.target.value)}><option value="low">低</option><option value="normal">普通</option><option value="high">高</option><option value="urgent">紧急</option><option value="critical">特急</option></select></Field></div><Field label="处理结论"><Textarea value={resolution} onChange={(event) => setResolution(event.target.value)} placeholder="解决或关闭工单时请填写处理结论" /></Field><Button type="submit" disabled={saving}>{saving ? "保存中…" : "保存更新"}</Button></form>
            <h3>本次新增评论</h3>{comments.length ? comments.map((item, index) => <div className="comment" key={item.id ?? index}><div className="comment-head"><span>{item.visibility === "public" ? "客户可见" : "内部备注"}</span><time>{formatTime(item.created_at)}</time></div>{item.content}</div>) : <Empty>暂无本次新增评论</Empty>}
            <form onSubmit={addComment}><Field label="添加评论"><Textarea value={comment} onChange={(event) => setComment(event.target.value)} placeholder="记录处理过程，或向客户说明进度" /></Field><div className="app-actions"><select className="sb-input" style={{ width: 150 }} value={visibility} onChange={(event) => setVisibility(event.target.value)}><option value="internal">内部备注</option><option value="public">客户可见</option></select><Button type="submit" disabled={saving || !comment.trim()}>提交评论</Button></div></form>
          </>}
        </Card>
      </div>
    </div>
  );
}
