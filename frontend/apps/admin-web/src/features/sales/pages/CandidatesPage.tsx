import { useEffect, useState } from "react";
import { api } from "@salebot/api-client";
import type { Message } from "@salebot/types";
import { Button, Card, Field, Textarea } from "@salebot/ui";
import { asItems, Data, DetailGrid, Feedback, Json, LoadingError, Messages, Page, RecordTable, Status, time, useAction, useResource } from "@salebot/ui";

function CandidateDetail({ id, onChanged }: { id: string; onChanged: () => Promise<void> }) {
  const resource = useResource<Data>(`/admin/candidates/${encodeURIComponent(id)}`);
  const action = useAction();
  const candidate = (resource.data?.candidate || {}) as Data;
  const [edited, setEdited] = useState("");
  const [reason, setReason] = useState("");
  const [recallReason, setRecallReason] = useState("");
  useEffect(() => { setEdited(candidate.edited_content || candidate.content || ""); }, [candidate.candidate_id]);
  async function operate(path: string, body: Data, success: string) {
    const result = await action.run(() => api.post(`/admin/candidates/${encodeURIComponent(id)}/${path}`, body), success);
    if (result) { await resource.reload(); await onChanged(); setReason(""); }
  }
  return <Card title={`候选详情 · ${id}`}><LoadingError loading={resource.loading} error={resource.error} /><Feedback error={action.error} message={action.message} />{resource.data && !resource.error && <>
    <p className="candidate-content">{candidate.final_content || candidate.content}</p><DetailGrid data={candidate} keys={[["risk_level", "风险"], ["approval_mode", "审批方式"], ["status", "状态"], ["thread_id", "线程"], ["created_at", "创建时间"], ["reject_reason", "驳回原因"]]} />
    <div className="two-columns"><div><h3>合规信息</h3><Json value={candidate.compliance} /></div><div><h3>人设信息</h3><Json value={candidate.persona || candidate.persona_id} /></div></div>
    <h3>线程消息</h3><Messages items={asItems<Message>(resource.data.messages)} /><hr />
    {candidate.approval_mode !== "auto" && ["pending", "claimed", "approved"].includes(candidate.status) && <><Field label="编辑正文后通过"><Textarea value={edited} onChange={(e) => setEdited(e.target.value)} /></Field><Button disabled={action.busy || !edited.trim()} onClick={() => void operate("approve", { edited_content: edited }, "候选已通过")}>通过候选</Button><Field label="驳回原因"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Button variant="danger" disabled={action.busy || !reason.trim()} onClick={() => void operate("reject", { reason }, "候选已驳回")}>驳回候选</Button><hr /></>}
    {candidate.status === "approved" && <><p className="muted">候选已批准但尚未投递，可立即重试。</p><Button variant="secondary" disabled={action.busy} onClick={() => void operate("redeliver", {}, "已触发补投")}>重新投递</Button></>}
    {candidate.status === "delivered" && <><Field label="撤回原因"><Textarea value={recallReason} onChange={(e) => setRecallReason(e.target.value)} placeholder="说明撤回已投递内容的原因" /></Field><Button variant="danger" disabled={action.busy || !recallReason.trim()} onClick={() => void operate("recall", { reason: recallReason }, "候选消息已撤回")}>撤回已投递消息</Button></>}
    {!["pending", "claimed", "approved", "delivered"].includes(candidate.status) && <p className="muted">当前状态无可用管理操作。</p>}
  </>}</Card>;
}
export default function CandidatesPage() {
  const [status, setStatus] = useState("");
  const [mode, setMode] = useState("");
  const [selected, setSelected] = useState("");
  const query = new URLSearchParams({ ...(status ? { status } : {}), ...(mode ? { approval_mode: mode } : {}) }).toString();
  const resource = useResource<Data[]>(`/admin/candidates${query ? `?${query}` : ""}`);
  return <Page title="候选管理" description="查看候选合规与线程上下文，执行通过、驳回和撤回" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}>
    <div className="filters"><Field label="状态"><select className="sb-input" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">全部状态</option>{["pending", "claimed", "delivered", "rejected"].map((value) => <option key={value}>{value}</option>)}</select></Field><Field label="审批方式"><select className="sb-input" value={mode} onChange={(e) => setMode(e.target.value)}><option value="">全部方式</option><option value="human">人工</option><option value="auto">自动</option></select></Field></div>
    <Card title="候选列表"><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <RecordTable items={asItems(resource.data)} columns={[{ key: "candidate_id", label: "编号" }, { key: "content", label: "正文" }, { key: "risk_level", label: "风险", render: (row) => <Status value={row.risk_level} /> }, { key: "approval_mode", label: "审批方式" }, { key: "status", label: "状态", render: (row) => <Status value={row.status} /> }, { key: "created_at", label: "创建时间", render: (row) => time(row.created_at) }]} onOpen={(row) => setSelected(row.candidate_id)} />}</Card>
    {selected && <CandidateDetail key={selected} id={selected} onChanged={resource.reload} />}
  </Page>;
}
