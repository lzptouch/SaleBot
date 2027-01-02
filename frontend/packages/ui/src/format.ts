export function errorText(error: unknown, fallback = "操作失败，请稍后重试") {
  return error instanceof Error ? error.message : fallback;
}

export function formatTime(value?: string) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
}

const STATUS_NAMES: Record<string, string> = {
  active: "进行中", closed: "已关闭", bot: "智能客服", transferring: "等待人工",
  team: "人工服务", queued: "排队中", pending: "待处理", assigned: "待接入",
  accepted: "进行中", resolved: "已解决", open: "待处理", in_progress: "处理中",
  cancelled: "已取消", reopened: "已重开", normal: "普通", high: "高",
  urgent: "紧急", critical: "特急", low: "低", online: "在线", offline: "离线",
  waiting: "等待中", expired: "已超时",
  approved: "已通过", rejected: "已拒绝", published: "已发布", draft: "草稿",
  sent: "已发送", failed: "失败", success: "成功", settled: "已结算",
  running: "运行中", stopped: "已停止", disabled: "已停用", enabled: "已启用",
  revoked: "已撤销", blocked: "已拦截", block: "拦截", pass: "通过",
  delivered: "已投递", completed: "已完成", submitted: "已提交", applied: "已申请",
  paid: "已支付", unpaid: "待支付", refunded: "已退款", completed_payment: "已支付",
  processing: "处理中", shipping: "发货中", shipped: "已发货", created: "待支付",
  on: "启用", off: "停用", yes: "是", no: "否", medium: "中", info: "通知",
  warning: "提醒", error: "异常", unknown: "未知", connected: "已连接",
  connecting: "连接中", disconnected: "已断开", ready: "就绪", degraded: "降级",
  failed_login: "登录失败", none: "未中奖", won: "已中奖", pending_fulfillment: "待履约",
  recalled: "已撤回", healthy: "健康", ok: "正常",
};

export function statusText(value?: string, overrides?: Record<string, string>) {
  return value ? overrides?.[value] ?? STATUS_NAMES[value] ?? value : "—";
}
