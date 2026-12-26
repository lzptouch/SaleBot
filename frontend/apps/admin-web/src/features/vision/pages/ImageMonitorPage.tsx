import { useState } from "react";
import { api } from "@salebot/api-client";
import { asItems, Button, Card, Feedback, Field, Input, Json, LoadingError, Page, RecordTable, useAction, useResource,  type Data } from "@salebot/ui";
export function ImageMonitorPage() {
  const overview = useResource<Data>("/admin/images/monitor/overview");
  const load = useResource<Data>("/admin/images/monitor/load");
  const probes = useResource<Data[]>("/admin/images/monitor/probes");
  const errors = useResource<Data>("/admin/images/monitor/errors?limit=20");
  const [probeResult, setProbeResult] = useState<Data[] | null>(null);
  const [cachePrefix, setCachePrefix] = useState("smoke");
  const [action, setAction] = useState<Record<string, boolean>>({});
  const op = useAction();
  async function runProbes() {
    const res = await op.run(() => api.post<Data[]>("/admin/images/monitor/probes/run", {}), "探针执行完成");
    if (res) setProbeResult(res);
  }
  async function simulate() {
    const res = await op.run(() => api.post<Data>("/admin/images/monitor/simulate", { call_llm: false }), "模拟请求完成（默认不调模型、不落库）");
    if (res) setProbeResult([res as unknown as Data]);
  }
  async function toggle(key: string) {
    const next = !action[key];
    setAction({ ...action, [key]: next });
    await op.run(() => api.post("/admin/images/monitor/switches", { [key]: next }), `开关 ${key} 已更新`);
    await overview.reload();
  }
  const metrics = overview.data ?? {};
  const stages = (metrics.stages ?? {}) as Record<string, { avg?: number; p95?: number }>;
  return <Page title="图像运行监控" description="舱壁水位、分阶段耗时、依赖探针、错误明细与运行时开关" actions={<Button variant="secondary" onClick={() => { void overview.reload(); void load.reload(); void errors.reload(); }}>全部刷新</Button>}>
    <Feedback error={op.error} message={op.message} />
    <div className="metric-grid">
      <div className="metric">累计请求<strong>{String(metrics.requests_total ?? 0)}</strong></div>
      <div className="metric">成功率<strong>{metrics.success_rate != null ? `${(Number(metrics.success_rate) * 100).toFixed(1)}%` : "—"}</strong></div>
      <div className="metric">截断次数<strong>{String(metrics.truncated_total ?? 0)}</strong></div>
      <div className="metric">内容键命中<strong>{String(metrics.content_key_hit ?? 0)}</strong></div>
    </div>
    <Card title="并发舱壁"><LoadingError loading={load.loading} error={load.error} />
      <RecordTable items={asItems(load.data?.bulkheads)} columns={[{ key: "name", label: "舱壁" }, { key: "limit", label: "上限" }, { key: "in_flight", label: "在飞" }, { key: "rejected", label: "拒绝次数" }]} />
    </Card>
    <Card title="阶段耗时（秒）"><Json value={stages} /></Card>
    <Card title="依赖探针" actions={<Button disabled={op.busy} onClick={() => void runProbes()}>执行探针</Button>}>
      <RecordTable items={asItems(probes.data)} columns={[{ key: "name", label: "探针" }, { key: "type", label: "类型" }]} />
      {probeResult && <Json value={probeResult} />}
    </Card>
    <div className="two-columns">
      <Card title="错误明细"><LoadingError loading={errors.loading} error={errors.error} /><Json value={errors.data?.items} /></Card>
      <Card title="模拟与开关">
        <p className="app-small">模拟请求走真实预处理与工作流，默认不调 LLM、不落库。</p>
        <Button disabled={op.busy} onClick={() => void simulate()}>执行 dry-run 模拟</Button>
        <div className="toolbar"><Field label="缓存前缀"><Input aria-label="缓存前缀" value={cachePrefix} onChange={(e) => setCachePrefix(e.target.value)} placeholder="至少 4 个字符" /></Field><Button variant="secondary" disabled={op.busy || cachePrefix.trim().length < 4} onClick={() => void op.run(() => api.post("/admin/images/cache/purge", { image_id_prefix: cachePrefix.trim() }), "图像缓存已清理")}>清理结果缓存</Button></div>
        <div className="toolbar"><Button variant="secondary" onClick={() => void toggle("cache_enabled")}>切换结果缓存</Button><Button variant="secondary" onClick={() => void toggle("fail_cooldown_enabled")}>切换失败冷却</Button><Button variant="danger" onClick={() => void toggle("persist_enabled")}>切换落库</Button></div>
        <Json value={metrics.switches} />
      </Card>
    </div>
  </Page>;
}

