const STATUS_LABELS: Record<string, string> = {
  applied: "待审核",
  approved: "已批准",
  received: "商家已收货",
  refunded: "已退款",
  rejected: "已拒绝",
  cancelled: "已取消",
  receipt_rejected: "商家拒绝收货",
  failed: "退款失败",
};

export function afterSaleStatusLabel(status: string): string {
  return STATUS_LABELS[status] || status || "未知状态";
}

export function afterSaleTypeLabel(type: string): string {
  return type === "return_refund" ? "退货退款" : "仅退款";
}

export function canReapplyAfterSale(status: string): boolean {
  return ["rejected", "cancelled", "receipt_rejected"].includes(status);
}

export function needsReturnLogistics(type: string, status: string): boolean {
  return type === "return_refund" && status === "approved";
}
