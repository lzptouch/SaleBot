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
};

export function statusText(value?: string, overrides?: Record<string, string>) {
  return value ? overrides?.[value] ?? STATUS_NAMES[value] ?? value : "—";
}
