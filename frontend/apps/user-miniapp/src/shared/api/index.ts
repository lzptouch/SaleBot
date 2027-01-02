import type {
  Bootstrap,
  ChatMessage,
  CheckoutPreview,
  ContentActivityArea,
  ContentArticle,
  ContentPolicy,
  DistributionCommission,
  DistributionMonthBill,
  DistributionOverview,
  DistributionStatus,
  DistributionTeamItem,
  FavoriteItem,
  DeletionStatus,
  HelpArticle,
  InboxPage,
  BargainActivity,
  BargainLaunch,
  LiveRoom,
  LogisticsInfo,
  LuckdrawConfig,
  LuckdrawPrize,
  LuckdrawRecord,
  LuckdrawWinner,
  MallCoupon,
  MallBanner,
  MallCart,
  MallCategory,
  MallAddress,
  MallOrder,
  MallProduct,
  MallSku,
  MeResponse,
  MessageSummary,
  MemberLevel,
  MemberProfile,
  MyCoupon,
  NotificationPreferences,
  PointAccount,
  PointFlow,
  ProductReview,
  RefundDetail,
  RefundRequest,
  ReviewImage,
  SeckillSession,
  TicketComment,
  TicketDetail,
  TicketSummary,
  ServiceSessionSummary,
  SelffetchShop,
  SignCalendar,
  TeamActivity,
  TeamFound,
  TeamOrderResult,
  WechatBindingResponse,
  WithdrawAccount,
  WithdrawConfig,
  WithdrawRequest,
} from "./types";
import { publicRequest, request } from "./clients";
import { uploadMultipart } from "./upload";

type Paged<T> = { items: T[]; total: number; page: number; page_size: number };

export function getBootstrap(): Promise<Bootstrap> {
  return publicRequest<Bootstrap>("/api/v1/miniapp/bootstrap");
}

export async function getMallHome(): Promise<{
  banners: MallBanner[];
  categories: MallCategory[];
  products: MallProduct[];
}> {
  const [banners, categories, products] = await Promise.all([
    request<{ items: MallBanner[] }>("/api/v1/mall/banners"),
    request<{ items: MallCategory[] }>("/api/v1/mall/categories"),
    request<Paged<MallProduct>>("/api/v1/mall/products?sort=sales&page=1&page_size=8"),
  ]);
  return {
    banners: banners.items || [],
    categories: categories.items || [],
    products: products.items || [],
  };
}

export function getMessageSummary(): Promise<MessageSummary> {
  return request<MessageSummary>("/api/v1/user/messages/summary");
}

export function getInbox(category: "system" | "promotion", before = ""): Promise<InboxPage> {
  return request<InboxPage>(
    `/api/v1/user/messages?category=${category}&limit=20&paged=true${before ? `&before=${encodeURIComponent(before)}` : ""}`,
  );
}

