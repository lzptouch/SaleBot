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

from app.platform.identity.models import AccountIdentity as MallUserAuth  # noqa: F401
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
    spec_value_ids: Mapped[list | None] = mapped_column(JSON)
    spec_value_text: Mapped[str] = mapped_column(String(255), default="")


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
    #: 领券类型：claim（用户自领）/ system（系统定向发）/ activity（活动赠券）
    get_type: Mapped[str] = mapped_column(String(16), default="claim")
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
    #: 发券来源：claim / system / activity / register / invite / luckdraw
    source: Mapped[str] = mapped_column(String(16), default="claim")
    granted_by: Mapped[str] = mapped_column(String(64), default="")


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
    #: 每人限购（0 表示不限购）
    per_user_limit: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")
    __table_args__ = (UniqueConstraint("session_id", "sku_id", name="uq_mall_seckill_item_session_sku"),)


class MallPointAccount(Base, TimestampMixin):
    """积分钱包：余额与累计获得，account_id 唯一。"""

    __tablename__ = "mall_point_account"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("pact"))
    account_id: Mapped[str] = mapped_column(String(64), unique=True)
    balance: Mapped[int] = mapped_column(default=0)
    total_earned: Mapped[int] = mapped_column(default=0)


class MallPointFlow(Base):
    """积分流水：`ref_id`（如 order_pay:{payment_id}）在账户内唯一，重复发放幂等。

    流水是不可变账本，只记录 created_at；数据库表没有 updated_at，
    因此不能混入会额外 SELECT updated_at 的 TimestampMixin。
    """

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
    return_company_code: Mapped[str] = mapped_column(String(32), default="")
    return_tracking_no: Mapped[str] = mapped_column(String(64), default="")
    quantity: Mapped[int] = mapped_column(default=1)
    evidence_images: Mapped[list | None] = mapped_column(JSON)
    reapplied_from: Mapped[str] = mapped_column(String(64), default="")
    operator_note: Mapped[str] = mapped_column(String(255), default="")
    applied_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    refunded_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallMemberLevel(Base, TimestampMixin):
    """会员等级：成长值门槛 + 会员折扣，后台可配置。"""

    __tablename__ = "mall_member_level"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mlvl"))
    name: Mapped[str] = mapped_column(String(64))
    growth_threshold: Mapped[int] = mapped_column(default=0, index=True)
    discount_rate: Mapped[Decimal] = mapped_column(DECIMAL(4, 3), default=Decimal("1.000"))
    icon: Mapped[str] = mapped_column(String(255), default="")
    benefits: Mapped[list | None] = mapped_column(JSON)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    __table_args__ = (UniqueConstraint("name", name="uq_mall_member_level_name"),)


class MallMemberProfile(Base, TimestampMixin):
    """商城会员档案：成长值、所属等级与支付密码。

    支付密码只保存 Argon2id 哈希；连续失败锁定信息也在此表，避免把商城安全字段耦合到账号主表。
    """

    __tablename__ = "mall_member_profile"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mprof"))
    account_id: Mapped[str] = mapped_column(String(64), unique=True)
    level_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    group_id: Mapped[str] = mapped_column(String(64), default="")
    growth_value: Mapped[int] = mapped_column(default=0)
    total_consume: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    pay_password_hash: Mapped[str] = mapped_column(String(255), default="")
    pay_password_failed_count: Mapped[int] = mapped_column(default=0)
    pay_password_locked_until: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    pay_password_set_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    #: 邀请人（分销关系链在阶段 4 实现；阶段 3 仅用于邀请奖励绑定）
    invited_by: Mapped[str] = mapped_column(String(64), default="")


class MallAccountLog(Base, TimestampMixin):
    """统一资产流水：余额、成长值以及后续佣金等资产共用。

    `(account_id, asset_type, ref_id)` 唯一，业务重放/并发回调只会入账一次。
    """

    __tablename__ = "mall_account_log"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mlog"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    asset_type: Mapped[str] = mapped_column(String(16), default="balance", index=True)
    change: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    balance_after: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    frozen_after: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    reason: Mapped[str] = mapped_column(String(64), default="")
    ref_id: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    __table_args__ = (
        UniqueConstraint("account_id", "asset_type", "ref_id", name="uq_mall_account_log_ref"),
        Index("ix_mall_account_log_account_asset_created", "account_id", "asset_type", "created_at"),
    )


