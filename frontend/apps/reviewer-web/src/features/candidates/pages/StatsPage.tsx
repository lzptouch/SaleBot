import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@salebot/api-client";
import type { Candidate, Message } from "@salebot/types";
import { Button, Card, Field, Input, Textarea, asItems, Feedback, Json, LoadingError, Messages, Page, Status, useAction, useResource, type Data } from "@salebot/ui";
import { CandidateBasics, CandidateTable } from "../../../shared/candidates";

export function StatsPage() {
  const resource = useResource<Data>("/reviewer/stats");
  const stats = resource.data;
  return <Page title="审核统计" description="候选处理量与自动通过率" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}><LoadingError loading={resource.loading} error={resource.error} />{stats && <>
    <div className="metric-grid"><div className="metric">候选总量<strong>{stats.total ?? 0}</strong></div><div className="metric">自动通过<strong>{stats.auto_approved ?? 0}</strong></div><div className="metric">自动通过率<strong>{((Number(stats.auto_rate) || 0) * 100).toFixed(1)}%</strong></div></div>
    <Card title="按状态统计"><div className="metric-grid">{Object.entries(stats.by_status || {}).map(([key, value]) => <div className="metric" key={key}><Status value={key} /><strong>{String(value)}</strong></div>)}</div></Card><Card title="原始统计数据"><Json value={stats} /></Card>
  </>}</Page>;
}
