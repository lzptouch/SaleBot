import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi, type MallRefundRequest } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const STATUS: Record<string, string> = {
  applied: "待审核",
  approved: "已批准",
  received: "已收货",
  refunded: "已退款",
  rejected: "已拒绝",
  cancelled: "已取消",
  receipt_rejected: "拒绝收货",
};
const REAPPLY = ["rejected", "cancelled", "receipt_rejected"];

function tone(status: string): string {
  if (status === "refunded") return "green";
  if (status === "rejected" || status === "receipt_rejected" || status === "cancelled") return "red";
  return "default";
}

export default function MallRefundsPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<MallRefundRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setItems((await mallApi.myRefundRequests()).items ?? []);
    } catch (err) {
      setError(errorText(err, "售后记录加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function cancel(id: string) {
    setError(""); setNotice("");
    try {
      await mallApi.cancelRefundRequest(id);
      setNotice("售后申请已撤销");
      await load();
    } catch (err) { setError(errorText(err, "撤销失败")); }
  }

  async function reapply(id: string) {
    setError(""); setNotice("");
    try {
      await mallApi.reapplyRefund(id);
      setNotice("已再次提交售后申请");
      await load();
    } catch (err) { setError(errorText(err, "再次申请失败")); }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>退款与售后</h1><p>查看全部售后申请、退款进度与退货物流；退货物流、凭证补充和拒绝收货后的再次申请可在订单详情继续操作。</p></div>
        <Button variant="secondary" onClick={() => void load()}>刷新</Button>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>
      {loading ? <Spinner label="正在加载售后记录…" /> : items.length ? (
        <div className="app-stack">
          {items.map((item) => (
            <Card key={item.id} title={`${item.refund_no} · 订单 ${item.order_id.slice(-8)}`} actions={<Badge tone={tone(item.status)}>{STATUS[item.status] ?? item.status}</Badge>}>
              <div className="app-list-item">
                <div className="app-list-main">
                  <strong>¥{Number(item.amount).toFixed(2)} · {item.reason || "未填写原因"}</strong>
                  <p className="app-small app-muted">{item.type === "return_refund" ? "退货退款" : "仅退款"} · 申请时间 {formatTime(item.created_at ?? "")}{item.operator_note ? ` · 商家备注：${item.operator_note}` : ""}</p>
                  {item.return_tracking_no ? <p className="app-small app-muted">退货物流：{item.return_company_code || "—"} / {item.return_tracking_no}</p> : null}
                </div>
                <div className="app-actions">
                  {item.status === "applied" ? <Button variant="secondary" onClick={() => void cancel(item.id)}>撤销申请</Button> : null}
                  {REAPPLY.includes(item.status) ? <Button variant="secondary" onClick={() => void reapply(item.id)}>再次申请</Button> : null}
                  <Button variant="secondary" onClick={() => navigate(`/mall/orders/${item.order_id}`)}>查看订单</Button>
                </div>
              </div>
            </Card>
          ))}
        </div>
      ) : <Empty>暂无售后记录</Empty>}
    </div>
  );
}