class MallRechargeTemplate(Base, TimestampMixin):
    """充值模板：面额与赠送余额/积分/成长值快照的来源。"""

    __tablename__ = "mall_recharge_template"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("rctpl"))
    title: Mapped[str] = mapped_column(String(128))
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    bonus_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    points_bonus: Mapped[int] = mapped_column(default=0)
    growth_bonus: Mapped[int] = mapped_column(default=0)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallRechargeOrder(Base, TimestampMixin):
    """充值订单：待支付 → 已支付/已取消，支付回调按 recharge_no + 幂等键结算。"""

    __tablename__ = "mall_recharge_order"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("rcord"))
    recharge_no: Mapped[str] = mapped_column(String(64), unique=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    template_id: Mapped[str] = mapped_column(String(64), default="")
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    bonus_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    points_bonus: Mapped[int] = mapped_column(default=0)
    growth_bonus: Mapped[int] = mapped_column(default=0)
    pay_method: Mapped[str] = mapped_column(String(16), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    payment_id: Mapped[str] = mapped_column(String(64), default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), default=None, unique=True)
    paid_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    cancelled_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallWithdrawRequest(Base, TimestampMixin):
    """提现申请：申请时冻结余额，驳回解冻，出款时扣减余额并核销冻结额。"""

    __tablename__ = "mall_withdraw_request"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("wdreq"))
    withdraw_no: Mapped[str] = mapped_column(String(64), unique=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    fee_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    actual_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    channel: Mapped[str] = mapped_column(String(16), default="manual", index=True)
    account_info: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    reason: Mapped[str] = mapped_column(String(255), default="")
    reviewer_note: Mapped[str] = mapped_column(String(255), default="")
    reviewed_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    paid_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), default=None, unique=True)
    payment_no: Mapped[str] = mapped_column(String(128), default="")
    voucher_url: Mapped[str] = mapped_column(String(512), default="")
    payout_attempts: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str] = mapped_column(String(255), default="")
    withdraw_account_id: Mapped[str] = mapped_column(String(64), default="")


class MallBrand(Base, TimestampMixin):
    """商品品牌。商品通过 `product.brand_id` 应用层关联，不建外键。"""

    __tablename__ = "mall_brand"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mbrd"))
    name: Mapped[str] = mapped_column(String(64), unique=True)
    logo: Mapped[str] = mapped_column(String(512), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallSupplier(Base, TimestampMixin):
    """供货商基础资料；本期只做资料管理，不做多商户隔离与结算。"""

    __tablename__ = "mall_supplier"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("msup"))
    name: Mapped[str] = mapped_column(String(128))
    contact: Mapped[str] = mapped_column(String(64), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    address: Mapped[str] = mapped_column(String(255), default="")
    remark: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallArticle(Base, TimestampMixin):
    """文章/公告内容；用户端仅返回已发布且发布时间已到的记录。"""

    __tablename__ = "mall_article"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mart"))
    title: Mapped[str] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(32), default="news", index=True)
    cover_url: Mapped[str] = mapped_column(String(512), default="")
    summary: Mapped[str] = mapped_column(String(500), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    published_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallPolicy(Base, TimestampMixin):
    """平台政策：服务条款 / 隐私政策 / 售后政策。"""

    __tablename__ = "mall_policy"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mpol"))
    type: Mapped[str] = mapped_column(String(32), unique=True)
    title: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="on")


class MallDecoration(Base, TimestampMixin):
    """首页/导航装修配置；items 决定展示顺序与模块类型。"""

    __tablename__ = "mall_decoration"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdec"))
    scene: Mapped[str] = mapped_column(String(32), default="home", index=True)
    title: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallDecorationItem(Base, TimestampMixin):
    """装修模块：banner / navigation / product / activity / article / image。"""

    __tablename__ = "mall_decoration_item"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdi"))
    decoration_id: Mapped[str] = mapped_column(String(64), index=True)
    type: Mapped[str] = mapped_column(String(32), default="banner")
    title: Mapped[str] = mapped_column(String(128), default="")
    image_url: Mapped[str] = mapped_column(String(512), default="")
    link_type: Mapped[str] = mapped_column(String(32), default="")
    link_value: Mapped[str] = mapped_column(String(255), default="")
    config: Mapped[dict | None] = mapped_column(JSON)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallActivityArea(Base, TimestampMixin):
    """活动专区：按时间窗生效的商品集合。"""

    __tablename__ = "mall_activity_area"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("marea"))
    title: Mapped[str] = mapped_column(String(128))
    subtitle: Mapped[str] = mapped_column(String(255), default="")
    image_url: Mapped[str] = mapped_column(String(512), default="")
    starts_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    ends_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    #: 营销接入配置：{"coupon_ids": [], "marketing": [{"type": "team", "id": "..."}]}
    config: Mapped[dict | None] = mapped_column(JSON)


