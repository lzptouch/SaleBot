import { useState } from "react";
import { api } from "@salebot/api-client";
import { ActionForm, asItems, Button, Card, Feedback, Field, Input, Json, LoadingError, Page, RecordTable, Status, time, useAction, useResource,  type Data } from "@salebot/ui";
export function AssignmentPage() {
  const strategy = useResource<Data>("/admin/assignments/strategy");
  const load = useResource<Data[]>("/admin/assignments/load");
  const records = useResource<Data[]>("/admin/assignments");
  const stats = useResource<Data>("/admin/assignments/stats");
  const action = useAction();
  const [sessionId, setSessionId] = useState("");
  const [targetId, setTargetId] = useState("");
  const current = strategy.data?.strategy ?? {};

  async function reassign() {
    const result = await action.run(() => api.post(`/admin/assignments/${encodeURIComponent(sessionId)}/reassign`, { target_id: targetId }), "改派完成");
    if (result) { await load.reload(); await records.reload(); await stats.reload(); }
  }

  return <Page title="分配管理" description="按 load / idle / decline 加权打分分配客服，可在线调整权重并手工改派" actions={<Button variant="secondary" onClick={() => { void load.reload(); void records.reload(); void stats.reload(); }}>刷新</Button>}>
    <Card title="策略概览"><LoadingError loading={stats.loading} error={stats.error} />{stats.data && <div className="metric-grid">
      <div className="metric">分配总数<strong>{stats.data.total ?? 0}</strong></div>
      <div className="metric">接受率<strong>{stats.data.accept_rate ?? 0}</strong></div>
      <div className="metric">策略版本<strong>{stats.data.policy_version ?? "—"}</strong></div>
    </div>}</Card>
    <ActionForm
      key={String(strategy.data?.version ?? 0)}
      title="分配权重"
      submitLabel="保存策略"
      fields={[
        { name: "load_weight", label: "负载权重", type: "number", initial: String(current.load_weight ?? 0.5) },
        { name: "idle_weight", label: "空闲权重", type: "number", initial: String(current.idle_weight ?? 0.3) },
        { name: "decline_weight", label: "拒接权重", type: "number", initial: String(current.decline_weight ?? 0.2) },
        { name: "jitter", label: "随机扰动", type: "number", initial: String(current.jitter ?? 0.05) },
        { name: "idle_cap_seconds", label: "空闲封顶(秒)", type: "number", initial: String(current.idle_cap_seconds ?? 600) },
      ]}
      onSubmit={(values) => api.put("/admin/assignments/strategy", {
        load_weight: Number(values.load_weight),
        idle_weight: Number(values.idle_weight),
        decline_weight: Number(values.decline_weight),
        jitter: Number(values.jitter),
        idle_cap_seconds: Number(values.idle_cap_seconds),
      })}
      onSuccess={() => strategy.reload()}
    />
    <Card title="客服负载" actions={<Button variant="secondary" onClick={() => void load.reload()}>刷新</Button>}>
      <LoadingError loading={load.loading} error={load.error} />
      {!load.loading && !load.error && <RecordTable items={asItems(load.data)} columns={[
        { key: "display_name", label: "客服" },
        { key: "presence", label: "在线态", render: (row) => <Status value={row.presence} /> },
        { key: "load", label: "进行中", render: (row) => `${row.load ?? 0} / ${row.capacity ?? 0}` },
        { key: "idle_seconds", label: "空闲秒" },
        { key: "decline_count", label: "拒接次数" },
        { key: "score", label: "综合得分" },
      ]} />}
    </Card>
    <Card title="手工改派">
      <Feedback error={action.error} message={action.message} />
      <div className="filters">
        <Field label="客服会话 ID"><Input value={sessionId} onChange={(e) => setSessionId(e.target.value)} placeholder="sess_..." /></Field>
        <Field label="目标客服 ID"><Input value={targetId} onChange={(e) => setTargetId(e.target.value)} placeholder="acc_..." /></Field>
        <Button disabled={action.busy || !sessionId.trim() || !targetId.trim()} onClick={() => void reassign()}>改派</Button>
      </div>
    </Card>
    <Card title="分配记录" actions={<Button variant="secondary" onClick={() => void records.reload()}>刷新</Button>}>
      <LoadingError loading={records.loading} error={records.error} />
      {!records.loading && !records.error && <RecordTable items={asItems(records.data)} columns={[
        { key: "created_at", label: "时间", render: (row) => time(row.created_at) },
        { key: "task_id", label: "任务" },
        { key: "mode", label: "方式" },
        { key: "result", label: "结果", render: (row) => <Status value={row.result} /> },
        { key: "policy_version", label: "策略版本" },
        { key: "scores", label: "打分快照", render: (row) => <Json value={row.scores} compact /> },
      ]} />}
    </Card>
  </Page>;
}
