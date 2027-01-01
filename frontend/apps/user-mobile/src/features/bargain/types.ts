import type { MallOrder } from "@salebot/types";

export type BargainProduct = {
  id: string;
  title: string;
  image_url: string;
  delivery_type: "virtual" | "physical";
  status: string;
};

export type BargainActivity = {
  id: string;
  product_id: string;
  sku_id: string;
  start_price: number;
  floor_price: number;
  starts_at: string;
  ends_at: string;
  time_limit_seconds: number;
  limit_count: number;
  knife_min_amount: number;
  knife_max_amount: number;
  status: string;
  live: boolean;
  product?: BargainProduct;
  sku?: { id: string; spec_text: string; code: string; price: number; stock: number };
  success_count?: number;
};

export type BargainKnife = {
  id: string;
  helper_account_id: string;
  amount: number;
  created_at: string;
};

export type BargainLaunch = {
  id: string;
  bargain_id: string;
  account_id: string;
  current_price: number;
  status: string;
  expire_at: string;
  order_id: string;
  expired?: boolean;
  idempotent?: boolean;
  cut_amount?: number;
  remaining_amount?: number;
  knife_count?: number;
  knives?: BargainKnife[];
  bargain?: BargainActivity;
};

export type BargainOrderResult = {
  order: MallOrder;
  items: unknown[];
  idempotent: boolean;
};

export const BARGAIN_LAUNCH_LABELS: Record<string, string> = {
  ongoing: "砍价中",
  success: "已砍到底价",
  expired: "已过期",
  closed: "已关闭",
};

export function effectiveBargainStatus(launch: Pick<BargainLaunch, "status" | "expired">): string {
  return launch.status === "ongoing" && launch.expired ? "expired" : launch.status;
}

export function bargainStatusTone(status: string): "default" | "success" | "danger" | "warning" | "primary" {
  if (status === "success") return "success";
  if (status === "expired" || status === "closed") return "default";
  if (status === "ongoing") return "primary";
  return "default";
}
