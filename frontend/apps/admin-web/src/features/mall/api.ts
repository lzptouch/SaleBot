import { api } from "@salebot/api-client";
import type { Data } from "@salebot/ui";
import type { MallBanner, MallCategoryNode, MallCoupon, MallOrder, MallProduct, MallRecommendItem, MallSku } from "@salebot/types";

export type Paged<T> = { items: T[]; total: number; page: number; page_size: number };

export type MallReview = {
  id: string;
  order_id: string;
  order_item_id: string;
  product_id: string;
  account_id: string;
  rating: number;
  content: string;
  status: string;
  reply?: string;
  helpful_count?: number;
  created_at?: string;
};

export type MallStats = {
  gmv_trend?: Array<{ date: string; amount: number }>;
  funnel?: { created: number; paid: number; shipped: number; completed: number };
  repeat_rate?: number;
  top_products?: Array<{ id: string; title: string; sales: number }>;
  slow_products?: Array<{ id: string; title: string }>;
  refund_reasons?: Array<{ reason: string; count: number }>;

  total_orders: number;
  paid_orders: number;
  completed_orders: number;
  revenue: number;
  avg_order_amount: number;
  product_count: number;
  sku_count: number;
  categories: Array<{ category: string; count: number }>;
  generated_at: string;
};

export type ProductPayload = {
  title: string;
  subtitle?: string;
  category?: string;
  category_id?: string;
  image_url?: string;
  gallery?: string[];
  sku?: string;
  price: number;
  delivery_type: "virtual" | "physical";
  description?: string;
  detail?: string;
  vendor?: string;
  status?: string;
  skus?: Array<{ code?: string; spec_text?: string; price: number; stock: number; status?: string }>;
};