export function markMessageRead(messageId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/user/messages/${encodeURIComponent(messageId)}/read`, { method: "POST", data: {} });
}

export function markAllMessagesRead(category: "system" | "promotion"): Promise<unknown> {
  return request<unknown>("/api/v1/user/messages/read-all", { method: "POST", data: { category } });
}

export function getMe(): Promise<MeResponse> {
  return request<MeResponse>("/api/v1/auth/me");
}

export function getWechatBinding(): Promise<WechatBindingResponse> {
  return request<WechatBindingResponse>("/api/v1/auth/wechat/mini/binding");
}

export function getProduct(productId: string): Promise<MallProduct> {
  return request<MallProduct>(`/api/v1/mall/products/${encodeURIComponent(productId)}`);
}

export function getCart(): Promise<MallCart> {
  return request<MallCart>("/api/v1/mall/cart");
}

export function addToCart(skuId: string, quantity: number): Promise<unknown> {
  return request("/api/v1/mall/cart", { method: "POST", data: { sku_id: skuId, quantity } });
}

export function updateCartItem(itemId: string, data: { quantity?: number; selected?: boolean }): Promise<unknown> {
  return request(`/api/v1/mall/cart/${encodeURIComponent(itemId)}`, { method: "PATCH", data });
}

export function removeCartItem(itemId: string): Promise<unknown> {
  return request(`/api/v1/mall/cart/${encodeURIComponent(itemId)}`, { method: "DELETE" });
}

export function selectAllCart(selected: boolean): Promise<unknown> {
  return request("/api/v1/mall/cart/select-all", { method: "POST", data: { selected } });
}

export function getAddresses(): Promise<{ items: MallAddress[] }> {
  return request<{ items: MallAddress[] }>("/api/v1/mall/addresses");
}

export function saveAddress(data: Omit<MallAddress, "id">): Promise<MallAddress> {
  return request<MallAddress>("/api/v1/mall/addresses", { method: "POST", data });
}

export function previewCheckout(data: {
  items: Array<{ sku_id: string; product_id: string; quantity: number }>;
  address_id?: string;
  delivery_type?: string;
  selffetch_shop_id?: string;
}): Promise<CheckoutPreview> {
  return request<CheckoutPreview>(
    "/api/v1/mall/checkout/preview",
    { method: "POST", data: { ...data, points_to_use: 0 } },
  );
}

export function createOrder(data: {
  items: Array<{ sku_id: string; product_id: string; quantity: number }>;
  request_id: string;
  address_id?: string;
  delivery_type?: string;
  selffetch_shop_id?: string;
  order_source: string;
}): Promise<{ order: MallOrder }> {
  return request<{ order: MallOrder; items: unknown[]; idempotent: boolean }>(
    "/api/v1/mall/orders",
    { method: "POST", data },
  );
}

export function getOrders(page = 1): Promise<{ items: MallOrder[]; total: number }> {
  return request(`/api/v1/mall/orders?page=${page}&page_size=20`);
}

export function getOrder(orderId: string): Promise<MallOrder> {
  return request<MallOrder>(`/api/v1/mall/orders/${encodeURIComponent(orderId)}`);
}

export function cancelOrder(orderId: string, reason = "用户取消"): Promise<{ order: MallOrder }> {
  return request(`/api/v1/mall/orders/${encodeURIComponent(orderId)}/cancel`, {
    method: "POST",
    data: { reason },
  });
}

export function confirmOrder(orderId: string): Promise<{ order: MallOrder }> {
  return request(`/api/v1/mall/orders/${encodeURIComponent(orderId)}/confirm`, { method: "POST", data: {} });
}

export function ensureSalesThread(): Promise<{ thread_id?: string }> {
  return request<{ thread_id?: string }>("/api/v1/user/sales/threads", { method: "POST", data: {} });
}

export function getSalesMessages(threadId: string): Promise<ChatMessage[]> {
  return request<ChatMessage[]>(`/api/v1/user/sales/threads/${encodeURIComponent(threadId)}/messages`);
}

export function getSalesState(threadId: string): Promise<{ phase_label?: string; phase?: string }> {
  return request<{ phase_label?: string; phase?: string }>(`/api/v1/user/sales/threads/${encodeURIComponent(threadId)}/state`);
}

export function sendSalesMessage(threadId: string, text: string, requestMessageId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/user/sales/threads/${encodeURIComponent(threadId)}/messages`, {
    method: "POST",
    data: { text, request_message_id: requestMessageId },
  });
}

export function readSalesThread(threadId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/user/sales/threads/${encodeURIComponent(threadId)}/read`, { method: "POST", data: {} });
}

export function requestSalesHandoff(threadId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/user/sales/threads/${encodeURIComponent(threadId)}/handoff`, { method: "POST", data: {} });
}

export function getServiceSessions(): Promise<ServiceSessionSummary[]> {
  return request<ServiceSessionSummary[]>("/api/v1/user/service/sessions");
}

export function createServiceSession(): Promise<ServiceSessionSummary> {
  return request<ServiceSessionSummary>("/api/v1/user/service/sessions", { method: "POST", data: {} });
}

export function getServiceMessages(sessionId: string): Promise<ChatMessage[]> {
  return request<ChatMessage[]>(`/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/messages`);
}

export function sendServiceMessage(sessionId: string, text: string): Promise<unknown> {
  return request<unknown>(`/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/messages`, {
    method: "POST",
    data: { text },
  });
}

export function readServiceSession(sessionId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/read`, { method: "POST", data: {} });
}

export function requestServiceHandoff(sessionId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/handoff`, { method: "POST", data: {} });
}

export function getRefundRequests(orderId = ""): Promise<{ items: RefundRequest[] }> {
  return request<{ items: RefundRequest[] }>(
    `/api/v1/mall/refund-requests?page=1&page_size=50${orderId ? `&order_id=${encodeURIComponent(orderId)}` : ""}`,
  );
}