class MallActivityAreaItem(Base, TimestampMixin):
    __tablename__ = "mall_activity_area_item"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mari"))
    area_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")
    __table_args__ = (
        UniqueConstraint("area_id", "product_id", name="uq_mall_activity_area_product"),
    )


class MallHotSearch(Base, TimestampMixin):
    """热搜词：记录命中次数，用户端仅返回启用词。"""

    __tablename__ = "mall_hot_search"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mhot"))
    keyword: Mapped[str] = mapped_column(String(64), unique=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    hit_count: Mapped[int] = mapped_column(default=0)


class MallFileCategory(Base, TimestampMixin):
    __tablename__ = "mall_file_category"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mfc"))
    name: Mapped[str] = mapped_column(String(64), unique=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")


class MallFile(Base, TimestampMixin):
    """通用文件台账：记录上传人、分类、MIME 与签名访问 URL。"""

    __tablename__ = "mall_file"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mfile"))
    category_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(String(512), default="")
    provider: Mapped[str] = mapped_column(String(32), default="local")
    url: Mapped[str] = mapped_column(String(1024), default="")
    mime: Mapped[str] = mapped_column(String(128), default="")
    size: Mapped[int] = mapped_column(default=0)
    uploader_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallProductSpec(Base, TimestampMixin):
    """商品规格组（如颜色/尺寸），值在其下独立维护。"""

    __tablename__ = "mall_product_spec"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mspec"))
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(64))
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    __table_args__ = (
        UniqueConstraint("product_id", "name", name="uq_mall_product_spec_name"),
    )


class MallProductSpecValue(Base, TimestampMixin):
    """规格值；SKU 通过 `spec_value_ids` JSON 引用，兼容旧 `spec_text`。"""

    __tablename__ = "mall_product_spec_value"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mspecv"))
    spec_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    value: Mapped[str] = mapped_column(String(128))
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    __table_args__ = (
        UniqueConstraint("spec_id", "value", name="uq_mall_product_spec_value"),
    )


class MallReviewImage(Base, TimestampMixin):
    """评价图片：保留 JSON 快照的同时落子表，便于审计/清理。"""

    __tablename__ = "mall_product_comment_image"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mrimg"))
    review_id: Mapped[str] = mapped_column(String(64), index=True)
    url: Mapped[str] = mapped_column(String(1024))
    sort_order: Mapped[int] = mapped_column(default=0)


class MallLiveRoom(Base, TimestampMixin):
    """直播间：微信 room_id 仅作外部引用，未配置时走本地/降级展示。"""

    __tablename__ = "mall_live_room"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mlive"))
    title: Mapped[str] = mapped_column(String(128))
    cover_url: Mapped[str] = mapped_column(String(512), default="")
    room_id: Mapped[str] = mapped_column(String(128), default="")
    room_url: Mapped[str] = mapped_column(String(512), default="")
    anchor_name: Mapped[str] = mapped_column(String(64), default="")
    starts_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    ends_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallLiveGoods(Base, TimestampMixin):
    __tablename__ = "mall_live_goods"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mlgood"))
    room_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on")
    __table_args__ = (
        UniqueConstraint("room_id", "product_id", name="uq_mall_live_room_product"),
    )


class MallAdPosition(Base, TimestampMixin):
    """广告位：按客户端/场景与编码区分，如 home_banner。"""

    __tablename__ = "mall_ad_position"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("madp"))
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    scene: Mapped[str] = mapped_column(String(32), default="home", index=True)
    width: Mapped[int] = mapped_column(default=0)
    height: Mapped[int] = mapped_column(default=0)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallAd(Base, TimestampMixin):
    """广告内容：按广告位投放，支持起止时间窗。"""

    __tablename__ = "mall_ad"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mad"))
    position_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(128))
    image_url: Mapped[str] = mapped_column(String(512), default="")
    link_type: Mapped[str] = mapped_column(String(32), default="")
    link_value: Mapped[str] = mapped_column(String(255), default="")
    starts_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    ends_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    sort_order: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


