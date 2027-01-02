export type Account = {
  id: string;
  username: string;
  display_name: string;
  avatar?: string;
  phone?: string | null;
  email?: string | null;
  primary_role: string;
};

export type SessionPayload = {
  status?: "ok";
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  refresh_expires_in: number;
  account: Account;
  permissions: string[];
};

export type StoredSession = {
  accessToken: string;
  refreshToken: string;
  refreshExpiresAt: number;
  account: Account;
  permissions: string[];
};

export type WechatLoginResponse =
  | { status: "needs_binding"; binding_required: true; bind_token: string; expires_in: number }
  | { status: "mfa_required"; mfa_required: true; mfa_token: string; expires_in: number }
  | SessionPayload;

export type Bootstrap = {
  channel: string;
  wechat_login: { enabled: boolean; mock: boolean };
  wechat_pay: { available: boolean; method: string };
  pay_methods: Array<{ code: string; name: string; enabled: boolean }>;
  subscribe_templates: Record<string, { template_id: string; page: string }>;
  open_registration: boolean;
};

export type MallProduct = {
  id: string;
  sku: string;
  title: string;
  subtitle?: string;
  category: string;
  image_url?: string;
  price: number;
  min_price: number;
  stock: number;
  sales: number;
  delivery_type: "virtual" | "physical";
  description?: string;
  skus?: MallSku[];
  favorited?: boolean;
};

export type MallSku = {
  id: string;
  product_id: string;
  code: string;
  spec_text: string;
  price: number;
  stock: number;
  sold: number;
  status: string;
  image_url?: string;
};

export type MallCartItem = {
  id: string;
  product_id: string;
  sku_id: string;
  title: string;
  spec_text: string;
  image_url: string;
  price: number;
  stock: number;
  quantity: number;
  selected: boolean;
  subtotal: number;
  valid?: boolean;
};

export type MallCart = {
  items: MallCartItem[];
  total: number;
  selected_count: number;
  selected_amount: number;
};

export type MallAddress = {
  id: string;
  receiver_name: string;
  receiver_phone: string;
  region: string;
  detail: string;
  is_default: boolean;
};

export type CheckoutPreview = {
  items: Array<{
    product_id: string;
    sku_id: string;
    title: string;
    sku_title: string;
    image_url: string;
    delivery_type: "virtual" | "physical";
    price: number;
    quantity: number;
    subtotal: number;
  }>;
  total_amount: number;
  discount_amount: number;
  pay_amount: number;
  shipping_fee?: number;
  delivery_type?: string;
  selffetch_shop_id?: string;
};

export type MallOrderItem = {
  id: string;
  product_id: string;
  sku_id: string;
  title: string;
  sku_title: string;
  image_url: string;
  price: number;
  quantity: number;
  subtotal: number;
};

export type MallOrder = {
  id: string;
  order_no: string;
  status: "created" | "paid" | "shipped" | "completed" | "cancelled" | "refunded";
  status_label: string;
  total_amount: number;
  pay_amount: number;
  pay_method: string;
  receiver_name?: string;
  receiver_phone?: string;
  receiver_address?: string;
  logistics_no?: string;
  delivery_type?: string;
  verification_code?: string;
  verification_status?: string;
  created_at?: string;
  items?: MallOrderItem[];
};

export type WechatPayParams = {
  appId: string;
  timeStamp: string;
  nonceStr: string;
  package: string;
  signType: "RSA";
  paySign: string;
};

export type PaymentResult = {
  paid: boolean;
  cancelled?: boolean;
  tradeState?: string;
};

export type ChatMessage = {
  id?: string;
  msg_id?: string;
  type?: string;
  sender_role?: string;
  content?: string;
  display_text?: string;
  created_at?: string;
  attachments?: Array<{ url?: string; mime?: string; filename?: string }>;
};

export type ServiceSessionSummary = {
  id: string;
  status: string;
  stage?: string;
  last_message?: string;
  csat_response_id?: string | null;
};

export type RefundRequest = {
  id: string;
  refund_no: string;
  order_id: string;
  order_item_id: string;
  type: "refund_only" | "return_refund" | string;
  amount: number;
  reason: string;
  status: string;
  quantity?: number;
  operator_note?: string;
  evidence_images?: string[];
  return_company_code?: string;
  return_tracking_no?: string;
  created_at?: string;
  refunded_at?: string | null;
};

