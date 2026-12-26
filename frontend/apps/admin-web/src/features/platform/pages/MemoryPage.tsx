import { useState } from "react";
import { api } from "@salebot/api-client";
import { Button, Card, Feedback, Field, Input, Json, Page, RecordTable, time, useAction,  type Data } from "@salebot/ui";
export function MemoryPage() {
  const [refId, setRefId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [query, setQuery] = useState("");
  const [timeline, setTimeline] = useState<Data[] | null>(null);
  const [recall, setRecall] = useState<Data[] | null>(null);
  const [profile, setProfile] = useState<Data | null>(null);
  const action = useAction();

  async function loadTimeline() {
    const result = await action.run(() => api.get<Data[]>(`/admin/memory/timeline?ref_id=${encodeURIComponent(refId)}`), "时间线已加载");
    if (result !== undefined) setTimeline(result);
  }
  async function runRecall() {
    const scope = refId ? `ref_id=${encodeURIComponent(refId)}` : `account_id=${encodeURIComponent(accountId)}`;
    const result = await action.run(() => api.get<Data[]>(`/admin/memory/recall?q=${encodeURIComponent(query)}&${scope}`), "召回完成");
    if (result !== undefined) setRecall(result);
  }
  async function loadProfile() {
    const result = await action.run(() => api.get<Data>(`/admin/memory/query?account_id=${encodeURIComponent(accountId)}`), "记忆档案已加载");
    if (result !== undefined) setProfile(result);
  }

  return <Page title="记忆查询" description="查看会话事件时间线、词法召回结果与客户事实档案">
    <Feedback error={action.error} message={action.message} />
    <Card title="会话记忆">
      <div className="filters">
        <Field label="会话 / 线程 ID"><Input value={refId} onChange={(e) => setRefId(e.target.value)} placeholder="customer:acc_... 或 sess_..." /></Field>
        <Button disabled={action.busy || !refId.trim()} onClick={() => void loadTimeline()}>读时间线</Button>
      </div>
      {timeline && <RecordTable items={timeline} columns={[
        { key: "created_at", label: "时间", render: (row) => time(row.created_at) },
        { key: "domain", label: "域" },
        { key: "event_type", label: "事件" },
        { key: "content", label: "内容" },
      ]} />}
    </Card>
    <Card title="语义召回">
      <div className="filters">
        <Field label="查询词"><Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="例如 预算 / 退货" /></Field>
        <Field label="客户 ID"><Input value={accountId} onChange={(e) => setAccountId(e.target.value)} placeholder="acc_..." /></Field>
        <Button disabled={action.busy || !query.trim() || (!refId.trim() && !accountId.trim())} onClick={() => void runRecall()}>召回</Button>
      </div>
      {recall && <RecordTable items={recall} columns={[
        { key: "created_at", label: "时间", render: (row) => time(row.created_at) },
        { key: "event_type", label: "事件" },
        { key: "content", label: "内容" },
        { key: "score", label: "相关度" },
        { key: "matched", label: "命中词数" },
      ]} />}
    </Card>
    <Card title="客户记忆档案">
      <div className="filters">
        <Button disabled={action.busy || !accountId.trim()} onClick={() => void loadProfile()}>加载档案</Button>
      </div>
      {profile && <Json value={profile} />}
    </Card>
  </Page>;
}

