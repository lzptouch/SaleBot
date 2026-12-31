import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Badge, Button, Card, Spinner } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import { mallApi, type MallBargainLaunch } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const STATUS_LABEL: Record<string, string> = {
  ongoing: "砍价中",
  success: "已砍到底价",
  expired: "已过期",
  closed: "已关闭",
};

export default function MallBargainLaunchPage() {
  const { launchId = "" } = useParams();
  const navigate = useNavigate();
  const { account } = useAuth();
  const [launch, setLaunch] = useState<MallBargainLaunch | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setLaunch(await mallApi.bargainLaunch(launchId));
    } catch (err) {
      setError(errorText(err, "砍价进度加载失败"));
    } finally { setLoading(false); }
  }, [launchId]);

  useEffect(() => { void load(); }, [load]);

  async function knife() {
    setBusy("knife"); setError(""); setNotice("");
    try {
      const result = await mallApi.knifeBargain(launchId);
      setNotice(`助力成功，砍掉 ¥${(result.cut_amount ?? 0).toFixed(2)}`);
      setLaunch(result);
    } catch (err) {
      setError(errorText(err, "助力失败"));
    } finally { setBusy(""); }
  }

  async function close() {
    setBusy("close"); setError(""); setNotice("");
    try {
      setLaunch(await mallApi.closeBargainLaunch(launchId));
      setNotice("已关闭本次砍价");
    } catch (err) {
      setError(errorText(err, "关闭失败"));
    } finally { setBusy(""); }
  }

  async function order() {
    setBusy("order"); setError(""); setNotice("");
    try {
      const result = await mallApi.createBargainOrder({
        launch_id: launchId, request_id: `bargain-order-${launchId}-${Date.now()}`,
      });
      navigate(`/mall/orders/${result.order.id}`);
    } catch (err) {
      setError(errorText(err, "下单失败"));
    } finally { setBusy(""); }
  }

  const mine = !!account && launch?.account_id === account.id;

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>砍价进度</h1><p>同一好友只能助力一次，砍到底价后即可下单。</p></div>
        <Button variant="secondary" onClick={() => navigate("/mall/bargain")}>返回砍价列表</Button>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>
      {loading && !launch ? <Spinner /> : launch ? (
        <>
          <Card
            title={launch.bargain?.product?.title ?? "砍价进度"}
            actions={<Badge tone={launch.status === "success" ? "green" : launch.status === "ongoing" ? "blue" : "default"}>{STATUS_LABEL[launch.status] ?? launch.status}</Badge>}
          >
            <div className="app-stack">
              <p>
                当前价 <strong>¥{launch.current_price.toFixed(2)}</strong>
                {" · "}底价 <strong>¥{(launch.bargain?.floor_price ?? 0).toFixed(2)}</strong>
                {" · "}还差 <strong>¥{(launch.remaining_amount ?? 0).toFixed(2)}</strong>
              </p>
              <p className="app-small app-muted">截止时间：{formatTime(launch.expire_at)} · 已助力 {launch.knife_count ?? 0} 人</p>
              <div className="app-actions">
                {!mine && launch.status === "ongoing" && (
                  <Button disabled={busy === "knife"} onClick={() => void knife()}>{busy === "knife" ? "助力中..." : "帮 TA 砍一刀"}</Button>
                )}
                {mine && launch.status === "ongoing" && (
                  <Button variant="secondary" disabled={busy === "close"} onClick={() => void close()}>{busy === "close" ? "关闭中..." : "关闭砍价"}</Button>
                )}
                {mine && launch.status === "success" && (
                  <Button disabled={busy === "order"} onClick={() => void order()}>{busy === "order" ? "下单中..." : "按底价下单"}</Button>
                )}
                {!mine && launch.status === "success" && <Badge tone="green">已砍到底价，等待发起人下单</Badge>}
              </div>
              {mine && (
                <p className="app-small app-muted">
                  分享给好友：当前页面链接即为好友助力入口（需登录）。好友打开后可点击「帮 TA 砍一刀」。
                </p>
              )}
            </div>
          </Card>
          <Card title="助力记录">
            <div className="app-list">
              {(launch.knives ?? []).map((item) => (
                <div className="app-list-item" key={item.id}>
                  <div className="app-list-main">
                    <strong>好友 {item.helper_account_id.slice(-6)}</strong>
                    <p className="app-small app-muted">{formatTime(item.created_at)}</p>
                  </div>
                  <Badge tone="green">砍掉 ¥{item.amount.toFixed(2)}</Badge>
                </div>
              ))}
              {!launch.knives?.length && <p className="app-small app-muted">还没有好友助力，快去分享吧</p>}
            </div>
          </Card>
        </>
      ) : null}
    </div>
  );
}