# ---------- 阶段 3：营销增长玩法 ----------


class MallTeamActivity(Base, TimestampMixin):
    """拼团活动：商品+SKU+拼团价+成团人数；活动库存独立于 SKU 并同时条件扣减。"""

    __tablename__ = "mall_team_activity"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mtact"))
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    sku_id: Mapped[str] = mapped_column(String(64), index=True)
    team_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    people_num: Mapped[int] = mapped_column(default=2)
    time_limit_seconds: Mapped[int] = mapped_column(default=86400)
    starts_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    ends_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    stock: Mapped[int] = mapped_column(default=0)
    sold: Mapped[int] = mapped_column(default=0)
    per_user_limit: Mapped[int] = mapped_column(default=0)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallTeamFound(Base, TimestampMixin):
    """开团记录：open → success（满员）/ failed（过期未成团）/ closed（后台关闭）。"""

    __tablename__ = "mall_team_found"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mtfnd"))
    activity_id: Mapped[str] = mapped_column(String(64), index=True)
    leader_account_id: Mapped[str] = mapped_column(String(64), index=True)
    need: Mapped[int] = mapped_column(default=2)
    joined: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    expire_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), index=True)
    order_id: Mapped[str] = mapped_column(String(64), default="")
    success_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    failed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallTeamFollow(Base, TimestampMixin):
    """参团记录：同一团同一账号唯一；未支付占位，取消/超时释放。"""

    __tablename__ = "mall_team_follow"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mtfol"))
    found_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    order_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    is_leader: Mapped[bool] = mapped_column(Boolean, default=False)
    #: pending（占位待支付）/ joined（已支付）/ cancelled（取消/超时释放）/ refunded（失败退款）
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    joined_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    __table_args__ = (
        UniqueConstraint("found_id", "account_id", name="uq_mall_team_follow_found_account"),
    )


class MallBargain(Base, TimestampMixin):
    """砍价活动：起始价 → 底价，时长与时间窗控制发起资格。"""

    __tablename__ = "mall_bargain"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mbgn"))
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    sku_id: Mapped[str] = mapped_column(String(64), index=True)
    start_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    floor_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    starts_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    ends_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    time_limit_seconds: Mapped[int] = mapped_column(default=86400)
    limit_count: Mapped[int] = mapped_column(default=1)
    knife_min_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("1.00"))
    knife_max_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("5.00"))
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallBargainLaunch(Base, TimestampMixin):
    """砍价发起：ongoing → success（到底价）/ expired / closed。"""

    __tablename__ = "mall_bargain_launch"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mbln"))
    bargain_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    current_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    status: Mapped[str] = mapped_column(String(16), default="ongoing", index=True)
    expire_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), index=True)
    order_id: Mapped[str] = mapped_column(String(64), default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), default=None, unique=True)
    success_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallBargainKnife(Base, TimestampMixin):
    """助力记录：同一发起同一助力人唯一。"""

    __tablename__ = "mall_bargain_knife"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mbkn"))
    launch_id: Mapped[str] = mapped_column(String(64), index=True)
    helper_account_id: Mapped[str] = mapped_column(String(64), index=True)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    __table_args__ = (
        UniqueConstraint("launch_id", "helper_account_id", name="uq_mall_bargain_knife_launch_helper"),
    )


