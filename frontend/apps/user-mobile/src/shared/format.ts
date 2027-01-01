export function formatDateTime(value?: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function roleLabel(role: string): string {
  return ({ user: "用户", agent: "客服", reviewer: "审核员", admin: "管理员" } as Record<string, string>)[role] ?? role;
}

export function statusLabel(value?: string | null): string {
  if (!value) return "未知状态";
  return ({
    active: "进行中",
    closed: "已关闭",
    bot: "智能客服",
    transferring: "等待人工",
    team: "人工服务",
    closing: "结束中",
    queued: "排队中",
    pending: "待处理",
    assigned: "处理中",
    accepted: "已接入",
    open: "待处理",
    resolved: "已解决",
    cancelled: "已取消",
    waiting: "排队中",
    online: "在线",
    offline: "离线",
    low: "低",
    normal: "普通",
    high: "高",
    urgent: "紧急",
    created: "待支付",
    paid: "已支付",
    shipped: "已发货",
    completed: "已完成",
    refunded: "已退款",
  } as Record<string, string>)[value] ?? value;
}
