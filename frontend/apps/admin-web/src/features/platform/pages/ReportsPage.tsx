import { downloadFile } from "@salebot/api-client";
import { useState } from "react";
import { Button, Card, Feedback, Field, Json, LoadingError, Page, RecordTable, useResource,  type Data } from "@salebot/ui";
export function ReportsPage() {
  const trend = useResource<Data>("/admin/reports/trend");
  const snapshot = useResource<Data>("/admin/reports/snapshot");
  const funnel = useResource<Data>("/admin/reports/funnel");
  const [period, setPeriod] = useState("day");
  const periodReport = useResource<Data>(`/admin/reports/period?period=${period}`);
  const [message, setMessage] = useState("");
  async function exportCsv() {
    try {
      await downloadFile("/admin/reports/export", "salebot-report.csv");
      setMessage("CSV 报表已下载。");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "导出失败");
    }
  }
  return <Page title="运营报表" description="查看趋势、销售/客服漏斗与实时快照，并导出 CSV" actions={<Button onClick={exportCsv}>导出 CSV</Button>}><Feedback message={message} />
    <Card title="销售漏斗" actions={<Button variant="secondary" onClick={() => void funnel.reload()}>刷新</Button>}><LoadingError loading={funnel.loading} error={funnel.error} />{!funnel.loading && !funnel.error && <RecordTable items={Array.isArray(funnel.data?.sales) ? funnel.data.sales : []} columns={[{ key: "name", label: "阶段" }, { key: "count", label: "数量" }, { key: "rate", label: "转化率" }]} />}</Card>
    <Card title="客服漏斗"><LoadingError loading={funnel.loading} error={funnel.error} />{!funnel.loading && !funnel.error && <RecordTable items={Array.isArray(funnel.data?.service) ? funnel.data.service : []} columns={[{ key: "name", label: "阶段" }, { key: "count", label: "数量" }, { key: "rate", label: "转化率" }]} />}{!funnel.loading && !funnel.error && <p className="page-description">平均满意度 {String(funnel.data?.avg_csat ?? 0)}</p>}</Card>
    <Card title="周期报表" actions={<div className="filters"><Field label="周期"><select className="sb-input" value={period} onChange={(e) => setPeriod(e.target.value)}><option value="day">近 1 天</option><option value="week">近 7 天</option><option value="month">近 30 天</option></select></Field><Button variant="secondary" onClick={() => void periodReport.reload()}>刷新</Button></div>}><LoadingError loading={periodReport.loading} error={periodReport.error} />{periodReport.data && <Json value={periodReport.data} />}</Card>
    <div className="two-columns"><Card title="趋势报表" actions={<Button variant="secondary" onClick={() => void trend.reload()}>刷新</Button>}><LoadingError loading={trend.loading} error={trend.error} />{!trend.loading && !trend.error && <Json value={trend.data} />}</Card><Card title="运营快照" actions={<Button variant="secondary" onClick={() => void snapshot.reload()}>刷新</Button>}><LoadingError loading={snapshot.loading} error={snapshot.error} />{!snapshot.loading && !snapshot.error && <Json value={snapshot.data} />}</Card></div>
  </Page>;
}