class MallSignRule(Base, TimestampMixin):
    """签到规则：按连续签到天数发放积分/成长值，可循环。"""

    __tablename__ = "mall_sign_rule"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("msgnr"))
    days: Mapped[int] = mapped_column(unique=True)
    reward_integral: Mapped[int] = mapped_column(default=0)
    reward_growth: Mapped[int] = mapped_column(default=0)
    is_cycle: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallSignRecord(Base, TimestampMixin):
    """签到记录：同一账号同一业务日唯一。"""

    __tablename__ = "mall_sign_record"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("msgnr"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    sign_date: Mapped[str] = mapped_column(String(10))
    days: Mapped[int] = mapped_column(default=1)
    reward_integral: Mapped[int] = mapped_column(default=0)
    reward_growth: Mapped[int] = mapped_column(default=0)
    rule_id: Mapped[str] = mapped_column(String(64), default="")
    __table_args__ = (
        UniqueConstraint("account_id", "sign_date", name="uq_mall_sign_record_account_date"),
    )


class MallLuckdrawPrize(Base, TimestampMixin):
    """积分抽奖奖品：weight 为权重（相对概率），stock=-1 表示不限量。"""

    __tablename__ = "mall_luckdraw_prize"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mldp"))
    name: Mapped[str] = mapped_column(String(128))
    #: integral / coupon / product / none
    prize_type: Mapped[str] = mapped_column(String(16), default="none")
    value: Mapped[str] = mapped_column(String(128), default="")
    weight: Mapped[int] = mapped_column(default=1)
    stock: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallLuckdrawRecord(Base, TimestampMixin):
    """抽奖记录：idempotency_key 唯一，重复请求返回同一结果不重复扣积分。"""

    __tablename__ = "mall_luckdraw_record"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mldr"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    prize_id: Mapped[str] = mapped_column(String(64), default="")
    prize_name: Mapped[str] = mapped_column(String(128), default="")
    prize_type: Mapped[str] = mapped_column(String(16), default="none")
    cost_integral: Mapped[int] = mapped_column(default=0)
    #: won（已发放）/ pending_fulfillment（商品待履约）/ none（谢谢参与）
    result: Mapped[str] = mapped_column(String(32), default="none")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), default=None, unique=True)
    request_id: Mapped[str] = mapped_column(String(128), default="")


# ---------- 阶段 4：分销与提现体系 ----------


class MallDistributionLevel(Base, TimestampMixin):
    """分销等级：等级序号 + 佣金比例 + 升级条件。"""

    __tablename__ = "mall_distribution_level"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdlvl"))
    name: Mapped[str] = mapped_column(String(64))
    level: Mapped[int] = mapped_column(unique=True)
    ratio: Mapped[Decimal] = mapped_column(DECIMAL(5, 4), default=Decimal("0.0500"))
    #: none / order_count / invite_count / commission
    condition_type: Mapped[str] = mapped_column(String(16), default="none")
    condition_value: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallDistributionMember(Base, TimestampMixin):
    """分销会员：资格、冻结、邀请码与直接上级。"""

    __tablename__ = "mall_distribution_member"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdmem"))
    account_id: Mapped[str] = mapped_column(String(64), unique=True)
    level_id: Mapped[str] = mapped_column(String(64), default="")
    is_distribution: Mapped[bool] = mapped_column(Boolean, default=False)
    is_frozen: Mapped[bool] = mapped_column(Boolean, default=False)
    invite_code: Mapped[str] = mapped_column(String(16), unique=True)
    parent_account_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    applied_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    approved_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallDistributionApply(Base, TimestampMixin):
    """分销申请记录：pending / approved / rejected。"""

    __tablename__ = "mall_distribution_apply"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdapp"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    note: Mapped[str] = mapped_column(String(255), default="")
    reviewer_note: Mapped[str] = mapped_column(String(255), default="")
    reviewed_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallDistributionRelation(Base, TimestampMixin):
    """上下级关系链：一个用户最多 3 层祖先。"""

    __tablename__ = "mall_distribution_relation"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdrel"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    ancestor_account_id: Mapped[str] = mapped_column(String(64), index=True)
    depth: Mapped[int] = mapped_column(default=1)
    bound_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    __table_args__ = (
        UniqueConstraint("account_id", "ancestor_account_id", name="uq_mall_distribution_relation"),
        Index("ix_mall_distribution_relation_ancestor_depth", "ancestor_account_id", "depth"),
    )


class MallDistributionGoods(Base, TimestampMixin):
    """分销商品配置：单品开关、比例与按等级覆盖比例。"""

    __tablename__ = "mall_distribution_goods"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdgood"))
    product_id: Mapped[str] = mapped_column(String(64), unique=True)
    is_distribution: Mapped[bool] = mapped_column(Boolean, default=True)
    ratio: Mapped[Decimal] = mapped_column(DECIMAL(5, 4), default=Decimal("0.0000"))
    level_ratios: Mapped[dict | None] = mapped_column(JSON)


