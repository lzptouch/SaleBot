export type DistributionLevel = {
  id: string;
  name: string;
  level: number;
  ratio: number;
  condition_type: string;
  condition_value: number;
  status: string;
};

export type DistributionMember = {
  id: string;
  account_id: string;
  level_id: string;
  is_distribution: boolean;
  is_frozen: boolean;
  invite_code: string;
  parent_account_id: string;
  applied_at?: string;
  approved_at?: string;
  level?: { id: string; name: string; level: number; ratio: number } | null;
};

export type DistributionApplication = {
  id: string;
  status: string;
  note: string;
  reviewer_note?: string;
};

export type DistributionStatus = {
  enabled: boolean;
  member: DistributionMember | null;
  latest_application: DistributionApplication | null;
};

export type DistributionOverview = {
  enabled: boolean;
  config: { max_depth: number; settle_days: number };
  member: DistributionMember | null;
  level: { id: string; name: string; level: number; ratio: number } | null;
  invite_code: string;
  invite_link: string;
  parent_account_id: string;
  wallet: { balance: number; frozen: number; available: number };
  commission: {
    pending: number;
    settled: number;
    invalid: number;
    total: number;
    counts?: Record<string, number>;
  };
  order_count: number;
  invite_count: number;
  fans: { depth_1: number; depth_2: number; depth_3: number; total: number };
};

export type DistributionTeamItem = {
  account_id: string;
  display_name: string;
  username: string;
  depth: number;
  bound_at: string;
};

export type DistributionCommission = {
  id: string;
  order_id: string;
  order_item_id: string;
  account_id: string;
  level: number;
  ratio: number;
  base_amount: number;
  commission_amount: number;
  status: string;
  settle_at?: string;
  invalid_reason: string;
  created_at?: string;
  order?: { id: string; order_no: string; status: string; pay_amount: number; paid_at: string };
  item?: { id: string; title: string; sku_title: string; subtotal: number };
};

export type DistributionMonthBill = {
  month: string;
  order_count: number;
  commission_total: number;
  settled_total: number;
  pending_total: number;
  invalid_total: number;
};

export type DistributionMonthBillDetail = DistributionMonthBill & {
  items: DistributionCommission[];
};

export type DistributionPoster = {
  invite_code: string;
  invite_link: string;
  share_text: string;
};

export type DistributionGoods = {
  id: string;
  product_id: string;
  ratio: number;
  is_distribution: boolean;
  product?: { id: string; title: string; status: string };
};

export const DISTRIBUTION_APPLICATION_LABELS: Record<string, string> = {
  pending: "待审核",
  approved: "已通过",
  rejected: "已驳回",
};

export const COMMISSION_STATUS_LABELS: Record<string, string> = {
  pending: "待结算",
  settled: "已结算",
  invalid: "已失效",
};

export function commissionStatusTone(status: string): "default" | "success" | "warning" | "danger" {
  if (status === "settled") return "success";
  if (status === "pending") return "warning";
  if (status === "invalid") return "danger";
  return "default";
}

export function distributionLevelCondition(level: DistributionLevel): string {
  if (level.condition_type === "order_count") return `分销订单数 ≥ ${level.condition_value}`;
  if (level.condition_type === "invite_count") return `邀请人数 ≥ ${level.condition_value}`;
  if (level.condition_type === "commission") return `累计佣金 ≥ ¥${level.condition_value}`;
  return "无升级条件";
}
