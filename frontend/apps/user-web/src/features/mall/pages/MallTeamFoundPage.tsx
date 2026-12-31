import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Badge, Button, Card, Spinner } from "@salebot/ui";
import { mallApi, type MallTeamFound } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const STATUS_LABEL: Record<string, string> = {
  open: "拼团中",
  success: "已成团",
  failed: "未成团（已自动退款）",
  closed: "已关闭",
};

const FOLLOW_LABEL: Record<string, string> = {
  pending: "待支付",
  joined: "已参团",
  cancelled: "已取消",
  refunded: "已退款",
};

export default function MallTeamFoundPage() {
  const { foundId = "" } = useParams();
  const navigate = useNavigate();
  const [found, setFound] = useState<MallTeamFound | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setFound(await mallApi.teamFound(foundId));
    } catch (err) {
      setError(errorText(err, "拼团详情加载失败"));
    } finally { setLoading(false); }
  }, [foundId]);

  useEffect(() => { void load(); }, [load]);

  async function join() {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await mallApi.createTeamOrder({
        mode: "join", found_id: foundId, request_id: `team-join-${foundId}-${Date.now()}`,
      });
      setNotice("参团成功，请完成支付");
      navigate(`/mall/orders/${result.order.id}`);
    } catch (err) {
      setError(errorText(err, "参团失败"));
    } finally { setBusy(false); }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>拼团进度</h1><p>支付完成人数达到成团人数即成团；到期未成团将自动退款。</p></div>
        <Button variant="secondary" onClick={() => navigate("/mall/team")}>返回拼团列表</Button>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>
      {loading && !found ? <Spinner /> : found ? (
        <>
          <Card title={found.activity?.product?.title ?? "拼团详情"} actions={<Badge tone={found.status === "success" ? "green" : found.status === "failed" ? "red" : "blue"}>{STATUS_LABEL[found.status] ?? found.status}</Badge>}>
            <div className="app-stack">
              <p>
                拼团价 <strong>¥{(found.activity?.team_price ?? 0).toFixed(2)}</strong>
                {" · "}已支付 <strong>{found.paid_count ?? 0}</strong> / 需 <strong>{found.need}</strong> 人
                {" · "}还差 <strong>{found.remaining ?? 0}</strong> 人
              </p>
              <p className="app-small app-muted">截止时间：{formatTime(found.expire_at)}</p>
              {found.status === "open" && !found.my_follow && (
                <div><Button disabled={busy} onClick={() => void join()}>{busy ? "参团中..." : "我要参团"}</Button></div>
              )}
              {found.my_follow?.status === "pending" && found.my_follow.order_id && (
                <div><Link className="app-link" to={`/mall/orders/${found.my_follow.order_id}`}>我的订单待支付，去支付 →</Link></div>
              )}
            </div>
          </Card>
          <Card title="参团成员">
            <div className="app-list">
              {(found.follows ?? []).map((follow) => (
                <div className="app-list-item" key={follow.id}>
                  <div className="app-list-main">
                    <strong>{follow.is_leader ? "团长" : "团员"} · {follow.account_id.slice(-6)}</strong>
                    <p className="app-small app-muted">订单 {follow.order_id || "-"} · {FOLLOW_LABEL[follow.status] ?? follow.status}</p>
                  </div>
                  <Badge tone={follow.status === "joined" ? "green" : follow.status === "pending" ? "orange" : "default"}>
                    {FOLLOW_LABEL[follow.status] ?? follow.status}
                  </Badge>
                </div>
              ))}
            </div>
          </Card>
        </>
      ) : null}
    </div>
  );
}
