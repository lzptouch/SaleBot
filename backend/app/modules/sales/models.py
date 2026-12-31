"""按业务域归属的 ORM 模型（表名与字段保持不变）。

商城域说明：`product` / `order` / `order_item` / `cart_item` 四张表物理位置仍留在本模块，
但业务归属已转为商城域（见 `docs/analysis/18-mall-domain.md` 的取舍说明）。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import DATETIME, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, TimestampMixin, gen_id


class Persona(Base, TimestampMixin):
    __tablename__ = "personas"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("per"))
    name: Mapped[str] = mapped_column(String(64), unique=True)
    role_type: Mapped[str] = mapped_column(String(32))
    prompt_profile: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="active")

class SalesCandidate(Base, TimestampMixin):
    __tablename__ = "sales_candidates"
    candidate_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("cand"))
    thread_id: Mapped[str] = mapped_column(String(128), index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    persona_id: Mapped[str] = mapped_column(String(64), default="")
    persona_reason: Mapped[str] = mapped_column(String(255), default="")
    content: Mapped[str] = mapped_column(Text)
    edited_content: Mapped[str | None] = mapped_column(Text)
    final_content: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    risk_level: Mapped[str] = mapped_column(String(16), default="")
    compliance: Mapped[dict | None] = mapped_column(JSON)
    approval_mode: Mapped[str] = mapped_column(String(8), default="human", index=True)
    auto_rule: Mapped[str] = mapped_column(String(32), default="")
    auto_rule_snapshot: Mapped[dict | None] = mapped_column(JSON)
    qa_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_approved_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    request_message_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    claimed_by: Mapped[str] = mapped_column(String(64), default="")
    claimed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    lease_until: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    reviewed_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    reject_reason: Mapped[str] = mapped_column(String(500), default="")
    delivered_message_id: Mapped[str] = mapped_column(String(64), default="")
    # W1-6：候选生成时绑定的 prompt 版本（sales/actor@vN），漏斗归因切片键
    prompt_version: Mapped[str] = mapped_column(String(128), default="", index=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    recalled_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    recall_reason: Mapped[str] = mapped_column(String(255), default="")
    qa_verdict: Mapped[str] = mapped_column(String(16), default="")
    qa_verdict_by: Mapped[str] = mapped_column(String(64), default="")
    qa_verdict_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    citations: Mapped[list | None] = mapped_column(JSON)
    delivery_attempts: Mapped[int] = mapped_column(default=0)
    delivery_error: Mapped[str] = mapped_column(String(500), default="")
    next_retry_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))

class Product(Base, TimestampMixin):
    """SPU（商品主档）：真实成交价与库存下沉到 `product_sku`，本表保留展示基准价与汇总值。"""

    __tablename__ = "product"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("prd"))
    sku: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    subtitle: Mapped[str] = mapped_column(String(255), default="")
    category: Mapped[str] = mapped_column(String(64), default="")
    category_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    brand_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    supplier_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    tags: Mapped[list | None] = mapped_column(JSON)
    video_url: Mapped[str] = mapped_column(String(512), default="")
    is_new: Mapped[bool] = mapped_column(Boolean, default=False)
    is_best: Mapped[bool] = mapped_column(Boolean, default=False)
    is_like: Mapped[bool] = mapped_column(Boolean, default=False)
    virtual_sales: Mapped[int] = mapped_column(default=0)
    virtual_views: Mapped[int] = mapped_column(default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    image_url: Mapped[str] = mapped_column(String(255), default="")
    gallery: Mapped[list | None] = mapped_column(JSON)
    price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    min_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    stock: Mapped[int] = mapped_column(default=0)
    # `sales` 是**购买量**：下单时按 SKU 维度累加已售，再由聚合同步回写 SPU。
    sales: Mapped[int] = mapped_column(default=0)
    # `views` 是**浏览量**：用户端商品详情页每次访问 +1，管理端查看不计数。
    views: Mapped[int] = mapped_column(default=0)
    # 评价聚合：由 modules/mall/review 在评价创建/审核时回写，读侧直接读列。
    avg_rating: Mapped[Decimal] = mapped_column(DECIMAL(3, 2), default=Decimal("0.00"))
    review_count: Mapped[int] = mapped_column(default=0)
    # 收藏数：由 modules/mall/favorite 在收藏变动时回写。
    favorite_count: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")
    delivery_type: Mapped[str] = mapped_column(String(16), default="virtual")
    #: 运费模板（阶段 5）；为空按包邮处理，兼容历史商品
    freight_template_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    vendor: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)

class Order(Base, TimestampMixin):
    """商城订单：状态机为 created / paid / shipped / completed / cancelled / refunded。

    `status` 保留 `paid` 字面量 —— 运营漏斗统计硬编码该值计数「已成交」，改名会导致漏斗归零。
    """

    __tablename__ = "order"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ord"))
    order_no: Mapped[str] = mapped_column(String(64), unique=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), default="created", index=True)
    total_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    pay_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    pay_method: Mapped[str] = mapped_column(String(16), default="")
    paid_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    shipped_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    completed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    cancelled_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    cancel_reason: Mapped[str] = mapped_column(String(255), default="")
    receiver_name: Mapped[str] = mapped_column(String(64), default="")
    receiver_phone: Mapped[str] = mapped_column(String(32), default="")
    receiver_address: Mapped[str] = mapped_column(String(255), default="")
    address_snapshot: Mapped[str] = mapped_column(String(255), default="")
    logistics_no: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(255), default="")
    pay_expire_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), default=None, unique=True)
    source: Mapped[str] = mapped_column(String(32), default="mall")
    user_coupon_id: Mapped[str] = mapped_column(String(64), default="")
    discount_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    member_discount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    coupon_discount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    points_discount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    points_used: Mapped[int] = mapped_column(default=0)
    refunded_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    activity_id: Mapped[str] = mapped_column(String(64), default="")
    address_id: Mapped[str] = mapped_column(String(64), default="")
    # ---- 阶段 5 履约投影：订单 status 仍是唯一状态机 ----
    #: normal / seckill / team / bargain
    order_type: Mapped[str] = mapped_column(String(16), default="normal", index=True)
    #: h5 / mini / app / pc / admin
    order_source: Mapped[str] = mapped_column(String(16), default="h5")
    #: none / shipped / delivered
    shipping_status: Mapped[str] = mapped_column(String(16), default="none")
    #: none / partial / full
    refund_status: Mapped[str] = mapped_column(String(16), default="none")
    #: express / selffetch / virtual
    delivery_type: Mapped[str] = mapped_column(String(16), default="express")
    selffetch_shop_id: Mapped[str] = mapped_column(String(64), default="")
    verification_code: Mapped[str] = mapped_column(String(32), default="")
    #: none / pending / verified
    verification_status: Mapped[str] = mapped_column(String(16), default="none")
    shipping_fee: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    admin_remark: Mapped[str] = mapped_column(String(255), default="")
    deleted_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)

class OrderItem(Base, TimestampMixin):
    """订单明细：标题 / 规格 / 图片 / 单价一律快照，商品改价后历史订单不可变。"""

    __tablename__ = "order_item"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("oi"))
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(String(64), default="")
    sku_id: Mapped[str] = mapped_column(String(64), default="")
    title: Mapped[str] = mapped_column(String(255), default="")
    sku_title: Mapped[str] = mapped_column(String(255), default="")
    image_url: Mapped[str] = mapped_column(String(255), default="")
    price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    quantity: Mapped[int] = mapped_column(default=1)
    subtotal: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))

class CartItem(Base, TimestampMixin):
    """购物车：唯一约束由 (account_id, product_id) 改为 (account_id, sku_id)，支持同商品多规格并存。"""

    __tablename__ = "cart_item"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("cart"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(String(64))
    sku_id: Mapped[str] = mapped_column(String(64), index=True, default="")
    quantity: Mapped[int] = mapped_column(default=1)
    selected: Mapped[bool] = mapped_column(Boolean, default=True)
    added_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    __table_args__ = (UniqueConstraint("account_id", "sku_id", name="uq_cart_account_sku"),)

class SalesQuote(Base, TimestampMixin):
    __tablename__ = "sales_quotes"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("quo"))
    quote_no: Mapped[str] = mapped_column(String(64), unique=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    thread_id: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(255))
    items: Mapped[list] = mapped_column(JSON)
    total_amount: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(16), default="sent", index=True)
    note: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    accepted_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))

class SalesFollowUp(Base, TimestampMixin):
    __tablename__ = "sales_followups"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("fup"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    thread_id: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(255))
    due_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    owner_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    note: Mapped[str] = mapped_column(String(500), default="")

class SalesAppointment(Base, TimestampMixin):
    __tablename__ = "sales_appointments"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("apt"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    thread_id: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(255))
    start_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    duration_minutes: Mapped[int] = mapped_column(default=30)
    status: Mapped[str] = mapped_column(String(16), default="scheduled", index=True)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(String(500), default="")
