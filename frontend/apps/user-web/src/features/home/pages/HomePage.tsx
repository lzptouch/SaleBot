import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import { api } from "@salebot/api-client";
import type { ServiceSession } from "@salebot/types";
import { ErrorMessage, StatusBadge, errorText, formatTime, type AnyRecord } from "../../../shared/message";

export default function HomePage() {
  const [data, setData] = useState<{ sales_threads: AnyRecord[]; service_sessions: ServiceSession[]; notices: AnyRecord[] } | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    setError("");
    try {
      setData(await api.get("/user/overview"));
    } catch (err) {
      setError(errorText(err, "首页数据加载失败"));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, []);

  const activeSessions = data?.service_sessions.filter((item) => item.status === "active") ?? [];
  return (
    <div>
      <div className="app-page-title">
        <div><h1>您好，欢迎使用 SaleBot</h1><p>无论是挑选商品，还是解决售后问题，我们都在这里。</p></div>
        <Button variant="secondary" onClick={() => void load()} disabled={loading}>刷新</Button>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <div className="app-grid-2">
        <Link to="/messages" className="sb-card app-entry">
          <span className="app-entry-icon">讯</span><h2>消息中心</h2>
          <p>销售顾问与在线客服合并入口：了解商品、比较方案、咨询订单与售后，并接收每日热销推荐。</p>
        </Link>
        <Link to="/mall" className="sb-card app-entry">
          <span className="app-entry-icon">购</span><h2>商城</h2>
          <p>浏览商品、加入购物车、下单支付，全流程在线完成。</p>
        </Link>
      </div>
      {loading && !data ? <Spinner label="正在加载您的主页…" /> : data && <>
        <div className="app-grid-2">
          <Card title="进行中的会话" actions={<Badge tone="green">{activeSessions.length + data.sales_threads.filter((item) => item.status !== "closed").length} 个</Badge>}>
            <div className="app-list">
              {data.sales_threads.filter((item) => item.status !== "closed").map((thread) => (
                <Link to="/messages" className="app-list-item app-link" key={thread.thread_id}>
                  <div className="app-list-main"><strong>销售顾问会话</strong><p>{thread.last_message || "继续咨询商品与购买方案"}</p></div>
                  <span className="app-small">{formatTime(thread.last_message_at ?? thread.updated_at)}</span>
                </Link>
              ))}
              {activeSessions.map((session) => (
                <Link to="/messages?tab=service" className="app-list-item app-link" key={session.id}>
                  <div className="app-list-main"><strong>在线客服</strong><p>会话编号：{session.id}</p></div>
                  <StatusBadge value={session.stage} />
                </Link>
              ))}
              {!activeSessions.length && !data.sales_threads.some((item) => item.status !== "closed") && <Empty>暂无进行中的会话，从上方入口开始咨询</Empty>}
            </div>
          </Card>
          <Card title="历史客服会话" actions={<Link to="/messages?tab=service" className="app-link">查看全部</Link>}>
            <div className="app-list">
              {data.service_sessions.slice(0, 4).map((session) => <div className="app-list-item" key={session.id}><div className="app-list-main"><strong>{session.id}</strong><p>{formatTime(session.last_active)}</p></div><StatusBadge value={session.status} /></div>)}
              {!data.service_sessions.length && <Empty>还没有客服会话</Empty>}
            </div>
          </Card>
        </div>
        <Card title="最新公告">
          {data.notices.length ? data.notices.map((notice) => <article className="notice" key={notice.id}><h3>{notice.title} <Badge>{notice.level === "important" ? "重要" : "公告"}</Badge></h3><p>{notice.content}</p><div className="app-small app-muted">{formatTime(notice.published_at ?? notice.created_at)}</div></article>) : <Empty>暂无公告</Empty>}
        </Card>
      </>}
    </div>
  );
}
