import { SaleBotSocket } from "@salebot/ws-client";
import { useEffect, useState } from "react";
import { Button, Card } from "@salebot/ui";
import { Data, Json, LoadingError, Page, Status, useResource } from "@salebot/ui";

export default function DashboardPage() {
  const resource = useResource<Data>("/admin/dashboard");
  const [wsStatus, setWsStatus] = useState("连接中");
  const [lastEvent, setLastEvent] = useState("暂无事件");
  useEffect(() => {
    const socket = new SaleBotSocket();
    const offStatus = socket.onStatus((status) => setWsStatus(status === "online" ? "已连接" : status === "connecting" ? "连接中" : "已断开"));
    const offAll = socket.on("*", (event) => setLastEvent(event.type || "未知事件"));
    socket.connect();
    return () => { offStatus(); offAll(); socket.close(); };
  }, []);
  const data = resource.data || {};
  return <Page title="运营总览" description="核心运营指标与实时连接状态" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新指标</Button>}>
    <LoadingError loading={resource.loading} error={resource.error} />
    <div className="metric-grid"><div className="metric">WebSocket<strong><Status value={wsStatus === "已连接" ? "online" : wsStatus} /></strong><span>{wsStatus}</span></div>{Object.entries(data).filter(([, value]) => typeof value !== "object").slice(0, 8).map(([key, value]) => <div className="metric" key={key}>{key}<strong>{String(value)}</strong></div>)}</div>
    <div className="two-columns"><Card title="核心指标"><Json value={data} /></Card><Card title="实时事件"><p>最近事件：<Status value={lastEvent} /></p><p className="muted">连接状态由浏览器 WebSocket 实时反馈；断开时请检查后端 8100 端口。</p></Card></div>
  </Page>;
}
