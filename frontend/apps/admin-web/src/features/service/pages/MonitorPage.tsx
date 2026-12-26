import type { Message } from "@salebot/types";
import { useState } from "react";
import { asItems, Button, Card, Json, LoadingError, Messages, Page, RecordTable, Status, time, useResource,  type Data } from "@salebot/ui";
function SessionMessages({ id }: { id: string }) {
  const resource = useResource<Message[]>(`/admin/monitor/sessions/${encodeURIComponent(id)}/messages`);
  return <Card title={`会话消息 · ${id}`} actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新消息</Button>}><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <Messages items={asItems<Message>(resource.data)} />}</Card>;
}


export function MonitorPage() {
  const dashboard = useResource<Data>("/admin/monitor/dashboard");
  const agents = useResource<Data[]>("/admin/monitor/online-agents");
  const sessions = useResource<Data[]>("/admin/monitor/sessions");
  const [selected, setSelected] = useState("");
  return <Page title="实时监控" description="运行指标、在线客服和最近客服会话" actions={<Button variant="secondary" onClick={() => { void dashboard.reload(); void agents.reload(); void sessions.reload(); }}>全部刷新</Button>}>
    <Card title="监控指标"><LoadingError loading={dashboard.loading} error={dashboard.error} />{!dashboard.loading && !dashboard.error && <Json value={dashboard.data} />}</Card>
    <Card title="在线客服"><LoadingError loading={agents.loading} error={agents.error} />{!agents.loading && !agents.error && <RecordTable items={asItems(agents.data)} columns={[{ key: "id", label: "账号 ID", render: (row) => row.id || row.account_id }, { key: "display_name", label: "客服" }, { key: "active_sessions", label: "活跃会话", render: (row) => row.active_sessions ?? row.current_load }, { key: "status", label: "状态", render: (row) => <Status value={row.status || "online"} /> }]} />}</Card>
    <Card title="客服会话"><LoadingError loading={sessions.loading} error={sessions.error} />{!sessions.loading && !sessions.error && <RecordTable items={asItems(sessions.data)} columns={[{ key: "id", label: "会话 ID" }, { key: "account_id", label: "客户" }, { key: "assignee_id", label: "客服" }, { key: "stage", label: "阶段" }, { key: "status", label: "状态", render: (row) => <Status value={row.status} /> }, { key: "last_active", label: "最近活跃", render: (row) => time(row.last_active) }]} onOpen={(row) => setSelected(row.id)} openLabel="查看消息" />}</Card>
    {selected && <SessionMessages key={selected} id={selected} />}
  </Page>;
}

