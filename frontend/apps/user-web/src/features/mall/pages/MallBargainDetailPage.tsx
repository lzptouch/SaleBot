import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi, type MallBargainActivity } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

export default function MallBargainDetailPage() {
  const { bargainId = "" } = useParams();
  const navigate = useNavigate();
  const [activity, setActivity] = useState<MallBargainActivity | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setActivity(await mallApi.bargainActivity(bargainId));
    } catch (err) {
      setError(errorText(err, "砍价活动加载失败"));
    } finally { setLoading(false); }
  }, [bargainId]);

  useEffect(() => { void load(); }, [load]);

  async function sponsor() {
    setBusy(true); setError(""); setNotice("");
    try {
      const launch = await mallApi.sponsorBargain(bargainId, `bargain-sp-${bargainId}-${Date.now()}`);
      setNotice("发起成功，快邀请好友帮你砍价吧");
      navigate(`/mall/bargain/launch/${launch.id}`);
    } catch (err) {
      setError(errorText(err, "发起砍价失败"));
    } finally { setBusy(false); }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>砍价活动详情</h1><p>好友助力一次即可砍价，砍到底价后可下单。</p></div>
        <Button variant="secondary" onClick={() => navigate("/mall/bargain")}>返回列表</Button>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>
      {loading && !activity ? <Spinner /> : activity ? (
        <Card title={activity.product?.title ?? "砍价活动"}>
          <div className="app-stack">
            <p>
              起始价 <strong>¥{activity.start_price.toFixed(2)}</strong> · 底价 <strong>¥{activity.floor_price.toFixed(2)}</strong>
            </p>
            <p className="app-small app-muted">
              单次助力 ¥{activity.knife_min_amount.toFixed(2)} ~ ¥{activity.knife_max_amount.toFixed(2)} · 每人最多发起 {activity.limit_count || "不限"} 次
              {" · "}活动时间 {formatTime(activity.starts_at)} ~ {formatTime(activity.ends_at)}
            </p>
            <p className="app-small app-muted">已有 {activity.success_count ?? 0} 人砍到底价</p>
            <div>
              <Button disabled={!activity.live || busy} onClick={() => void sponsor()}>
                {busy ? "发起中..." : activity.live ? "免费发起砍价" : "活动未开始或已结束"}
              </Button>
            </div>
          </div>
        </Card>
      ) : <Empty>活动不存在</Empty>}
    </div>
  );
}
