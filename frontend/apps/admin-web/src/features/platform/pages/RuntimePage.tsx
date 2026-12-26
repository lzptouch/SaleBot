import { useState } from "react";
import { api } from "@salebot/api-client";
import { asItems, Button, Card, Feedback, Json, LoadingError, Page, RecordTable, ResourceCard, Status, useAction, useResource,  type Data } from "@salebot/ui";
export function RuntimePage() {
  const health = useResource<Data[]>("/admin/llm/health");
  const usage = useResource<Data[]>("/admin/llm/usage");
  const action = useAction();
  const [testResult, setTestResult] = useState<Data | null>(null);
  async function testLlm() {
    const result = await action.run(() => api.post<Data>("/admin/llm/test", { scene: "test", text: "请回复 ok" }), "连通性检查完成");
    if (result) { setTestResult(result); await health.reload(); await usage.reload(); }
  }
  return <Page title="系统运行态" description="WebSocket、队列、LLM provider 健康与用量状态">
    <div className="two-columns"><ResourceCard title="运行状态 /admin/runtime" path="/admin/runtime" /><ResourceCard title="队列状态 /admin/queues" path="/admin/queues" /></div>
    <Feedback error={action.error} message={action.message} />
    <Card title="LLM Provider 健康" actions={<><Button variant="secondary" onClick={() => void health.reload()}>刷新</Button><Button disabled={action.busy} onClick={() => void testLlm()}>连通性测试</Button></>}>
      <LoadingError loading={health.loading} error={health.error} />
      {!health.loading && !health.error && <RecordTable items={asItems(health.data)} columns={[{ key: "name", label: "Provider" }, { key: "model", label: "模型" }, { key: "priority", label: "优先级" }, { key: "available", label: "可用", render: (row) => <Status value={row.available ? "online" : "offline"} /> }, { key: "consecutive_failures", label: "连续失败" }, { key: "p95_latency_ms", label: "P95(ms)" }]} />}
    </Card>
    {testResult && <Card title="连通性结果"><Json value={testResult} /></Card>}
    <Card title="LLM 用量" actions={<Button variant="secondary" onClick={() => void usage.reload()}>刷新</Button>}>
      <LoadingError loading={usage.loading} error={usage.error} />
      {!usage.loading && !usage.error && <RecordTable items={asItems(usage.data)} columns={[{ key: "created_at", label: "时间" }, { key: "scene", label: "场景" }, { key: "provider", label: "Provider" }, { key: "input_tokens", label: "输入 Token" }, { key: "output_tokens", label: "输出 Token" }, { key: "latency_ms", label: "耗时(ms)" }]} />}
    </Card>
  </Page>;
}

