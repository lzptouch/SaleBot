from __future__ import annotations

import asyncio
from datetime import timedelta

from sqlalchemy import select

from app.bootstrap.models import Account, CartItem, Order, OrderItem, Product, ProductSku
from app.main import lifespan
from app.platform.identity.service import create_account
from app.shared.db import SessionLocal, utcnow


async def main() -> None:
    async with lifespan(None):
        pass
    users = [
        ("user01", "User@123456", "user", "演示用户一"),
        ("user02", "User@123456", "user", "演示用户二"),
        ("agent01", "Agent@123456", "agent", "客服小明"),
        ("agent02", "Agent@123456", "agent", "客服小红"),
        ("reviewer01", "Review@123456", "reviewer", "审核员小周"),
        ("admin", "Admin@123456", "admin", "系统管理员"),
    ]
    for index, (username, password, role, name) in enumerate(users, start=1):
        existing = None
        async with SessionLocal() as db:
            existing = await db.scalar(select(Account).where(Account.username == username))
        if not existing:
            account = await create_account({
                "username": username,
                "password": password,
                "roles": [role],
                "primary_role": role,
                "display_name": name,
                "email": f"{username}@example.com",
                "phone": f"139{index:08d}",
                "work_no": {"agent": f"A{username[-2:]}", "reviewer": f"R{username[-2:]}"}.get(role),
            }, actor=None)  # type: ignore[arg-type]
            print("created", username, account.id)
        if role == "agent":
            from app.modules.service.pool import pool_service


            async with SessionLocal() as db:
                account = await db.scalar(select(Account).where(Account.username == username))
                await pool_service.set_presence(account.id, "online")
    async with SessionLocal() as db:
        from app.bootstrap.models import MallBanner, MallCategory, MallRecommend, SystemNotice
        from app.modules.mall.models import MallPolicy

        # 默认商城政策（幂等；后台可继续编辑）
        for ptype, title, content in (
            ("service", "服务条款", "欢迎使用 SaleBot 优选商城。下单即表示您同意按商品页面与订单约定履行交易；会员、积分、优惠券等权益以页面展示规则为准。"),
            ("privacy", "隐私政策", "我们仅在提供订单履约、售后与客服服务所必需的范围内使用您的账号、联系方式与收货信息，并采用加密与最小化留存措施保护数据。"),
            ("after_sale", "售后政策", "支持符合条件的商品 7 天无理由退货退款（定制与虚拟商品除外）；售后请在订单详情提交申请，退货商品验收后按原支付渠道退回。"),
        ):
            if not await db.scalar(select(MallPolicy).where(MallPolicy.type == ptype)):
                db.add(MallPolicy(type=ptype, title=title, content=content, status="on"))
        await db.flush()

        products = list(
            (
                await db.execute(select(Product).order_by(Product.created_at))
            ).scalars().all()
        )
        if not products:
            products = [
                Product(sku="SKU-PRO", title="SaleBot 专业版", category="会员", price=1999, stock=100, sales=12, description="适合团队的销售与客服一体化方案"),
                Product(sku="SKU-STD", title="SaleBot 标准版", category="会员", price=699, stock=200, sales=45, description="适合个人与小型团队"),
                Product(sku="SKU-ENT", title="SaleBot 企业版", category="会员", price=8999, stock=20, sales=3, description="支持私有化部署与定制"),
                Product(sku="SKU-TRA", title="销售话术训练包", category="服务", price=299, stock=999, sales=88, description="销售沟通训练资料"),
            ]
            db.add_all(products)
            await db.flush()

        # 二级类目树（幂等）
        category_specs = [
            ("软件会员", [("团队会员", "会员"), ("企业方案", "会员")]),
            ("办公周边", [("机械键盘", "周边"), ("品牌杯具", "周边")]),
            ("增值服务", [("话术训练", "服务"), ("部署咨询", "服务")]),
        ]
        for root_name, children in category_specs:
            root = await db.scalar(select(MallCategory).where(MallCategory.name == root_name, MallCategory.parent_id == ""))
            if not root:
                root = MallCategory(name=root_name, parent_id="")
                db.add(root)
                await db.flush()
            for child_name, _ in children:
                if not await db.scalar(select(MallCategory).where(MallCategory.name == child_name, MallCategory.parent_id == root.id)):
                    db.add(MallCategory(name=child_name, parent_id=root.id))
        await db.flush()

        # 商品图文、图集与二级类目回填（幂等：仅补齐空字段，不覆盖运营修改）
        product_enrichment = {
            "SKU-PRO": ("saas-pro.svg", "团队会员", "适合 5~50 人销售团队，含候选审核与多厂商路由"),
            "SKU-STD": ("saas-std.svg", "团队会员", "个人与小微团队首选，开箱即用的智能销售助手"),
            "SKU-ENT": ("saas-pro.svg", "企业方案", "支持私有化部署、SSO 与定制合规策略"),
            "SKU-TRA": ("mug.svg", "话术训练", "覆盖破冰、异议处理与成交推进的实战话术库"),
        }
        for product in products:
            existing_sku = await db.scalar(
                select(ProductSku).where(ProductSku.product_id == product.id)
            )
            if not existing_sku:
                db.add(
                    ProductSku(
                        product_id=product.id,
                        code=f"{product.sku}-S1",
                        spec_text="默认规格",
                        price=product.price,
                        stock=product.stock,
                        sold=product.sales,
                        status="on",
                    )
                )
            image_file, sub_name, subtitle = product_enrichment.get(product.sku, ("saas-std.svg", "", product.description))
            if not product.image_url:
                product.image_url = f"/mall/{image_file}"
                product.gallery = [f"/mall/{image_file}"]
                product.subtitle = subtitle
                product.detail = f"{product.title}\n\n{subtitle}\n\n支持 7 天无理由退款与专属客服售后保障。"
                product.published_at = product.published_at or product.created_at
            if not product.category_id:
                child = await db.scalar(select(MallCategory).where(MallCategory.name == sub_name))
                if child:
                    product.category_id = child.id
            product.min_price = product.min_price or product.price
            product.delivery_type = product.delivery_type or "virtual"
        await db.flush()

        # 实物演示商品：客制化机械键盘（多规格 SKU，含图集）
        if not await db.scalar(select(Product).where(Product.sku == "SKU-KBD")):
            from app.modules.mall.catalog import sync_product_aggregate

            kbd_cat = await db.scalar(select(MallCategory).where(MallCategory.name == "机械键盘"))
            kbd = Product(
                sku="SKU-KBD",
                title="SaleBot 客制化机械键盘 87 键",
                subtitle="Gasket 结构 · 三模热插拔 · 办公游戏两相宜",
                category="周边",
                category_id=kbd_cat.id if kbd_cat else "",
                image_url="/mall/keyboard.svg",
                gallery=["/mall/keyboard.svg"],
                price=399,
                min_price=399,
                stock=0,
                sales=26,
                status="on",
                delivery_type="physical",
                description="87 键紧凑布局，支持蓝牙/2.4G/有线三模连接。",
                detail="全键热插拔，PBT 双色注塑键帽，内置 4000mAh 电池。",
                published_at=products[0].published_at,
            )
            db.add(kbd)
            await db.flush()
            for idx, (code, spec, price, stock) in enumerate([
                ("KBD-RED", "红轴 / 白光", 399, 30),
                ("KBD-BROWN", "茶轴 / 白光", 419, 20),
                ("KBD-RGB", "银轴 / RGB 彩光", 469, 15),
            ]):
                db.add(ProductSku(product_id=kbd.id, code=code, spec_text=spec, price=price, stock=stock, sold=idx * 3, sort_order=idx))
            await db.flush()
            await sync_product_aggregate(db, kbd.id)

        # Banner、推荐池与公告（幂等）
        if not await db.scalar(select(MallBanner.id).limit(1)):
            db.add_all([
                MallBanner(title="年终好物节 · 全场领券立减", image_url="/mall/banner-sale.svg", link_type="category", link_value="", sort_order=1),
                MallBanner(title="客制化机械键盘新品首发", image_url="/mall/banner-keyboard.svg", link_type="product", link_value="SKU-KBD", sort_order=2),
                MallBanner(title="7×24 智能售后与专属顾问", image_url="/mall/banner-service.svg", link_type="url", link_value="/messages?tab=service", sort_order=3),
            ])
        pro = await db.scalar(select(Product).where(Product.sku == "SKU-PRO"))
        std = await db.scalar(select(Product).where(Product.sku == "SKU-STD"))
        kbd_row = await db.scalar(select(Product).where(Product.sku == "SKU-KBD"))
        for idx, prod in enumerate([pro, kbd_row, std]):
            if prod and not await db.scalar(select(MallRecommend).where(MallRecommend.pool == "featured", MallRecommend.product_id == prod.id)):
                db.add(MallRecommend(pool="featured", product_id=prod.id, sort_order=idx))
        if not await db.scalar(select(SystemNotice.id).limit(1)):
            db.add(SystemNotice(title="SaleBot 商城全新升级公告", content="商城现已支持优惠券、收货地址簿与订单进度实时通知；消息中心升级为系统消息、优惠大促与销售、售后客服三类会话，欢迎使用！", level="info", created_by="system"))
        await db.flush()

        user = await db.scalar(select(Account).where(Account.username == "user01"))
        existing_order = await db.scalar(
            select(Order).where(Order.order_no == "SO20261212001")
        )
        if not existing_order:
            order = Order(
                order_no="SO20261212001",
                account_id=user.id,
                status="paid",
                total_amount=699,
                pay_amount=699,
                pay_method="mock",
                address_snapshot="上海市浦东新区***",
                logistics_no="SF123456789",
            )
            db.add(order)
            await db.flush()
            db.add(
                OrderItem(
                    order_id=order.id,
                    product_id=products[1].id,
                    title=products[1].title,
                    price=699,
                    quantity=1,
                    subtotal=699,
                )
            )
        # 购物车：指向默认规格，满足 (account_id, sku_id) 唯一约束
        default_sku = await db.scalar(
            select(ProductSku).where(ProductSku.product_id == products[0].id)
        )
        if default_sku:
            existing_cart = await db.scalar(
                select(CartItem).where(
                    CartItem.account_id == user.id, CartItem.sku_id == default_sku.id
                )
            )
            if not existing_cart:
                db.add(
                    CartItem(
                        account_id=user.id,
                        product_id=products[0].id,
                        sku_id=default_sku.id,
                        quantity=1,
                        added_price=products[0].price,
                    )
                )
        await db.commit()

    # 优惠券模板与演示优惠推送（独立会话，避免嵌套事务）
    from app.bootstrap.models import MallCoupon
    from app.modules.mall import notify, promotion

    async with SessionLocal() as db:
        has_coupon = await db.scalar(select(MallCoupon.id).limit(1))
    if not has_coupon:
        now = utcnow()
        await promotion.create_coupon({
            "title": "新人满 200 减 30",
            "type": "cash",
            "threshold_amount": 200,
            "discount_amount": 30,
            "total_quantity": 500,
            "per_user_limit": 1,
            "valid_type": "relative",
            "valid_days": 30,
        })
        await promotion.create_coupon({
            "title": "会员方案 9 折券",
            "type": "discount",
            "threshold_amount": 0,
            "discount_rate": 0.9,
            "total_quantity": 100,
            "per_user_limit": 1,
            "valid_type": "fixed",
            "ends_at": (now + timedelta(days=60)).isoformat(),
            "scope_type": "category",
            "scope_ids": ["团队会员", "企业方案"],
        })
        await notify.fanout_message(
            category="promotion",
            kind="campaign",
            title="年终好物节开启",
            content="全场优惠券已上线：新人满 200 减 30，会员方案享 9 折，快来商城领取吧！",
            payload={"link": "/mall"},
            dedup_key="seed:campaign:welcome",
        )

    # v1.1 会员互动演示配置：签到规则与积分抽奖奖品池（幂等，后台可继续修改）
    from app.modules.mall import luckdraw
    from app.modules.mall import sign as sign_service
    from app.modules.mall.models import MallLuckdrawPrize, MallSignRule

    async with SessionLocal() as db:
        has_sign_rules = await db.scalar(select(MallSignRule.id).limit(1))
        has_luckdraw_prizes = await db.scalar(select(MallLuckdrawPrize.id).limit(1))
    if not has_sign_rules:
        for days, integral, growth, cycle in (
            (1, 5, 2, False),
            (2, 10, 3, False),
            (3, 15, 4, False),
            (4, 20, 5, False),
            (5, 25, 6, False),
            (6, 30, 8, False),
            (7, 50, 12, True),
        ):
            await sign_service.save_rule({
                "days": days,
                "reward_integral": integral,
                "reward_growth": growth,
                "is_cycle": cycle,
                "status": "on",
            })
    if not has_luckdraw_prizes:
        for payload in (
            {"name": "5 积分", "prize_type": "integral", "value": "5", "weight": 6, "stock": -1, "sort_order": 1, "status": "on"},
            {"name": "10 积分", "prize_type": "integral", "value": "10", "weight": 3, "stock": -1, "sort_order": 2, "status": "on"},
            {"name": "50 积分", "prize_type": "integral", "value": "50", "weight": 1, "stock": 20, "sort_order": 3, "status": "on"},
            {"name": "谢谢参与", "prize_type": "none", "value": "", "weight": 4, "stock": -1, "sort_order": 4, "status": "on"},
        ):
            await luckdraw.save_prize(payload)

    # v1.1 拼团/砍价演示配置：标准版虚拟商品，便于无地址场景直接联调
    from app.modules.mall import bargain as bargain_service
    from app.modules.mall import team as team_service
    from app.modules.mall.models import MallBargain, MallTeamActivity

    async with SessionLocal() as db:
        standard = await db.scalar(select(Product).where(Product.sku == "SKU-STD"))
        standard_sku = (
            await db.scalar(
                select(ProductSku)
                .where(ProductSku.product_id == standard.id, ProductSku.status == "on")
                .order_by(ProductSku.created_at)
            )
            if standard
            else None
        )
        has_team_activity = await db.scalar(select(MallTeamActivity.id).limit(1))
        has_bargain_activity = await db.scalar(select(MallBargain.id).limit(1))
    if standard and standard_sku:
        now = utcnow()
        if not has_team_activity:
            await team_service.save_activity({
                "product_id": standard.id,
                "sku_id": standard_sku.id,
                "team_price": round(float(standard_sku.price) * 0.85, 2),
                "people_num": 2,
                "time_limit_seconds": 3600,
                "starts_at": (now - timedelta(hours=1)).isoformat(),
                "ends_at": (now + timedelta(days=30)).isoformat(),
                "stock": 50,
                "per_user_limit": 0,
                "status": "on",
            })
        if not has_bargain_activity:
            price = float(standard_sku.price)
            floor = max(0.01, round(price - 39, 2))
            await bargain_service.save_bargain({
                "product_id": standard.id,
                "sku_id": standard_sku.id,
                "start_price": price,
                "floor_price": floor,
                "knife_min_amount": round(price - floor, 2),
                "knife_max_amount": round(price - floor, 2),
                "time_limit_seconds": 3600,
                "limit_count": 0,
                "starts_at": (now - timedelta(hours=1)).isoformat(),
                "ends_at": (now + timedelta(days=30)).isoformat(),
                "status": "on",
            })

    # v1.1 分销演示配置：仅在全新库无配置/等级时写入，避免覆盖后台已有策略
    from app.bootstrap.models import SystemConfig
    from app.modules.mall import distribution as distribution_service
    from app.modules.mall.models import MallDistributionGoods, MallDistributionLevel

    async with SessionLocal() as db:
        has_distribution_config = await db.get(SystemConfig, distribution_service.CONFIG_KEY)
        has_distribution_levels = await db.scalar(select(MallDistributionLevel.id).limit(1))
        existing_goods = (
            await db.scalar(
                select(MallDistributionGoods.id).where(
                    MallDistributionGoods.product_id == standard.id
                )
            )
            if standard
            else None
        )
    if has_distribution_config is None:
        await distribution_service.save_config({
            "enabled": True,
            "auto_approve": True,
            "max_depth": 3,
            "default_ratio": 0.08,
            "settle_days": 7,
            "level_up_enabled": True,
        })
    if not has_distribution_levels:
        await distribution_service.save_level({
            "name": "见习分销员",
            "level": 1,
            "ratio": "0.05",
            "condition_type": "none",
            "condition_value": "0",
            "status": "on",
        })
        await distribution_service.save_level({
            "name": "高级分销员",
            "level": 2,
            "ratio": "0.08",
            "condition_type": "invite_count",
            "condition_value": "5",
            "status": "on",
        })
    if standard and not existing_goods:
        await distribution_service.upsert_goods({
            "product_id": standard.id,
            "is_distribution": True,
            "ratio": "0.08",
            "level_ratios": {},
        })

    # v1.1 内容/直播/自提演示数据：仅在对应表为空时写入，避免覆盖后台运营内容
    from app.modules.mall import content as content_service
    from app.modules.mall import live as live_service
    from app.modules.mall import pickup as pickup_service
    from app.modules.mall import settings as mall_settings
    from app.modules.mall.models import (
        MallActivityArea,
        MallArticle,
        MallLiveRoom,
        MallPolicy,
        MallSelffetchShop,
    )

    async with SessionLocal() as db:
        has_articles = await db.scalar(select(MallArticle.id).limit(1))
        has_activity_area = await db.scalar(select(MallActivityArea.id).limit(1))
        has_live_room = await db.scalar(select(MallLiveRoom.id).limit(1))
        has_shop = await db.scalar(select(MallSelffetchShop.id).limit(1))
        existing_policy_types = set((await db.execute(select(MallPolicy.type))).scalars().all())

    content_now = utcnow()
    if not has_articles:
        for payload in (
            {
                "title": "SaleBot 标准版使用指南",
                "category": "guide",
                "summary": "了解标准版的适用场景、开通方式与常见问题。",
                "content": (
                    "SaleBot 标准版适合个人与小微团队快速搭建智能销售与售后服务。\n\n"
                    "1. 登录后进入商城选择规格并完成下单；\n"
                    "2. 在首页或消息中心发起销售咨询，也可以上传图片说明问题；\n"
                    "3. 需要人工协助时可在会话中申请转人工；\n"
                    "4. 实物商品支持快递配送，开通自提后也可选择门店自提。\n\n"
                    "本文为演示内容，运营人员可在管理后台修改或下线。"
                ),
                "status": "published",
                "sort_order": 1,
            },
            {
                "title": "售后与退换货说明",
                "category": "service",
                "summary": "订单售后入口、审核流程与退货物流填写说明。",
                "content": (
                    "订单支付后，可在订单详情对商品发起仅退款或退货退款，并上传最多 9 张凭证图片。\n\n"
                    "商家审核通过退货退款后，请在售后详情填写退货物流公司与单号；"
                    "商家确认收货后完成退款。待审核售后可以撤销，被拒绝或取消后可以再次申请。\n\n"
                    "退款金额与可退数量以服务端校验为准；本文为演示内容，可在管理后台调整。"
                ),
                "status": "published",
                "sort_order": 2,
            },
        ):
            await content_service.save_article(payload)

    if not has_activity_area and standard:
        await content_service.save_activity_area({
            "title": "SaleBot 标准版体验活动",
            "subtitle": "演示活动专区：活动商品可在管理后台调整",
            "starts_at": (content_now - timedelta(hours=1)).isoformat(),
            "ends_at": (content_now + timedelta(days=30)).isoformat(),
            "status": "on",
            "sort_order": 1,
            "product_ids": [standard.id],
        })

    if not has_live_room and standard:
        await live_service.save_room({
            "title": "SaleBot 标准版直播讲解",
            "anchor_name": "SaleBot 小助手",
            "starts_at": (content_now - timedelta(minutes=30)).isoformat(),
            "ends_at": (content_now + timedelta(days=7)).isoformat(),
            "status": "on",
            "sort_order": 1,
            "product_ids": [standard.id],
        })

    for policy_type, title, content in (
        (
            "service",
            "SaleBot 商城服务条款",
            "本条款为演示内容：下单前请确认商品规格、价格、库存与配送方式；"
            "订单金额、优惠、积分与运费以服务端结算结果为准。",
        ),
        (
            "after_sale",
            "售后政策",
            "本政策为演示内容：支持在订单详情发起仅退款或退货退款，"
            "退款金额与可退数量以服务端校验为准；审核结果与退货物流可在售后详情查看。",
        ),
        (
            "privacy",
            "商城隐私说明",
            "本说明为演示内容：商城仅处理下单、支付、履约与售后所必需的信息，"
            "完整隐私与权限说明请查看 App 首次启动的隐私说明页面。",
        ),
    ):
        if policy_type not in existing_policy_types:
            await content_service.save_policy({"type": policy_type, "title": title, "content": content, "status": "on"})

    if not has_shop:
        for payload in (
            {
                "name": "SaleBot 杭州体验店",
                "address": "浙江省杭州市西湖区文三路 100 号",
                "phone": "0571-88888888",
                "business_hours": "每日 09:00-21:00",
                "status": "on",
                "sort_order": 1,
            },
            {
                "name": "SaleBot 上海服务点",
                "address": "上海市浦东新区世纪大道 200 号",
                "phone": "021-66666666",
                "business_hours": "周一至周六 10:00-20:00",
                "status": "on",
                "sort_order": 2,
            },
        ):
            await pickup_service.save_shop(payload)
        # 仅当 seed 新建门店时开启自提开关；已有门店说明后台可能已自行配置，不覆盖。
        await mall_settings.save_group_settings("features", {"mall.features.selffetch": True})

    print("seed completed")


async def _run() -> None:
    from app.shared.db import engine


    try:
        await main()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_run())
