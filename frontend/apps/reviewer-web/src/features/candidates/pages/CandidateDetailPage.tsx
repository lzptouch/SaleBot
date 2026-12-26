import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@salebot/api-client";
import type { Candidate, Message } from "@salebot/types";
import { Button, Card, Field, Input, Textarea, asItems, Feedback, Json, LoadingError, Messages, Page, Status, useAction, useResource, type Data } from "@salebot/ui";
import { CandidateBasics, CandidateTable } from "../../../shared/candidates";

export function CandidateDetailPage() {
  const { id = "" } = useParams();
  const resource = useResource<Data>(`/reviewer/candidates/${encodeURIComponent(id)}`);
  const action = useAction();
  const [edited, setEdited] = useState("");
  const [reason, setReason] = useState("");
  const candidate = resource.data?.candidate as (Candidate & Data) | undefined;
  useEffect(() => { if (candidate) setEdited(candidate.edited_content || candidate.content || ""); }, [candidate?.candidate_id, candidate?.content]);
  async function operate(path: string, body: unknown, success: string) {
    const result = await action.run(() => api.post(`/reviewer/candidates/${encodeURIComponent(id)}/${path}`, body), success);
    if (result) { await resource.reload(); if (path === "reject") setReason(""); }
  }
  const readOnly = !candidate || candidate.approval_mode === "auto" || !["pending", "claimed", "approved"].includes(candidate.status);
  return <Page title="候选审核详情" description={id} actions={<><Link className="sb-button sb-button-secondary" to="/queue">返回队列</Link><Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button></>}>
    <LoadingError loading={resource.loading} error={resource.error} /><Feedback error={action.error} message={action.message} />
    {candidate && <>
      {candidate.approval_mode === "auto" && <div className="notice success">此记录由系统自动通过，仅供质检查看，不可执行人工审核操作。</div>}
      <CandidateBasics candidate={candidate} account={resource.data?.account} />
      <Card title="线程消息"><Messages items={asItems<Message>(resource.data?.messages)} /></Card>
      <Card title="审核操作" actions={<Status value={candidate.status} />}>
        {readOnly ? <p className="muted">当前记录已结束或为自动通过记录，所有操作均为只读。</p> : <>
          <div className="toolbar"><Button variant="secondary" disabled={action.busy || candidate.status === "claimed"} onClick={() => void operate("claim", {}, "已认领候选")}>认领</Button><Button variant="secondary" disabled={action.busy || candidate.status !== "claimed"} onClick={() => void operate("release", {}, "已释放候选")}>释放</Button></div>
          <Field label="编辑后正文（不修改则按原文通过）"><Textarea rows={7} value={edited} onChange={(e) => setEdited(e.target.value)} /></Field>
          <Button disabled={action.busy || !edited.trim()} onClick={() => void operate("approve", { edited_content: edited }, "候选已通过并投递")}>{action.busy ? "处理中…" : "通过并投递"}</Button>
          <hr />
          <Field label="驳回原因（必填）"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="请说明不合规或不适合发送的原因" required /></Field>
          <Button variant="danger" disabled={action.busy || !reason.trim()} onClick={() => void operate("reject", { reason }, "候选已驳回")}>驳回候选</Button>
        </>}
      </Card>
    </>}
  </Page>;
}
