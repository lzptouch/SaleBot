import { asItems, Button, Card, LoadingError, Page, RecordTable, time, useResource, type Data } from "@salebot/ui";
export function CsatPage() {
  const summary = useResource<Data>("/admin/csat/summary");
  const responses = useResource<Data[]>("/admin/csat/responses");
  const agentStats = useResource<Data[]>("/admin/csat/agents/stats");
  return <Page title="满意度" description="满意度汇总、坐席维度统计与客户评价明细" actions={<Button variant="secondary" onClick={() => { void summary.reload(); void responses.reload(); void agentStats.reload(); }}>刷新</Button>}>
    <Card title="满意度汇总"><LoadingError loading={summary.loading} error={summary.error} />{summary.data && <div className="metric-grid"><div className="metric">评价数量<strong>{summary.data.count ?? 0}</strong></div><div className="metric">平均得分<strong>{summary.data.average ?? 0}</strong></div></div>}</Card>
    <Card title="坐席满意度"><LoadingError loading={agentStats.loading} error={agentStats.error} />{!agentStats.loading && !agentStats.error && <RecordTable items={asItems(agentStats.data)} columns={[{ key: "display_name", label: "客服" }, { key: "count", label: "评价数" }, { key: "average", label: "平均分" }]} />}</Card>
    <Card title="评价明细"><LoadingError loading={responses.loading} error={responses.error} />{!responses.loading && !responses.error && <RecordTable items={asItems(responses.data)} columns={[{ key: "id", label: "评价编号" }, { key: "account_id", label: "客户" }, { key: "score", label: "评分" }, { key: "comment", label: "评价内容" }, { key: "created_at", label: "提交时间", render: (row) => time(row.created_at) }]} />}</Card>
  </Page>;
}

