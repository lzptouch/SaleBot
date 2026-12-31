import { api } from "@salebot/api-client";
import type { Data } from "@salebot/ui";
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

  previewCheckout: (items: Array<{ sku_id?: string; product_id?: string; quantity: number }>, userCouponId = "", pointsToUse = 0, extra: { address_id?: string; receiver_address?: string; delivery_type?: string; selffetch_shop_id?: string } = {}) =>
    api.post<CheckoutPreview & { points_use: number; points_discount: number; points_balance: number }>("/mall/checkout/preview", { items, user_coupon_id: userCouponId, points_to_use: pointsToUse, ...extra }),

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
    delivery_type?: string;
    selffetch_shop_id?: string;
    order_source?: string;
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
  createRefundRequest: (orderId: string, body: { order_item_id: string; type: string; amount: number; reason: string; quantity?: number; evidence_images?: string[] }) =>
    api.post<MallRefundRequest>(`/mall/orders/${encodeURIComponent(orderId)}/refund-requests`, body),
  selffetchShops: () => api.get<{ enabled: boolean; items: Array<{ id: string; name: string; address: string; phone: string; business_hours: string; status: string }> }>("/mall/selffetch/shops"),
  selffetchCode: (orderId: string) => api.get<{ order_id: string; verification_code: string; verification_status: string; verified: boolean; expired: boolean; status: string; shop?: { name: string; address: string } | null }>(`/mall/selffetch/orders/${encodeURIComponent(orderId)}/code`),
  submitReturnLogistics: (requestId: string, body: { company_code: string; tracking_no: string }) =>
    api.post<MallRefundRequest>(`/mall/refund-requests/${encodeURIComponent(requestId)}/return-logistics`, body),
  reapplyRefund: (requestId: string) => api.post<MallRefundRequest>(`/mall/refund-requests/${encodeURIComponent(requestId)}/reapply`, {}),
  siteConfig: () => api.get<{ site: Record<string, any>; service: Record<string, any>; map: Record<string, any>; features: Record<string, any> }>("/mall/site-config"),
  sendSmsCode: (purpose: string, mobile?: string) => api.post<{ sent: boolean; provider: string; expires_in: number; debug_code?: string }>("/mall/sms/send", { purpose, mobile }),
  wechatBinding: () => api.get<{ binding: Record<string, any> | null; status: Record<string, any> }>("/mall/wechat/mini/binding"),
  bindWechatMini: (code: string) => api.post<Record<string, any>>("/mall/wechat/mini/bind", { code }),
  unbindWechatMini: () => api.delete<Record<string, any>>("/mall/wechat/mini/bind"),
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
    withdraw_account_id?: string;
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

  orderCoupons: (total?: number) =>
    api.get<{ items: MallUserCoupon[] }>(`/mall/order-coupons${query({ total })}`),
  activityArea: (id: string) =>
    api.get<MallActivityAreaDetail>(`/mall/activity-areas/${encodeURIComponent(id)}`),

  teamActivities: () => api.get<{ items: MallTeamActivity[] }>("/mall/team/activities"),
  teamActivity: (id: string) =>
    api.get<MallTeamActivity>(`/mall/team/activities/${encodeURIComponent(id)}`),
  createTeamOrder: (body: {
    mode?: "open" | "join";
    activity_id?: string;
    found_id?: string;
    address_id?: string;
    request_id?: string;
  }) => api.post<MallTeamOrderResult>("/mall/team/orders", body),
  teamFound: (id: string) => api.get<MallTeamFound>(`/mall/team/found/${encodeURIComponent(id)}`),
  myTeam: (page = 1) => api.get<Paged<MallTeamFound>>(`/mall/team/my${query({ page, page_size: 20 })}`),

  bargainActivities: () => api.get<{ items: MallBargainActivity[] }>("/mall/bargain/activities"),
  bargainActivity: (id: string) =>
    api.get<MallBargainActivity>(`/mall/bargain/activities/${encodeURIComponent(id)}`),
  sponsorBargain: (activityId: string, requestId: string) =>
    api.post<MallBargainLaunch>("/mall/bargain/sponsor", { activity_id: activityId, request_id: requestId }),
  knifeBargain: (launchId: string) =>
    api.post<MallBargainLaunch>(`/mall/bargain/launch/${encodeURIComponent(launchId)}/knife`, {}),
  bargainLaunch: (id: string) =>
    api.get<MallBargainLaunch>(`/mall/bargain/launch/${encodeURIComponent(id)}`),
  closeBargainLaunch: (id: string) =>
    api.post<MallBargainLaunch>(`/mall/bargain/launch/${encodeURIComponent(id)}/close`, {}),
  myBargain: (page = 1) => api.get<Paged<MallBargainLaunch>>(`/mall/bargain/my${query({ page, page_size: 20 })}`),
  createBargainOrder: (body: { launch_id: string; address_id?: string; request_id: string }) =>
    api.post<{ order: MallOrder; items: unknown[]; idempotent: boolean }>("/mall/bargain/orders", body),

  signIn: () => api.post<MallSignResult>("/mall/sign", {}),
  signCalendar: (month = "") => api.get<MallSignCalendar>(`/mall/sign/calendar${query({ month })}`),
  signRules: () => api.get<{ items: MallSignRule[] }>("/mall/sign/rules"),

  luckdrawPrizes: () =>
    api.get<{ items: MallLuckdrawPrize[]; config: MallLuckdrawConfig }>("/mall/luckdraw/prizes"),
  luckdrawConfig: () => api.get<MallLuckdrawConfig>("/mall/luckdraw/config"),
  luckdrawDraw: (requestId: string) =>
    api.post<MallLuckdrawResult>("/mall/luckdraw/draw", { request_id: requestId }),
  luckdrawRecords: (page = 1) =>
    api.get<Paged<MallLuckdrawRecord>>(`/mall/luckdraw/records${query({ page, page_size: 20 })}`),
  luckdrawWinners: (limit = 20) =>
    api.get<{ items: MallLuckdrawWinner[] }>(`/mall/luckdraw/winners${query({ limit })}`),

  marketingConfig: () => api.get<MallMarketingConfig>("/mall/marketing/config"),
  marketingMine: () => api.get<{ invited_by: string; invite_count: number }>("/mall/marketing/mine"),
  bindInvite: (inviterId: string) =>
    api.post<Data>("/mall/marketing/invite", { inviter_id: inviterId }),

  distributionStatus: () => api.get<MallDistributionStatus>("/mall/distribution/status"),
  distributionOverview: () => api.get<MallDistributionOverview>("/mall/distribution/overview"),
  applyDistribution: (note = "") => api.post<Data>("/mall/distribution/apply", { note }),
  bindDistribution: (body: { invite_code?: string; inviter_id?: string }) =>
    api.post<Data>("/mall/distribution/bind", body),
  distributionPoster: () =>
    api.get<{ invite_code: string; invite_link: string; share_text: string }>("/mall/distribution/poster"),
  distributionLevels: () => api.get<{ items: MallDistributionLevel[] }>("/mall/distribution/levels"),
  distributionGoods: () =>
    api.get<{ items: Array<{ id: string; product_id: string; ratio: number; is_distribution: boolean; product?: { id: string; title: string } }> }>(
      "/mall/distribution/goods",
    ),
  distributionTeam: (depth = 0, page = 1) =>
    api.get<Paged<MallDistributionTeamItem> & { counts: Record<string, number> }>(
      `/mall/distribution/team${query({ depth, page, page_size: 20 })}`,
    ),
  distributionOrders: (status = "", page = 1) =>
    api.get<Paged<MallDistributionCommission>>(`/mall/distribution/orders${query({ status, page, page_size: 20 })}`),
  distributionCommissions: (status = "", page = 1) =>
    api.get<Paged<MallDistributionCommission>>(`/mall/distribution/commissions${query({ status, page, page_size: 20 })}`),
  distributionMonthBill: () => api.get<{ items: MallDistributionMonthBill[] }>("/mall/distribution/month-bill"),
  distributionMonthBillDetail: (month: string) =>
    api.get<MallDistributionMonthBillDetail>(`/mall/distribution/month-bill/${encodeURIComponent(month)}`),

  withdrawConfig: () => api.get<MallWithdrawConfig>("/mall/withdraw/config"),
  withdrawAccounts: () => api.get<{ items: MallWithdrawAccount[] }>("/mall/withdraw/accounts"),
  createWithdrawAccount: (body: { channel: string; account_info: string; is_default?: boolean }) =>
    api.post<MallWithdrawAccount>("/mall/withdraw/accounts", body),
  deleteWithdrawAccount: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/mall/withdraw/accounts/${encodeURIComponent(id)}`),
  withdrawDetail: (id: string) => api.get<WithdrawRequest>(`/mall/withdrawals/${encodeURIComponent(id)}`),
};

export type MallTeamActivity = {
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
  product?: { id: string; title: string; image_url: string; delivery_type: string; status: string };
  sku?: { id: string; spec_text: string; code: string; price: number; stock: number };
  open_founds?: MallTeamFound[];
};

export type MallTeamFollow = {
  id: string;
  found_id: string;
  account_id: string;
  order_id: string;
  is_leader: boolean;
  status: string;
  joined_at?: string;
};

export type MallTeamFound = {
  id: string;
  activity_id: string;
  leader_account_id: string;
  need: number;
  joined: number;
  status: string;
  expire_at: string;
  order_id: string;
  activity?: MallTeamActivity;
  follows?: MallTeamFollow[];
  paid_count?: number;
  pending_count?: number;
  remaining?: number;
  my_follow?: MallTeamFollow | null;
};

export type MallTeamOrderResult = {
  order: MallOrder;
  items: unknown[];
  idempotent: boolean;
  found?: MallTeamFound;
};

export type MallBargainActivity = {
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
  product?: { id: string; title: string; image_url: string; delivery_type: string; status: string };
  sku?: { id: string; spec_text: string; code: string; price: number; stock: number };
  success_count?: number;
};

export type MallBargainKnife = {
  id: string;
  helper_account_id: string;
  amount: number;
  created_at: string;
};

export type MallBargainLaunch = {
  id: string;
  bargain_id: string;
  account_id: string;
  current_price: number;
  status: string;
  expire_at: string;
  order_id: string;
  idempotent?: boolean;
  cut_amount?: number;
  remaining_amount?: number;
  knife_count?: number;
  knives?: MallBargainKnife[];
  bargain?: MallBargainActivity;
};

export type MallSignRule = {
  id: string;
  days: number;
  reward_integral: number;
  reward_growth: number;
  is_cycle: boolean;
  status: string;
};

export type MallSignRecord = {
  id: string;
  sign_date: string;
  days: number;
  reward_integral: number;
  reward_growth: number;
  created_at?: string;
};

export type MallSignResult = {
  record: MallSignRecord;
  already_signed: boolean;
  days: number;
  reward_integral: number;
  reward_growth: number;
};

export type MallSignCalendar = {
  month: string;
  today: string;
  signed_today: boolean;
  continuous_days: number;
  total_days: number;
  records: MallSignRecord[];
  rules: MallSignRule[];
};

export type MallLuckdrawConfig = {
  enabled: boolean;
  cost_integral: number;
  daily_limit: number;
  total_limit: number;
};

export type MallLuckdrawPrize = {
  id: string;
  name: string;
  prize_type: string;
  value: string;
  weight: number;
  stock: number;
  status: string;
  sort_order: number;
  available: boolean;
};

export type MallLuckdrawRecord = {
  id: string;
  prize_id: string;
  prize_name: string;
  prize_type: string;
  cost_integral: number;
  result: string;
  prize_points?: number;
  coupon_id?: string;
  points_balance?: number;
  created_at?: string;
};

export type MallLuckdrawResult = {
  record: MallLuckdrawRecord;
  idempotent: boolean;
  config: MallLuckdrawConfig;
};

export type MallLuckdrawWinner = {
  id: string;
  prize_name: string;
  prize_type: string;
  result: string;
  account_hint: string;
  created_at: string;
};

export type MallMarketingConfig = {
  enabled: boolean;
  register: { enabled: boolean; points: number; growth: number; coupon_ids: string[] };
  order: {
    enabled: boolean;
    points_fixed: number;
    points_per_yuan: number;
    growth_fixed: number;
    growth_per_yuan: number;
  };
  invite: {
    enabled: boolean;
    inviter_points: number;
    invitee_points: number;
    inviter_growth: number;
    invitee_growth: number;
    inviter_coupon_ids: string[];
    invitee_coupon_ids: string[];
  };
  activities: { team: boolean; bargain: boolean; sign: boolean; luckdraw: boolean };
};

export type MallActivityAreaDetail = {
  id: string;
  title: string;
  subtitle: string;
  products: Array<{ id: string; title: string; image_url: string; price: number; status: string }>;
  coupons: Array<{ id: string; title: string; type: string; threshold_amount: number; discount_amount: number; discount_rate: number; get_type: string }>;
  marketing_items: Array<{ type: string; item: MallTeamActivity | MallBargainActivity | SeckillSession }>;
};

export type MallDistributionLevel = {
  id: string;
  name: string;
  level: number;
  ratio: number;
  condition_type: string;
  condition_value: number;
  status: string;
};

export type MallDistributionMember = {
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

export type MallDistributionStatus = {
  enabled: boolean;
  member: MallDistributionMember | null;
  latest_application: { id: string; status: string; note: string; reviewer_note: string } | null;
};

export type MallDistributionOverview = {
  enabled: boolean;
  config: { max_depth: number; settle_days: number };
  member: MallDistributionMember | null;
  level: { id: string; name: string; level: number; ratio: number } | null;
  invite_code: string;
  invite_link: string;
  parent_account_id: string;
  wallet: { balance: number; frozen: number; available: number };
  commission: { pending: number; settled: number; invalid: number; total: number; counts?: Record<string, number> };
  order_count: number;
  invite_count: number;
  fans: { depth_1: number; depth_2: number; depth_3: number; total: number };
};

export type MallDistributionTeamItem = {
  account_id: string;
  display_name: string;
  username: string;
  depth: number;
  bound_at: string;
};

export type MallDistributionCommission = {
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

export type MallDistributionMonthBill = {
  month: string;
  order_count: number;
  commission_total: number;
  settled_total: number;
  pending_total: number;
  invalid_total: number;
};

export type MallDistributionMonthBillDetail = MallDistributionMonthBill & {
  items: MallDistributionCommission[];
};

export type MallWithdrawConfig = {
  enabled: boolean;
  min_amount: number;
  max_amount: number;
  fee_rate: number;
  daily_limit: number;
  channels: string[];
  sandbox_fail_channels: string[];
};

export type MallWithdrawAccount = {
  id: string;
  channel: string;
  account_info: string;
  is_default: boolean;
  status: string;
  created_at?: string;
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
  payment_no?: string;
  voucher_url?: string;
  payout_attempts?: number;
  last_error?: string;
  withdraw_account_id?: string;
  created_at?: string;
  paid_at?: string;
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
  return_company_code?: string;
  return_tracking_no?: string;
  quantity?: number;
  evidence_images?: string[];
  reapplied_from?: string;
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