export type RefundDetail = RefundRequest & {
  logs?: Array<{ id: string; action: string; note?: string; operator_role?: string; created_at?: string }>;
  refund_orders?: Array<{ id: string; status: string; amount?: number; channel?: string; failure_reason?: string }>;
};

export type DeletionStatus = {
  status: "none" | "pending" | "completed" | string;
  can_request: boolean;
  blockers: Array<{ kind?: string; label?: string; count?: number; action?: string }>;
  requested_at?: string | null;
  scheduled_for?: string | null;
  cancelled_at?: string | null;
  completed_at?: string | null;
  reason?: string;
  blocked_reason?: string;
  last_error?: string;
};

export type HelpArticle = {
  id: string;
  slug: string;
  title: string;
  category?: string;
  summary?: string;
  content?: string;
};

export type TicketSummary = {
  id: string;
  title: string;
  content?: string;
  status: string;
  priority: string;
  resolution?: string;
  created_at?: string;
};

export type TicketComment = {
  id: string;
  author_role?: string;
  content: string;
  created_at?: string;
};

export type TicketDetail = {
  ticket: TicketSummary;
  comments: TicketComment[];
};

export type MemberLevel = {
  id: string;
  name: string;
  growth_threshold: number;
  discount_rate: number;
  benefits?: string[];
};

export type MemberProfile = {
  account_id: string;
  growth_value: number;
  total_consume: number;
  level?: MemberLevel | null;
  next_level?: { id: string; name: string; growth_threshold: number; gap: number } | null;
  pay_password_set?: boolean;
};

export type SignRule = {
  id: string;
  days: number;
  reward_integral: number;
  reward_growth: number;
  status: string;
};

export type SignCalendar = {
  month: string;
  today: string;
  signed_today: boolean;
  continuous_days: number;
  total_days: number;
  records: Array<{ id: string; sign_date: string; days: number; reward_integral: number; reward_growth: number }>;
  rules: SignRule[];
};

export type PointAccount = {
  balance: number;
  total_earned: number;
  level: string;
  next_level?: { name: string; threshold: number; gap: number } | null;
};

export type PointFlow = {
  id: string;
  change: number;
  balance_after: number;
  reason: string;
  created_at?: string;
};

export type MallCoupon = {
  id: string;
  title: string;
  type: "cash" | "discount";
  threshold_amount: number;
  discount_amount: number;
  discount_rate: number;
  claimed_by_me?: number;
  per_user_limit: number;
  valid_days: number;
  valid_type: "fixed" | "relative";
  starts_at?: string | null;
  ends_at?: string | null;
  can_claim?: boolean;
  sold_out?: boolean;
};

export type MyCoupon = {
  id: string;
  coupon_id: string;
  status: string;
  expire_at?: string | null;
  coupon?: MallCoupon;
};

export type ContentArticle = {
  id: string;
  title: string;
  category?: string;
  cover_url?: string;
  summary?: string;
  content?: string;
  published_at?: string;
};

export type ContentActivityArea = {
  id: string;
  title: string;
  subtitle?: string;
  image_url?: string;
  active: boolean;
  products: Array<{ id: string; title: string; price: number }>;
};

export type LiveRoom = {
  id: string;
  title: string;
  cover_url?: string;
  room_url?: string;
  anchor_name?: string;
  status: string;
  products?: Array<{ id: string; title: string; price: number }>;
};

export type SelffetchShop = {
  id: string;
  name: string;
  address: string;
  phone?: string;
  business_hours?: string;
  status?: string;
};

export type ContentPolicy = {
  id: string;
  type: string;
  title: string;
  content: string;
};

export type LuckdrawConfig = {
  enabled: boolean;
  cost_integral: number;
  daily_limit: number;
  total_limit: number;
};

export type LuckdrawPrize = {
  id: string;
  name: string;
  prize_type: string;
  value?: string;
  stock: number;
  available: boolean;
};

export type LuckdrawRecord = {
  id: string;
  prize_name: string;
  prize_type?: string;
  cost_integral: number;
  result: string;
  created_at?: string;
};

export type LuckdrawWinner = {
  id: string;
  prize_name: string;
  prize_type?: string;
  result: string;
  account_hint?: string;
  created_at?: string;
};

export type TeamActivity = {
  id: string;
  product_id: string;
  sku_id: string;
  team_price: number;
  people_num: number;
  starts_at: string;
  ends_at: string;
  status: string;
  remaining_stock: number;
  live: boolean;
  product?: { id: string; title: string; image_url: string; delivery_type: string; status: string };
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
  found?: TeamFound;
};

