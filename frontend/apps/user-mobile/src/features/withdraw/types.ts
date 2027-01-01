export type WithdrawConfig = {
  enabled: boolean;
  min_amount: number;
  max_amount: number;
  fee_rate: number;
  daily_limit: number;
  channels: string[];
  sandbox_fail_channels?: string[];
};

export type WithdrawAccount = {
  id: string;
  channel: string;
  account_info: string;
  is_default: boolean;
  status: string;
  created_at?: string;
};

export type WithdrawRequest = {
  id: string;
  withdraw_no: string;
  amount: number;
  fee_amount: number;
  actual_amount: number;
  channel: string;
  account_info: string;
  status: string;
  reviewer_note?: string;
  payment_no?: string;
  voucher_url?: string;
  payout_attempts?: number;
  last_error?: string;
  withdraw_account_id?: string;
  created_at?: string;
  paid_at?: string;
};

export type WithdrawMemberProfile = {
  pay_password_set: boolean;
  pay_password_locked?: boolean;
};

export const WITHDRAW_STATUS_LABELS: Record<string, string> = {
  pending: "待审核",
  approved: "待出款",
  processing: "出款中",
  paid: "已到账",
  failed: "出款失败（已解冻）",
  rejected: "已驳回",
  cancelled: "已取消",
};

export const WITHDRAW_CHANNEL_LABELS: Record<string, string> = {
  manual: "人工打款",
  wechat: "微信",
  alipay: "支付宝",
  wechat_balance: "微信零钱",
  wechat_qr: "微信收款码",
  alipay_qr: "支付宝收款码",
  bank: "银行卡",
};

export function withdrawStatusTone(status: string): "default" | "success" | "warning" | "danger" {
  if (status === "paid") return "success";
  if (status === "failed" || status === "rejected") return "danger";
  if (status === "pending" || status === "approved" || status === "processing") return "warning";
  return "default";
}
