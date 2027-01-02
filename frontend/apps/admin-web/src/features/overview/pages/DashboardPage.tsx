import { SaleBotSocket } from "@salebot/ws-client";
import { useEffect, useState } from "react";
import { Button, Card } from "@salebot/ui";
import { Data, Json, LoadingError, Page, Status, useResource } from "@salebot/ui";

const METRICS: Array<{ key: string; label: string; hint: string }> = [
  { key: "users", label: "用户总数", hint: "C 端注册账号" },
  { key: "agents", label: "客服坐席", hint: "客服团队人数" },
  { key: "reviewers", label: "审核员", hint: "内容审核团队" },
  { key: "service_sessions", label: "客服会话", hint: "累计接待会话" },
  { key: "active_sessions", label: "活跃会话", hint: "当前进行中" },
  { key: "pending_candidates", label: "待审候选", hint: "等待人工审核" },
  { key: "open_tickets", label: "未结工单", hint: "待跟进处理" },
  { key: "avg_csat", label: "平均满意度", hint: "满分 5.0 分" },
];

function metricValue(value: unknown) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return Number.isInteger(value) ? value : value.toFixed(1);
  return String(value);
}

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
    <div className="metric-grid dashboard-metrics">
      {METRICS.map((metric) => (
        <div className="metric" key={metric.key}>
          <span className="metric-label">{metric.label}</span>
          <strong>{metricValue(data[metric.key])}</strong>
          <span className="metric-hint">{metric.hint}</span>
        </div>
      ))}
    </div>
    <div className="two-columns">
      <Card title="实时事件" actions={<Status value={wsStatus === "已连接" ? "online" : wsStatus === "连接中" ? "pending" : "offline"} />}>
        <div className="live-event">
          <span className={`live-dot ${wsStatus === "已连接" ? "is-online" : ""}`} aria-hidden="true" />
          <div>
            <strong>{wsStatus}</strong>
            <p className="muted">最近事件：{lastEvent}</p>
          </div>
        </div>
        <p className="muted live-note">连接状态由浏览器 WebSocket 实时反馈；断开时请检查后端服务与网络连接。</p>
      </Card>
      <Card title="接口数据详情"><Json value={data} /></Card>
    </div>
  </Page>;
}
