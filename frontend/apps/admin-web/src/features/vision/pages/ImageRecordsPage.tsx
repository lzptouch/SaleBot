import { useState } from "react";
import { api } from "@salebot/api-client";
import { asItems, Button, Card, DetailGrid, Feedback, Field, Input, LoadingError, Page, RecordTable, Textarea, time, useAction, useResource,  type Data } from "@salebot/ui";

// W6-7 置信度展示：与后端 IMAGE_CONFIDENCE_THRESHOLD（默认 0.6）同口径
const CONFIDENCE_THRESHOLD = 0.6;

function ConfidenceBadge({ trade }: { trade: Data | undefined }) {
  const confidence = Number(trade?.confidence);
  if (!Number.isFinite(confidence)) return <span className="app-muted">—</span>;
  const lowFields = Array.isArray(trade?.low_confidence_fields) ? trade.low_confidence_fields : [];
  const needsReview = confidence < CONFIDENCE_THRESHOLD || lowFields.length > 0;
  return (
    <span title={needsReview ? `低置信字段：${lowFields.join(", ") || "整体"}` : undefined}>
      {Math.round(confidence * 100)}%
      {needsReview ? <span style={{ marginLeft: 6, padding: "1px 6px", borderRadius: 8, background: "#fef3c7", color: "#b45309", fontSize: 12 }}>待确认</span> : null}
    </span>
  );
}
export function ImageRecordsPage() {
  const [accountId, setAccountId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const query = [accountId ? `account_id=${encodeURIComponent(accountId)}` : "", keyword ? `keyword=${encodeURIComponent(keyword)}` : "", `page=${page}&page_size=15`].filter(Boolean).join("&");
  const records = useResource<Data>(`/admin/images/records?${query}`);
  const action = useAction();
  const [selected, setSelected] = useState<Data | null>(null);
  const [desc, setDesc] = useState("");
  const [tradeJson, setTradeJson] = useState("");

  function open(row: Data) {
    setSelected(row);
    setDesc(row.description ?? "");
    setTradeJson(JSON.stringify(row.trade_result ?? {}, null, 2));
  }
  async function save() {
    if (!selected) return;
    let trade: unknown;
    try { trade = JSON.parse(tradeJson); } catch { action.setError("trade_result 必须是合法 JSON"); return; }
    const res = await action.run(() => api.put(`/admin/images/records/${encodeURIComponent(selected.image_id)}`, { description: desc, trade_result: trade }), "记录已更新");
    if (res) { setSelected(null); await records.reload(); }
  }
  async function remove(row: Data) {
    if (!window.confirm(`确定删除分析记录 ${row.image_id}？（同步清理缓存，不可回滚）`)) return;
    const res = await action.run(() => api.delete(`/admin/images/records/${encodeURIComponent(row.image_id)}`), "删除完成");
    if (res) await records.reload();
  }
  async function replay(row: Data) {
    const res = await action.run(() => api.post(`/admin/images/records/${encodeURIComponent(row.image_id)}/replay`, {}), "已按原图重跑");
    if (res) { setSelected(res as Data); await records.reload(); }
  }
  const items = asItems(records.data);
  return <Page title="图像分析记录" description="全量查看用户的图像分析结果，支持修正描述、删除与按原图重跑" actions={<Button variant="secondary" onClick={() => void records.reload()}>刷新</Button>}>
    <Feedback error={action.error} message={action.message} />
    <Card title="记录列表" actions={<div className="filters">
      <Input placeholder="账号 ID" value={accountId} onChange={(e) => { setPage(1); setAccountId(e.target.value); }} />
      <Input placeholder="关键词（描述 / 内容键）" value={keyword} onChange={(e) => { setPage(1); setKeyword(e.target.value); }} />
    </div>}>
      <LoadingError loading={records.loading} error={records.error} />
      <RecordTable items={items} columns={[
        { key: "created_at", label: "时间", render: (r) => time(r.created_at) },
        { key: "image_id", label: "内容键", render: (r) => <code>{String(r.image_id).slice(0, 14)}…</code> },
        { key: "account_id", label: "用户" },
        { key: "source", label: "来源", render: (r) => <span>{String(r.source ?? "—")} {r.matched ? "(复用)" : ""}</span> },
        { key: "trade_result", label: "图片类型 / 订单", render: (r) => `${r.trade_result?.scene_type ?? "—"} ${r.trade_result?.order_no ?? r.trade_result?.product_name ?? ""}` },
        { key: "confidence", label: "置信度", render: (r) => <ConfidenceBadge trade={r.trade_result} /> },
      ]} onOpen={open} openLabel="查看/编辑" />
      <div className="toolbar"><Button variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>上一页</Button><span className="app-small">共 {String(records.data?.total ?? 0)} 条</span><Button variant="secondary" disabled={page * 15 >= Number(records.data?.total ?? 0)} onClick={() => setPage((p) => p + 1)}>下一页</Button></div>
    </Card>
    {selected && <Card title={`记录详情 · ${selected.image_id}`} actions={<Button variant="secondary" onClick={() => setSelected(null)}>关闭</Button>}>
      <DetailGrid data={selected} keys={[["account_id", "用户"], ["model_name", "模型"], ["duration_ms", "耗时(ms)"], ["trace_id", "Trace ID"], ["error", "错误"]]} />
      <Field label="描述 description"><Textarea value={desc} onChange={(e) => setDesc(e.target.value)} /></Field>
      <Field label="结构化分析结果 trade_result（JSON）"><Textarea value={tradeJson} onChange={(e) => setTradeJson(e.target.value)} /></Field>
      <div className="toolbar"><Button disabled={action.busy} onClick={() => void save()}>保存修改</Button><Button variant="secondary" disabled={action.busy} onClick={() => void replay(selected)}>按原图重跑</Button><Button variant="danger" disabled={action.busy} onClick={() => void remove(selected)}>删除记录</Button></div>
    </Card>}
    <AnnotationFeedbackCard />
  </Page>;
}



function AnnotationFeedbackCard() {
  const annotations = useResource<Data>("/admin/images/annotations");
  const action = useAction();
  const items = (annotations.data?.items ?? []) as Data[];
  const [converted, setConverted] = useState<string[]>([]);

  async function toEval(row: Data) {
    const key = String(row.annotation_id);
    const result = await action.run(
      () => api.post<Data>(`/admin/images/annotations/${encodeURIComponent(key)}/to-eval`, {}),
      "已转评测采样（待复核）",
    );
    if (result) {
      setConverted((prev) => [...prev, key]);
      await annotations.reload();
    }
  }

  return (
    <Card
      title="标注回流（W4-6）"
      actions={<Button variant="secondary" onClick={() => void annotations.reload()}>刷新</Button>}
    >
      <Feedback error={action.error} message={action.message} />
      <LoadingError loading={annotations.loading} error={annotations.error} />
      {!annotations.loading && !annotations.error && !items.length && <p className="app-small app-muted">暂无人工标注；在导出 JSONL 前可先在此将标注转为评测采样。</p>}
      {!annotations.loading && !annotations.error && !!items.length && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {items.slice(0, 10).map((row) => (
            <div key={String(row.annotation_id)} style={{ border: "1px solid #e2e8f0", borderRadius: 8, padding: "8px 10px" }}>
              <div className="app-small app-muted">{String(row.annotation_id)} · {String(row.image_id).slice(0, 14)}…</div>
              <div className="app-small">修正字段：{Object.entries((row.corrections ?? {}) as Record<string, unknown>).map(([k, v]) => `${k}=${String(v)}`).join("；")}</div>
              <div className="app-actions" style={{ marginTop: 6 }}>
                {converted.includes(String(row.annotation_id)) ? (
                  <span className="app-small" style={{ color: "#15803d" }}>✓ 已入评测采样（待复核）</span>
                ) : (
                  <Button variant="secondary" disabled={action.busy} onClick={() => void toEval(row)}>转评测采样</Button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
