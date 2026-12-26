import { useCallback, useEffect, useState } from "react";
import { Button, Card, Spinner } from "@salebot/ui";
import { api } from "@salebot/api-client";
import { ErrorMessage, errorText, type AnyRecord } from "../../../shared/message";

export default function PerformancePage() {
  const [data, setData] = useState<AnyRecord | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      setData(await api.get("/agent/performance"));
    } catch (err) {
      setError(errorText(err, "绩效数据加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);
  const completion = data?.sessions ? `${Math.round((data.closed / data.sessions) * 100)}%` : "0%";

  return <div><div className="app-page-title"><div><h1>我的绩效</h1><p>查看接待量、完成情况和客户满意度。</p></div><Button variant="secondary" onClick={() => void load()} disabled={loading}>刷新</Button></div><ErrorMessage>{error}</ErrorMessage>{loading ? <Spinner label="正在统计绩效…" /> : data && <><div className="app-grid-4"><Card><div className="stat-card"><span className="app-muted">累计接入任务</span><strong>{data.accepted}</strong><span>次</span></div></Card><Card><div className="stat-card"><span className="app-muted">接待会话</span><strong>{data.sessions}</strong><span>个</span></div></Card><Card><div className="stat-card"><span className="app-muted">已结束会话</span><strong>{data.closed}</strong><span>完成率 {completion}</span></div></Card><Card><div className="stat-card"><span className="app-muted">平均满意度</span><strong>{data.avg_csat}</strong><span>满分 5 分</span></div></Card></div><Card title="工作质量提示"><p>当前拒接任务 <strong>{data.decline_count}</strong> 次。及时接入排队任务、完整填写结束结论，有助于保持稳定的服务质量。</p></Card><FollowUpsCard /></>}</div>;
}

function FollowUpsCard() {
  const [items, setItems] = useState<AnyRecord[]>([]);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try { setItems(await api.get<AnyRecord[]>("/agent/followups")); } catch (err) { setError(errorText(err, "跟进任务加载失败")); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function done(id: string) {
    try { await api.post(`/agent/followups/${encodeURIComponent(id)}/done`, {}); await load(); } catch (err) { setError(errorText(err, "完成失败")); }
  }
  return <Card title="我的销售跟进任务"><ErrorMessage>{error}</ErrorMessage>{items.length ? items.map((item) => <div className="app-list-item" key={item.id}><div><strong>{item.title}</strong><p>客户 {item.account_id} · {item.due_at ? new Date(item.due_at).toLocaleString("zh-CN") : "待安排"}</p></div><Button variant="secondary" onClick={() => void done(item.id)}>标记完成</Button></div>) : <p className="app-muted">暂无待办跟进任务</p>}</Card>;
}