class MallDistributionOrderGoods(Base, TimestampMixin):
    """佣金记录：order_item 实付基数为快照，唯一键防重复分佣。"""

    __tablename__ = "mall_distribution_order_goods"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdcog"))
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    order_item_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    level: Mapped[int] = mapped_column(default=1)
    ratio: Mapped[Decimal] = mapped_column(DECIMAL(5, 4), default=Decimal("0.0000"))
    base_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    commission_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    #: pending / settled / invalid
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    settle_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    invalid_reason: Mapped[str] = mapped_column(String(255), default="")
    __table_args__ = (
        UniqueConstraint("order_item_id", "account_id", "level", name="uq_mall_distribution_order_goods"),
    )


class MallWithdrawAccount(Base, TimestampMixin):
    """用户提现账户：账户信息加密保存，列表仅返回脱敏值。"""

    __tablename__ = "mall_withdraw_account"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdwa"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    channel: Mapped[str] = mapped_column(String(32), default="manual")
    account_info: Mapped[str] = mapped_column(String(1024), default="")
    account_info_masked: Mapped[str] = mapped_column(String(255), default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallWithdrawLog(Base, TimestampMixin):
    """提现申请操作日志：申请、审核、出款、失败、重试、取消。"""

    __tablename__ = "mall_withdraw_log"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdwlog"))
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(32), default="")
    operator_id: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(String(255), default="")
    detail: Mapped[dict | None] = mapped_column(JSON)


# ---------- 阶段 5：履约、自提、售后增强与打印 ----------


class MallFreightTemplate(Base, TimestampMixin):
    """运费模板：free 包邮 / fixed 统一运费 / region 按地区规则。"""

    __tablename__ = "mall_freight_template"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mftpl"))
    name: Mapped[str] = mapped_column(String(128))
    #: free / fixed / region
    type: Mapped[str] = mapped_column(String(16), default="fixed")
    default_fee: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    #: 0 表示不设免运费门槛；商品小计达到门槛时免运费
    free_threshold: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallFreightRule(Base, TimestampMixin):
    """地区运费规则：region_code 支持省市区文本片段或标准行政区划码。"""

    __tablename__ = "mall_freight_rule"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mfrul"))
    template_id: Mapped[str] = mapped_column(String(64), index=True)
    region_code: Mapped[str] = mapped_column(String(64))
    fee: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    status: Mapped[str] = mapped_column(String(16), default="on")
    __table_args__ = (
        UniqueConstraint("template_id", "region_code", name="uq_mall_freight_rule_region"),
    )


class MallExpressCompany(Base, TimestampMixin):
    """快递公司字典：发货/面单使用 code 关联，不建外键。"""

    __tablename__ = "mall_express_company"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mexpc"))
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    logo_url: Mapped[str] = mapped_column(String(512), default="")
    tracking_url: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallDelivery(Base, TimestampMixin):
    """发货单：一个订单当前一条主发货单，保留多包裹扩展字段。"""

    __tablename__ = "mall_delivery"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdele"))
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    company_code: Mapped[str] = mapped_column(String(32), default="")
    company_name: Mapped[str] = mapped_column(String(64), default="")
    tracking_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    status: Mapped[str] = mapped_column(String(16), default="shipped")
    shipped_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    operator_id: Mapped[str] = mapped_column(String(64), default="")
    extra: Mapped[dict | None] = mapped_column(JSON)


class MallOrderLog(Base, TimestampMixin):
    """订单操作日志：只记录非敏感摘要，前后值写入 detail（不打款/不存支付凭证）。"""

    __tablename__ = "mall_order_log"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("molog"))
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(32), default="")
    content: Mapped[str] = mapped_column(String(255), default="")
    actor_id: Mapped[str] = mapped_column(String(64), default="")
    actor_role: Mapped[str] = mapped_column(String(16), default="system")
    detail: Mapped[dict | None] = mapped_column(JSON)


