export type AfterSaleRequest = {
  id: string;
  refund_no: string;
  order_id: string;
  order_item_id: string;
  type: string;
  amount: number;
  reason: string;
  status: string;
  quantity?: number;
  evidence_images?: string[] | null;
  reapplied_from?: string;
  operator_note?: string;
  logistics_no?: string;
  return_company_code?: string;
  return_tracking_no?: string;
  created_at?: string;
  applied_at?: string;
  approved_at?: string | null;
  refunded_at?: string | null;
};

export type AfterSaleLog = {
  id: string;
  action: string;
  note?: string;
  operator_role?: string;
  created_at?: string;
};

export type AfterSaleRefundOrder = {
  id: string;
  refund_no?: string;
  status: string;
  amount?: number;
  channel?: string;
  failure_reason?: string;
};

export type AfterSaleDetail = AfterSaleRequest & {
  logs?: AfterSaleLog[];
  refund_orders?: AfterSaleRefundOrder[];
};

export const AFTER_SALE_STATUS_LABELS: Record<string, string> = {
  applied: "待审核",
  approved: "已批准",
  received: "商家已收货",
  refunded: "已退款",
  rejected: "已拒绝",
  cancelled: "已取消",
  receipt_rejected: "商家拒绝收货",
  settled: "已结算",
  failed: "退款失败",
};

export const REAPPLY_STATUSES = ["rejected", "cancelled", "receipt_rejected"];

export const AFTER_SALE_LOG_LABELS: Record<string, string> = {
  applied: "提交售后申请",
  approved: "商家批准申请",
  rejected: "商家拒绝申请",
  cancelled: "撤销售后申请",
  return_logistics: "填写退货物流",
  received: "商家确认收货",
  receipt_rejected: "商家拒绝收货",
  refunded: "退款成功",
  refund_failed: "退款失败",
  coupon_restored: "回补优惠券",
};

export const REFUND_ORDER_STATUS_LABELS: Record<string, string> = {
  pending: "待处理",
  processing: "退款处理中",
  success: "退款成功",
  failed: "退款失败",
};

export function refundTypeLabel(type: string): string {
  return type === "return_refund" ? "退货退款" : "仅退款";
}

export function afterSaleStatusTone(
  status: string,
): "default" | "primary" | "success" | "warning" | "danger" {
  if (status === "refunded") return "success";
  if (["rejected", "failed", "receipt_rejected", "cancelled"].includes(status)) return "danger";
  if (["applied", "approved", "received"].includes(status)) return "warning";
  return "default";
}