export type BargainActivity = {
  id: string;
  product_id: string;
  sku_id: string;
  start_price: number;
  floor_price: number;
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

export type BargainLaunch = {
  id: string;
  bargain_id: string;
  account_id: string;
  current_price: number;
  status: string;
  expire_at: string;
  order_id?: string;
  expired?: boolean;
  cut_amount?: number;
  remaining_amount?: number;
  knife_count?: number;
  knives?: Array<{ id: string; helper_account_id: string; amount: number; created_at?: string }>;
  bargain?: BargainActivity;
};

export type DistributionOverview = {
  enabled: boolean;
  member: { invite_code: string; parent_account_id?: string; level?: { name: string; ratio: number } | null } | null;
  latest_application?: { status: string; reviewer_note?: string } | null;
  parent_account_id?: string;
  level?: { name: string; ratio: number } | null;
  invite_code?: string;
  wallet: { balance: number; frozen: number; available: number };
  commission: { pending: number; settled: number; invalid: number; total: number };
  order_count: number;
  invite_count: number;
  fans: { depth_1: number; depth_2: number; depth_3: number; total: number };
};

export type DistributionStatus = {
  enabled: boolean;
  member: DistributionOverview["member"];
  latest_application?: { status: string; reviewer_note?: string } | null;
};

export type DistributionTeamItem = {
  account_id: string;
  display_name?: string;
  depth: number;
  bound_at?: string;
};

export type DistributionCommission = {
  id: string;
  commission_amount: number;
  base_amount: number;
  ratio: number;
  status: string;
  created_at?: string;
  item?: { title?: string };
  order?: { order_no?: string };
};

export type DistributionMonthBill = {
  month: string;
  order_count: number;
  commission_total: number;
  settled_total: number;
  pending_total: number;
  invalid_total: number;
};

export type WithdrawConfig = {
  enabled: boolean;
  min_amount: number;
  max_amount: number;
  fee_rate: number;
  channels: string[];
};

export type WithdrawAccount = {
  id: string;
  channel: string;
  account_info: string;
  is_default: boolean;
  status: string;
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
  created_at?: string;
};

export type ReviewImage = { url?: string; file_path?: string };

export type ProductReview = {
  id: string;
  rating: number;
  content?: string;
  images?: string[];
  created_at?: string;
  merchant_reply?: string;
  helpful_count?: number;
};

export type LogisticsInfo = {
  order_no: string;
  logistics_no: string;
  company_name: string;
  status_label: string;
  trail: Array<{ status: string; status_label: string; text: string; reached: boolean }>;
};

export type NotificationPreferences = {
  message: boolean;
  order: boolean;
  after_sale: boolean;
  system: boolean;
  marketing: boolean;
};

export type FavoriteItem = {
  id: string;
  title: string;
  subtitle?: string;
  image_url?: string;
  price: number;
  stock: number;
  sales: number;
};

export type SeckillItem = {
  id: string;
  sku_id: string;
  seckill_price: number;
  activity_stock: number;
  sold: number;
  per_user_limit: number;
  product?: { id: string; title: string; image_url?: string; delivery_type: string; status: string };
  sku?: { id: string; spec_text?: string; code?: string; price: number };
};

export type SeckillSession = {
  id: string;
  title: string;
  starts_at: string;
  ends_at: string;
  live: boolean;
  items: SeckillItem[];
};

export type InboxMessage = {
  id: string;
  title: string;
  content: string;
  read: boolean;
  created_at?: string;
};

export type InboxPage = {
  items: InboxMessage[];
  has_more: boolean;
  next_cursor: string;
};

export type MallBanner = {
  id: string;
  title: string;
  image_url: string;
  link_type: string;
  link_value: string;
};

export type MallCategory = { category: string; count: number };

export type MessageSummary = {
  system_unread: number;
  promotion_unread: number;
  sales_unread: number;
  service_unread: number;
  promotion_total_unread: number;
  total_unread: number;
  previews: Record<"system" | "promotion" | "sales" | "service", { title: string; last_text: string; last_at?: string | null } | null>;
};

export type MeResponse = {
  account: Account;
  permissions: string[];
  restricted: boolean;
};

export type WechatBindingResponse = {
  binding: {
    provider: string;
    openid: string;
    unionid: string;
    status: string;
  } | null;
};