class MallSelffetchShop(Base, TimestampMixin):
    """自提门店：用户下单选择，核销员按门店归属校验。"""

    __tablename__ = "mall_selffetch_shop"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mshop"))
    name: Mapped[str] = mapped_column(String(128))
    address: Mapped[str] = mapped_column(String(255), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    business_hours: Mapped[str] = mapped_column(String(128), default="")
    lat: Mapped[Decimal] = mapped_column(DECIMAL(10, 6), default=Decimal("0.000000"))
    lng: Mapped[Decimal] = mapped_column(DECIMAL(10, 6), default=Decimal("0.000000"))
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallSelffetchVerifier(Base, TimestampMixin):
    """核销员：一个账号可绑定多个门店；核销时只允许所属门店订单。"""

    __tablename__ = "mall_selffetch_verifier"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mver"))
    shop_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    verifier_no: Mapped[str] = mapped_column(String(64), unique=True)
    mobile: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    __table_args__ = (
        UniqueConstraint("shop_id", "account_id", name="uq_mall_selffetch_verifier_shop_account"),
    )


class MallVerification(Base, TimestampMixin):
    """自提核销记录：order_id 唯一兜住并发重复核销。"""

    __tablename__ = "mall_verification"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mverify"))
    order_id: Mapped[str] = mapped_column(String(64), unique=True)
    shop_id: Mapped[str] = mapped_column(String(64), index=True)
    verifier_id: Mapped[str] = mapped_column(String(64), default="")
    code: Mapped[str] = mapped_column(String(32), default="")
    scene: Mapped[str] = mapped_column(String(16), default="selffetch")
    verified_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    note: Mapped[str] = mapped_column(String(255), default="")


class MallAfterSaleLog(Base, TimestampMixin):
    """售后操作日志：申请、审核、退货物流、收货、拒绝收货、退款、取消、再次申请。"""

    __tablename__ = "mall_after_sale_log"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("maslog"))
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(32), default="")
    operator_id: Mapped[str] = mapped_column(String(64), default="")
    operator_role: Mapped[str] = mapped_column(String(16), default="system")
    note: Mapped[str] = mapped_column(String(255), default="")
    detail: Mapped[dict | None] = mapped_column(JSON)