export function getRefundRequest(requestId: string): Promise<RefundDetail> {
  return request<RefundDetail>(`/api/v1/mall/refund-requests/${encodeURIComponent(requestId)}`);
}

export function createRefundRequest(orderId: string, data: {
  order_item_id: string;
  type: "refund_only" | "return_refund";
  amount: number;
  reason: string;
  quantity: number;
  evidence_images?: string[];
}): Promise<RefundRequest> {
  return request<RefundRequest>(`/api/v1/mall/orders/${encodeURIComponent(orderId)}/refund-requests`, {
    method: "POST",
    data,
  });
}

export function cancelRefundRequest(requestId: string): Promise<RefundRequest> {
  return request<RefundRequest>(`/api/v1/mall/refund-requests/${encodeURIComponent(requestId)}/cancel`, {
    method: "POST",
    data: {},
  });
}

export function reapplyRefundRequest(requestId: string): Promise<RefundRequest> {
  return request<RefundRequest>(`/api/v1/mall/refund-requests/${encodeURIComponent(requestId)}/reapply`, {
    method: "POST",
    data: {},
  });
}

export function submitReturnLogistics(requestId: string, data: { company_code: string; tracking_no: string }): Promise<RefundRequest> {
  return request<RefundRequest>(`/api/v1/mall/refund-requests/${encodeURIComponent(requestId)}/return-logistics`, {
    method: "POST",
    data,
  });
}

export function getSubscribeTemplates(): Promise<{ items: Record<string, { template_id: string; page: string }> }> {
  return request<{ items: Record<string, { template_id: string; page: string }> }>("/api/v1/miniapp/subscribe/templates");
}

export function recordSubscribeAuthorization(results: Record<string, string>): Promise<unknown> {
  return request<unknown>("/api/v1/miniapp/subscribe/authorizations", { method: "POST", data: { results } });
}

export function changePassword(oldPassword: string, newPassword: string): Promise<unknown> {
  return request<unknown>("/api/v1/auth/password", {
    method: "POST",
    data: { old_password: oldPassword, new_password: newPassword },
  });
}

export function revokeAllSessions(): Promise<unknown> {
  return request<unknown>("/api/v1/auth/mobile/revoke-all", { method: "POST" });
}

export function unbindWechat(password: string, mfaCode = ""): Promise<unknown> {
  return request<unknown>("/api/v1/auth/wechat/mini/unbind", {
    method: "POST",
    data: { password, ...(mfaCode ? { mfa_code: mfaCode } : {}) },
  });
}

export function getDeletionStatus(): Promise<DeletionStatus> {
  return request<DeletionStatus>("/api/v1/auth/account/deletion");
}

export function requestAccountDeletion(password: string, reason: string, mfaCode = ""): Promise<DeletionStatus> {
  return request<DeletionStatus>("/api/v1/auth/account/deletion", {
    method: "POST",
    data: { password, reason, ...(mfaCode ? { mfa_code: mfaCode } : {}) },
  });
}

export function cancelAccountDeletion(): Promise<DeletionStatus> {
  return request<DeletionStatus>("/api/v1/auth/account/deletion/cancel", { method: "POST", data: {} });
}

export function getHelpArticles(query = ""): Promise<{ items: HelpArticle[]; total: number }> {
  return request<{ items: HelpArticle[]; total: number }>(
    `/api/v1/user/help/articles?q=${encodeURIComponent(query)}&page=1&page_size=20`,
  );
}

export function getHelpArticle(slug: string): Promise<HelpArticle> {
  return request<HelpArticle>(`/api/v1/user/help/articles/${encodeURIComponent(slug)}`);
}

export function getTickets(): Promise<TicketSummary[]> {
  return request<TicketSummary[]>("/api/v1/user/tickets");
}

export function createTicket(data: { title: string; content: string; priority: string }): Promise<TicketSummary> {
  return request<TicketSummary>("/api/v1/user/tickets", {
    method: "POST",
    data: { ...data, domain: "service" },
  });
}

export function getTicket(ticketId: string): Promise<TicketDetail> {
  return request<TicketDetail>(`/api/v1/user/tickets/${encodeURIComponent(ticketId)}`);
}

