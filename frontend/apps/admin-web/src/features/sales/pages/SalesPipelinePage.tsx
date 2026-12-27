import { useState } from "react";
import { asItems, Button, Card, Input, LoadingError, Page, RecordTable, useResource, type Data } from "@salebot/ui";

function fmtDwell(value: unknown): string {
  if (value === null || value === undefined) return "—";
  const seconds = Number(value);
  if (!Number.isFinite(seconds)) return "—";
  if (seconds < 3600) return `${Math.round(seconds / 60)} 分钟`;
  return `${(seconds / 3600).toFixed(1)} 小时`;
}

function StageCard({ stage }: { stage: Data }) {
  return (
    <div style={{ border: "1px solid #e2e8f0", borderRadius: 10, padding: "12px 14px", background: "#fff", minWidth: 130 }}>
      <div className="app-small app-muted">{stage.label}</div>
      <div style={{ fontSize: 24, fontWeight: 700, margin: "4px 0 2px" }}>{stage.count}</div>
      <div className="app-small app-muted">平均停留 {fmtDwell(stage.avg_dwell_seconds)}</div>
      <div className="app-small app-muted">中位 {fmtDwell(stage.median_dwell_seconds)}</div>
      <div className="app-small" style={{ color: "#059669" }}>已转化 {stage.converted_count ?? 0}</div>
    </div>
  );
}

export function SalesPipelinePage() {
  const pipeline = useResource<Data>("/admin/sales/pipeline");
  const [version, setVersion] = useState("sales/actor@v1");
  const funnel = useResource<Data>(`/admin/sales/funnel?prompt_version=${encodeURIComponent(version)}`);
  const stages = (pipeline.data?.stages ?? []) as Data[];
  const layers = (funnel.data?.layers ?? []) as Data[];
  const maxCount = Math.max(1, ...layers.map((layer) => Number(layer.count) || 0));

  return (
    <Page
      title="销售管道看板"
      description="六阶段分布与停留时长（W1-5）；漏斗按 prompt 版本切片归因（W1-6）"
      actions={<Button variant="secondary" onClick={() => { void pipeline.reload(); void funnel.reload(); }}>全部刷新</Button>}
    >
      <Card title="阶段管道">
        <LoadingError loading={pipeline.loading} error={pipeline.error} />
        {!pipeline.loading && !pipeline.error && (
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            {stages.map((stage) => <StageCard key={stage.phase} stage={stage} />)}
          </div>
        )}
        {!pipeline.loading && !pipeline.error && <div className="app-small app-muted" style={{ marginTop: 8 }}>线程总数 {pipeline.data?.total_threads ?? 0}</div>}
      </Card>
      <Card
        title="候选漏斗"
        actions={
          <div className="filters">
            <Input placeholder="prompt 版本（如 sales/actor@v1）" value={version} onChange={(e) => setVersion(e.target.value)} />
            <Button variant="secondary" onClick={() => void funnel.reload()}>切片</Button>
          </div>
        }
      >
        <LoadingError loading={funnel.loading} error={funnel.error} />
        {!funnel.loading && !funnel.error && (
          <>
            <div className="app-small app-muted" style={{ marginBottom: 8 }}>
              {funnel.data?.sliced ? `按 ${funnel.data?.prompt_version} 切片 · 候选 ${funnel.data?.total_candidates ?? 0} 条` : "全量"} · 自动通过 {funnel.data?.by_agent ? "" : ""}{(funnel.data as any)?.by_approval?.auto ?? 0} · 人工通过 {(funnel.data as any)?.by_approval?.human ?? 0}
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {layers.map((layer) => (
                <div key={layer.key} style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <div style={{ width: 90 }} className="app-small">{layer.label}</div>
                  <div style={{ flex: 1, background: "#f1f5f9", borderRadius: 6, height: 20, overflow: "hidden" }}>
                    <div style={{ width: `${Math.max(2, ((Number(layer.count) || 0) / maxCount) * 100)}%`, background: "#2563eb", height: "100%", borderRadius: 6 }} />
                  </div>
                  <div style={{ width: 120 }} className="app-small app-muted">
                    {layer.count}{layer.rate !== null && layer.rate !== undefined ? ` · ${(Number(layer.rate) * 100).toFixed(1)}%` : ""}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </Card>
    </Page>
  );
}
