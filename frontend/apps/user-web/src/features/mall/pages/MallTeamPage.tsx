import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi, type MallTeamActivity, type MallTeamFound } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

export default function MallTeamPage() {
  const navigate = useNavigate();
  const [activities, setActivities] = useState<MallTeamActivity[]>([]);
  const [mine, setMine] = useState<MallTeamFound[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [a, m] = await Promise.all([mallApi.teamActivities(), mallApi.myTeam()]);
      setActivities(a.items ?? []);
      setMine(m.items ?? []);
    } catch (err) {
      setError(errorText(err, "拼团活动加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function open(activityId: string) {
    setBusy(activityId); setError(""); setNotice("");
    try {
      const result = await mallApi.createTeamOrder({
        mode: "open", activity_id: activityId, request_id: `team-open-${activityId}-${Date.now()}`,
      });
      setNotice("开团成功，请在 30 分钟内完成支付");
      navigate(`/mall/orders/${result.order.id}`);
    } catch (err) {
      setError(errorText(err, "开团失败"));
    } finally { setBusy(""); }
  }

  async function join(foundId: string) {
    setBusy(foundId); setError(""); setNotice("");
    try {
      const result = await mallApi.createTeamOrder({
        mode: "join", found_id: foundId, request_id: `team-join-${foundId}-${Date.now()}`,
      });
      setNotice("参团成功，请在 30 分钟内完成支付");
      navigate(`/mall/orders/${result.order.id}`);
    } catch (err) {
      setError(errorText(err, "参团失败"));
    } finally { setBusy(""); }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>拼团活动</h1><p>开团或加入好友的团，人满即成团，未成团将自动退款。</p></div>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      <Card title="进行中的拼团">
        {loading && !activities.length ? <Spinner /> : activities.length ? (
          <div className="app-list">
            {activities.map((activity) => (
              <div className="app-list-item" key={activity.id}>
                <div className="app-list-main">
                  <strong>{activity.product?.title ?? activity.id} {activity.live ? null : <Badge>未开始</Badge>}</strong>
                  <p className="app-small app-muted">
                    拼团价 ¥{activity.team_price.toFixed(2)} · {activity.people_num} 人成团 · 剩余 {activity.remaining_stock} 件
                    {" · "}活动至 {formatTime(activity.ends_at)}
                  </p>
                  {!!activity.open_founds?.length && (
                    <div className="app-actions" style={{ marginTop: 8 }}>
                      {activity.open_founds.slice(0, 4).map((found) => (
                        <Button key={found.id} variant="secondary" disabled={busy === found.id} onClick={() => void join(found.id)}>
                          {busy === found.id ? "参团中..." : `参团 · 还差 ${Math.max(0, found.need - found.joined)} 人`}
                        </Button>
                      ))}
                    </div>
                  )}
                </div>
                <Button disabled={!activity.live || activity.remaining_stock <= 0 || busy === activity.id} onClick={() => void open(activity.id)}>
                  {busy === activity.id ? "开团中..." : activity.remaining_stock <= 0 ? "已抢完" : "我要开团"}
                </Button>
              </div>
            ))}
          </div>
        ) : <Empty>暂无进行中的拼团活动</Empty>}
      </Card>

      <Card title="我的拼团">
        {mine.length ? (
          <div className="app-list">
            {mine.map((found) => (
              <div className="app-list-item" key={found.id}>
                <div className="app-list-main">
                  <strong>{found.activity?.product?.title ?? "拼团"} · 还差 {found.remaining ?? 0} 人</strong>
                  <p className="app-small app-muted">
                    状态：{found.status === "open" ? "拼团中" : found.status === "success" ? "已成团" : found.status === "failed" ? "未成团（已退款）" : "已关闭"}
                    {" · "}已支付 {(found.paid_count ?? 0)}/{found.need} 人 · 截止 {formatTime(found.expire_at)}
                  </p>
                </div>
                <Button variant="secondary" onClick={() => navigate(`/mall/team/found/${found.id}`)}>查看进度</Button>
              </div>
            ))}
          </div>
        ) : <Empty>还没有参与拼团</Empty>}
      </Card>
    </div>
  );
}
