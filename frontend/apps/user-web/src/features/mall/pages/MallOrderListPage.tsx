import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import type { MallOrder, MallOrderItem } from "@salebot/types";
import { mallApi } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, errorText } from "../../../shared/message";

const STATUS_FILTERS = [
  { value: "", label: "全部" },
  { value: "created", label: "待支付" },
  { value: "paid", label: "已支付" },
  { value: "shipped", label: "已发货" },
  { value: "completed", label: "已完成" },
  { value: "cancelled", label: "已取消" },
  { value: "refunded", label: "已退款" },
];
const PAGE_SIZE = 8;
const PAY_METHOD_LABELS: Record<string, string> = { balance: "余额支付", mock: "模拟支付", cod: "货到付款" };

function statusTone(status: string): string {
  if (status === "completed") return "green";
  if (status === "cancelled" || status === "refunded") return "red";
  if (status === "paid" || status === "shipped") return "blue";
  return "default";
}

function paymentText(order: MallOrder): string {
  if (order.status === "created") return "待支付";
  if (order.status === "cancelled") return order.pay_method ? "已取消（已支付）" : "已取消";
  if (order.status === "refunded") return order.pay_method ? "已退款（已支付）" : "已退款";
  if (!order.pay_method) return "未记录支付方式";
  return `支付方式 ${PAY_METHOD_LABELS[order.pay_method] ?? order.pay_method}`;
}

function expireHint(expireAt?: string | null): string {
  if (!expireAt) return "";
  const ms = new Date(expireAt).getTime() - Date.now();
  if (ms <= 0) return "已超时，待系统自动取消";
  const minutes = Math.floor(ms / 60000);
  const seconds = Math.floor((ms % 60000) / 1000);
  return `剩 ${minutes}分${seconds}秒 自动取消`;
}

export default function MallOrderListPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const [page, setPage] = useState(1);
  const [items, setItems] = useState<MallOrder[]>([]);
  const [thumbs, setThumbs] = useState<Record<string, MallOrderItem[]>>({});
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await mallApi.orders({ status, page, page_size: PAGE_SIZE });
      const orders = data.items ?? [];
      setItems(orders);
      setTotal(data.total ?? 0);
      const details = await Promise.allSettled(orders.map((o) => mallApi.order(o.id)));
      const map: Record<string, MallOrderItem[]> = {};
      details.forEach((res) => {
        if (res.status === "fulfilled") map[res.value.id] = res.value.items ?? [];
      });
      setThumbs(map);
    } catch (err) {
      setError(errorText(err, "订单列表加载失败"));
    } finally {
      setLoading(false);
    }
  }, [status, page]);

  useEffect(() => { void load(); }, [load]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>我的订单</h1><p>查看订单状态、继续支付、申请售后或确认收货。</p></div>
        <Badge tone="blue">{total} 笔订单</Badge>
      </div>

      <ErrorMessage>{error}</ErrorMessage>

      <div className="app-actions">
        {STATUS_FILTERS.map((f) => (
          <Button
            key={f.value || "all"}
            type="button"
            variant={status === f.value ? "primary" : "secondary"}
            onClick={() => { setPage(1); const next = new URLSearchParams(params); if (f.value) next.set("status", f.value); else next.delete("status"); setParams(next); }}
          >
            {f.label}
          </Button>
        ))}
      </div>

      {loading ? (
        <Spinner label="正在加载订单…" />
      ) : items.length ? (
        <Card title="订单列表">
          <div className="app-list">
            {items.map((order) => (
              <div className="app-list-item" key={order.id}>
                <div className="mall-thumb-group">
                  {(thumbs[order.id] ?? []).slice(0, 3).map((item) => (
                    item.image_url ? <img key={item.id} src={item.image_url} alt={item.title} /> : <div key={item.id} className="mall-thumb-placeholder" />
                  ))}
                  {!thumbs[order.id]?.length ? <div className="mall-thumb-placeholder">订</div> : null}
                </div>
                <div className="app-list-main">
                  <div className="conversation-item-top">
                    <strong>{order.order_no}</strong>
                    <Badge tone={statusTone(order.status)}>{order.status_label || order.status}</Badge>
                  </div>
                  <p>
                    {(thumbs[order.id]?.[0]?.title) ?? "查看商品明细"}
                    {order.discount_amount ? ` · 已优惠 ¥${order.discount_amount.toFixed(2)}` : ""}
                    {order.status === "created" ? ` · ${expireHint(order.pay_expire_at)}` : ` · ${paymentText(order)}`}
                    {order.logistics_no ? ` · 物流 ${order.logistics_no}` : ""}
                  </p>
                </div>
                <div className="app-actions">
                  <strong>¥{order.pay_amount.toFixed(2)}</strong>
                  <Button type="button" variant="secondary" onClick={() => navigate(`/mall/orders/${order.id}`)}>查看详情</Button>
                </div>
              </div>
            ))}
          </div>
        </Card>
      ) : (
        <Empty>还没有订单，去商城看看吧</Empty>
      )}

      {totalPages > 1 ? (
        <div className="app-actions" style={{ justifyContent: "center" }}>
          <Button variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</Button>
          <span className="app-muted">第 {page} / {totalPages} 页</span>
          <Button variant="secondary" disabled={page >= totalPages} onClick={() => setPage(page + 1)}>下一页</Button>
        </div>
      ) : null}
    </div>
  );
}
