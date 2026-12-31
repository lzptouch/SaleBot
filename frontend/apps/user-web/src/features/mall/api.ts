import { api } from "@salebot/api-client";
import type {
  CheckoutPreview,
  HotProductBoard,
  MallAddress,
  MallBalance,
  MallBanner,
  MallCart,
  MallCartItem,
  MallCategory,
  MallCategoryNode,
  MallCoupon,
  MallOrder,
  MallProduct,
  MallUserCoupon,
} from "@salebot/types";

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
  images?: string[];
  created_at?: string;
};

export type Paged<T> = { items: T[]; total: number; page: number; page_size: number };

export type ProductQuery = {
  q?: string;
  category?: string;
  category_id?: string;
  price_min?: number;
  price_max?: number;
  delivery_type?: string;
  sort?: string;
  page?: number;
  page_size?: number;
};

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== "" && value !== null) search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const mallApi = {
  products: (params: ProductQuery = {}) =>
    api.get<Paged<MallProduct>>(`/mall/products${query({ ...params })}`),
  product: (id: string, viewToken = "") =>
    api.get<MallProduct>(
      `/mall/products/${encodeURIComponent(id)}${viewToken ? `?view_token=${encodeURIComponent(viewToken)}` : ""}`,
    ),
  categories: () => api.get<{ items: MallCategory[] }>("/mall/categories"),
  categoryTree: () => api.get<{ items: MallCategoryNode[] }>("/mall/categories/tree"),
  banners: () => api.get<{ items: MallBanner[]; interval_seconds: number }>("/mall/banners"),
  recommends: (pool = "featured") =>
    api.get<{ pool: string; items: MallProduct[]; fallback: boolean }>(`/mall/recommends${query({ pool })}`),

  coupons: () => api.get<{ items: MallCoupon[] }>("/mall/coupons"),
  myCoupons: (status = "") => api.get<{ items: MallUserCoupon[] }>(`/mall/coupons/mine${query({ status })}`),
  claimCoupon: (id: string) => api.post<MallUserCoupon>(`/mall/coupons/${encodeURIComponent(id)}/claim`, {}),

  cart: () => api.get<MallCart>("/mall/cart"),
  addToCart: (skuId: string, quantity: number) =>
    api.post<MallCartItem>("/mall/cart", { sku_id: skuId, quantity }),
  updateCart: (id: string, body: { quantity?: number; selected?: boolean }) =>
    api.patch<MallCartItem>(`/mall/cart/${encodeURIComponent(id)}`, body),
  selectAllCart: (selected: boolean) => api.post<MallCart>("/mall/cart/select-all", { selected }),
  clearInvalidCart: () => api.delete<{ removed: number }>("/mall/cart/invalid"),
  removeCart: (id: string) => api.delete(`/mall/cart/${encodeURIComponent(id)}`),

  previewCheckout: (items: Array<{ sku_id?: string; product_id?: string; quantity: number }>, userCouponId = "", pointsToUse = 0) =>
    api.post<CheckoutPreview & { points_use: number; points_discount: number; points_balance: number }>("/mall/checkout/preview", { items, user_coupon_id: userCouponId, points_to_use: pointsToUse }),

  addresses: () => api.get<{ items: MallAddress[] }>("/mall/addresses"),
  createAddress: (body: Omit<MallAddress, "id" | "account_id">) => api.post<MallAddress>("/mall/addresses", body),

  createOrder: (body: {
    items: Array<{ sku_id?: string; product_id?: string; quantity: number }>;
    request_id: string;
    receiver_name?: string;
    receiver_phone?: string;
    receiver_address?: string;
    remark?: string;
    user_coupon_id?: string;
    address_id?: string;
    points_to_use?: number;
  }) => api.post<{ order: MallOrder; items: unknown[]; idempotent: boolean }>("/mall/orders", body),
  orders: (params: { status?: string; page?: number; page_size?: number } = {}) =>
    api.get<Paged<MallOrder>>(`/mall/orders${query({ ...params })}`),
  order: (id: string) => api.get<MallOrder>(`/mall/orders/${encodeURIComponent(id)}`),
  payOrder: (id: string, method: string) =>
    api.post<{ order: MallOrder; payment: unknown; idempotent: boolean }>(
      `/mall/orders/${encodeURIComponent(id)}/pay`,
      { method },
    ),
  cancelOrder: (id: string, reason = "用户取消") =>
    api.post<{ order: MallOrder }>(`/mall/orders/${encodeURIComponent(id)}/cancel`, { reason }),
  confirmOrder: (id: string) => api.post<{ order: MallOrder }>(`/mall/orders/${encodeURIComponent(id)}/confirm`, {}),

  createReview: (orderId: string, body: { order_item_id: string; rating: number; content: string; images?: string[] }) =>
    api.post<MallReview>(`/mall/orders/${encodeURIComponent(orderId)}/reviews`, body),
  productReviews: (productId: string, page = 1) =>
    api.get<{ items: MallReview[]; total: number; page: number; page_size: number; summary: { avg_rating: number; review_count: number; distribution: Record<string, number> } }>(
      `/mall/products/${encodeURIComponent(productId)}/reviews?page=${page}&page_size=10`,
    ),
  reviewHelpful: (reviewId: string) =>
    api.post<{ review_id: string; helpful_count: number }>(`/mall/reviews/${encodeURIComponent(reviewId)}/helpful`, {}),

  addFavorite: (productId: string) =>
    api.post<{ product_id: string; favorited: boolean; favorite_count: number }>(`/mall/products/${encodeURIComponent(productId)}/favorite`, {}),
  removeFavorite: (productId: string) =>
    api.delete<{ product_id: string; favorited: boolean; favorite_count: number }>(`/mall/products/${encodeURIComponent(productId)}/favorite`),
  favorites: (page = 1) =>
    api.get<Paged<MallProduct & { favorited_at?: string }>>(`/mall/favorites${query({ page, page_size: 20 })}`),
  browseHistory: (limit = 20) =>
    api.get<{ items: MallProduct[]; total: number }>(`/mall/browse-history${query({ limit })}`),

  seckillSessions: () => api.get<{ items: SeckillSession[] }>("/mall/seckill/sessions"),

  points: () => api.get<{ balance: number; total_earned: number; level: string; config: { points_per_yuan: number; max_redeem_percent: number } }>("/mall/points"),
  pointFlows: (page = 1) => api.get<Paged<{ id: string; change: number; balance_after: number; reason: string; created_at: string }>>(`/mall/points/flows${query({ page, page_size: 20 })}`),
  orderLogistics: (orderId: string) =>
    api.get<{ order_no: string; logistics_no: string; company_name: string; status_label: string; trail: Array<{ status: string; status_label: string; text: string; reached: boolean }> }>(
      `/mall/orders/${encodeURIComponent(orderId)}/logistics`,
    ),
  createRefundRequest: (orderId: string, body: { order_item_id: string; type: string; amount: number; reason: string }) =>
    api.post<MallRefundRequest>(`/mall/orders/${encodeURIComponent(orderId)}/refund-requests`, body),
  myRefundRequests: (orderId = "") =>
    api.get<Paged<MallRefundRequest>>(`/mall/refund-requests${query({ order_id: orderId })}`),
  cancelRefundRequest: (requestId: string) =>
    api.post<MallRefundRequest>(`/mall/refund-requests/${encodeURIComponent(requestId)}/cancel`, {}),
  stockHold: (skuId: string, token: string, quantity: number) =>
    api.post<{ sku_id: string; held: number }>("/mall/stock-hold", { sku_id: skuId, token, quantity }),
  createSeckillOrder: (body: { item_id: string; quantity: number; address_id?: string; request_id: string }) =>
    api.post<{ order: MallOrder; items: unknown[]; idempotent: boolean }>("/mall/seckill/orders", body),

  balance: () => api.get<MallBalance>("/mall/balance"),
  recharge: (amount: number) => api.post<{ balance: MallBalance }>("/mall/balance/recharge", { amount }),
  memberProfile: () => api.get<MemberProfile>("/mall/member/profile"),
  memberLevels: () => api.get<{ items: MemberLevel[] }>("/mall/member/levels"),
  setPayPassword: (password: string, currentPassword = "") =>
    api.post<{ account_id: string; pay_password_set: boolean }>("/mall/member/pay-password", {
      password,
      current_password: currentPassword,
    }),
  walletLogs: (assetType = "", page = 1) =>
    api.get<Paged<WalletLog>>(`/mall/wallet/logs${query({ asset_type: assetType, page, page_size: 20 })}`),
  payMethods: (scene: "order" | "recharge") =>
    api.get<{ items: PayMethod[] }>(`/mall/pay-methods${query({ scene })}`),
  rechargeTemplates: () => api.get<{ items: RechargeTemplate[] }>("/mall/recharge/templates"),
  createRechargeOrder: (templateId: string, requestId: string) =>
    api.post<RechargeOrder>("/mall/recharge/orders", { template_id: templateId, request_id: requestId }),
  rechargeOrders: (page = 1) =>
    api.get<Paged<RechargeOrder>>(`/mall/recharge/orders${query({ page, page_size: 20 })}`),
  payRechargeOrder: (id: string, method: string) =>
    api.post<RechargeOrder & { payment?: unknown; pending?: boolean }>(
      `/mall/recharge/orders/${encodeURIComponent(id)}/pay`,
      { method },
    ),
  cancelRechargeOrder: (id: string) =>
    api.post<RechargeOrder>(`/mall/recharge/orders/${encodeURIComponent(id)}/cancel`, {}),
  withdrawals: (page = 1) =>
    api.get<Paged<WithdrawRequest>>(`/mall/withdrawals${query({ page, page_size: 20 })}`),
  applyWithdrawal: (body: {
    amount: number;
    pay_password: string;
    channel: string;
    account_info: string;
    request_id: string;
  }) => api.post<WithdrawRequest>("/mall/withdrawals", body),
  cancelWithdrawal: (id: string) =>
    api.post<WithdrawRequest>(`/mall/withdrawals/${encodeURIComponent(id)}/cancel`, {}),
  brands: () => api.get<{ items: Array<{ id: string; name: string; logo: string }> }>("/mall/brands"),
  articles: (page = 1) => api.get<Paged<ContentArticle>>(`/mall/articles?page=${page}&page_size=20`),
  article: (id: string) => api.get<ContentArticle>(`/mall/articles/${encodeURIComponent(id)}`),
  policy: (type: "service" | "privacy" | "after_sale") => api.get<ContentPolicy>(`/mall/policies/${type}`),
  activityAreas: () => api.get<{ items: ContentActivityArea[] }>("/mall/activity-areas"),
  contentHome: () => api.get<ContentHome>("/mall/content/home"),
  liveRooms: () => api.get<{ items: LiveRoom[] }>("/mall/live/rooms"),
  liveRoom: (id: string) => api.get<LiveRoom>(`/mall/live/rooms/${encodeURIComponent(id)}`),
  uploadReviewImage: (file: File) => api.upload<{ url: string }>("/mall/review-images/upload", file),
  hotProducts: () => api.get<HotProductBoard>("/user/messages/hot-products"),
};

