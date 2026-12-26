import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@salebot/api-client";
import type { Candidate, Message } from "@salebot/types";
import { Button, Card, Field, Input, Textarea, asItems, Feedback, Json, LoadingError, Messages, Page, Status, useAction, useResource, type Data } from "@salebot/ui";
import { CandidateBasics, CandidateTable } from "../../../shared/candidates";

export function HistoryPage() {
  const [mode, setMode] = useState("");
  const resource = useResource<Candidate[]>(`/reviewer/history${mode ? `?approval_mode=${mode}` : ""}`);
  return <Page title="审核历史" description="查询人工与自动审批的完整候选记录" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}>
    <div className="filters"><Field label="审批方式"><select className="sb-input" value={mode} onChange={(e) => setMode(e.target.value)}><option value="">全部记录</option><option value="human">人工审批</option><option value="auto">自动审批</option></select></Field></div>
    <Card><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <CandidateTable items={asItems<Candidate>(resource.data)} />}</Card>
  </Page>;
}