export function addTicketComment(ticketId: string, content: string): Promise<TicketComment> {
  return request<TicketComment>(`/api/v1/user/tickets/${encodeURIComponent(ticketId)}/comments`, {
    method: "POST",
    data: { content },
  });
}

export function getMemberProfile(): Promise<MemberProfile> {
  return request<MemberProfile>("/api/v1/mall/member/profile");
}

export function getMemberLevels(): Promise<{ items: MemberLevel[] }> {
  return request<{ items: MemberLevel[] }>("/api/v1/mall/member/levels");
}

export function getSignCalendar(): Promise<SignCalendar> {
  return request<SignCalendar>("/api/v1/mall/sign/calendar");
}

export function signToday(): Promise<unknown> {
  return request<unknown>("/api/v1/mall/sign", { method: "POST", data: {} });
}

export function getPoints(): Promise<PointAccount> {
  return request<PointAccount>("/api/v1/mall/points");
}

export function getPointFlows(): Promise<{ items: PointFlow[]; total: number }> {
  return request<{ items: PointFlow[]; total: number }>("/api/v1/mall/points/flows?page=1&page_size=50");
}

export function getCoupons(): Promise<{ items: MallCoupon[] }> {
  return request<{ items: MallCoupon[] }>("/api/v1/mall/coupons");
}

export function getMyCoupons(status: string): Promise<{ items: MyCoupon[] }> {
  return request<{ items: MyCoupon[] }>(`/api/v1/mall/coupons/mine?status=${encodeURIComponent(status)}`);
}

