import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@salebot/api-client";
import type { Candidate, Message } from "@salebot/types";
import { Button, Card, Field, Input, Textarea, asItems, Feedback, Json, LoadingError, Messages, Page, Status, useAction, useResource, type Data } from "@salebot/ui";
import { CandidateBasics, CandidateTable } from "../../../shared/candidates";

export function QueuePage() {
  const [risk, setRisk] = useState("");
  const [mode, setMode] = useState("");
  const query = new URLSearchParams({ status: "pending", ...(risk ? { risk } : {}), ...(mode ? { approval_mode: mode } : {}) }).toString();
  const resource = useResource<Candidate[]>(`/reviewer/candidates?${query}`);
  return <Page title="待审核队列" description="认领并处理需要人工审批的销售回复" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}>
    <div className="filters"><Field label="风险等级"><select className="sb-input" value={risk} onChange={(e) => setRisk(e.target.value)}><option value="">全部风险</option><option value="low">低</option><option value="medium">中</option><option value="high">高</option><option value="critical">严重</option></select></Field><Field label="审批方式"><select className="sb-input" value={mode} onChange={(e) => setMode(e.target.value)}><option value="">全部方式</option><option value="human">人工审批</option><option value="auto">自动审批</option></select></Field></div>
    <Feedback error={resource.error} /><LoadingError loading={resource.loading} error="" />
    {!resource.loading && !resource.error && <Card title={`待处理 ${asItems(resource.data).length} 条`}><CandidateTable items={asItems<Candidate>(resource.data)} /></Card>}
  </Page>;
}
