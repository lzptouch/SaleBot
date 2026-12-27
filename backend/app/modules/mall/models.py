"""商城域新增的 ORM 模型：规格、支付流水与余额钱包。

与销售域的既有四张表（product / order / order_item / cart_item）不同，本模块的表全部是
商城专属新增表，需在 `app/bootstrap/models.py` 中显式注册，否则 Base.metadata 不含新表，
`create_all` 与迁移都会漏建。

金额一律使用 DECIMAL(12, 2)，禁止 Float。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, TimestampMixin, gen_id, utcnow


class ProductSku(Base, TimestampMixin):
    """商品规格（SKU）：承载真实成交价与独立库存，SPU 层只保留展示基准与汇总值。"""

    __tablename__ = "product_sku"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("psku"))
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    spec_text: Mapped[str] = mapped_column(String(255), default="")
    price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    stock: Mapped[int] = mapped_column(default=0)
    sold: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")
    sort_order: Mapped[int] = mapped_column(default=0)
    image_url: Mapped[str] = mapped_column(String(255), default="")


class Payment(Base, TimestampMixin):
    """支付流水：每次支付尝试一条，`idempotency_key` 建唯一约束兜住并发重复扣款。"""

    __tablename__ = "payment"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("pay"))
    payment_no: Mapped[str] = mapped_column(String(64), unique=True)
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    order_no: Mapped[str] = mapped_column(String(64), default="")
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    method: Mapped[str] = mapped_column(String(16), default="")
    channel: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    provider_txn_id: Mapped[str] = mapped_column(String(128), default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), default=None, unique=True)
    paid_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    refunded_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    raw_payload: Mapped[dict | None] = mapped_column(JSON)


class AccountBalance(Base, TimestampMixin):
    """余额钱包：演示用余额支付与货到付款之外的第三条支付路径。"""

    __tablename__ = "account_balance"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("bal"))
    account_id: Mapped[str] = mapped_column(String(64), unique=True)
    balance: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    frozen: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    total_recharge: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))


class UserMessage(Base, TimestampMixin):
    """用户级消息：系统向单个用户推送的消息（如每日热销商品推荐）。

    与 `system_notice` 的区别：那张表是**全站公告**（没有 account_id，运营面向所有用户发布）；
    本表按用户维度存储，带已读时间，支持「哪些消息是推给我的、读没读过」。

    `payload` 存结构化数据（热销商品列表等），`content` 存人可读正文。
    """

    __tablename__ = "user_message"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("umsg"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="hot_product", index=True)
    title: Mapped[str] = mapped_column(String(128), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="published", index=True)
    read_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    published_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    category: Mapped[str] = mapped_column(String(16), default="system", index=True)
    dedup_key: Mapped[str] = mapped_column(String(128), default="")
    __table_args__ = (Index("ix_user_message_account_category_read", "account_id", "category", "read_at"),)


class MallCategory(Base, TimestampMixin):
    """商城类目树：支持二级类目（parent_id 为空表示一级类目）。"""

    __tablename__ = "mall_category"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mcat"))
    parent_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    name: Mapped[str] = mapped_column(String(64))
    icon: Mapped[str] = mapped_column(String(255), default="")
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")


class MallBanner(Base, TimestampMixin):
    """首页运营轮播图 / 广告位。"""

    __tablename__ = "mall_banner"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("bnr"))
    title: Mapped[str] = mapped_column(String(128), default="")
    image_url: Mapped[str] = mapped_column(String(512), default="")
    link_type: Mapped[str] = mapped_column(String(16), default="product")
    link_value: Mapped[str] = mapped_column(String(255), default="")
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")
    starts_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    ends_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallRecommend(Base, TimestampMixin):
    """运营推荐商品池：按 pool 区分精选 / 新品 / 热销等专区。"""

    __tablename__ = "mall_recommend"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mrec"))
    pool: Mapped[str] = mapped_column(String(32), index=True)
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")
    __table_args__ = (UniqueConstraint("pool", "product_id", name="uq_mall_recommend_pool_product"),)


class MallCoupon(Base, TimestampMixin):
    """优惠券模板：满减券（cash）与折扣券（discount）。"""

    __tablename__ = "mall_coupon"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("cpn"))
    title: Mapped[str] = mapped_column(String(128))
    type: Mapped[str] = mapped_column(String(16), default="cash")
    threshold_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    discount_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    discount_rate: Mapped[Decimal] = mapped_column(DECIMAL(4, 3), default=Decimal("1.000"))
    total_quantity: Mapped[int] = mapped_column(default=0)
    claimed_quantity: Mapped[int] = mapped_column(default=0)
    per_user_limit: Mapped[int] = mapped_column(default=1)
    valid_type: Mapped[str] = mapped_column(String(16), default="fixed")
    starts_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    ends_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    valid_days: Mapped[int] = mapped_column(default=30)
    scope_type: Mapped[str] = mapped_column(String(16), default="all")
    scope_ids: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="on")


class MallUserCoupon(Base, TimestampMixin):
    """用户领券记录：unused → locked（下单）→ used（支付）；取消释放回 unused。"""

    __tablename__ = "mall_user_coupon"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ucpn"))
    coupon_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), default="unused", index=True)
    order_id: Mapped[str] = mapped_column(String(64), default="")
    claimed_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    expire_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    used_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallAddress(Base, TimestampMixin):
    """用户收货地址簿。"""

    __tablename__ = "mall_address"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("addr"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    receiver_name: Mapped[str] = mapped_column(String(64), default="")
    receiver_phone: Mapped[str] = mapped_column(String(32), default="")
    region: Mapped[str] = mapped_column(String(128), default="")
    detail: Mapped[str] = mapped_column(String(255), default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)


class MallReview(Base, TimestampMixin):
    """商品评价：确认收货/完成后按订单明细评价，唯一约束防重复评价。

    状态流转：pending（命中敏感词待审）→ visible（默认）/ hidden（管理端隐藏）。
    """

    __tablename__ = "mall_review"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("rev"))
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    order_item_id: Mapped[str] = mapped_column(String(64))
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    sku_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    rating: Mapped[int] = mapped_column(default=5)
    content: Mapped[str] = mapped_column(Text, default="")
    images: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="visible", index=True)
    reply: Mapped[str] = mapped_column(Text, default="")
    replied_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    helpful_count: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("order_item_id", "account_id", name="uq_mall_review_item_account"),)


class MallFavorite(Base, TimestampMixin):
    """商品收藏：一人一品一条，唯一约束兜底幂等。"""

    __tablename__ = "mall_favorite"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("fav"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    __table_args__ = (UniqueConstraint("account_id", "product_id", name="uq_mall_favorite_account_product"),)


class MallSeckillSession(Base, TimestampMixin):
    """秒杀场次：时间窗 + 上下线。活动库存隔离在 mall_seckill_item，不污染日常 SKU。"""

    __tablename__ = "mall_seckill_session"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("seck"))
    title: Mapped[str] = mapped_column(String(128))
    starts_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    ends_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    status: Mapped[str] = mapped_column(String(16), default="on")


class MallSeckillItem(Base, TimestampMixin):
    """秒杀场次商品：秒杀价与活动库存独立，条件 UPDATE 防超卖。"""

    __tablename__ = "mall_seckill_item"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("seci"))
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    sku_id: Mapped[str] = mapped_column(String(64), index=True)
    seckill_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    activity_stock: Mapped[int] = mapped_column(default=0)
    sold: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("session_id", "sku_id", name="uq_mall_seckill_item_session_sku"),)


class MallPointAccount(Base, TimestampMixin):
    """积分钱包：余额与累计获得，account_id 唯一。"""

    __tablename__ = "mall_point_account"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("pact"))
    account_id: Mapped[str] = mapped_column(String(64), unique=True)
    balance: Mapped[int] = mapped_column(default=0)
    total_earned: Mapped[int] = mapped_column(default=0)


class MallPointFlow(Base, TimestampMixin):
    """积分流水：`ref_id`（如 order_pay:{payment_id}）在账户内唯一，重复发放幂等。"""

    __tablename__ = "mall_point_flow"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("pflw"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    change: Mapped[int] = mapped_column(default=0)
    balance_after: Mapped[int] = mapped_column(default=0)
    reason: Mapped[str] = mapped_column(String(64), default="")
    ref_id: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    __table_args__ = (UniqueConstraint("account_id", "ref_id", name="uq_mall_point_flow_account_ref"),)


class MallRefundRequest(Base, TimestampMixin):
    """售后单：部分退款 / 退货退款，独立子状态机，不回退订单主状态。

    状态流转：applied → approved → refunded（仅退款可直接执行）；
    applied → approved → received（退货确认收货）→ refunded；
    applied → rejected / cancelled（终态）。
    """

    __tablename__ = "mall_refund_request"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("refd"))
    refund_no: Mapped[str] = mapped_column(String(64), unique=True)
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    order_item_id: Mapped[str] = mapped_column(String(64), default="")
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    type: Mapped[str] = mapped_column(String(16), default="refund_only")
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    reason: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="applied", index=True)
    logistics_no: Mapped[str] = mapped_column(String(64), default="")
    operator_note: Mapped[str] = mapped_column(String(255), default="")
    applied_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    refunded_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
