import { useState } from "react";
import { api } from "@salebot/api-client";
import { ActionForm, asItems, Button, Card, Feedback, Input, Json, LoadingError, Page, RecordTable, useAction, useResource, errorText,  type Data } from "@salebot/ui";

function OnlineSamplingCard({ onChanged }: { onChanged: () => void }) {
  const [domain, setDomain] = useState("sales");
  const [limit, setLimit] = useState("10");
  const samples = useResource<Data>("/admin/eval/samples?status=pending_review");
  const action = useAction();
  const [editing, setEditing] = useState<Data | null>(null);
  const [rubric, setRubric] = useState("");
  const [keywords, setKeywords] = useState("");
  const items = (samples.data?.items ?? []) as Data[];

  async function doImport() {
    const result = await action.run(() => api.post<Data>("/admin/eval/samples/import", { domain, limit: Number(limit) || 10 }), "采样完成");
    if (result) await samples.reload();
  }

  async function approve(row: Data) {
    const payload: Data = { action: "approve", rubric: rubric.trim(), expected_keywords: keywords.split(/[，,\s]+/).filter(Boolean) };
    const okResult = await action.run(() => api.post(`/admin/eval/samples/${encodeURIComponent(String(row.id))}/review`, payload), "已复核入集");
    if (okResult) {
      setEditing(null);
      setRubric("");
      setKeywords("");
      await Promise.all([samples.reload(), Promise.resolve(onChanged())]);
    }
  }

  async function discard(row: Data) {
    const okResult = await action.run(() => api.post(`/admin/eval/samples/${encodeURIComponent(String(row.id))}/review`, { action: "discard" }), "已丢弃");
    if (okResult) await samples.reload();
  }

  return (
    <Card
      title="线上采样（W5-4）"
      actions={
        <div className="filters">
          <select value={domain} onChange={(e) => setDomain(e.target.value)} className="sb-input" aria-label="采样域">
            <option value="sales">销售域</option>
            <option value="service">客服域</option>
          </select>
          <Input value={limit} onChange={(e) => setLimit(e.target.value)} placeholder="条数" style={{ width: 64 }} aria-label="采样条数" />
          <Button variant="secondary" disabled={action.busy} onClick={() => void doImport()}>导入采样</Button>
          <Button variant="secondary" onClick={() => void samples.reload()}>刷新</Button>
        </div>
      }
    >
      <Feedback error={action.error} message={action.message} />
      <LoadingError loading={samples.loading} error={samples.error} />
      {!samples.loading && !samples.error && !items.length && <p className="app-small app-muted">暂无待复核采样，点击「导入采样」从线上会话抽样。</p>}
      {!samples.loading && !samples.error && !!items.length && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {items.map((row) => (
            <div key={String(row.id)} style={{ border: "1px solid #e2e8f0", borderRadius: 8, padding: "8px 10px" }}>
              <div className="app-small" style={{ marginBottom: 4 }}>
                <span style={{ padding: "1px 6px", borderRadius: 8, background: "#dcfce7", color: "#15803d", marginRight: 6 }}>已脱敏</span>
                <strong>{String(row.scene ?? "")}</strong>
                {row.prompt_ref ? <span className="app-muted"> · {String(row.prompt_ref)}</span> : null}
              </div>
              <div style={{ lineHeight: 1.6 }}>{String(row.input ?? "")}</div>
              {editing?.id === row.id ? (
                <div style={{ marginTop: 6, display: "flex", flexDirection: "column", gap: 6 }}>
                  <Input value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="期望关键词（逗号分隔，可选）" />
                  <textarea className="sb-input sb-textarea" value={rubric} onChange={(e) => setRubric(e.target.value)} placeholder="评分要点 rubric（可选）" />
                  <div className="app-actions">
                    <Button onClick={() => void approve(row)}>确认入集</Button>
                    <Button variant="secondary" onClick={() => setEditing(null)}>取消</Button>
                  </div>
                </div>
              ) : (
                <div className="app-actions" style={{ marginTop: 6 }}>
                  <Button variant="secondary" onClick={() => { setEditing(row); setRubric(String(row.rubric ?? "")); setKeywords((row.expected_keywords ?? []).join("，")); }}>复核入集</Button>
                  <Button variant="secondary" onClick={() => void discard(row)}>丢弃</Button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
function RegressionCard() {
  const [refA, setRefA] = useState("sales/actor@v1");
  const [refB, setRefB] = useState("sales/actor@v2");
  const [report, setReport] = useState<Data | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function compare() {
    setBusy(true);
    setError("");
    try {
      setReport(await api.get<Data>(`/admin/eval/regression?a=${encodeURIComponent(refA)}&b=${encodeURIComponent(refB)}`));
    } catch (err) {
      setError(errorText(err, "对比失败"));
    } finally {
      setBusy(false);
    }
  }

  const stats = report?.stats as Data | undefined;
  return (
    <Card
      title="回归对比（W5-5）"
      actions={
        <div className="filters">
          <Input value={refA} onChange={(e) => setRefA(e.target.value)} placeholder="版本 A（如 sales/actor@v1）" style={{ width: 180 }} aria-label="版本 A" />
          <Input value={refB} onChange={(e) => setRefB(e.target.value)} placeholder="版本 B（如 sales/actor@v2）" style={{ width: 180 }} aria-label="版本 B" />
          <Button variant="secondary" disabled={busy} onClick={() => void compare()}>配对对比</Button>
        </div>
      }
    >
      <Feedback error={error} message="" />
      {!report && <p className="app-small app-muted">输入两个 prompt 版本，按批量评测成绩做配对 t 检验（正差异 = A 优于 B）。</p>}
      {report && stats?.insufficient && (
        <p className="app-small" style={{ color: "#b45309" }}>
          配对样本不足：{String(stats.n)} 对（需 ≥ {String(stats.min_required)}）。请先用两版本各跑一轮批量评测。
        </p>
      )}
      {report && !stats?.insufficient && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 12 }}>
          {[
            { label: "配对用例", value: `${String(stats?.n ?? 0)} 对` },
            { label: "平均分差 (A-B)", value: String(stats?.mean_diff ?? "—") },
            { label: "t 统计量", value: String(stats?.t_stat ?? "—") },
            { label: "p 值", value: String(stats?.p_value ?? "—") },
            { label: "Cohens d", value: stats?.cohens_d === null || stats?.cohens_d === undefined ? "—" : String(stats?.cohens_d) },
            {
              label: "结论",
              value: stats?.significant ? `差异显著，${String(stats?.better ?? "")} 更优` : "差异不显著",
            },
          ].map((tile) => (
            <div key={tile.label} style={{ border: "1px solid #e2e8f0", borderRadius: 10, padding: "10px 12px", background: "#fff" }}>
              <div className="app-small app-muted">{tile.label}</div>
              <div style={{ fontSize: 18, fontWeight: 700, marginTop: 2 }}>{tile.value}</div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
export function EvalPage() {
  const results = useResource<Data>("/admin/eval/results");
  const scenes = useResource<Data[]>("/admin/eval/scenes");
  const cases = useResource<Data[]>("/admin/eval/cases");
  const history = useResource<Data>("/admin/eval/history");
  const [judgeResult, setJudgeResult] = useState<unknown>(null);
  const [batchRun, setBatchRun] = useState<Data | null>(null);
  const action = useAction();
  async function runBatch() {
    const result = await action.run(() => api.post<Data>("/admin/eval/runs", { case_ids: caseOptions.filter((o) => o.value).map((o) => o.value) }), "批量评测已启动");
    if (!result) return;
    const poll = async () => {
      const detail = await api.get<Data>(`/admin/eval/runs/${encodeURIComponent(result.run_id)}`);
      setBatchRun(detail);
      if (detail.status === "running") setTimeout(() => void poll(), 2000);
    };
    void poll();
  }
  const caseOptions = [{ value: "", label: "默认用例（价格异议）" }, ...asItems(cases.data).map((item) => ({ value: String(item.id), label: `${item.scene_name ?? item.scene ?? ""} · ${item.input}` }))];
  return <Page title="模型评测" description="按场景与用例评测答案，查看关键词命中与合规结论">
    <ActionForm
      title="答案裁判"
      submitLabel="提交评测"
      fields={[
        { name: "case_id", label: "评测用例", type: "select", options: caseOptions, initial: "" },
        { name: "answer", label: "待评测答案", type: "textarea", required: true },
      ]}
      onSubmit={(values) => api.post("/admin/eval/judge", values)}
      onSuccess={(result) => { setJudgeResult(result); void results.reload(); void history.reload(); }}
    />
    <div className="two-columns"><ActionForm title="新增评测用例" submitLabel="保存用例" fields={[{ name: "scene", label: "场景 ID", initial: "sales_price" }, { name: "input", label: "客户输入", required: true }, { name: "reference_answer", label: "参考答案（可选）" }, { name: "rubric", label: "评分要点", type: "textarea" }]} onSubmit={(values) => api.post("/admin/eval/cases", { ...values, expected_keywords: values.input.split(/[，,\s]+/).filter(Boolean).slice(0, 3) })} onSuccess={() => cases.reload()} /><Card title="批量评测" actions={<Button disabled={action.busy || !caseOptions.length} onClick={() => void runBatch()}>运行全部用例</Button>}><Feedback error={action.error} message={action.message} />{batchRun ? <Json value={{ run_id: batchRun.run_id, status: batchRun.status, finished: batchRun.finished, total: batchRun.total, results: batchRun.results }} /> : <p>点击按钮使用当前模型批量生成并评分。</p>}</Card></div>
    <OnlineSamplingCard onChanged={() => void cases.reload()} />
    <RegressionCard />
    {judgeResult !== null && <Card title="本次裁判结果"><Json value={judgeResult} /></Card>}
    <div className="two-columns"><Card title="评测场景"><LoadingError loading={scenes.loading} error={scenes.error} />{!scenes.loading && !scenes.error && <RecordTable items={asItems(scenes.data)} columns={[{ key: "id", label: "场景 ID" }, { key: "name", label: "场景名称" }, { key: "case_count", label: "用例数" }, { key: "description", label: "说明" }]} />}</Card><Card title="评测用例" actions={<Button variant="secondary" onClick={() => void cases.reload()}>刷新</Button>}><LoadingError loading={cases.loading} error={cases.error} />{!cases.loading && !cases.error && <RecordTable items={asItems(cases.data)} columns={[{ key: "id", label: "用例" }, { key: "scene_name", label: "场景" }, { key: "input", label: "输入" }, { key: "expected_keywords", label: "期望关键词", render: (row) => <Json value={row.expected_keywords} compact /> }]} />}</Card></div>
    <div className="two-columns"><Card title="最新评测结果"><LoadingError loading={results.loading} error={results.error} />{!results.loading && !results.error && <Json value={results.data} />}</Card><Card title="评测聚合"><LoadingError loading={history.loading} error={history.error} />{!history.loading && !history.error && <Json value={history.data} />}</Card></div>
  </Page>;
}
