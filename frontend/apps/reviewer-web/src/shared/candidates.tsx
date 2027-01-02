import { Link } from "react-router-dom";
import { Badge, Button, Card, DataTable, DetailGrid, Json, Status, text, time, type Data } from "@salebot/ui";
import type { Candidate } from "@salebot/types";

export function CandidateTable({ items, base = "/queue", admin = false, onOpen }: { items: Candidate[]; base?: string; admin?: boolean; onOpen?: (id: string) => void }) {
  return <div className="candidate-table">
    <DataTable headers={["候选编号", "候选内容", "风险", "审批方式", "状态", "创建时间", "操作"]} rows={items.map((item) => [
      <code>{item.candidate_id}</code>,
      <span className="cell-content" title={item.final_content || item.content}>{item.final_content || item.content}</span>,
      <Status value={item.risk_level} />,
      <Badge tone={item.approval_mode === "auto" ? "blue" : "default"}>{item.approval_mode === "auto" ? "自动" : "人工"}</Badge>,
      <Status value={item.status} />,
      time(item.created_at),
      onOpen ? <Button variant="secondary" onClick={() => onOpen(item.candidate_id)}>查看</Button> : <Link className="table-link" to={`${base}/${item.candidate_id}`}>{admin ? "管理" : "审核"}</Link>,
    ])} />
  </div>;
}

export function CandidateBasics({ candidate, account }: { candidate: Candidate & Data; account?: Data | null }) {
  return <>
    <Card title="候选正文"><p className="candidate-content">{candidate.final_content || candidate.edited_content || candidate.content}</p>{candidate.reject_reason && <p className="danger-text">驳回原因：{candidate.reject_reason}</p>}</Card>
    <div className="two-columns">
      <Card title="合规结果"><Json value={candidate.compliance} /></Card>
      <Card title="人设信息"><Json value={candidate.persona || candidate.persona_info || candidate.persona_id} /></Card>
    </div>
    <Card title="风险与来源"><DetailGrid data={candidate} keys={[["candidate_id", "候选编号"], ["thread_id", "线程编号"], ["risk_level", "风险等级"], ["approval_mode", "审批方式"], ["status", "当前状态"], ["created_at", "创建时间"]]} />{account && <p className="muted">客户：{text(account.display_name || account.username)}（{text(account.id)}）</p>}</Card>
  </>;
}
