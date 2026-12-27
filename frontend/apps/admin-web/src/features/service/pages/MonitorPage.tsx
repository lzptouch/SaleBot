import type { Message } from "@salebot/types";
import { useState } from "react";
import { asItems, Button, Card, Json, LoadingError, Messages, Page, RecordTable, Status, time, useResource,  type Data } from "@salebot/ui";
function SessionMessages({ id }: { id: string }) {
  const resource = useResource<Message[]>(`/admin/monitor/sessions/${encodeURIComponent(id)}/messages`);
  return <Card title={`会话消息 · ${id}`} actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新消息</Button>}><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <Messages items={asItems<Message>(resource.data)} />}</Card>;
}

function fmtSeconds(value: unknown): string {
  if (value === null || value === undefined) return "—";
  const seconds = Number(value);
  if (!Number.isFinite(seconds)) return "—";
  if (seconds < 90) return `${Math.round(seconds)} 秒`;
  return `${(seconds / 60).toFixed(1)} 分钟`;
}

function fmtPercent(value: unknown): string {
  if (value === null || value === undefined) return "—";
  return `${(Number(value) * 100).toFixed(1)}%`;
}

function EfficiencyCards({ data }: { data: Data | null }) {
  const tiles: Array<{ label: string; value: string; hint?: string }> = [
    { label: "一次解决率 FCR", value: fmtPercent(data?.fcr), hint: "无转接人工会话占比" },
    { label: "首次响应", value: fmtSeconds(data?.first_response_seconds), hint: "全体会话首条应答均值" },
    { label: "平均解决时长", value: fmtSeconds(data?.avg_resolution_seconds) },
    { label: "CSAT 均值", value: data?.csat_avg === null || data?.csat_avg === undefined ? "—" : `${data?.csat_avg} / 5` },
  ];
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 12 }}>
      {tiles.map((tile) => (
        <div key={tile.label} style={{ border: "1px solid #e2e8f0", borderRadius: 10, padding: "12px 14px", background: "#fff" }}>
          <div className="app-small app-muted">{tile.label}</div>
          <div style={{ fontSize: 22, fontWeight: 700, margin: "4px 0 2px" }}>{tile.value}</div>
          {tile.hint ? <div className="app-small app-muted">{tile.hint}</div> : null}
        </div>
      ))}
    </div>
  );
}


function ProblemClustersCard() {
  const clusters = useResource<Data>("/admin/service/problem-clusters?days=7&top_n=10");
  const items = (clusters.data?.items ?? []) as Data[];
  const maxCount = Math.max(1, ...items.map((item) => Number(item.count) || 0));
  return (
    <Card title="问题聚类 Top-N（近 7 天）" actions={<Button variant="secondary" onClick={() => void clusters.reload()}>刷新</Button>}>
      <LoadingError loading={clusters.loading} error={clusters.error} />
      {!clusters.loading && !clusters.error && <>
        <div className="app-small app-muted" style={{ marginBottom: 8 }}>
          已关闭会话 {clusters.data?.total_closed ?? 0} 条 · 意图识别 {clusters.data?.classified_by_intent ?? 0} / 规则兜底 {clusters.data?.classified_by_rule ?? 0}
        </div>
        {!items.length && <p className="app-small app-muted">窗口内暂无已关闭会话。</p>}
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {items.map((item) => (
            <div key={String(item.cluster)} style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <div style={{ width: 90 }} className="app-small">{String(item.cluster)}</div>
              <div style={{ flex: 1, background: "#f1f5f9", borderRadius: 6, height: 18, overflow: "hidden" }}>
                <div style={{ width: `${Math.max(2, ((Number(item.count) || 0) / maxCount) * 100)}%`, background: "#0ea5e9", height: "100%", borderRadius: 6 }} />
              </div>
              <div style={{ width: 170 }} className="app-small app-muted">
                {item.count} 条 · {((Number(item.share) || 0) * 100).toFixed(1)}%{item.csat_avg !== null && item.csat_avg !== undefined ? ` · CSAT ${item.csat_avg}` : ""}
              </div>
            </div>
          ))}
        </div>
      </>}
    </Card>
  );
}
export function MonitorPage() {
  const dashboard = useResource<Data>("/admin/monitor/dashboard");
  const agents = useResource<Data[]>("/admin/monitor/online-agents");
  const sessions = useResource<Data[]>("/admin/monitor/sessions");
  const efficiency = useResource<Data>("/admin/service/efficiency?days=7");
  const [selected, setSelected] = useState("");
  return <Page title="实时监控" description="运行指标、在线客服和最近客服会话" actions={<Button variant="secondary" onClick={() => { void dashboard.reload(); void agents.reload(); void sessions.reload(); void efficiency.reload(); }}>全部刷新</Button>}>
    <Card title="客服效率（近 7 天）"><LoadingError loading={efficiency.loading} error={efficiency.error} />{!efficiency.loading && !efficiency.error && <>
      <EfficiencyCards data={efficiency.data} />
      {!!(efficiency.data?.by_agent ?? []).length && <RecordTable items={asItems(efficiency.data?.by_agent ?? [])} columns={[
        { key: "agent_id", label: "坐席" },
        { key: "handled", label: "处理会话" },
        { key: "fcr", label: "FCR", render: (row) => fmtPercent(row.fcr) },
        { key: "csat_avg", label: "CSAT 均值", render: (row) => (row.csat_avg === null || row.csat_avg === undefined ? "—" : `${row.csat_avg}`) },
      ]} />}
    </>}</Card>
    <ProblemClustersCard />
    <Card title="监控指标"><LoadingError loading={dashboard.loading} error={dashboard.error} />{!dashboard.loading && !dashboard.error && <Json value={dashboard.data} />}</Card>
    <Card title="在线客服"><LoadingError loading={agents.loading} error={agents.error} />{!agents.loading && !agents.error && <RecordTable items={asItems(agents.data)} columns={[{ key: "id", label: "账号 ID", render: (row) => row.id || row.account_id }, { key: "display_name", label: "客服" }, { key: "active_sessions", label: "活跃会话", render: (row) => row.active_sessions ?? row.current_load }, { key: "status", label: "状态", render: (row) => <Status value={row.status || "online"} /> }]} />}</Card>
    <Card title="客服会话"><LoadingError loading={sessions.loading} error={sessions.error} />{!sessions.loading && !sessions.error && <RecordTable items={asItems(sessions.data)} columns={[{ key: "id", label: "会话 ID" }, { key: "account_id", label: "客户" }, { key: "assignee_id", label: "客服" }, { key: "stage", label: "阶段" }, { key: "status", label: "状态", render: (row) => <Status value={row.status} /> }, { key: "last_active", label: "最近活跃", render: (row) => time(row.last_active) }]} onOpen={(row) => setSelected(row.id)} openLabel="查看消息" />}</Card>
    {selected && <SessionMessages key={selected} id={selected} />}
  </Page>;
}

