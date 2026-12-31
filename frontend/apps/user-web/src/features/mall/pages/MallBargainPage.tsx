import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi, type MallBargainActivity, type MallBargainLaunch } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const LAUNCH_LABEL: Record<string, string> = {
  ongoing: "砍价中",
  success: "已砍到底价",
  expired: "已过期",
  closed: "已关闭",
};

export default function MallBargainPage() {
  const navigate = useNavigate();
  const [activities, setActivities] = useState<MallBargainActivity[]>([]);
  const [mine, setMine] = useState<MallBargainLaunch[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [a, m] = await Promise.all([mallApi.bargainActivities(), mallApi.myBargain()]);
      setActivities(a.items ?? []);
      setMine(m.items ?? []);
    } catch (err) {
      setError(errorText(err, "砍价活动加载失败"));
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function sponsor(activityId: string) {
    setBusy(activityId); setError(""); setNotice("");
    try {
      const launch = await mallApi.sponsorBargain(activityId, `bargain-sp-${activityId}-${Date.now()}`);
      setNotice("发起成功，快邀请好友帮你砍价吧");
      navigate(`/mall/bargain/launch/${launch.id}`);
    } catch (err) {
      setError(errorText(err, "发起砍价失败"));
    } finally { setBusy(""); }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>砍价活动</h1><p>发起砍价并邀请好友助力，最低可砍到底价下单。</p></div>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      <Card title="进行中的砍价活动">
        {loading && !activities.length ? <Spinner /> : activities.length ? (
          <div className="app-list">
            {activities.map((activity) => (
              <div className="app-list-item" key={activity.id}>
                <div className="app-list-main">
                  <strong>{activity.product?.title ?? activity.id} {activity.live ? null : <Badge>未开始</Badge>}</strong>
                  <p className="app-small app-muted">
                    起始价 ¥{activity.start_price.toFixed(2)} · 底价 ¥{activity.floor_price.toFixed(2)}
                    {" · "}单次可砍 ¥{activity.knife_min_amount.toFixed(2)}~¥{activity.knife_max_amount.toFixed(2)}
                    {" · "}活动至 {formatTime(activity.ends_at)}
                  </p>
                </div>
                <div className="app-actions">
                  <Button variant="secondary" onClick={() => navigate(`/mall/bargain/activity/${activity.id}`)}>详情</Button>
                  <Button disabled={!activity.live || busy === activity.id} onClick={() => void sponsor(activity.id)}>
                    {busy === activity.id ? "发起中..." : "发起砍价"}
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : <Empty>暂无进行中的砍价活动</Empty>}
      </Card>

      <Card title="我的砍价">
        {mine.length ? (
          <div className="app-list">
            {mine.map((launch) => (
              <div className="app-list-item" key={launch.id}>
                <div className="app-list-main">
                  <strong>{launch.bargain?.product?.title ?? "砍价"} · 当前 ¥{launch.current_price.toFixed(2)}</strong>
                  <p className="app-small app-muted">
                    {LAUNCH_LABEL[launch.status] ?? launch.status} · 底价 ¥{(launch.bargain?.floor_price ?? 0).toFixed(2)}
                    {" · "}已助力 {launch.knife_count ?? 0} 人 · 截止 {formatTime(launch.expire_at)}
                  </p>
                </div>
                <Button variant="secondary" onClick={() => navigate(`/mall/bargain/launch/${launch.id}`)}>查看进度</Button>
              </div>
            ))}
          </div>
        ) : <Empty>还没有发起砍价</Empty>}
      </Card>
    </div>
  );
}
