import type { MallOrder } from "@salebot/types";

export type TeamActivity = {
  id: string;
  product_id: string;
  sku_id: string;
  team_price: number;
  people_num: number;
  time_limit_seconds: number;
  starts_at: string;
  ends_at: string;
  status: string;
  stock: number;
  sold: number;
  per_user_limit: number;
  remaining_stock: number;
  live: boolean;
  product?: {
    id: string;
    title: string;
    image_url: string;
    delivery_type: "virtual" | "physical";
    status: string;
  };
  sku?: { id: string; spec_text: string; code: string; price: number; stock: number };
  open_founds?: TeamFound[];
};

export type TeamFollow = {
  id: string;
  found_id: string;
  account_id: string;
  order_id: string;
  is_leader: boolean;
  status: string;
  joined_at?: string;
};

export type TeamFound = {
  id: string;
  activity_id: string;
  leader_account_id: string;
  need: number;
  joined: number;
  status: string;
  expire_at: string;
  order_id: string;
  activity?: TeamActivity;
  follows?: TeamFollow[];
  paid_count?: number;
  pending_count?: number;
  remaining?: number;
  my_follow?: TeamFollow | null;
};

export type TeamOrderResult = {
  order: MallOrder;
  items: unknown[];
  idempotent: boolean;
  found?: TeamFound;
};

export const TEAM_STATUS_LABELS: Record<string, string> = {
  open: "拼团中",
  success: "已成团",
  failed: "未成团（已自动退款）",
  closed: "已关闭",
};

export const TEAM_FOLLOW_STATUS_LABELS: Record<string, string> = {
  pending: "待支付",
  joined: "已参团",
  cancelled: "已取消",
  refunded: "已退款",
};

export function teamStatusTone(status: string): "default" | "success" | "danger" | "warning" | "primary" {
  if (status === "success") return "success";
  if (status === "failed" || status === "closed") return "danger";
  if (status === "open") return "primary";
  return "default";
}

export function teamFollowTone(status: string): "default" | "success" | "warning" | "danger" {
  if (status === "joined") return "success";
  if (status === "pending") return "warning";
  if (status === "refunded") return "danger";
  return "default";
}
