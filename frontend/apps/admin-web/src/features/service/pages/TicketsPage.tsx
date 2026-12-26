import { useEffect, useState } from "react";
import { api } from "@salebot/api-client";
import { Button, Card, Field, Input, Textarea } from "@salebot/ui";
import { ActionForm, asItems, Data, DetailGrid, Feedback, Json, LoadingError, Page, RecordTable, Status, time, useAction, useResource } from "@salebot/ui";

function TicketDetail({ id, onChanged }: { id: string; onChanged: () => Promise<void> }) {
  const resource = useResource<Data>(`/admin/tickets/${encodeURIComponent(id)}`);
  const action = useAction();
  const ticket = (resource.data?.ticket || resource.data || {}) as Data;
  const [status, setStatus] = useState("open");
  const [priority, setPriority] = useState("normal");
  const [resolution, setResolution] = useState("");
  const [assignee, setAssignee] = useState("");
  const [comment, setComment] = useState("");
  const [visibility, setVisibility] = useState("internal");
  useEffect(() => { if (ticket.id) { setStatus(ticket.status || "open"); setPriority(ticket.priority || "normal"); setResolution(ticket.resolution || ""); setAssignee(ticket.assignee_id || ""); } }, [ticket.id]);
  async function save() { const result = await action.run(() => api.patch(`/admin/tickets/${encodeURIComponent(id)}`, { status, priority, resolution }), "工单已更新"); if (result) { await resource.reload(); await onChanged(); } }
  async function assign() { const result = await action.run(() => api.post(`/admin/tickets/${encodeURIComponent(id)}/assign`, { assignee_id: assignee }), "工单已分派"); if (result) { await resource.reload(); await onChanged(); } }
  async function addComment() { const result = await action.run(() => api.post(`/admin/tickets/${encodeURIComponent(id)}/comments`, { content: comment, visibility }), "评论已添加"); if (result) { setComment(""); await resource.reload(); } }
  return <Card title={`工单详情 · ${id}`}><LoadingError loading={resource.loading} error={resource.error} /><Feedback error={action.error} message={action.message} />{resource.data && !resource.error && <>
    <DetailGrid data={ticket} keys={[["title", "标题"], ["account_id", "客户账号"], ["status", "状态"], ["priority", "优先级"], ["created_at", "创建时间"], ["sla_due_at", "SLA 截止"]]} /><p>{ticket.content}</p>
    <div className="three-columns"><Field label="状态"><select className="sb-input" value={status} onChange={(e) => setStatus(e.target.value)}>{["open", "assigned", "in_progress", "pending", "resolved", "closed", "cancelled"].map((value) => <option key={value}>{value}</option>)}</select></Field><Field label="优先级"><select className="sb-input" value={priority} onChange={(e) => setPriority(e.target.value)}>{["low", "normal", "high", "urgent", "critical"].map((value) => <option key={value}>{value}</option>)}</select></Field><Field label="处理结果"><Input value={resolution} onChange={(e) => setResolution(e.target.value)} /></Field></div><Button disabled={action.busy} onClick={() => void save()}>保存工单</Button>
    <hr /><Field label="分派给账号 ID"><Input value={assignee} onChange={(e) => setAssignee(e.target.value)} /></Field><Button variant="secondary" disabled={action.busy || !assignee.trim()} onClick={() => void assign()}>分派工单</Button>
    <hr /><h3>工单评论</h3>{asItems(resource.data.comments).map((item) => <div className="message" key={item.id}><p>{item.content}</p><small>{item.visibility} · {time(item.created_at)}</small></div>)}<Field label="新增评论"><Textarea value={comment} onChange={(e) => setComment(e.target.value)} /></Field><Field label="可见范围"><select className="sb-input" value={visibility} onChange={(e) => setVisibility(e.target.value)}><option value="internal">内部</option><option value="public">客户可见</option></select></Field><Button disabled={action.busy || !comment.trim()} onClick={() => void addComment()}>添加评论</Button>
  </>}</Card>;
}
export default function TicketsPage() {
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState("");
  const resource = useResource<Data[]>(`/admin/tickets${status ? `?status=${status}` : ""}`);
  const sla = useResource<Data[]>("/admin/tickets/sla-breaches");
  return <Page title="工单管理" description="创建、分派和跟进工单，维护状态、优先级与评论" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}>
    <ActionForm title="创建工单" fields={[{ name: "title", label: "标题", required: true }, { name: "content", label: "问题描述", type: "textarea", required: true }, { name: "priority", label: "优先级", type: "select", initial: "normal", options: ["low", "normal", "high", "urgent", "critical"].map((value) => ({ value, label: value })) }, { name: "type", label: "类型", type: "select", initial: "inquiry", options: ["inquiry", "complaint", "refund", "technical"].map((value) => ({ value, label: value })) }]} onSubmit={(values) => api.post("/admin/tickets", values)} onSuccess={() => resource.reload()} />
    <Card title={`SLA 违约（${asItems(sla.data).length}）`} actions={<Button variant="secondary" onClick={() => void sla.reload()}>刷新</Button>}><LoadingError loading={sla.loading} error={sla.error} />{!sla.loading && !sla.error && <RecordTable items={asItems(sla.data)} columns={[{ key: "title", label: "标题" }, { key: "account_id", label: "客户" }, { key: "priority", label: "优先级", render: (row) => <Status value={row.priority} /> }, { key: "sla_due_at", label: "SLA 截止", render: (row) => time(row.sla_due_at) }, { key: "overdue_seconds", label: "已超时(秒)" }, { key: "status", label: "状态", render: (row) => <Status value={row.status} /> }]} onOpen={(row) => setSelected(row.id)} />}</Card>
    <div className="filters"><Field label="状态筛选"><select className="sb-input" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">全部状态</option>{["open", "assigned", "in_progress", "pending", "resolved", "closed"].map((value) => <option key={value}>{value}</option>)}</select></Field></div>
    <Card title="工单列表"><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <RecordTable items={asItems(resource.data)} columns={[{ key: "title", label: "标题" }, { key: "account_id", label: "客户" }, { key: "priority", label: "优先级", render: (row) => <Status value={row.priority} /> }, { key: "status", label: "状态", render: (row) => <Status value={row.status} /> }, { key: "assignee_id", label: "处理人" }, { key: "created_at", label: "创建时间", render: (row) => time(row.created_at) }]} onOpen={(row) => setSelected(row.id)} />}</Card>
    {selected && <TicketDetail key={selected} id={selected} onChanged={resource.reload} />}
  </Page>;
}