class MallRefundOrder(Base, TimestampMixin):
    """退款流水：按售后单幂等，记录渠道退款状态与失败原因，可由任务重试。"""

    __tablename__ = "mall_refund_order"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mrord"))
    refund_no: Mapped[str] = mapped_column(String(64), unique=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    payment_id: Mapped[str] = mapped_column(String(64), default="")
    account_id: Mapped[str] = mapped_column(String(64), default="")
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), default=Decimal("0.00"))
    channel: Mapped[str] = mapped_column(String(32), default="")
    #: pending / processing / success / failed
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    failure_reason: Mapped[str] = mapped_column(String(255), default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    channel_refund_no: Mapped[str] = mapped_column(String(128), default="")
    attempts: Mapped[int] = mapped_column(default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    raw_payload: Mapped[dict | None] = mapped_column(JSON)


class MallFaceSheetSender(Base, TimestampMixin):
    """面单发件人信息。"""

    __tablename__ = "mall_face_sheet_sender"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mfsnd"))
    name: Mapped[str] = mapped_column(String(64))
    mobile: Mapped[str] = mapped_column(String(32), default="")
    address: Mapped[str] = mapped_column(String(255), default="")
    company_code: Mapped[str] = mapped_column(String(32), default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)


class MallFaceSheetTemplate(Base, TimestampMixin):
    """电子面单模板：按快递公司配置模板 ID 与扩展参数。"""

    __tablename__ = "mall_face_sheet_template"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mfstpl"))
    company_code: Mapped[str] = mapped_column(String(32))
    template_id: Mapped[str] = mapped_column(String(128), default="")
    provider: Mapped[str] = mapped_column(String(32), default="mock")
    config: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    __table_args__ = (
        UniqueConstraint("company_code", name="uq_mall_face_sheet_template_company"),
    )


class MallPrinter(Base, TimestampMixin):
    """云打印机：配置加密保存，接口仅返回脱敏信息。"""

    __tablename__ = "mall_printer"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mprnt"))
    name: Mapped[str] = mapped_column(String(128))
    sn: Mapped[str] = mapped_column(String(128), default="")
    provider: Mapped[str] = mapped_column(String(32), default="mock")
    config_encrypted: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str] = mapped_column(String(255), default="")
    last_test_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MallPrintLog(Base, TimestampMixin):
    """打印/面单任务日志：idempotency_key 唯一防重复打印。"""

    __tablename__ = "mall_print_log"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mplog"))
    order_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    printer_id: Mapped[str] = mapped_column(String(64), default="")
    kind: Mapped[str] = mapped_column(String(16), default="print")
    status: Mapped[str] = mapped_column(String(16), default="success", index=True)
    request_id: Mapped[str] = mapped_column(String(128), default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    error: Mapped[str] = mapped_column(String(255), default="")
    operator_id: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[dict | None] = mapped_column(JSON)


# ---------- 阶段 6：平台配置、短信与消息模板 ----------


class MallSmsLog(Base, TimestampMixin):
    """短信发送记录：不保存验证码明文，只保存哈希与状态。"""

    __tablename__ = "mall_sms_log"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("msms"))
    mobile: Mapped[str] = mapped_column(String(32), index=True)
    purpose: Mapped[str] = mapped_column(String(32), default="")
    template_code: Mapped[str] = mapped_column(String(64), default="")
    provider: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="sent", index=True)
    provider_msg_id: Mapped[str] = mapped_column(String(128), default="")
    error: Mapped[str] = mapped_column(String(255), default="")
    code_hash: Mapped[str] = mapped_column(String(64), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    scene: Mapped[str] = mapped_column(String(16), default="code")


class MallMessageTemplate(Base, TimestampMixin):
    """消息模板：场景 + 渠道（site/sms/wechat）+ 标题/正文模板，{参数} 渲染。"""

    __tablename__ = "mall_message_template"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mmtpl"))
    scene: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    channels: Mapped[list | None] = mapped_column(JSON)
    title: Mapped[str] = mapped_column(String(128), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="on", index=True)
    sort_order: Mapped[int] = mapped_column(default=0)


class MallNotifyLog(Base, TimestampMixin):
    """多渠道消息发送记录：同一业务幂等键 + 渠道只记录一次。"""

    __tablename__ = "mall_notify_log"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mnlog"))
    scene: Mapped[str] = mapped_column(String(64), default="", index=True)
    channel: Mapped[str] = mapped_column(String(16), default="site")
    account_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    target: Mapped[str] = mapped_column(String(128), default="")
    title: Mapped[str] = mapped_column(String(128), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="sent", index=True)
    provider_msg_id: Mapped[str] = mapped_column(String(128), default="")
    error: Mapped[str] = mapped_column(String(255), default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    payload: Mapped[dict | None] = mapped_column(JSON)


class MallContentSecurityCheck(Base, TimestampMixin):
    """微信内容安全检查记录：文本同步结果、图片异步任务与回调状态。

    ``content_hash`` 只保存文本/图片 URL 的摘要，不保存正文； ``payload`` 仅用于
    图片审核通过后恢复待投递消息的上下文（不写入日志）。``trace_id`` 是微信
    ``mediaCheckAsync`` 返回的异步任务号，供回调幂等定位。
    """

    __tablename__ = "mall_content_security_check"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("csec"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    business_type: Mapped[str] = mapped_column(String(32), default="", index=True)
    business_id: Mapped[str] = mapped_column(String(64), default="")
    media_type: Mapped[str] = mapped_column(String(8), default="text")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    suggestion: Mapped[str] = mapped_column(String(16), default="")
    label: Mapped[str] = mapped_column(String(32), default="")
    trace_id: Mapped[str | None] = mapped_column(String(128), default=None)
    content_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    error: Mapped[str] = mapped_column(String(255), default="")
    attempts: Mapped[int] = mapped_column(default=0)
    provider_payload: Mapped[dict | None] = mapped_column(JSON)
    payload: Mapped[dict | None] = mapped_column(JSON)
    resolved_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    __table_args__ = (
        UniqueConstraint("trace_id", name="uq_mall_content_security_trace_id"),
        Index("ix_mall_content_security_business", "business_type", "business_id"),
    )


class MallCronJob(Base, TimestampMixin):
    """后台任务配置：key 只接受已注册的调度器 handler 白名单。"""

    __tablename__ = "mall_cron_job"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mcron"))
    name: Mapped[str] = mapped_column(String(128), default="")
    key: Mapped[str] = mapped_column(String(64), unique=True)
    cron: Mapped[str] = mapped_column(String(64), default="* * * * *")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    last_result: Mapped[str] = mapped_column(Text, default="")
    last_error: Mapped[str] = mapped_column(String(255), default="")
    run_count: Mapped[int] = mapped_column(default=0)
    fail_count: Mapped[int] = mapped_column(default=0)
