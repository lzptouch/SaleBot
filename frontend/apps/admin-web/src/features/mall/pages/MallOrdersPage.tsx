import { useCallback, useEffect, useState } from "react";
import { downloadFile } from "@salebot/api-client";
import {
  Badge,
  Button,
  Card,
  DataTable,
  DetailGrid,
  Empty,
  Feedback,
  Field,
  Input,
  Page,
  RecordTable,
  Spinner,
  formatTime,
  type Data,
} from "@salebot/ui";
import type { MallOrder } from "@salebot/types";
import { adminMallApi, type MallRefundRequest } from "../api";
import { fulfillmentApi } from "../platformApi";

const STATUS_FILTERS = [
  { value: "", label: "全部" },
  { value: "created", label: "待支付" },
  { value: "paid", label: "已支付" },
  { value: "shipped", label: "已发货" },
  { value: "completed", label: "已完成" },
  { value: "cancelled", label: "已取消" },
  { value: "refunded", label: "已退款" },
];

const PAY_METHOD_LABELS: Record<string, string> = {
  balance: "余额支付",
  mock: "模拟支付",
  cod: "货到付款",
};

function payMethodText(value?: string): string {
  if (!value) return "未支付";
  return PAY_METHOD_LABELS[value] ?? value;
}

const REFUND_STATUS: Record<string, string> = { applied: "待审核", approved: "已批准", received: "已收货", refunded: "已退款", rejected: "已拒绝", cancelled: "已取消" };

function tone(status: string): string {
  if (status === "completed") return "green";
  if (status === "cancelled" || status === "refunded") return "red";
  if (status === "paid" || status === "shipped") return "blue";
  return "default";
}

