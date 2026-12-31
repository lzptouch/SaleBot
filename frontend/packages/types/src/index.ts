export type Message = { id?: string; msg_id?: string; type?: string; sender_role?: string; sender_id?: string; content: string; display_text?: string; created_at?: string; citations?: any[]; cards?: any[]; attachments?: Array<{ url: string; mime?: string; filename?: string }>; ocr_text?: string; recalled?: boolean };
export type Candidate = { candidate_id: string; thread_id: string; account_id: string; content: string; edited_content?: string; final_content?: string; status: string; risk_level: string; approval_mode: string; compliance?: any; created_at?: string; reviewed_by?: string; reject_reason?: string };
export type ServiceSession = { id: string; account_id: string; stage: string; status: string; assignee_id?: string; last_seq: number; last_active?: string; close_reason?: string; unread_count?: number; last_message?: string; last_message_at?: string };
export type HandoffTask = { id: string; domain: string; ref_id: string; account_id: string; status: string; assignee_id?: string; reason?: string; resolution?: string; created_at?: string };
export type Ticket = { id: string; title: string; content: string; status: string; priority: string; account_id: string; assignee_id?: string; resolution?: string; created_at?: string };
export type Product = { id: string; sku: string; title: string; category: string; price: number; stock: number; sales: number; status: string; description?: string };

/* ---- 商城域 ---- */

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
  sort_order?: number;
  spec_value_ids?: string[];
  spec_value_text?: string;
};

export type MallProduct = {
  id: string;
  sku: string;
  title: string;
  subtitle?: string;
  category: string;
  category_id?: string;
  image_url?: string;
  gallery?: string[];
  price: number;
  min_price: number;
  stock: number;
  /** 购买量：下单成交后回写 */
  sales: number;
  /** 浏览量：用户端商品详情页每次访问 +1 */
  views: number;
  /** 评价聚合：由评价系统回写 */
  avg_rating?: number;
  review_count?: number;
  /** 收藏数：由收藏系统回写 */
  favorite_count?: number;
  /** 当前用户是否已收藏（用户端详情） */
  favorited?: boolean;
  status: string;
  delivery_type: "virtual" | "physical";
  description?: string;
  detail?: string;
  published_at?: string | null;
  skus?: MallSku[];
  brand_id?: string;
  supplier_id?: string;
  tags?: string[];
  video_url?: string;
  is_new?: boolean;
  is_best?: boolean;
  is_like?: boolean;
  virtual_sales?: number;
  virtual_views?: number;
  specs?: Array<{
    id: string;
    name: string;
    sort_order?: number;
    values: Array<{ id: string; value: string; sort_order?: number }>;
  }>;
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
  added_price: number;
  subtotal: number;
  valid?: boolean;
};

export type MallCart = {
  items: MallCartItem[];
  total: number;
  selected_count: number;
  selected_amount: number;
};

/* ---- 消息中心 ---- */

/** 热销榜中的一项商品。 */
export type HotProduct = {
  product_id: string;
  title: string;
  price: number;
  image_url?: string;
  category?: string;
  /** 该统计窗口内的销量（回退榜单下为累计销量） */
  sold: number;
  amount?: number;
  stock?: number;
};

/** 热销榜整体：含口径与是否回退。 */
export type HotProductBoard = {
  items: HotProduct[];
  /** 统计口径：quantity = 按销量 */
  metric: string;
  /** true 表示统计窗口内无成交，榜单已回退为累计销量榜 */
  fallback: boolean;
  date: string;
  window?: { start: string; end: string };
};

