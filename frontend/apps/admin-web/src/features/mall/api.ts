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

function query(params: Record<string, string | number | boolean | undefined>): string {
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

  orders: (params: { status?: string; order_type?: string; order_source?: string; keyword?: string; include_deleted?: boolean; page?: number; page_size?: number } = {}) =>
    api.get<Paged<MallOrder>>(`/admin/mall/orders${query({ ...params })}`),
  order: (id: string) => api.get<MallOrder>(`/admin/mall/orders/${encodeURIComponent(id)}`),
  shipOrder: (id: string, logisticsNo: string, companyCode = "") =>
    api.post<{ order: MallOrder; delivery?: Data; idempotent?: boolean }>(`/admin/mall/orders/${encodeURIComponent(id)}/ship`, { logistics_no: logisticsNo, company_code: companyCode || undefined }),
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
  members: (keyword = "", page = 1) =>
    api.get<Paged<MallMember>>(`/admin/mall/members${query({ keyword, page, page_size: 20 })}`),
  memberLevels: () => api.get<{ items: MallMemberLevel[] }>("/admin/mall/member/levels"),
  adjustMember: (accountId: string, body: { growth_delta?: number; level_id?: string; group_id?: string }) =>
    api.post<MallMemberProfile>(`/admin/mall/members/${encodeURIComponent(accountId)}/adjust`, body),
  accountLogs: (params: { account_id?: string; asset_type?: string; page?: number } = {}) =>
    api.get<Paged<MallAccountLog>>(`/admin/mall/account-logs${query({ ...params, page_size: 20 })}`),
  payMethods: () => api.get<{ items: MallPayMethod[] }>("/admin/mall/pay-methods"),
  savePayMethods: (methods: MallPayMethod[]) =>
    api.put<{ items: MallPayMethod[] }>("/admin/mall/pay-methods", { methods }),
  rechargeTemplates: () => api.get<{ items: MallRechargeTemplate[] }>("/admin/mall/recharge/templates"),
  createRechargeTemplate: (body: Partial<MallRechargeTemplate> & { title: string; amount: number }) =>
    api.post<MallRechargeTemplate>("/admin/mall/recharge/templates", body),
  updateRechargeTemplate: (id: string, body: Partial<MallRechargeTemplate>) =>
    api.patch<MallRechargeTemplate>(`/admin/mall/recharge/templates/${encodeURIComponent(id)}`, body),
  rechargeOrders: (params: { status?: string; page?: number } = {}) =>
    api.get<Paged<MallRechargeOrder>>(`/admin/mall/recharge/orders${query({ ...params, page_size: 20 })}`),
  withdrawals: (params: { status?: string; page?: number } = {}) =>
    api.get<Paged<MallWithdrawRequest>>(`/admin/mall/withdrawals${query({ ...params, page_size: 20 })}`),
  reviewWithdrawal: (id: string, body: { action: "approve" | "reject"; note?: string }) =>
    api.post<MallWithdrawRequest>(`/admin/mall/withdrawals/${encodeURIComponent(id)}/review`, body),
  payWithdrawal: (id: string, note: string) =>
    api.post<MallWithdrawRequest>(`/admin/mall/withdrawals/${encodeURIComponent(id)}/pay`, { note }),
  withdrawConfig: () => api.get<{ enabled: boolean; min_amount: number; max_amount: number; fee_rate: number; daily_limit: number; channels: string[]; sandbox_fail_channels: string[] }>("/admin/mall/withdraw-config"),
  saveWithdrawConfig: (body: { enabled: boolean; min_amount: number; max_amount: number; fee_rate: number; daily_limit?: number; channels: string[]; sandbox_fail_channels?: string[] }) =>
    api.put<unknown>("/admin/mall/withdraw-config", body),
  contentBrands: () => api.get<{ items: MallContentBrand[] }>("/admin/mall/content/brands"),
  createContentBrand: (body: { name: string; logo?: string; description?: string }) =>
    api.post<MallContentBrand>("/admin/mall/content/brands", body),
  deleteContentBrand: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/content/brands/${encodeURIComponent(id)}`),
  contentSuppliers: () => api.get<{ items: MallContentSupplier[] }>("/admin/mall/content/suppliers"),
  createContentSupplier: (body: { name: string; contact?: string; phone?: string }) =>
    api.post<MallContentSupplier>("/admin/mall/content/suppliers", body),
  contentPolicies: () => api.get<{ items: MallContentPolicy[] }>("/admin/mall/content/policies"),
  saveContentPolicy: (body: { type: string; title: string; content: string; status?: string }) =>
    api.post<MallContentPolicy>("/admin/mall/content/policies", body),
  contentActivityAreas: () => api.get<{ items: MallContentActivityArea[] }>("/admin/mall/content/activity-areas"),
  createContentActivityArea: (body: { title: string; subtitle?: string; product_ids: string[] }) =>
    api.post<MallContentActivityArea>("/admin/mall/content/activity-areas", body),
  deleteContentActivityArea: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/content/activity-areas/${encodeURIComponent(id)}`),
  contentAdPositions: () => api.get<{ items: Array<{ id: string; code: string; name: string; scene: string; status: string }> }>("/admin/mall/content/ad-positions"),
  createContentAdPosition: (body: { code: string; name: string; scene?: string }) =>
    api.post<{ id: string; code: string; name: string; scene: string; status: string }>("/admin/mall/content/ad-positions", body),
  contentAds: () => api.get<{ items: Array<{ id: string; name: string; position_id: string; position_name: string; image_url: string; status: string }> }>("/admin/mall/content/ads"),
  createContentAd: (body: { position_id: string; name: string; image_url: string }) =>
    api.post<{ id: string; name: string; position_id: string; image_url: string; status: string }>("/admin/mall/content/ads", body),
  contentArticles: (page = 1) => api.get<Paged<MallContentArticle>>(`/admin/mall/content/articles?page=${page}&page_size=20`),
  createContentArticle: (body: Partial<MallContentArticle> & { title: string; content: string }) =>
    api.post<MallContentArticle>("/admin/mall/content/articles", body),
  updateContentArticle: (id: string, body: Partial<MallContentArticle>) =>
    api.patch<MallContentArticle>(`/admin/mall/content/articles/${encodeURIComponent(id)}`, body),
  deleteContentArticle: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/content/articles/${encodeURIComponent(id)}`),
  contentDecorations: () => api.get<{ items: MallContentDecoration[] }>("/admin/mall/content/decorations"),
  createContentDecoration: (body: { title: string; scene?: string; items: unknown[] }) =>
    api.post<MallContentDecoration>("/admin/mall/content/decorations", body),
  deleteContentDecoration: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/content/decorations/${encodeURIComponent(id)}`),
  contentLiveRooms: () => api.get<{ items: MallLiveRoom[] }>("/admin/mall/content/live/rooms"),
  createContentLiveRoom: (body: Partial<MallLiveRoom> & { title: string; product_ids?: string[] }) =>
    api.post<MallLiveRoom>("/admin/mall/content/live/rooms", body),
  deleteContentLiveRoom: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/content/live/rooms/${encodeURIComponent(id)}`),
  contentFiles: (page = 1) => api.get<Paged<MallContentFile>>(`/admin/mall/content/files?page=${page}&page_size=20`),
  uploadContentFile: (file: File, categoryId = "") =>
    api.upload<MallContentFile>("/admin/mall/content/files/upload", file, { category_id: categoryId }),
  deleteContentFile: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/content/files/${encodeURIComponent(id)}?remove_physical=true`),

  coupons: () => api.get<{ items: MallCoupon[] }>("/admin/mall/coupons"),
  couponGrants: (params: { coupon_id?: string; account_id?: string; source?: string; status?: string; page?: number } = {}) =>
    api.get<Paged<MallUserCouponGrant>>(`/admin/mall/coupons/grants${query({ ...params })}`),
  batchSeckillStatus: (ids: string[], status: "on" | "off") =>
    api.post<{ updated: number; status: string }>("/admin/mall/seckill/items/batch-status", { ids, status }),

  teamActivities: () => api.get<{ items: MallTeamAdminActivity[] }>("/admin/mall/team/activities"),
  saveTeamActivity: (body: Partial<MallTeamActivityPayload>, id = "") =>
    id
      ? api.patch<MallTeamAdminActivity>(`/admin/mall/team/activities/${encodeURIComponent(id)}`, body)
      : api.post<MallTeamAdminActivity>("/admin/mall/team/activities", body),
  deleteTeamActivity: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/team/activities/${encodeURIComponent(id)}`),
  teamFounds: (params: { activity_id?: string; status?: string; page?: number } = {}) =>
    api.get<Paged<MallTeamFoundAdmin>>(`/admin/mall/team/founds${query({ ...params })}`),
  teamFound: (id: string) => api.get<MallTeamFoundAdmin>(`/admin/mall/team/founds/${encodeURIComponent(id)}`),
  closeTeamFound: (id: string, note = "后台关闭拼团") =>
    api.post<{ found_id: string; changed: boolean; status?: string; refunded?: number }>(
      `/admin/mall/team/founds/${encodeURIComponent(id)}/close`,
      { note },
    ),

  bargainActivities: () => api.get<{ items: MallBargainAdminActivity[] }>("/admin/mall/bargain/activities"),
  saveBargainActivity: (body: Partial<MallBargainActivityPayload>, id = "") =>
    id
      ? api.patch<MallBargainAdminActivity>(`/admin/mall/bargain/activities/${encodeURIComponent(id)}`, body)
      : api.post<MallBargainAdminActivity>("/admin/mall/bargain/activities", body),
  deleteBargainActivity: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/bargain/activities/${encodeURIComponent(id)}`),
  bargainLaunches: (params: { bargain_id?: string; status?: string; page?: number } = {}) =>
    api.get<Paged<MallBargainLaunchAdmin>>(`/admin/mall/bargain/launches${query({ ...params })}`),
  bargainKnives: (launchId: string) =>
    api.get<{ launch_id: string; items: Array<{ id: string; helper_account_id: string; amount: number; created_at: string }> }>(
      `/admin/mall/bargain/launches/${encodeURIComponent(launchId)}/knives`,
    ),

  signRules: () => api.get<{ items: MallSignRuleAdmin[] }>("/admin/mall/sign/rules"),
  saveSignRule: (body: Partial<MallSignRuleAdmin> & { days: number }, id = "") =>
    id
      ? api.patch<MallSignRuleAdmin>(`/admin/mall/sign/rules/${encodeURIComponent(id)}`, body)
      : api.post<MallSignRuleAdmin>("/admin/mall/sign/rules", body),
  deleteSignRule: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/sign/rules/${encodeURIComponent(id)}`),
  signRecords: (params: { account_id?: string; page?: number } = {}) =>
    api.get<Paged<MallSignRecordAdmin>>(`/admin/mall/sign/records${query({ ...params })}`),

  luckdrawPrizes: () => api.get<{ items: MallLuckdrawPrizeAdmin[] }>("/admin/mall/luckdraw/prizes"),
  saveLuckdrawPrize: (body: Partial<MallLuckdrawPrizeAdmin> & { name: string; prize_type: string }, id = "") =>
    id
      ? api.patch<MallLuckdrawPrizeAdmin>(`/admin/mall/luckdraw/prizes/${encodeURIComponent(id)}`, body)
      : api.post<MallLuckdrawPrizeAdmin>("/admin/mall/luckdraw/prizes", body),
  deleteLuckdrawPrize: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/luckdraw/prizes/${encodeURIComponent(id)}`),
  luckdrawRecords: (params: { account_id?: string; prize_id?: string; page?: number } = {}) =>
    api.get<Paged<MallLuckdrawRecordAdmin>>(`/admin/mall/luckdraw/records${query({ ...params })}`),
  luckdrawConfig: () => api.get<MallLuckdrawConfigAdmin>("/admin/mall/luckdraw/config"),
  saveLuckdrawConfig: (body: Partial<MallLuckdrawConfigAdmin>) =>
    api.put<MallLuckdrawConfigAdmin>("/admin/mall/luckdraw/config", body),

  marketingConfig: () => api.get<MallMarketingConfigAdmin>("/admin/mall/marketing/config"),
  saveMarketingConfig: (body: Partial<MallMarketingConfigAdmin> & Record<string, unknown>) =>
    api.put<MallMarketingConfigAdmin>("/admin/mall/marketing/config", body),

  distributionSettings: () => api.get<MallDistributionSettings>("/admin/mall/distribution/settings"),
  saveDistributionSettings: (body: Partial<MallDistributionSettings>) =>
    api.put<MallDistributionSettings>("/admin/mall/distribution/settings", body),
  distributionApplications: (params: { status?: string; page?: number } = {}) =>
    api.get<Paged<MallDistributionApplication>>(`/admin/mall/distribution/applications${query({ ...params })}`),
  reviewDistributionApplication: (id: string, body: { action: "approve" | "reject"; note?: string }) =>
    api.post<Data>(`/admin/mall/distribution/applications/${encodeURIComponent(id)}/review`, body),
  distributionMembers: (params: { is_distribution?: boolean; frozen?: boolean; keyword?: string; page?: number; page_size?: number } = {}) =>
    api.get<Paged<MallDistributionMemberAdmin>>(`/admin/mall/distribution/members${query({ ...params })}`),
  freezeDistributionMember: (id: string) =>
    api.post<MallDistributionMemberAdmin>(`/admin/mall/distribution/members/${encodeURIComponent(id)}/freeze`, {}),
  unfreezeDistributionMember: (id: string) =>
    api.post<MallDistributionMemberAdmin>(`/admin/mall/distribution/members/${encodeURIComponent(id)}/unfreeze`, {}),
  setDistributionMemberLevel: (id: string, levelId: string) =>
    api.patch<MallDistributionMemberAdmin>(`/admin/mall/distribution/members/${encodeURIComponent(id)}`, { level_id: levelId }),
  distributionLevels: () => api.get<{ items: MallDistributionLevelAdmin[] }>("/admin/mall/distribution/levels"),
  saveDistributionLevel: (body: Partial<MallDistributionLevelAdmin> & { name: string; level: number }, id = "") =>
    id
      ? api.patch<MallDistributionLevelAdmin>(`/admin/mall/distribution/levels/${encodeURIComponent(id)}`, body)
      : api.post<MallDistributionLevelAdmin>("/admin/mall/distribution/levels", body),
  deleteDistributionLevel: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/distribution/levels/${encodeURIComponent(id)}`),
  distributionGoods: () => api.get<{ items: MallDistributionGoodsAdmin[] }>("/admin/mall/distribution/goods"),
  saveDistributionGoods: (body: { product_id: string; is_distribution?: boolean; ratio?: number; level_ratios?: Record<string, number> }) =>
    api.post<MallDistributionGoodsAdmin>("/admin/mall/distribution/goods", body),
  deleteDistributionGoods: (id: string) =>
    api.delete<{ id: string; deleted: boolean }>(`/admin/mall/distribution/goods/${encodeURIComponent(id)}`),
  distributionCommissions: (params: { account_id?: string; status?: string; order_id?: string; page?: number; page_size?: number } = {}) =>
    api.get<Paged<MallDistributionCommissionAdmin>>(`/admin/mall/distribution/commissions${query({ ...params })}`),
  settleDistributionCommissions: () =>
    api.post<{ settled: number; amount: number }>("/admin/mall/distribution/commissions/settle", {}),
  generateDistributionForOrder: (orderId: string) =>
    api.post<{ enabled: boolean; created: number }>(`/admin/mall/distribution/orders/${encodeURIComponent(orderId)}/generate`, {}),
  rebuildDistributionRelations: () =>
    api.post<{ members: number; relations: number }>("/admin/mall/distribution/rebuild-relations", {}),

  withdrawalDetail: (id: string) => api.get<MallWithdrawDetail>(`/admin/mall/withdrawals/${encodeURIComponent(id)}`),
  processWithdrawal: (id: string, note = "") =>
    api.post<MallWithdrawRequest>(`/admin/mall/withdrawals/${encodeURIComponent(id)}/process`, { note }),
  failWithdrawal: (id: string, reason: string) =>
    api.post<MallWithdrawRequest>(`/admin/mall/withdrawals/${encodeURIComponent(id)}/fail`, { reason }),
  retryWithdrawal: (id: string, note = "") =>
    api.post<MallWithdrawRequest>(`/admin/mall/withdrawals/${encodeURIComponent(id)}/retry`, { note }),
};

export type MallContentBrand = { id: string; name: string; logo: string; description: string; status: string };
export type MallContentSupplier = { id: string; name: string; contact: string; phone: string; status: string };
export type MallContentPolicy = { id: string; type: string; title: string; content: string; status: string };
export type MallContentActivityArea = {
  id: string;
  title: string;
  subtitle: string;
  status: string;
  products: Array<{ id: string; title: string }>;
};
export type MallContentArticle = {
  id: string;
  title: string;
  category: string;
  cover_url: string;
  summary: string;
  content: string;
  status: string;
  published_at?: string;
};
export type MallContentDecoration = { id: string; scene: string; title: string; status: string; items: unknown[] };
export type MallLiveRoom = {
  id: string;
  title: string;
  cover_url: string;
  room_id: string;
  room_url: string;
  anchor_name: string;
  status: string;
  products?: unknown[];
};
export type MallContentFile = {
  id: string;
  filename: string;
  url: string;
  mime: string;
  size: number;
  category_id: string;
};

export type MallMemberLevel = {
  id: string;
  name: string;
  growth_threshold: number;
  discount_rate: number;
  status: string;
  benefits?: string[];
};

export type MallMemberProfile = {
  account_id: string;
  growth_value: number;
  level: MallMemberLevel | null;
  total_consume: number;
  pay_password_set: boolean;
};

export type MallMember = {
  account_id: string;
  username: string;
  display_name: string;
  phone: string;
  growth_value: number;
  level_id: string;
  level_name: string;
  discount_rate: number;
  total_consume: number;
  pay_password_set: boolean;
};

export type MallAccountLog = {
  id: string;
  account_id: string;
  asset_type: string;
  change: number;
  balance_after: number;
  reason: string;
  created_at?: string;
};

export type MallPayMethod = {
  code: string;
  name: string;
  enabled: boolean;
  sort_order: number;
  scenes: string[];
  description: string;
};

export type MallRechargeTemplate = {
  id: string;
  title: string;
  amount: number;
  bonus_amount: number;
  points_bonus: number;
  growth_bonus: number;
  status: string;
};

export type MallRechargeOrder = {
  id: string;
  recharge_no: string;
  amount: number;
  bonus_amount: number;
  total_credit: number;
  status: string;
  pay_method: string;
  account_id: string;
  created_at?: string;
};

export type MallWithdrawRequest = {
  id: string;
  withdraw_no: string;
  account_id: string;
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
  per_user_limit?: number;
  status?: string;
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

export type MallUserCouponGrant = {
  id: string;
  coupon_id: string;
  account_id: string;
  status: string;
  source: string;
  granted_by: string;
  claimed_at?: string;
  expire_at?: string;
  used_at?: string;
  order_id?: string;
  coupon?: MallCoupon;
};

export type MallTeamAdminActivity = {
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
  sort_order: number;
  remaining_stock: number;
  live: boolean;
  product?: { id: string; title: string; image_url: string; status: string };
  sku?: { id: string; spec_text: string; price: number; stock: number };
};

export type MallTeamActivityPayload = {
  product_id: string;
  sku_id: string;
  team_price: number;
  people_num: number;
  time_limit_seconds: number;
  starts_at: string;
  ends_at: string;
  stock: number;
  per_user_limit?: number;
  status?: string;
};

export type MallTeamFoundAdmin = {
  id: string;
  activity_id: string;
  leader_account_id: string;
  need: number;
  joined: number;
  status: string;
  expire_at: string;
  order_id: string;
  paid_count?: number;
  pending_count?: number;
  activity?: MallTeamAdminActivity;
  follows?: Array<{ id: string; account_id: string; order_id: string; status: string; is_leader: boolean }>;
};

export type MallBargainAdminActivity = {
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
  product?: { id: string; title: string; image_url: string; status: string };
  sku?: { id: string; spec_text: string; price: number; stock: number };
};

export type MallBargainActivityPayload = {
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
  status?: string;
};

export type MallBargainLaunchAdmin = {
  id: string;
  bargain_id: string;
  account_id: string;
  current_price: number;
  status: string;
  expire_at: string;
  order_id: string;
  knife_count?: number;
};

export type MallSignRuleAdmin = {
  id: string;
  days: number;
  reward_integral: number;
  reward_growth: number;
  is_cycle: boolean;
  status: string;
};

export type MallSignRecordAdmin = {
  id: string;
  account_id: string;
  sign_date: string;
  days: number;
  reward_integral: number;
  reward_growth: number;
};

export type MallLuckdrawPrizeAdmin = {
  id: string;
  name: string;
  prize_type: string;
  value: string;
  weight: number;
  stock: number;
  status: string;
  sort_order: number;
};

export type MallLuckdrawRecordAdmin = {
  id: string;
  account_id: string;
  prize_id: string;
  prize_name: string;
  prize_type: string;
  cost_integral: number;
  result: string;
  created_at?: string;
};

export type MallLuckdrawConfigAdmin = {
  enabled: boolean;
  cost_integral: number;
  daily_limit: number;
  total_limit: number;
};

export type MallMarketingConfigAdmin = {
  enabled: boolean;
  team_enabled: boolean;
  bargain_enabled: boolean;
  sign_enabled: boolean;
  luckdraw_enabled: boolean;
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
};

export type MallDistributionSettings = {
  enabled: boolean;
  max_depth: number;
  auto_approve: boolean;
  default_ratio: number;
  level_up_enabled: boolean;
  settle_days: number;
};

export type MallDistributionApplication = {
  id: string;
  account_id: string;
  status: string;
  note: string;
  reviewer_note: string;
  reviewed_by: string;
  reviewed_at?: string;
  created_at?: string;
  account?: { username: string; display_name: string };
};

export type MallDistributionLevelAdmin = {
  id: string;
  name: string;
  level: number;
  ratio: number;
  condition_type: string;
  condition_value: number;
  status: string;
  sort_order: number;
};

export type MallDistributionMemberAdmin = {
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
  account?: { username: string; display_name: string };
};

export type MallDistributionGoodsAdmin = {
  id: string;
  product_id: string;
  is_distribution: boolean;
  ratio: number;
  level_ratios: Record<string, number>;
  product?: { id: string; title: string; status: string };
};

export type MallDistributionCommissionAdmin = {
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
  order?: { id: string; order_no: string; status: string; pay_amount: number };
  item?: { id: string; title: string; sku_title: string; subtotal: number };
  account?: { username: string; display_name: string };
};

export type MallWithdrawDetail = MallWithdrawRequest & {
  logs?: Array<{ id: string; action: string; operator_id: string; note: string; created_at?: string }>;
  payment_no?: string;
  payout_attempts?: number;
  last_error?: string;
};
