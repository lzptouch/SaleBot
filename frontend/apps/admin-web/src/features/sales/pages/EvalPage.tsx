import { useState } from "react";
import { api } from "@salebot/api-client";
import { ActionForm, asItems, Button, Card, Feedback, Json, LoadingError, Page, RecordTable, useAction, useResource,  type Data } from "@salebot/ui";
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
    {judgeResult !== null && <Card title="本次裁判结果"><Json value={judgeResult} /></Card>}
    <div className="two-columns"><Card title="评测场景"><LoadingError loading={scenes.loading} error={scenes.error} />{!scenes.loading && !scenes.error && <RecordTable items={asItems(scenes.data)} columns={[{ key: "id", label: "场景 ID" }, { key: "name", label: "场景名称" }, { key: "case_count", label: "用例数" }, { key: "description", label: "说明" }]} />}</Card><Card title="评测用例" actions={<Button variant="secondary" onClick={() => void cases.reload()}>刷新</Button>}><LoadingError loading={cases.loading} error={cases.error} />{!cases.loading && !cases.error && <RecordTable items={asItems(cases.data)} columns={[{ key: "id", label: "用例" }, { key: "scene_name", label: "场景" }, { key: "input", label: "输入" }, { key: "expected_keywords", label: "期望关键词", render: (row) => <Json value={row.expected_keywords} /> }]} />}</Card></div>
    <div className="two-columns"><Card title="最新评测结果"><LoadingError loading={results.loading} error={results.error} />{!results.loading && !results.error && <Json value={results.data} />}</Card><Card title="评测聚合"><LoadingError loading={history.loading} error={history.error} />{!history.loading && !history.error && <Json value={history.data} />}</Card></div>
  </Page>;
}