export default function MallOrdersPage() {
  const [status, setStatus] = useState("");
  const [orders, setOrders] = useState<MallOrder[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [detail, setDetail] = useState<MallOrder | null>(null);
  const [logisticsNo, setLogisticsNo] = useState("");
  const [companyCode, setCompanyCode] = useState("SF");
  const [orderType, setOrderType] = useState("");
  const [note, setNote] = useState("");
  const [refunds, setRefunds] = useState<MallRefundRequest[]>([]);
  const [refundStatus, setRefundStatus] = useState("applied");

  const loadRefunds = useCallback(async () => {
    try {
      setRefunds((await adminMallApi.refundRequests({ status: refundStatus, page_size: 50 })).items ?? []);
    } catch {
      setRefunds([]);
    }
  }, [refundStatus]);

  useEffect(() => { void loadRefunds(); }, [loadRefunds]);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await adminMallApi.orders({ status, order_type: orderType || undefined, page_size: 50 });
      setOrders(data.items ?? []);
      setTotal(data.total ?? 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "订单列表加载失败");
    } finally {
      setLoading(false);
    }
  }, [status, orderType]);

  useEffect(() => {
    void load();
  }, [load]);

  async function openDetail(order: MallOrder) {
    setDetail(order);
    setLogisticsNo(order.logistics_no ?? "");
    setNotice("");
    setError("");
    try {
      setDetail(await adminMallApi.order(order.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "订单详情加载失败");
    }
  }

  async function act(fn: () => Promise<unknown>, message: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(message);
      await load();
      if (detail) setDetail(await adminMallApi.order(detail.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Page
      title="商城订单履约"
      description="发货、取消与退款。退款在未发货时回补库存，已发货不回补。"
      actions={<span className="app-actions"><Button variant="secondary" onClick={() => void downloadFile(`/admin/mall/orders/export?status=${encodeURIComponent(status)}&order_type=${encodeURIComponent(orderType)}`, "mall-orders.csv")}>导出 CSV</Button><Button variant="secondary" onClick={() => void load()}>刷新</Button></span>}
    >
      <Feedback error={error} message={notice} />

      <div className="filters">
        {STATUS_FILTERS.map((filter) => (
          <Button
            key={filter.value || "all"}
            variant={status === filter.value ? "primary" : "secondary"}
            onClick={() => setStatus(filter.value)}
          >
            {filter.label}
          </Button>
        ))}
        <select className="sb-input" style={{ width: "auto" }} value={orderType} onChange={(e) => setOrderType(e.target.value)}>
          <option value="">全部类型</option><option value="normal">普通</option><option value="seckill">秒杀</option><option value="team">拼团</option><option value="bargain">砍价</option>
        </select>
        <span className="muted">共 {total} 笔订单</span>
      </div>

      <Card
        title="售后审核"
        actions={
          <div className="toolbar">
            <select className="sb-input" style={{ width: "auto" }} value={refundStatus} onChange={(e) => setRefundStatus(e.target.value)}>
              <option value="applied">待审核</option>
              <option value="">全部</option>
              <option value="refunded">已退款</option>
              <option value="rejected">已拒绝</option>
            </select>
            <Button variant="secondary" onClick={() => void loadRefunds()}>刷新</Button>
          </div>
        }
      >
        {refunds.length ? (
          <div className="app-list">
            {refunds.map((req) => (
              <div className="app-list-item" key={req.id} style={{ alignItems: "flex-start" }}>
                <div className="app-list-main">
                  <strong>¥{req.amount.toFixed(2)} · {req.reason}</strong>
                  <p className="muted">{req.refund_no} · 订单 {req.order_id.slice(-8)} · {req.type === "return_refund" ? "退货退款" : "仅退款"} · {formatTime(req.created_at ?? "")}</p>
                </div>
                <div className="toolbar">
                  <Badge tone={req.status === "refunded" ? "green" : req.status === "rejected" ? "red" : "default"}>{REFUND_STATUS[req.status] ?? req.status}</Badge>
                  {req.status === "applied" ? (
                    <>
                      <Button onClick={() => void act(() => adminMallApi.reviewRefund(req.id, { action: "approve" }), "已通过并执行退款").then(loadRefunds)}>通过</Button>
                      <Button variant="danger" onClick={() => void act(() => adminMallApi.reviewRefund(req.id, { action: "reject", note: "不符合退款条件" }), "已拒绝").then(loadRefunds)}>拒绝</Button>
                    </>
                  ) : null}
                  {req.status === "approved" && req.type === "return_refund" ? (
                    <>
                      <Button onClick={() => void act(() => adminMallApi.refundReceipt(req.id, "退货已收到"), "已确认收货并退款").then(loadRefunds)}>确认收货</Button>
                      <Button variant="danger" onClick={() => void act(() => fulfillmentApi.rejectReceipt(req.id, "退货验收不通过"), "已拒绝收货，用户可再次申请").then(loadRefunds)}>拒绝收货</Button>
                    </>
                  ) : null}
                  {(req as unknown as Data).return_tracking_no ? <span className="app-small muted">退货物流：{(req as unknown as Data).return_company_code || "—"} / {(req as unknown as Data).return_tracking_no}</span> : null}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <Empty>没有符合条件的售后单</Empty>
        )}
      </Card>

      <Card title="订单列表">
        {loading ? (
          <Spinner label="正在加载订单…" />
        ) : orders.length ? (
          <RecordTable
            items={orders as unknown as Data[]}
            columns={[
              { key: "order_no", label: "订单号" },
              { key: "total_amount", label: "金额", render: (r) => `¥${Number(r.total_amount ?? 0).toFixed(2)}` },
              { key: "pay_method", label: "支付方式", render: (r) => payMethodText(r.pay_method ? String(r.pay_method) : "") },
              {
                key: "status",
                label: "状态",
                render: (r) => <Badge tone={tone(String(r.status))}>{r.status_label || String(r.status)}</Badge>,
              },
              { key: "receiver_name", label: "收货人" },
              { key: "logistics_no", label: "物流单号", render: (r) => (r.logistics_no ? String(r.logistics_no) : "—") },
              { key: "created_at", label: "创建时间", render: (r) => formatTime(r.created_at ? String(r.created_at) : "") },
            ]}
            onOpen={(row) => void openDetail(row as unknown as MallOrder)}
            openLabel="履约"
          />
        ) : (
          <Empty>没有符合条件的订单</Empty>
        )}
      </Card>

      {detail ? (
        <Card title={`订单详情 · ${detail.order_no}`}>
          <DetailGrid
            data={{
              ...(detail as unknown as Data),
              pay_method: payMethodText(detail.pay_method ?? ""),
              created_at: formatTime(detail.created_at),
              paid_at: detail.paid_at ? formatTime(detail.paid_at) : "—",
              shipped_at: detail.shipped_at ? formatTime(detail.shipped_at) : "—",
              completed_at: detail.completed_at ? formatTime(detail.completed_at) : "—",
            }}
            keys={[
              ["order_no", "订单号"],
              ["status_label", "状态"],
              ["total_amount", "订单金额"],
              ["pay_amount", "应付金额"],
              ["pay_method", "支付方式"],
              ["receiver_name", "收货人"],
              ["receiver_phone", "联系电话"],
              ["receiver_address", "收货地址"],
              ["remark", "备注"],
              ["created_at", "创建时间"],
              ["paid_at", "支付时间"],
              ["shipped_at", "发货时间"],
              ["completed_at", "完成时间"],
            ]}
          />

          <div className="toolbar">
            <Field label="快递公司编码">
              <Input value={companyCode} onChange={(e) => setCompanyCode(e.target.value.toUpperCase())} placeholder="SF / YD / ZT" />
            </Field>
            <Field label="物流单号">
              <Input value={logisticsNo} onChange={(e) => setLogisticsNo(e.target.value)} placeholder="发货时填写" />
            </Field>
            <Button
              variant="secondary"
              disabled={busy || detail.status !== "paid"}
              onClick={() => void act(() => adminMallApi.shipOrder(detail.id, logisticsNo, companyCode), "已发货")}
            >
              发货
            </Button>
            <Button
              variant="secondary"
              disabled={busy || detail.status !== "shipped" || !logisticsNo}
              onClick={() => void act(() => fulfillmentApi.changeDelivery(detail.id, { company_code: companyCode, tracking_no: logisticsNo }), "快递已修改并记录日志")}
            >
              改快递
            </Button>
            <Button
              variant="danger"
              disabled={busy || detail.status !== "created"}
              onClick={() => void act(() => adminMallApi.cancelOrder(detail.id, "管理员取消"), "订单已取消，库存已回补")}
            >
              取消订单
            </Button>
            <Button
              variant="danger"
              disabled={busy || !["paid", "shipped", "completed"].includes(detail.status)}
              onClick={() => {
                const tip = detail.pay_method === "balance"
                  ? `确认退款 ¥${detail.pay_amount.toFixed(2)}？余额支付将原路退回用户钱包。`
                  : `确认退款 ¥${detail.pay_amount.toFixed(2)}？`;
                if (window.confirm(tip)) void act(() => adminMallApi.refundOrder(detail.id, "管理员退款"), "已退款并写入用户系统通知");
              }}
            >
              退款
            </Button>
          </div>
          <div className="toolbar">
            <Field label="管理员备注">
              <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="内部备注（用户不可见）" />
            </Field>
            <Button variant="secondary" disabled={busy || !note} onClick={() => void act(async () => { await fulfillmentApi.addOrderNote(detail.id, note); setNote(""); }, "备注已保存")}>保存备注</Button>
            {!(detail as unknown as Data).deleted_at ? (
              <Button variant="danger" disabled={busy || !["created", "cancelled", "refunded"].includes(detail.status)} onClick={() => void act(() => fulfillmentApi.deleteOrder(detail.id), "订单已软删")}>软删订单</Button>
            ) : (
              <Button variant="secondary" onClick={() => void act(() => fulfillmentApi.restoreOrder(detail.id), "订单已恢复")}>恢复订单</Button>
            )}
            {detail.status === "shipped" ? <span className="app-small muted">已发货订单可修改快递</span> : null}
          </div>

          <h3>订单日志</h3>
          {((detail as unknown as Data).logs ?? []).length ? (
            <DataTable headers={["时间", "动作", "内容", "操作者"]} rows={(((detail as unknown as Data).logs ?? []) as Data[]).map((log) => [formatTime(log.created_at), log.action, log.content, `${log.actor_role || ""} ${log.actor_id || "system"}`])} />
          ) : <Empty>暂无日志</Empty>}

          <h3>发货单</h3>
          {((detail as unknown as Data).deliveries ?? []).length ? (
            <DataTable headers={["快递公司", "单号", "状态", "发货时间"]} rows={(((detail as unknown as Data).deliveries ?? []) as Data[]).map((d) => [d.company_name || d.company_code, d.tracking_no, d.status, formatTime(d.shipped_at)])} />
          ) : <Empty>暂无发货单</Empty>}

          <h3>商品明细</h3>
          {detail.items?.length ? (
            <RecordTable
              items={detail.items as unknown as Data[]}
              columns={[
                { key: "title", label: "商品" },
                { key: "sku_title", label: "规格" },
                { key: "price", label: "单价", render: (r) => `¥${Number(r.price ?? 0).toFixed(2)}` },
                { key: "quantity", label: "数量" },
                { key: "subtotal", label: "小计", render: (r) => `¥${Number(r.subtotal ?? 0).toFixed(2)}` },
              ]}
            />
          ) : (
            <Empty>订单没有商品明细</Empty>
          )}
        </Card>
      ) : null}
    </Page>
  );
}
