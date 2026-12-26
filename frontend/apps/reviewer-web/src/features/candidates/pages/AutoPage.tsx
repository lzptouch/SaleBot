import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@salebot/api-client";
import type { Candidate, Message } from "@salebot/types";
import { Button, Card, Field, Input, Textarea, asItems, Feedback, Json, LoadingError, Messages, Page, Status, useAction, useResource, type Data } from "@salebot/ui";
import { CandidateBasics, CandidateTable } from "../../../shared/candidates";

export function AutoPage() {
  const candidates = useResource<Candidate[]>("/reviewer/candidates?approval_mode=auto");
  const samples = useResource<Data[]>("/reviewer/qa-samples");
  const action = useAction();
  const [verdicts, setVerdicts] = useState<Record<string, string>>({});
  async function verdict(id: string, value: string) {
    const result = await action.run(() => api.post(`/reviewer/qa-samples/${encodeURIComponent(id)}/verdict`, { verdict: value }), `样本 ${id} 已提交质检结论`);
    if (result) { setVerdicts((old) => ({ ...old, [id]: value })); await samples.reload(); }
  }
  return <Page title="自动通过与质检" description="查看自动审批结果，并对抽样记录给出质量结论">
    <Feedback error={action.error} message={action.message} />
    <Card title="自动通过记录" actions={<Button variant="secondary" onClick={() => void candidates.reload()}>刷新</Button>}><LoadingError loading={candidates.loading} error={candidates.error} />{!candidates.loading && !candidates.error && <CandidateTable items={asItems<Candidate>(candidates.data)} />}</Card>
    <Card title="质检抽样" actions={<Button variant="secondary" onClick={() => void samples.reload()}>刷新</Button>}><LoadingError loading={samples.loading} error={samples.error} />{!samples.loading && !samples.error && <div className="sample-list">{asItems(samples.data).map((sample) => <article className="sample" key={sample.candidate_id}><div><Link className="table-link" to={`/queue/${sample.candidate_id}`}>{sample.candidate_id}</Link><Status value={sample.risk_level} /></div><p>{sample.final_content || sample.content}</p><div className="actions"><Button variant="secondary" disabled={action.busy} onClick={() => void verdict(sample.candidate_id, "pass")}>质量合格</Button><Button variant="danger" disabled={action.busy} onClick={() => void verdict(sample.candidate_id, "fail")}>质量不合格</Button>{verdicts[sample.candidate_id] && <Status value={verdicts[sample.candidate_id]} />}</div></article>)}</div>}</Card>
  </Page>;
}