export function claimCoupon(couponId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/mall/coupons/${encodeURIComponent(couponId)}/claim`, { method: "POST", data: {} });
}

export function getArticles(): Promise<{ items: ContentArticle[] }> {
  return request<{ items: ContentArticle[] }>("/api/v1/mall/articles?page=1&page_size=50");
}

export function getArticle(articleId: string): Promise<ContentArticle> {
  return request<ContentArticle>(`/api/v1/mall/articles/${encodeURIComponent(articleId)}`);
}

export function getActivityAreas(): Promise<{ items: ContentActivityArea[] }> {
  return request<{ items: ContentActivityArea[] }>("/api/v1/mall/activity-areas");
}

export function getLiveRooms(): Promise<{ items: LiveRoom[] }> {
  return request<{ items: LiveRoom[] }>("/api/v1/mall/live/rooms");
}

export function getLiveRoom(roomId: string): Promise<LiveRoom> {
  return request<LiveRoom>(`/api/v1/mall/live/rooms/${encodeURIComponent(roomId)}`);
}

export function getContentPolicy(policyType: string): Promise<ContentPolicy> {
  return request<ContentPolicy>(`/api/v1/mall/policies/${encodeURIComponent(policyType)}`);
}

export function getSelffetchShops(): Promise<{ enabled: boolean; items: SelffetchShop[] }> {
  return request<{ enabled: boolean; items: SelffetchShop[] }>("/api/v1/mall/selffetch/shops");
}

export function getLuckdrawPrizes(): Promise<{ items: LuckdrawPrize[]; config: LuckdrawConfig }> {
  return request<{ items: LuckdrawPrize[]; config: LuckdrawConfig }>("/api/v1/mall/luckdraw/prizes");
}

export function drawLuckdraw(requestId: string): Promise<{ record: LuckdrawRecord; idempotent?: boolean; config?: LuckdrawConfig }> {
  return request<{ record: LuckdrawRecord; idempotent?: boolean; config?: LuckdrawConfig }>("/api/v1/mall/luckdraw/draw", {
    method: "POST",
    data: { request_id: requestId },
  });
}

export function getLuckdrawRecords(): Promise<{ items: LuckdrawRecord[]; total: number }> {
  return request<{ items: LuckdrawRecord[]; total: number }>("/api/v1/mall/luckdraw/records?page=1&page_size=20");
}

export function getLuckdrawWinners(): Promise<{ items: LuckdrawWinner[] }> {
  return request<{ items: LuckdrawWinner[] }>("/api/v1/mall/luckdraw/winners?limit=20");
}

export function getSelffetchOrderCode(orderId: string): Promise<{
  order_id: string;
  verification_code?: string;
  verification_status: string;
  verified: boolean;
  expired: boolean;
  shop?: { name: string; address: string } | null;
}> {
  return request<{
    order_id: string;
    verification_code?: string;
    verification_status: string;
    verified: boolean;
    expired: boolean;
    shop?: { name: string; address: string } | null;
  }>(`/api/v1/mall/selffetch/orders/${encodeURIComponent(orderId)}/code`);
}

export function getTeamActivities(): Promise<{ items: TeamActivity[] }> {
  return request<{ items: TeamActivity[] }>("/api/v1/mall/team/activities");
}

export function getMyTeams(): Promise<{ items: TeamFound[] }> {
  return request<{ items: TeamFound[] }>("/api/v1/mall/team/my?page=1&page_size=20");
}

export function getTeamFound(foundId: string): Promise<TeamFound> {
  return request<TeamFound>(`/api/v1/mall/team/found/${encodeURIComponent(foundId)}`);
}

export function createTeamOrder(data: {
  mode: "open" | "join";
  activity_id?: string;
  found_id?: string;
  request_id: string;
  address_id?: string;
}): Promise<TeamOrderResult> {
  return request<TeamOrderResult>("/api/v1/mall/team/orders", { method: "POST", data });
}

export function getBargainActivities(): Promise<{ items: BargainActivity[] }> {
  return request<{ items: BargainActivity[] }>("/api/v1/mall/bargain/activities");
}

export function getMyBargains(): Promise<{ items: BargainLaunch[] }> {
  return request<{ items: BargainLaunch[] }>("/api/v1/mall/bargain/my?page=1&page_size=20");
}

export function sponsorBargain(activityId: string, requestId: string): Promise<BargainLaunch> {
  return request<BargainLaunch>("/api/v1/mall/bargain/sponsor", {
    method: "POST",
    data: { activity_id: activityId, request_id: requestId },
  });
}

export function getBargainLaunch(launchId: string): Promise<BargainLaunch> {
  return request<BargainLaunch>(`/api/v1/mall/bargain/launch/${encodeURIComponent(launchId)}`);
}

export function knifeBargain(launchId: string): Promise<BargainLaunch> {
  return request<BargainLaunch>(`/api/v1/mall/bargain/launch/${encodeURIComponent(launchId)}/knife`, {
    method: "POST",
    data: {},
  });
}

export function closeBargain(launchId: string): Promise<BargainLaunch> {
  return request<BargainLaunch>(`/api/v1/mall/bargain/launch/${encodeURIComponent(launchId)}/close`, {
    method: "POST",
    data: {},
  });
}

export function createBargainOrder(launchId: string, requestId: string, addressId = ""): Promise<{ order: MallOrder }> {
  return request<{ order: MallOrder }>("/api/v1/mall/bargain/orders", {
    method: "POST",
    data: { launch_id: launchId, request_id: requestId, ...(addressId ? { address_id: addressId } : {}) },
  });
}

export function getDistributionOverview(): Promise<DistributionOverview> {
  return request<DistributionOverview>("/api/v1/mall/distribution/overview");
}

export function getDistributionStatus(): Promise<DistributionStatus> {
  return request<DistributionStatus>("/api/v1/mall/distribution/status");
}

export function applyDistribution(note = "小程序申请分销资格"): Promise<{ status: string }> {
  return request<{ status: string }>("/api/v1/mall/distribution/apply", { method: "POST", data: { note } });
}

export function bindDistribution(inviteCode: string): Promise<unknown> {
  return request<unknown>("/api/v1/mall/distribution/bind", { method: "POST", data: { invite_code: inviteCode } });
}

export function getDistributionTeam(): Promise<{ items: DistributionTeamItem[] }> {
  return request<{ items: DistributionTeamItem[] }>("/api/v1/mall/distribution/team?depth=0&page=1&page_size=50");
}

export function getDistributionCommissions(): Promise<{ items: DistributionCommission[] }> {
  return request<{ items: DistributionCommission[] }>("/api/v1/mall/distribution/commissions?page=1&page_size=50");
}

export function getDistributionBills(): Promise<{ items: DistributionMonthBill[] }> {
  return request<{ items: DistributionMonthBill[] }>("/api/v1/mall/distribution/month-bill");
}

export function getWithdrawConfig(): Promise<WithdrawConfig> {
  return request<WithdrawConfig>("/api/v1/mall/withdraw/config");
}

export function getWithdrawAccounts(): Promise<{ items: WithdrawAccount[] }> {
  return request<{ items: WithdrawAccount[] }>("/api/v1/mall/withdraw/accounts");
}

export function getWithdrawals(): Promise<{ items: WithdrawRequest[] }> {
  return request<{ items: WithdrawRequest[] }>("/api/v1/mall/withdrawals?page=1&page_size=50");
}

export function getMemberPayPasswordStatus(): Promise<{ pay_password_set: boolean; pay_password_locked?: boolean }> {
  return request<{ pay_password_set: boolean; pay_password_locked?: boolean }>("/api/v1/mall/member/profile");
}

export function setPayPassword(password: string, currentPassword = ""): Promise<unknown> {
  return request<unknown>("/api/v1/mall/member/pay-password", {
    method: "POST",
    data: { password, current_password: currentPassword },
  });
}

export function addWithdrawAccount(channel: string, accountInfo: string, isDefault: boolean): Promise<unknown> {
  return request<unknown>("/api/v1/mall/withdraw/accounts", {
    method: "POST",
    data: { channel, account_info: accountInfo, is_default: isDefault },
  });
}

export function deleteWithdrawAccount(accountId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/mall/withdraw/accounts/${encodeURIComponent(accountId)}`, { method: "DELETE" });
}

