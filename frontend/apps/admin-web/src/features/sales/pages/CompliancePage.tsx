import { useState } from "react";
import { api } from "@salebot/api-client";
import { ActionForm, asItems, Button, Card, Json, LoadingError, Page, RecordTable, ResourceCard, Status, time, useResource,  type Data } from "@salebot/ui";
export function CompliancePage() {
  const reviews = useResource<Data[]>("/admin/compliance/reviews");
  const stats = useResource<Data>("/admin/compliance/stats");
  const rules = useResource<Data[]>("/admin/compliance/rules");
  const [selected, setSelected] = useState("");
  const [syncResult, setSyncResult] = useState<unknown>(null);
  return <Page title="合规审查" description="同步审查文本，查看分级规则、记录与统计">
    <ActionForm title="同步文本审查" submitLabel="立即审查" fields={[{ name: "text", label: "待审查文本", type: "textarea", required: true }]} onSubmit={(values) => api.post("/admin/compliance/reviews/sync", values)} onSuccess={(result) => { setSyncResult(result); void reviews.reload(); void stats.reload(); }} />{syncResult !== null && <Card title="审查结果"><Json value={syncResult} /></Card>}
    <Card title="合规统计"><LoadingError loading={stats.loading} error={stats.error} />{stats.data && <div className="metric-grid">{Object.entries(stats.data).filter(([, value]) => typeof value !== "object").map(([key, value]) => <div className="metric" key={key}>{key}<strong>{String(value)}</strong></div>)}</div>}</Card>
    <Card title="规则清单"><LoadingError loading={rules.loading} error={rules.error} />{!rules.loading && !rules.error && <RecordTable items={asItems(rules.data)} columns={[{ key: "id", label: "规则" }, { key: "name", label: "名称" }, { key: "level", label: "级别", render: (row) => <Status value={row.level} /> }, { key: "category", label: "分类" }, { key: "detail", label: "说明" }]} />}</Card>
    <Card title="审查记录" actions={<Button variant="secondary" onClick={() => void reviews.reload()}>刷新</Button>}><LoadingError loading={reviews.loading} error={reviews.error} />{!reviews.loading && !reviews.error && <RecordTable items={asItems(reviews.data)} columns={[{ key: "review_id", label: "审查编号", render: (row) => row.review_id || row.id }, { key: "text", label: "文本" }, { key: "verdict", label: "结论", render: (row) => <Status value={row.verdict} /> }, { key: "created_at", label: "时间", render: (row) => time(row.created_at) }]} onOpen={(row) => setSelected(row.review_id || row.id)} />}</Card>
    {selected && <ResourceCard key={selected} title={`审查详情 · ${selected}`} path={`/admin/compliance/reviews/${encodeURIComponent(selected)}`} />}
  </Page>;
}