export type SkuPayload = {
  code: string;
  spec_text?: string;
  price: number;
  stock: number;
  status?: string;
  image_url?: string;
  sort_order?: number;
};

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== "") search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const adminMallApi = {
  products: (params: { q?: string; category?: string; category_id?: string; page?: number; page_size?: number } = {}) =>
    api.get<Paged<MallProduct>>(`/admin/mall/products${query({ ...params })}`),
  product: (id: string) => api.get<MallProduct>(`/admin/mall/products/${encodeURIComponent(id)}`),
  createProduct: (body: ProductPayload) => api.post<MallProduct>("/admin/mall/products", body),
  updateProduct: (id: string, body: Partial<ProductPayload>) =>
    api.patch<MallProduct>(`/admin/mall/products/${encodeURIComponent(id)}`, body),
  deleteProduct: (id: string) =>
    api.delete<{ id: string; removed: boolean }>(`/admin/mall/products/${encodeURIComponent(id)}`),
  publishProduct: (id: string, action: "on" | "off" | "draft") =>
    api.post<{ status: string }>(`/admin/mall/products/${encodeURIComponent(id)}/publish`, { action }),

  skus: (productId = "") =>
    api.get<{ items: MallSku[] }>(`/admin/mall/skus${productId ? `?product_id=${encodeURIComponent(productId)}` : ""}`),
  createSku: (productId: string, body: SkuPayload) =>
    api.post<MallSku>(`/admin/mall/products/${encodeURIComponent(productId)}/skus`, body),
  updateSku: (skuId: string, body: Partial<SkuPayload>) =>
    api.patch<MallSku>(`/admin/mall/skus/${encodeURIComponent(skuId)}`, body),
  deleteSku: (skuId: string) =>
    api.delete<{ id: string; removed: boolean }>(`/admin/mall/skus/${encodeURIComponent(skuId)}`),
  adjustStock: (skuId: string, delta: number) =>
    api.post<{ sku_id: string; product_id: string; stock: number }>(
      `/admin/mall/skus/${encodeURIComponent(skuId)}/stock`,
      { delta },
    ),

  orders: (params: { status?: string; page?: number; page_size?: number } = {}) =>
    api.get<Paged<MallOrder>>(`/admin/mall/orders${query({ ...params })}`),
  order: (id: string) => api.get<MallOrder>(`/admin/mall/orders/${encodeURIComponent(id)}`),
  shipOrder: (id: string, logisticsNo: string) =>
    api.post<{ order: MallOrder }>(`/admin/mall/orders/${encodeURIComponent(id)}/ship`, { logistics_no: logisticsNo }),
  cancelOrder: (id: string, reason: string) =>
    api.post<{ order: MallOrder }>(`/admin/mall/orders/${encodeURIComponent(id)}/cancel`, { reason }),
  refundOrder: (id: string, reason: string) =>
    api.post<{ order: MallOrder }>(`/admin/mall/orders/${encodeURIComponent(id)}/refund`, { reason }),

  reconcileImport: (channel: string, records: unknown) => api.post<Data>("/admin/mall/reconcile/import", { channel, records }),
  reconcileDiffs: (status = "") => api.get<{ items: Data[] }>(`/admin/mall/reconcile/diffs${status ? `?status=${status}` : ""}`),
  reconcileResolve: (diffId: number, action: string, note: string) => api.post<Data>(`/admin/mall/reconcile/diffs/${diffId}/resolve`, { action, note }),
  refundAutoRule: () => api.get<{ enabled: boolean; max_amount: number }>("/admin/mall/refund-auto-rule"),
  saveRefundAutoRule: (body: Data) => api.put<Data>("/admin/mall/refund-auto-rule", body),
  stats: (category_id = "") => api.get<MallStats>(`/admin/mall/stats${category_id ? `?category_id=${encodeURIComponent(category_id)}` : ""}`),

  categoryTree: () => api.get<{ items: MallCategoryNode[] }>("/admin/mall/categories/tree"),
  createCategory: (body: { name: string; parent_id?: string; icon?: string; sort_order?: number; status?: string }) =>
    api.post<MallCategoryNode>("/admin/mall/categories", body),
  updateCategory: (id: string, body: Partial<{ name: string; parent_id: string; icon: string; sort_order: number; status: string }>) =>
    api.patch<MallCategoryNode>(`/admin/mall/categories/${encodeURIComponent(id)}`, body),
  deleteCategory: (id: string) => api.delete<{ id: string; deleted: boolean }>(`/admin/mall/categories/${encodeURIComponent(id)}`),

  banners: () => api.get<{ items: MallBanner[] }>("/admin/mall/banners"),
  createBanner: (body: Partial<MallBanner>) => api.post<MallBanner>("/admin/mall/banners", body),
  updateBanner: (id: string, body: Partial<MallBanner>) => api.patch<MallBanner>(`/admin/mall/banners/${encodeURIComponent(id)}`, body),
  deleteBanner: (id: string) => api.delete<{ id: string; deleted: boolean }>(`/admin/mall/banners/${encodeURIComponent(id)}`),

  recommends: () => api.get<{ pool: string; items: MallProduct[]; fallback: boolean }>("/admin/mall/recommends"),
  saveRecommend: (body: { pool: string; product_id: string; sort_order?: number; status?: string }) =>
    api.post<MallRecommendItem>("/admin/mall/recommends", body),
  deleteRecommend: (id: string) => api.delete<{ id: string; deleted: boolean }>(`/admin/mall/recommends/${encodeURIComponent(id)}`),

  createCoupon: (body: Partial<MallCoupon> & { title: string }) => api.post<MallCoupon>("/admin/mall/coupons", body),
  updateCoupon: (id: string, body: Partial<MallCoupon>) => api.patch<MallCoupon>(`/admin/mall/coupons/${encodeURIComponent(id)}`, body),
  grantCoupon: (id: string, accountIds: string[] = []) =>
    api.post<{ coupon_id: string; granted: number }>(`/admin/mall/coupons/${encodeURIComponent(id)}/grant`, { account_ids: accountIds }),
  reviews: (params: { status?: string; page?: number; page_size?: number } = {}) =>
    api.get<Paged<MallReview>>(`/admin/mall/reviews${query({ ...params })}`),
  moderateReview: (id: string, body: { action: "approve" | "hide" | "show"; reply?: string }) =>
    api.post<MallReview>(`/admin/mall/reviews/${encodeURIComponent(id)}/moderate`, body),
  pushCampaign: (body: { title: string; content: string; link?: string; account_ids?: string[] }) =>
    api.post<{ delivered: number }>("/admin/mall/messages/campaign", body),
  seckillSessions: () => api.get<{ items: SeckillSession[] }>("/admin/mall/seckill/sessions"),
  createSeckillSession: (body: { title: string; starts_at: string; ends_at: string }) =>
    api.post<SeckillSession>("/admin/mall/seckill/sessions", body),
  updateSeckillSession: (id: string, body: Partial<{ title: string; starts_at: string; ends_at: string; status: string }>) =>
    api.patch<SeckillSession>(`/admin/mall/seckill/sessions/${encodeURIComponent(id)}`, body),
  addSeckillItem: (sessionId: string, body: { sku_id: string; seckill_price: number; activity_stock: number }) =>
    api.post<SeckillItem>(`/admin/mall/seckill/sessions/${encodeURIComponent(sessionId)}/items`, body),
  updateSeckillItem: (id: string, body: Partial<{ seckill_price: number; activity_stock: number }>) =>
    api.patch<SeckillItem>(`/admin/mall/seckill/items/${encodeURIComponent(id)}`, body),
  removeSeckillItem: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/seckill/items/${encodeURIComponent(id)}`),
  refundRequests: (params: { status?: string; page?: number; page_size?: number } = {}) =>
    api.get<Paged<MallRefundRequest>>(`/admin/mall/refund-requests${query({ ...params })}`),
  reviewRefund: (id: string, body: { action: "approve" | "reject"; note?: string }) =>
    api.post<MallRefundRequest>(`/admin/mall/refund-requests/${encodeURIComponent(id)}/review`, body),
  refundReceipt: (id: string, note = "") =>
    api.post<MallRefundRequest>(`/admin/mall/refund-requests/${encodeURIComponent(id)}/receipt`, { note }),
  pointsConfig: () => api.get<{ earn_per_yuan: number; points_per_yuan: number; max_redeem_percent: number; enabled: boolean }>("/admin/mall/points-config"),
  savePointsConfig: (body: { earn_per_yuan: number; points_per_yuan: number; max_redeem_percent: number; enabled: boolean }) =>
    api.put<unknown>("/admin/mall/points-config", body),
  remindConfig: () => api.get<{ cart_remind_enabled: boolean; repurchase_remind_enabled: boolean }>("/admin/mall/remind-config"),
  saveRemindConfig: (body: { cart_remind_enabled: boolean; repurchase_remind_enabled: boolean }) =>
    api.put<unknown>("/admin/mall/remind-config", body),
};

export type MallRefundRequest = {
  id: string;
  refund_no: string;
  order_id: string;
  order_item_id: string;
  account_id: string;
  type: string;
  amount: number;
  reason: string;
  status: string;
  logistics_no?: string;
  operator_note?: string;
  created_at?: string;
};

export type SeckillItem = {
  id: string;
  session_id: string;
  sku_id: string;
  seckill_price: number;
  activity_stock: number;
  sold: number;
  product?: { id: string; title: string; image_url: string; delivery_type: string; status: string };
  sku?: { id: string; spec_text: string; code: string; price: number };
};

export type SeckillSession = {
  id: string;
  title: string;
  starts_at: string;
  ends_at: string;
  status: string;
  live?: boolean;
  items: SeckillItem[];
};