/** 系统推送给单个用户的消息。 */
export type UserMessage = {
  id: string;
  account_id: string;
  /** hot_product = 每日热销推送；order_* = 订单通知；campaign / coupon_granted = 优惠活动 */
  kind: string;
  /** system = 系统消息；promotion = 优惠大促；service = 售后客服 */
  category?: "system" | "promotion" | "service";
  dedup_key?: string;
  title: string;
  content: string;
  payload?: HotProductBoard & { date: string } | Record<string, any>;
  status: string;
  read: boolean;
  read_at?: string | null;
  published_at?: string | null;
  created_at?: string;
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
  account_id: string;
  status: "created" | "paid" | "shipped" | "completed" | "cancelled" | "refunded";
  status_label: string;
  total_amount: number;
  pay_amount: number;
  pay_method: string;
  receiver_name?: string;
  receiver_phone?: string;
  receiver_address?: string;
  logistics_no?: string;
  remark?: string;
  paid_at?: string | null;
  shipped_at?: string | null;
  completed_at?: string | null;
  created_at?: string;
  pay_expire_at?: string | null;
  discount_amount?: number;
  user_coupon_id?: string;
  items?: MallOrderItem[];
  order_type?: string;
  order_source?: string;
  shipping_status?: string;
  refund_status?: string;
  delivery_type?: string;
  selffetch_shop_id?: string;
  verification_code?: string;
  verification_status?: string;
  shipping_fee?: number;
  admin_remark?: string;
  deleted_at?: string | null;
  refunded_amount?: number;
  member_discount?: number;
  coupon_discount?: number;
  points_discount?: number;
  logs?: Array<{ id: string; action: string; content: string; actor_role?: string; created_at?: string }>;
  deliveries?: Array<{ id: string; company_code: string; company_name: string; tracking_no: string; status: string; shipped_at?: string }>;
  refund_requests?: Array<Record<string, unknown>>;
};

export type MallBalance = {
  account_id: string;
  balance: number;
  frozen: number;
  total_recharge: number;
};

export type MallCategory = { category: string; count: number };

export type MallCategoryNode = {
  id: string;
  parent_id: string;
  name: string;
  icon?: string;
  sort_order: number;
  status: string;
  product_count: number;
  children: MallCategoryNode[];
};

export type MallBanner = {
  id: string;
  title: string;
  image_url: string;
  link_type: "product" | "category" | "activity" | "url";
  link_value: string;
  sort_order: number;
  status: string;
  starts_at?: string | null;
  ends_at?: string | null;
};

export type MallCoupon = {
  id: string;
  title: string;
  type: "cash" | "discount";
  threshold_amount: number;
  discount_amount: number;
  discount_rate: number;
  total_quantity: number;
  claimed_quantity: number;
  per_user_limit: number;
  valid_type: "fixed" | "relative";
  starts_at?: string | null;
  ends_at?: string | null;
  valid_days: number;
  scope_type: "all" | "category" | "product";
  scope_ids?: string[];
  status: string;
  claimed_by_me?: number;
  sold_out?: boolean;
  can_claim?: boolean;
};

export type MallUserCoupon = {
  id: string;
  coupon_id: string;
  account_id: string;
  status: "unused" | "locked" | "used" | "expired";
  order_id: string;
  claimed_at?: string;
  expire_at?: string | null;
  used_at?: string | null;
  coupon?: MallCoupon;
};

export type MallAddress = {
  id: string;
  account_id: string;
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
  shipping_details?: Array<{ template_id: string; template_name: string; subtotal: number; fee: number; reason: string }>;
  delivery_type?: string;
  selffetch_shop_id?: string;
  coupon?: { user_coupon_id: string; coupon_id: string; title: string; type: string } | null;
  coupons: MallUserCoupon[];
};

export type MallRecommendItem = {
  id: string;
  pool: string;
  product_id: string;
  sort_order: number;
  status: string;
};

export type MessagePreview = {
  title: string;
  last_text: string;
  last_at?: string | null;
  session_id?: string;
  unread?: number;
};

export type MessageSummary = {
  system_unread: number;
  promotion_unread: number;
  sales_unread: number;
  service_unread: number;
  promotion_total_unread: number;
  total_unread: number;
  previews: Record<"system" | "promotion" | "sales" | "service", MessagePreview | null>;
};
