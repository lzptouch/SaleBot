import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, DataTable, Spinner } from "@salebot/ui";
import { api } from "@salebot/api-client";
import { ErrorMessage, StatusBadge, SuccessMessage, errorText, formatTime, type AnyRecord } from "../../../shared/message";

export default function QueuePage() {
  const [queue, setQueue] = useState<AnyRecord[]>([]);
  const [agents, setAgents] = useState<AnyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [accepting, setAccepting] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [queueData, agentData] = await Promise.all([api.get<AnyRecord[]>("/agent/queue"), api.get<AnyRecord[]>("/agent/online-agents")]);
      setQueue(queueData); setAgents(agentData);
    } catch (err) {
      setError(errorText(err, "排队信息加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function accept(taskId: string) {
    setAccepting(taskId); setError(""); setNotice("");
    try {
      await api.post(`/agent/tasks/${taskId}/accept`, {});
      setNotice("任务接入成功，请前往工作台回复客户");
      await load();
    } catch (err) {
      setError(errorText(err, "任务接入失败"));
    } finally {
      setAccepting("");
    }
  }

  return (
    <div>
      <div className="app-page-title"><div><h1>排队与客服状态</h1><p>查看等待接入的任务，并合理分配当前工作量。</p></div><Button variant="secondary" onClick={() => void load()} disabled={loading}>刷新</Button></div>
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      <div className="queue-banner"><span>当前等待任务</span><strong>{queue.length}</strong></div>
      {notice && <Link to="/inbox" className="app-link">进入工作台处理已接入任务 →</Link>}
      <Card title="等待队列">
        {loading ? <Spinner /> : <DataTable headers={["任务编号", "业务", "队列", "优先级", "进入时间", "操作"]} rows={queue.map((item) => [item.task_id, item.domain === "sales" ? "销售顾问" : "在线客服", item.queue_name, item.priority_score ?? item.priority, formatTime(item.enqueue_time), <Button key={item.id} disabled={accepting === item.task_id} onClick={() => void accept(item.task_id)}>{accepting === item.task_id ? "接入中…" : "接受任务"}</Button>])} />}
      </Card>
      <Card title="客服在线情况">
        {loading ? <Spinner /> : <DataTable headers={["客服", "工号", "状态", "当前接待量"]} rows={agents.map((agent) => [agent.display_name, agent.work_no || "—", <StatusBadge key={agent.id} value={agent.presence} />, agent.current_load])} />}
      </Card>
    </div>
  );
}
