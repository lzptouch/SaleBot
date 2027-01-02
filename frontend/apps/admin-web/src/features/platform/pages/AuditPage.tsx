import { useState } from "react";
import { asItems, Button, Card, Field, Input, Json, LoadingError, Page, RecordTable, time, useResource,  type Data } from "@salebot/ui";
export function AuditPage() {
  const [actionName, setActionName] = useState("");
  const [actorId, setActorId] = useState("");
  const query = new URLSearchParams({ ...(actionName ? { action: actionName } : {}), ...(actorId ? { actor_id: actorId } : {}) }).toString();
  const logs = useResource<Data[]>(`/admin/audit/logs${query ? `?${query}` : ""}`);
  const stats = useResource<Data>("/admin/audit/stats");
  return <Page title="审计日志" description="按操作与操作者检索审计事件" actions={<Button variant="secondary" onClick={() => { void logs.reload(); void stats.reload(); }}>刷新</Button>}>
    <Card title="审计统计"><LoadingError loading={stats.loading} error={stats.error} />{!stats.loading && !stats.error && <Json value={stats.data} />}</Card>
    <div className="filters"><Field label="操作 action"><Input value={actionName} onChange={(e) => setActionName(e.target.value)} placeholder="例如 account.update" /></Field><Field label="操作者 actor_id"><Input value={actorId} onChange={(e) => setActorId(e.target.value)} placeholder="acc_..." /></Field></div>
    <Card title={`日志（${asItems(logs.data).length}）`}><LoadingError loading={logs.loading} error={logs.error} />{!logs.loading && !logs.error && <RecordTable items={asItems(logs.data)} columns={[{ key: "created_at", label: "时间", render: (row) => time(row.created_at) }, { key: "actor_id", label: "操作者" }, { key: "action", label: "操作" }, { key: "resource_type", label: "资源类型" }, { key: "resource_id", label: "资源 ID" }, { key: "after", label: "变更内容", render: (row) => <Json value={row.after_data || row.after || row.detail} compact /> }]} />}</Card>
  </Page>;
}