export type ContentArticle = {
  id: string;
  title: string;
  category: string;
  cover_url: string;
  summary: string;
  content: string;
  published_at?: string;
};

export type ContentPolicy = { id: string; type: string; title: string; content: string };

export type ContentActivityArea = {
  id: string;
  title: string;
  subtitle: string;
  image_url: string;
  starts_at?: string;
  ends_at?: string;
  active: boolean;
  products: Array<{ id: string; title: string; image_url: string; price: number; status: string }>;
};

export type ContentDecorationItem = {
  id: string;
  type: string;
  title: string;
  image_url: string;
  link_type: string;
  link_value: string;
  config?: Record<string, unknown>;
};

export type ContentHome = {
  decorations: Array<{ id: string; scene: string; title: string; items: ContentDecorationItem[] }>;
  activity_areas: ContentActivityArea[];
  hot_searches: Array<{ id: string; keyword: string; hit_count: number }>;
  articles: ContentArticle[];
};

export type LiveRoom = {
  id: string;
  title: string;
  cover_url: string;
  room_id: string;
  room_url: string;
  anchor_name: string;
  starts_at?: string;
  ends_at?: string;
  status: string;
  products: Array<{ id: string; title: string; image_url: string; price: number; status: string }>;
};

export type MemberLevel = {
  id: string;
  name: string;
  growth_threshold: number;
  discount_rate: number;
  benefits: string[];
  status: string;
};

export type MemberProfile = {
  account_id: string;
  growth_value: number;
  total_consume: number;
  level: MemberLevel | null;
  next_level: { id: string; name: string; growth_threshold: number; gap: number } | null;
  pay_password_set: boolean;
  pay_password_locked: boolean;
};

export type WalletLog = {
  id: string;
  asset_type: string;
  change: number;
  balance_after: number;
  frozen_after: number;
  reason: string;
  ref_id: string;
  created_at?: string;
};

export type PayMethod = {
  code: string;
  name: string;
  enabled: boolean;
  scenes: string[];
  description: string;
};

export type RechargeTemplate = {
  id: string;
  title: string;
  amount: number;
  bonus_amount: number;
  points_bonus: number;
  growth_bonus: number;
  status: string;
};

export type RechargeOrder = {
  id: string;
  recharge_no: string;
  amount: number;
  bonus_amount: number;
  total_credit: number;
  points_bonus: number;
  growth_bonus: number;
  pay_method: string;
  status: string;
  created_at?: string;
  paid_at?: string;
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
  created_at?: string;
};

export type MallRefundRequest = {
  id: string;
  refund_no: string;
  order_id: string;
  order_item_id: string;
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
  live: boolean;
  items: SeckillItem[];
};
