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
    print("seed completed")


async def _run() -> None:
    from app.shared.db import engine


    try:
        await main()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_run())
