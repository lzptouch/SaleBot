import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Badge, Button, Card, DetailGrid, Empty, Field, Input, Spinner, Textarea } from "@salebot/ui";
import type { MallOrder } from "@salebot/types";
import { mallApi, type MallRefundRequest } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const PAY_METHOD_LABELS: Record<string, string> = { balance: "余额支付", mock: "模拟支付", cod: "货到付款" };

function statusTone(status: string): string {
  if (status === "completed") return "green";
  if (status === "cancelled" || status === "refunded") return "red";
  if (status === "paid" || status === "shipped") return "blue";
  return "default";
}

export default function MallOrderDetailPage() {
  const { orderId = "" } = useParams();
  const navigate = useNavigate();
  const [order, setOrder] = useState<MallOrder | null>(null);
  const [method, setMethod] = useState("mock");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reviewingItem, setReviewingItem] = useState("");
  const [reviewRating, setReviewRating] = useState(5);
  const [reviewContent, setReviewContent] = useState("");
  const [reviewImages, setReviewImages] = useState<string[]>([]);
  const [uploadingReviewImage, setUploadingReviewImage] = useState(false);
  const [reviewedItems, setReviewedItems] = useState<Set<string>>(new Set());
  const [refunds, setRefunds] = useState<MallRefundRequest[]>([]);
  const [refundingItem, setRefundingItem] = useState("");
  const [refundAmount, setRefundAmount] = useState("");
  const [refundReason, setRefundReason] = useState("");
  const [logistics, setLogistics] = useState<{ company_name: string; logistics_no: string; status_label: string; trail: Array<{ status: string; status_label: string; text: string; reached: boolean }> } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setOrder(await mallApi.order(orderId));
    } catch (err) {
      setError(errorText(err, "订单详情加载失败"));
    } finally {
      setLoading(false);
    }
  }, [orderId]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (!order || !["paid", "shipped", "completed"].includes(order.status)) return;
    mallApi.myRefundRequests(orderId).then((data) => setRefunds(data.items ?? [])).catch(() => {});
    if (order.status === "shipped" || order.status === "completed") {
      mallApi.orderLogistics(orderId).then(setLogistics).catch(() => {});
    }
  }, [order, orderId]);

  async function submitRefund(itemId: string, maxAmount: number) {
    setError("");
    setNotice("");
    const amount = Number(refundAmount);
    if (!amount || amount <= 0 || amount > maxAmount) {
      setError(`退款金额需在 0.01 ~ ${maxAmount.toFixed(2)} 之间`);
      return;
    }
    if (!refundReason.trim()) {
      setError("请填写售后原因");
      return;
    }
    try {
      const created = await mallApi.createRefundRequest(orderId, { order_item_id: itemId, type: "refund_only", amount, reason: refundReason });
      setRefunds((rows) => [created, ...rows]);
      setRefundingItem("");
      setRefundAmount("");
      setRefundReason("");
      setNotice(created.status === "applied" ? "售后申请已提交，等待商家审核" : "售后申请已提交");
    } catch (err) {
      setError(errorText(err, "售后申请失败"));
    }
  }

  const REFUND_STATUS: Record<string, string> = { applied: "待审核", approved: "已批准", received: "已收货", refunded: "已退款", rejected: "已拒绝", cancelled: "已取消" };

  async function pay() {
    setError("");
    setNotice("");
    try {
      const result = await mallApi.payOrder(orderId, method);
      setNotice("支付成功");
      setOrder(result.order);
      await load();
    } catch (err) {
      setError(errorText(err, "支付失败"));
    }
  }

  async function cancel() {
    setError("");
    setNotice("");
    try {
      await mallApi.cancelOrder(orderId, "用户取消");
      setNotice("订单已取消，库存与优惠券已释放");
      await load();
    } catch (err) {
      setError(errorText(err, "取消失败"));
    }
  }

  async function confirm() {
    setError("");
    setNotice("");
    try {
      await mallApi.confirmOrder(orderId);
      setNotice("已确认收货");
      await load();
    } catch (err) {
      setError(errorText(err, "确认收货失败"));
    }
  }

  async function submitReview(orderItemId: string) {
    setError("");
    setNotice("");
    try {
      const created = await mallApi.createReview(orderId, { order_item_id: orderItemId, rating: reviewRating, content: reviewContent, images: reviewImages });
      setReviewedItems((current) => new Set(current).add(orderItemId));
      setReviewingItem("");
      setReviewContent("");
      setReviewImages([]);
      setNotice(created.status === "pending" ? "评价已提交，将在审核通过后展示" : "评价发布成功，感谢反馈");
    } catch (err) {
      const message = errorText(err, "评价提交失败");
      if (message.includes("已评价过")) {
        setReviewedItems((current) => new Set(current).add(orderItemId));
        setReviewingItem("");
      }
      setError(message);
    }
  }

  async function uploadReviewImage(file: File | null) {
    if (!file) return;
    setError("");
    setUploadingReviewImage(true);
    try {
      const uploaded = await mallApi.uploadReviewImage(file);
      setReviewImages((current) => [...current, uploaded.url].slice(0, 9));
    } catch (err) {
      setError(errorText(err, "评价图片上传失败"));
    } finally {
      setUploadingReviewImage(false);
    }
  }

  if (loading) return <Spinner label="正在加载订单…" />;
  if (!order) {
    return (
      <div className="app-stack">
        <ErrorMessage>{error}</ErrorMessage>
        <Empty>订单不存在</Empty>
        <Button type="button" variant="secondary" onClick={() => navigate("/mall/orders")}>返回订单列表</Button>
      </div>
    );
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>订单详情</h1><p>{order.order_no}</p></div>
        <Badge tone={statusTone(order.status)}>{order.status_label || order.status}</Badge>
      </div>

      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      <Card title="订单信息">
        <DetailGrid
          data={{
            ...(order as unknown as Record<string, unknown>),
            total_amount: `¥${order.total_amount.toFixed(2)}`,
            discount_amount: `¥${(order.discount_amount ?? 0).toFixed(2)}`,
            pay_amount: `¥${order.pay_amount.toFixed(2)}`,
            pay_method: order.pay_method ? PAY_METHOD_LABELS[order.pay_method] ?? order.pay_method : "—",
            created_at: formatTime(order.created_at),
            paid_at: order.paid_at ? formatTime(order.paid_at) : "—",
            shipped_at: order.shipped_at ? formatTime(order.shipped_at) : "—",
            completed_at: order.completed_at ? formatTime(order.completed_at) : "—",
          }}
          keys={[
            ["order_no", "订单号"],
            ["status_label", "状态"],
            ["total_amount", "商品总额"],
            ["discount_amount", "优惠抵扣"],
            ["pay_amount", "实付金额"],
            ["pay_method", "支付方式"],
            ["receiver_name", "收货人"],
            ["receiver_phone", "联系电话"],
            ["receiver_address", "收货地址"],
            ["logistics_no", "物流单号"],
            ["remark", "备注"],
            ["created_at", "创建时间"],
            ["paid_at", "支付时间"],
            ["shipped_at", "发货时间"],
            ["completed_at", "完成时间"],
          ]}
        />
      </Card>

      <Card title="商品明细">
        <div className="app-list">
          {(order.items ?? []).map((item) => (
            <div key={item.id}>
              <div className="app-list-item">
                {item.image_url ? <img className="mall-row-thumb" src={item.image_url} alt={item.title} /> : <div className="mall-row-thumb mall-thumb-placeholder" />}
                <div className="app-list-main">
                  <strong>{item.title || "商品"}</strong>
                  <p>{item.sku_title ? `${item.sku_title} · ` : ""}¥{item.price.toFixed(2)} × {item.quantity}</p>
                </div>
                <div className="app-actions">
                  {order.status === "completed" && !reviewedItems.has(item.id) ? (
                    <Button type="button" variant="secondary" onClick={() => { setReviewingItem(reviewingItem === item.id ? "" : item.id); setReviewRating(5); setReviewContent(""); }}>{reviewingItem === item.id ? "收起" : "评价"}</Button>
                  ) : null}
                  {["paid", "shipped", "completed"].includes(order.status) ? (
                    <Button type="button" variant="secondary" onClick={() => { setRefundingItem(refundingItem === item.id ? "" : item.id); setRefundAmount(item.subtotal.toFixed(2)); setRefundReason(""); }}>{refundingItem === item.id ? "收起" : "申请退款"}</Button>
                  ) : null}
                  <strong>¥{item.subtotal.toFixed(2)}</strong>
                </div>
              </div>
              {reviewingItem === item.id ? (
                <div className="mall-review-form">
                  <div className="score-buttons">{[1, 2, 3, 4, 5].map((value) => <button type="button" key={value} className={reviewRating === value ? "selected" : ""} onClick={() => setReviewRating(value)} aria-label={`${value} 分`}>{value}</button>)}</div>
                  <Textarea value={reviewContent} onChange={(e) => setReviewContent(e.target.value)} placeholder="分享商品质量、使用体验或售后感受（必填）" maxLength={1000} />
                  <div className="app-actions">
                    <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" disabled={uploadingReviewImage} onChange={(e) => { void uploadReviewImage(e.target.files?.[0] ?? null); e.target.value = ""; }} />
                    {uploadingReviewImage ? <span className="app-small app-muted">上传中…</span> : <span className="app-small app-muted">最多 9 张图片</span>}
                  </div>
                  {reviewImages.length ? <div className="app-actions">{reviewImages.map((url) => <img key={url} src={url} alt="评价图片" style={{ width: 72, height: 72, objectFit: "cover", borderRadius: 10 }} />)}</div> : null}
                  <div className="app-actions" style={{ marginTop: 8 }}>
                    <Button type="button" disabled={!reviewContent.trim()} onClick={() => void submitReview(item.id)}>提交评价</Button>
                    <Button type="button" variant="secondary" onClick={() => setReviewingItem("")}>取消</Button>
                  </div>
                </div>
              ) : null}
              {refundingItem === item.id ? (
                <div className="mall-review-form">
                  <div className="form-row">
                    <Field label={`退款金额（上限 ¥${item.subtotal.toFixed(2)}）`}>
                      <Input type="number" min={0.01} max={item.subtotal} value={refundAmount} onChange={(e) => setRefundAmount(e.target.value)} />
                    </Field>
                    <Field label="售后类型"><Input value="仅退款" readOnly /></Field>
                  </div>
                  <Textarea value={refundReason} onChange={(e) => setRefundReason(e.target.value)} placeholder="请填写退款原因（必填）" maxLength={255} />
                  <div className="app-actions" style={{ marginTop: 8 }}>
                    <Button type="button" disabled={!refundReason.trim()} onClick={() => void submitRefund(item.id, item.subtotal)}>提交申请</Button>
                    <Button type="button" variant="secondary" onClick={() => setRefundingItem("")}>取消</Button>
                  </div>
                </div>
              ) : null}
            </div>
          ))}
          {!order.items?.length ? <Empty>订单没有商品明细</Empty> : null}
        </div>
      </Card>

      {logistics && logistics.trail?.length ? (
        <Card title={`物流轨迹 · ${logistics.company_name} ${logistics.logistics_no || ""}`} actions={<Badge tone="blue">{logistics.status_label}</Badge>}>
          <div className="mall-logistics-trail">
            {[...logistics.trail].reverse().map((node, index) => (
              <div key={index} className={`mall-logistics-node ${node.reached ? "reached" : ""}`}>
                <span className="mall-logistics-dot" />
                <div><strong>{node.status_label}</strong><p className="app-small app-muted">{node.text}</p></div>
              </div>
            ))}
          </div>
        </Card>
      ) : null}

      {refunds.length ? (
        <Card title="售后记录">
          <div className="app-list">
            {refunds.map((req) => (
              <div className="app-list-item" key={req.id}>
                <div className="app-list-main">
                  <strong>¥{req.amount.toFixed(2)} · {req.reason}</strong>
                  <p className="app-small app-muted">{req.refund_no}{req.operator_note ? ` · 商家备注：${req.operator_note}` : ""}</p>
                </div>
                <div className="app-actions">
                  <Badge tone={req.status === "refunded" ? "green" : req.status === "rejected" ? "red" : "default"}>{REFUND_STATUS[req.status] ?? req.status}</Badge>
                  {req.status === "applied" ? <Button type="button" variant="secondary" onClick={() => void mallApi.cancelRefundRequest(req.id).then(() => setRefunds((rows) => rows.map((r) => r.id === req.id ? { ...r, status: "cancelled" } : r)))}>撤销</Button> : null}
                </div>
              </div>
            ))}
          </div>
        </Card>
      ) : null}

      <div className="app-actions">
        <Button type="button" variant="secondary" onClick={() => navigate("/mall/orders")}>返回订单列表</Button>
        <Button type="button" variant="secondary" onClick={() => navigate("/messages?tab=service")}>联系客服 / 申请售后</Button>
        {order.status === "created" ? (
          <>
            <select className="sb-input" style={{ width: "auto" }} value={method} onChange={(e) => setMethod(e.target.value)}>
              <option value="mock">模拟支付</option>
              <option value="balance">余额支付</option>
              <option value="cod">货到付款</option>
            </select>
            <Button type="button" onClick={() => void pay()}>立即支付</Button>
            <Button type="button" variant="danger" onClick={() => void cancel()}>取消订单</Button>
          </>
        ) : null}
        {order.status === "shipped" ? (
          <Button type="button" onClick={() => void confirm()}>确认收货</Button>
        ) : null}
      </div>
    </div>
  );
}