export function createWithdrawal(data: { amount: number; pay_password: string; request_id: string; withdraw_account_id: string }): Promise<unknown> {
  return request<unknown>("/api/v1/mall/withdrawals", { method: "POST", data });
}

export function cancelWithdrawal(requestId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/mall/withdrawals/${encodeURIComponent(requestId)}/cancel`, { method: "POST", data: {} });
}

export function submitServiceCsat(sessionId: string, score: number, comment = ""): Promise<unknown> {
  return request<unknown>(`/api/v1/user/service/sessions/${encodeURIComponent(sessionId)}/csat`, {
    method: "POST",
    data: { score, comment },
  });
}

export function getOrderLogistics(orderId: string): Promise<LogisticsInfo> {
  return request<LogisticsInfo>(`/api/v1/mall/orders/${encodeURIComponent(orderId)}/logistics`);
}

export function getProductReviews(productId: string, page = 1): Promise<{ items: ProductReview[]; total: number }> {
  return request<{ items: ProductReview[]; total: number }>(
    `/api/v1/mall/products/${encodeURIComponent(productId)}/reviews?page=${page}&page_size=20`,
  );
}

export function submitOrderReview(orderId: string, data: {
  order_item_id: string;
  rating: number;
  content: string;
  images?: string[];
}): Promise<unknown> {
  return request<unknown>(`/api/v1/mall/orders/${encodeURIComponent(orderId)}/reviews`, {
    method: "POST",
    data,
  });
}

export function uploadReviewImage(path: string, fileName: string): Promise<ReviewImage> {
  return uploadMultipart<ReviewImage>("/api/v1/mall/review-images/upload", path, {}, fileName);
}

export function getNotificationPreferences(): Promise<NotificationPreferences> {
  return request<NotificationPreferences>("/api/v1/mobile/notification-preferences");
}

export function updateNotificationPreferences(preferences: NotificationPreferences): Promise<NotificationPreferences> {
  return request<NotificationPreferences>("/api/v1/mobile/notification-preferences", {
    method: "PATCH",
    data: { ...preferences, system: true },
  });
}

export function addFavorite(productId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/mall/products/${encodeURIComponent(productId)}/favorite`, { method: "POST", data: {} });
}

export function removeFavorite(productId: string): Promise<unknown> {
  return request<unknown>(`/api/v1/mall/products/${encodeURIComponent(productId)}/favorite`, { method: "DELETE" });
}

export function getFavorites(): Promise<{ items: FavoriteItem[]; total: number }> {
  return request<{ items: FavoriteItem[]; total: number }>("/api/v1/mall/favorites?page=1&page_size=50");
}

export function getSeckillSessions(): Promise<{ items: SeckillSession[] }> {
  return request<{ items: SeckillSession[] }>("/api/v1/mall/seckill/sessions");
}

export function createSeckillOrder(data: {
  item_id: string;
  quantity: number;
  request_id: string;
  address_id?: string;
}): Promise<{ order: MallOrder }> {
  return request<{ order: MallOrder }>("/api/v1/mall/seckill/orders", { method: "POST", data });
}
