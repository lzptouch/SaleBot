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
  const [refundType, setRefundType] = useState("refund_only");
  const [refundQuantity, setRefundQuantity] = useState(1);
  const [returnForms, setReturnForms] = useState<Record<string, { company_code: string; tracking_no: string }>>({});
  const [pickup, setPickup] = useState<{ verification_code: string; verified: boolean; expired: boolean; verification_status: string; status: string; shop?: { name: string; address: string } | null } | null>(null);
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

  useEffect(() => {
    if (!order || order.delivery_type !== "selffetch") return;
    mallApi.selffetchCode(orderId).then(setPickup).catch(() => setPickup(null));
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
      const created = await mallApi.createRefundRequest(orderId, { order_item_id: itemId, type: refundType, amount, reason: refundReason, quantity: refundQuantity });
      setRefunds((rows) => [created, ...rows]);
      setRefundingItem("");
      setRefundAmount("");
      setRefundReason("");
      setNotice(created.status === "applied" ? "售后申请已提交，等待商家审核" : "售后申请已提交");
    } catch (err) {
      setError(errorText(err, "售后申请失败"));
    }
  }

  const REFUND_STATUS: Record<string, string> = { applied: "待审核", approved: "已批准", received: "已收货", refunded: "已退款", rejected: "已拒绝", cancelled: "已取消", receipt_rejected: "拒绝收货", settled: "已结算", failed: "失败" };

  async function refreshRefunds() {
    try { setRefunds((await mallApi.myRefundRequests(orderId)).items ?? []); } catch { /* 忽略刷新失败 */ }
  }

  async function submitReturnLogistics(requestId: string) {
    const form = returnForms[requestId] ?? { company_code: "SF", tracking_no: "" };
    if (!form.tracking_no.trim()) { setError("请填写退货物流单号"); return; }
    setError(""); setNotice("");
    try {
      await mallApi.submitReturnLogistics(requestId, form);
      setNotice("退货物流已提交，等待商家确认收货");
      await refreshRefunds();
    } catch (err) { setError(errorText(err, "提交退货物流失败")); }
  }

  async function reapply(requestId: string) {
    setError(""); setNotice("");
    try {
      await mallApi.reapplyRefund(requestId);
      setNotice("已再次提交售后申请，等待商家审核");
      await refreshRefunds();
    } catch (err) { setError(errorText(err, "再次申请失败")); }
  }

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
            member_discount: `- ¥${Number(order.member_discount ?? 0).toFixed(2)}`,
            coupon_discount: `- ¥${Number(order.coupon_discount ?? 0).toFixed(2)}`,
            points_discount: `- ¥${Number(order.points_discount ?? 0).toFixed(2)}`,
            pay_amount: `¥${order.pay_amount.toFixed(2)}`,
            shipping_fee: `¥${Number(order.shipping_fee ?? 0).toFixed(2)}`,
            delivery_type: order.delivery_type === "selffetch" ? "门店自提" : order.delivery_type === "virtual" ? "虚拟发货" : "快递配送",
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
            ["discount_amount", "优惠抵扣合计"],
            ["member_discount", "会员折扣"],
            ["coupon_discount", "优惠券抵扣"],
            ["points_discount", "积分抵扣"],
            ["shipping_fee", "运费"],
            ["pay_amount", "实付金额"],
            ["delivery_type", "配送方式"],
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

      {order.delivery_type === "selffetch" ? (
        <Card title="自提核销码" actions={pickup ? <Badge tone={pickup.verified ? "green" : pickup.expired ? "red" : "blue"}>{pickup.verified ? "已核销" : pickup.expired ? "已失效" : "待核销"}</Badge> : null}>
          {pickup ? (
            <div className="app-stack">
              <p className="app-muted">自提门店：{pickup.shop ? `${pickup.shop.name} · ${pickup.shop.address}` : order.selffetch_shop_id || "—"}</p>
              {pickup.verification_code ? (
                <div style={{ fontSize: 32, letterSpacing: 8, fontWeight: 700 }}>{pickup.verification_code}</div>
              ) : <p className="app-small app-muted">{pickup.verified ? "该订单已完成核销。" : pickup.expired ? "核销码已失效（订单取消/退款或已超过有效期）。" : "支付完成后展示核销码。"}</p>}
              <p className="app-small app-muted">请向门店核销员出示以上 8 位核销码；核销码一次性使用。</p>
            </div>
          ) : <p className="app-small app-muted">正在加载自提信息…</p>}
        </Card>
      ) : null}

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
                    <Field label="售后类型">
                      <select className="sb-input" value={refundType} onChange={(e) => setRefundType(e.target.value)}>
                        <option value="refund_only">仅退款</option><option value="return_refund">退货退款</option>
                      </select>
                    </Field>
                    <Field label={`申请数量（上限 ${item.quantity}）`}>
                      <Input type="number" min={1} max={item.quantity} value={refundQuantity} onChange={(e) => setRefundQuantity(Math.max(1, Math.min(item.quantity, Number(e.target.value) || 1)))} />
                    </Field>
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
                  {["rejected", "cancelled", "receipt_rejected"].includes(req.status) ? <Button type="button" variant="secondary" onClick={() => void reapply(req.id)}>再次申请</Button> : null}
                </div>
                {req.status === "approved" && req.type === "return_refund" ? (
                  <div className="toolbar" style={{ marginTop: 8 }}>
                    <span className="app-small app-muted">商家同意退货，请填写退货物流</span>
                    <Input placeholder="快递编码（如 SF）" value={returnForms[req.id]?.company_code ?? "SF"} onChange={(e) => setReturnForms((prev) => ({ ...prev, [req.id]: { ...(prev[req.id] ?? { company_code: "SF", tracking_no: "" }), company_code: e.target.value.toUpperCase() } }))} />
                    <Input placeholder="退货物流单号" value={returnForms[req.id]?.tracking_no ?? ""} onChange={(e) => setReturnForms((prev) => ({ ...prev, [req.id]: { ...(prev[req.id] ?? { company_code: "SF", tracking_no: "" }), tracking_no: e.target.value } }))} />
                    <Button type="button" variant="secondary" onClick={() => void submitReturnLogistics(req.id)}>提交退货物流</Button>
                  </div>
                ) : null}
                {req.return_tracking_no ? <p className="app-small app-muted">退货物流：{req.return_company_code || "—"} / {req.return_tracking_no}</p> : null}
              </div>
            ))}
          </div>
        </Card>
      ) : null}

      {(order.logs ?? []).length ? (
        <Card title="订单日志">
          <div className="app-list">
            {(order.logs ?? []).map((log) => (
              <div className="app-list-item" key={log.id}>
                <div className="app-list-main"><strong>{log.content}</strong><p className="app-small app-muted">{formatTime(log.created_at ?? "")}</p></div>
                <Badge tone="default">{log.action}</Badge>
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
