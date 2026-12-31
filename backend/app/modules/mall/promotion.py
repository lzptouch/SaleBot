"""商城运营能力：类目树、首页 Banner、推荐商品池、优惠券与收货地址簿。"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update

from app.bootstrap.models import (
    MallAddress,
    MallBanner,
    MallCategory,
    MallCoupon,
    MallRecommend,
    MallUserCoupon,
    Product,
)
from app.modules.mall import catalog, notify
from app.modules.mall.models import ProductSku
from app.modules.mall.money import money
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict


def _coupon_dict(coupon: MallCoupon) -> dict[str, Any]:
    data = model_dict(coupon)
    for key in ("threshold_amount", "discount_amount", "discount_rate"):
        data[key] = float(getattr(coupon, key) or 0)
    return data


def _address_dict(row: MallAddress) -> dict[str, Any]:
    return model_dict(row)


# ---------- 类目树 ----------

async def category_tree(*, admin: bool = False) -> list[dict[str, Any]]:
    """返回二级类目树，并附带各节点可见商品数（父类目含子类目汇总）。"""
    async with SessionLocal() as db:
        stmt = select(MallCategory).order_by(MallCategory.sort_order, MallCategory.created_at)
        if not admin:
            stmt = stmt.where(MallCategory.status == "on")
        rows = (await db.execute(stmt)).scalars().all()
        counts = dict(
            (
                await db.execute(
                    select(Product.category_id, func.count(Product.id))
                    .where(Product.status.in_(catalog.VISIBLE_STATUSES), Product.category_id != "")
                    .group_by(Product.category_id)
                )
            ).all()
        )
        nodes: dict[str, dict[str, Any]] = {}
        for row in rows:
            data = model_dict(row)
            data["product_count"] = int(counts.get(row.id, 0))
            data["children"] = []
            nodes[row.id] = data
        roots: list[dict[str, Any]] = []
        for row in rows:
            node = nodes[row.id]
            parent = nodes.get(row.parent_id)
            if parent is not None and parent is not node:
                parent["children"].append(node)
            else:
                roots.append(node)
        for root in roots:
            root["product_count"] += sum(child["product_count"] for child in root["children"])
        return roots


async def save_category(payload: dict[str, Any], category_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallCategory, category_id) if category_id else None
            if category_id and not row:
                raise DomainError("MALL_CATEGORY_NOT_FOUND", "类目不存在", 404)
            name = str(payload["name"]).strip() if "name" in payload else (row.name if row else "")
            if not name:
                raise DomainError("VALIDATION_ERROR", "类目名称不能为空", 422)
            parent_id = str(payload["parent_id"] or "").strip() if "parent_id" in payload else (row.parent_id if row else "")
            if parent_id and parent_id == category_id:
                raise DomainError("VALIDATION_ERROR", "类目不能以自身为父类目", 422)
            if parent_id:
                parent = await db.get(MallCategory, parent_id)
                if not parent or parent.parent_id:
                    raise DomainError("VALIDATION_ERROR", "父类目不存在或仅支持二级类目", 422)
            if row is None:
                row = MallCategory(name=name, parent_id=parent_id)
                db.add(row)
            row.name = name
            row.parent_id = parent_id
            row.icon = str(payload.get("icon") or "")
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


async def delete_category(category_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallCategory, category_id)
            if not row:
                raise DomainError("MALL_CATEGORY_NOT_FOUND", "类目不存在", 404)
            child_count = await db.scalar(select(func.count()).select_from(MallCategory).where(MallCategory.parent_id == category_id))
            if int(child_count or 0) > 0:
                raise DomainError("MALL_CATEGORY_IN_USE", "该类目下仍有子类目，请改用停用", 409)
            bound_count = await db.scalar(select(func.count()).select_from(Product).where(Product.category_id == category_id))
            if int(bound_count or 0) > 0:
                raise DomainError("MALL_CATEGORY_IN_USE", "该类目已绑定商品，请改用停用", 409)
            await db.delete(row)
            return {"id": category_id, "deleted": True}


# ---------- Banner ----------

async def list_banners(*, admin: bool = False) -> list[dict[str, Any]]:
    now = utcnow()
    async with SessionLocal() as db:
        stmt = select(MallBanner).order_by(MallBanner.sort_order, MallBanner.created_at)
        if not admin:
            stmt = stmt.where(
                MallBanner.status == "on",
                (MallBanner.starts_at.is_(None)) | (MallBanner.starts_at <= now),
                (MallBanner.ends_at.is_(None)) | (MallBanner.ends_at > now),
            )
        rows = (await db.execute(stmt.limit(50))).scalars().all()
        return [model_dict(row) for row in rows]


def _parse_dt(value: Any):
    if not value:
        return None
    if isinstance(value, str):
        from datetime import UTC, datetime

        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo else parsed
    return value


async def save_banner(payload: dict[str, Any], banner_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallBanner, banner_id) if banner_id else None
            if banner_id and not row:
                raise DomainError("MALL_BANNER_NOT_FOUND", "Banner 不存在", 404)
            title = str(payload["title"] or "").strip() if "title" in payload else (row.title if row else "")
            image_url = str(payload["image_url"] or "").strip() if "image_url" in payload else (row.image_url if row else "")
            if not title or not image_url:
                raise DomainError("VALIDATION_ERROR", "Banner 标题与图片地址不能为空", 422)
            link_type = str(payload.get("link_type") or (row.link_type if row else "product"))
            if link_type not in {"product", "category", "activity", "url"}:
                raise DomainError("VALIDATION_ERROR", "不支持的 Banner 跳转类型", 422)
            if row is None:
                row = MallBanner(title=title, image_url=image_url)
                db.add(row)
            row.title = title
            row.image_url = image_url[:512]
            row.link_type = link_type
            row.link_value = str(payload.get("link_value") or "")[:255]
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            row.starts_at = _parse_dt(payload.get("starts_at"))
            row.ends_at = _parse_dt(payload.get("ends_at"))
            await db.flush()
            return model_dict(row)


async def delete_banner(banner_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(MallBanner, banner_id)
        if not row:
            raise DomainError("MALL_BANNER_NOT_FOUND", "Banner 不存在", 404)
        await db.delete(row)
        await db.commit()
        return {"id": banner_id, "deleted": True}


# ---------- 推荐商品池 ----------

async def list_recommends(pool: str = "featured") -> dict[str, Any]:
    """读取推荐池商品；运营未配置时回退到热销榜商品。"""
    pool = pool or "featured"
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallRecommend.product_id)
                .where(MallRecommend.pool == pool, MallRecommend.status == "on")
                .order_by(MallRecommend.sort_order, MallRecommend.created_at)
                .limit(12)
            )
        ).scalars().all()
        product_ids = list(rows)
        fallback = False
        if not product_ids:
            from app.modules.mall import hot

            board = await hot.current_hot_products()
            return {"pool": pool, "items": board.get("items", []), "fallback": True}
        products = (
            await db.execute(
                select(Product).where(Product.id.in_(product_ids), Product.status.in_(catalog.VISIBLE_STATUSES))
            )
        ).scalars().all()
        by_id = {p.id: p for p in products}
        items = []
        for pid in product_ids:
            product = by_id.get(pid)
            if not product:
                continue
            data = model_dict(product)
            data["price"] = float(product.price or 0)
            data["min_price"] = float(product.min_price or 0)
            skus = (
                await db.execute(
                    select(ProductSku).where(ProductSku.product_id == pid, ProductSku.status == "on").order_by(ProductSku.sort_order)
                )
            ).scalars().all()
            data["skus"] = [
                {"id": s.id, "code": s.code, "spec_text": s.spec_text, "price": float(s.price or 0), "stock": s.stock or 0, "image_url": s.image_url or ""}
                for s in skus
            ]
            items.append(data)
        return {"pool": pool, "items": items, "fallback": fallback}


async def save_recommend(payload: dict[str, Any]) -> dict[str, Any]:
    pool = str(payload.get("pool") or "featured").strip()
    product_id = str(payload.get("product_id") or "").strip()
    if not product_id:
        raise DomainError("VALIDATION_ERROR", "缺少商品 product_id", 422)
    async with SessionLocal() as db:
        async with db.begin():
            if not await db.get(Product, product_id):
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
            row = await db.scalar(select(MallRecommend).where(MallRecommend.pool == pool, MallRecommend.product_id == product_id))
            if row is None:
                row = MallRecommend(pool=pool, product_id=product_id)
                db.add(row)
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


async def delete_recommend(recommend_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(MallRecommend, recommend_id)
        if not row:
            raise DomainError("MALL_RECOMMEND_NOT_FOUND", "推荐配置不存在", 404)
        await db.delete(row)
        await db.commit()
        return {"id": recommend_id, "deleted": True}


# ---------- 优惠券 ----------

async def list_available_coupons(account_id: str) -> list[dict[str, Any]]:
    now = utcnow()
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallCoupon)
                .where(MallCoupon.status == "on", (MallCoupon.starts_at.is_(None)) | (MallCoupon.starts_at <= now), (MallCoupon.ends_at.is_(None)) | (MallCoupon.ends_at > now))
                .order_by(MallCoupon.created_at.desc())
                .limit(50)
            )
        ).scalars().all()
        mine = dict(
            (
                await db.execute(
                    select(MallUserCoupon.coupon_id, func.count(MallUserCoupon.id))
                    .where(MallUserCoupon.account_id == account_id, MallUserCoupon.status != "expired")
                    .group_by(MallUserCoupon.coupon_id)
                )
            ).all()
        )
        result = []
        for row in rows:
            data = _coupon_dict(row)
            claimed = int(mine.get(row.id, 0))
            data["claimed_by_me"] = claimed
            data["sold_out"] = row.total_quantity > 0 and row.claimed_quantity >= row.total_quantity
            data["can_claim"] = (
                row.get_type == "claim"
                and not data["sold_out"]
                and claimed < row.per_user_limit
            )
            result.append(data)
        return result


async def list_my_coupons(account_id: str, status: str = "") -> list[dict[str, Any]]:
    now = utcnow()
    async with SessionLocal() as db:
        async with db.begin():
            await db.execute(
                update(MallUserCoupon)
                .where(MallUserCoupon.account_id == account_id, MallUserCoupon.status == "unused", MallUserCoupon.expire_at.is_not(None), MallUserCoupon.expire_at <= now)
                .values(status="expired")
            )
        stmt = select(MallUserCoupon, MallCoupon).join(MallCoupon, MallCoupon.id == MallUserCoupon.coupon_id).where(MallUserCoupon.account_id == account_id)
        if status:
            stmt = stmt.where(MallUserCoupon.status == status)
        rows = (await db.execute(stmt.order_by(MallUserCoupon.created_at.desc()).limit(100))).all()
        result = []
        for user_coupon, coupon in rows:
            data = model_dict(user_coupon)
            data["coupon"] = _coupon_dict(coupon)
            result.append(data)
        return result


async def claim_coupon(account_id: str, coupon_id: str) -> dict[str, Any]:
    now = utcnow()
    async with SessionLocal() as db:
        async with db.begin():
            # 行锁串行化同一券的并发领取：先查后改会突破每人限领
            coupon = await db.scalar(
                select(MallCoupon).where(MallCoupon.id == coupon_id).with_for_update()
            )
            if not coupon or coupon.status != "on":
                raise DomainError("MALL_COUPON_NOT_FOUND", "优惠券不存在或已停用", 404)
            if coupon.get_type != "claim":
                raise DomainError("MALL_COUPON_NOT_CLAIMABLE", "该券为定向发放，不支持用户领取", 409)
            if (coupon.starts_at and coupon.starts_at > now) or (coupon.ends_at and coupon.ends_at <= now):
                raise DomainError("MALL_COUPON_INVALID", "优惠券不在领取时间内", 409)
            claimed_rows = (
                await db.execute(
                    select(MallUserCoupon.id)
                    .where(
                        MallUserCoupon.coupon_id == coupon_id,
                        MallUserCoupon.account_id == account_id,
                        MallUserCoupon.status != "expired",
                    )
                    .with_for_update()
                )
            ).scalars().all()
            if len(claimed_rows) >= coupon.per_user_limit:
                raise DomainError("MALL_COUPON_LIMIT_REACHED", "已达到该券的每人限领数量", 409)
            result = await db.execute(
                update(MallCoupon)
                .where(
                    MallCoupon.id == coupon_id,
                    (MallCoupon.total_quantity <= 0) | (MallCoupon.claimed_quantity < MallCoupon.total_quantity),
                )
                .values(claimed_quantity=MallCoupon.claimed_quantity + 1)
            )
            if result.rowcount == 0:
                raise DomainError("MALL_COUPON_SOLD_OUT", "优惠券已领完", 409)
            expire_at = coupon.ends_at if coupon.valid_type == "fixed" else now + timedelta(days=max(1, coupon.valid_days))
            user_coupon = MallUserCoupon(
                coupon_id=coupon.id,
                account_id=account_id,
                status="unused",
                claimed_at=now,
                expire_at=expire_at,
                source="claim",
            )
            db.add(user_coupon)
            await db.flush()
            data = model_dict(user_coupon)
            data["coupon"] = _coupon_dict(coupon)
            return data


async def create_coupon(payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise DomainError("VALIDATION_ERROR", "优惠券标题不能为空", 422)
    coupon_type = str(payload.get("type") or "cash")
    if coupon_type not in {"cash", "discount"}:
        raise DomainError("VALIDATION_ERROR", "优惠券类型只能是 cash 或 discount", 422)
    rate = Decimal(str(payload.get("discount_rate", 1)))
    if coupon_type == "discount" and not (Decimal("0") < rate < Decimal("1")):
        raise DomainError("VALIDATION_ERROR", "折扣率应在 0 与 1 之间（如 0.9 表示 9 折）", 422)
    scope_type = str(payload.get("scope_type") or "all")
    if scope_type not in {"all", "product", "category", "exclude"}:
        raise DomainError("VALIDATION_ERROR", "适用范围只能是 all / product / category / exclude", 422)
    get_type = str(payload.get("get_type") or "claim")
    if get_type not in {"claim", "system", "activity"}:
        raise DomainError("VALIDATION_ERROR", "领券类型只能是 claim / system / activity", 422)
    async with SessionLocal() as db:
        async with db.begin():
            row = MallCoupon(
                title=title,
                type=coupon_type,
                threshold_amount=money(payload.get("threshold_amount", 0)),
                discount_amount=money(payload.get("discount_amount", 0)),
                discount_rate=rate,
                total_quantity=max(0, int(payload.get("total_quantity", 0))),
                per_user_limit=max(1, int(payload.get("per_user_limit", 1))),
                valid_type=str(payload.get("valid_type") or "fixed"),
                starts_at=_parse_dt(payload.get("starts_at")),
                ends_at=_parse_dt(payload.get("ends_at")),
                valid_days=max(1, int(payload.get("valid_days", 30))),
                scope_type=scope_type,
                scope_ids=payload.get("scope_ids") or [],
                get_type=get_type,
                status=str(payload.get("status") or "on"),
            )
            if row.valid_type == "fixed" and not row.ends_at:
                raise DomainError("VALIDATION_ERROR", "固定有效期优惠券必须设置结束时间 ends_at", 422)
            if row.valid_type == "fixed" and row.ends_at <= now_utc():
                raise DomainError("VALIDATION_ERROR", "优惠券结束时间必须晚于当前时间", 422)
            db.add(row)
            await db.flush()
            return _coupon_dict(row)


def now_utc():
    return utcnow()


async def update_coupon(coupon_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallCoupon, coupon_id)
            if not row:
                raise DomainError("MALL_COUPON_NOT_FOUND", "优惠券不存在", 404)
            for field in ("title", "status", "valid_type"):
                if field in payload:
                    setattr(row, field, str(payload.get(field) or ""))
            if "scope_type" in payload:
                scope_type = str(payload.get("scope_type") or "all")
                if scope_type not in {"all", "product", "category", "exclude"}:
                    raise DomainError("VALIDATION_ERROR", "适用范围只能是 all / product / category / exclude", 422)
                row.scope_type = scope_type
            if "get_type" in payload:
                get_type = str(payload.get("get_type") or "claim")
                if get_type not in {"claim", "system", "activity"}:
                    raise DomainError("VALIDATION_ERROR", "领券类型只能是 claim / system / activity", 422)
                row.get_type = get_type
            for field in ("threshold_amount", "discount_amount"):
                if field in payload:
                    setattr(row, field, money(payload.get(field)))
            if "discount_rate" in payload:
                row.discount_rate = Decimal(str(payload.get("discount_rate") or 1))
            for field in ("total_quantity", "per_user_limit", "valid_days"):
                if field in payload:
                    setattr(row, field, int(payload.get(field)))
            if "starts_at" in payload:
                row.starts_at = _parse_dt(payload.get("starts_at"))
            if "ends_at" in payload:
                row.ends_at = _parse_dt(payload.get("ends_at"))
            if "scope_ids" in payload:
                row.scope_ids = payload.get("scope_ids") or []
            await db.flush()
            return _coupon_dict(row)


async def grant_coupon(
    coupon_id: str,
    account_ids: list[str] | None = None,
    *,
    source: str = "system",
    granted_by: str = "",
    dedupe: bool = False,
    ignore_user_limit: bool = False,
) -> dict[str, Any]:
    """定向发券：为指定用户（或全量用户）发券并推送优惠消息。

    `source` 记录发券来源（system/activity/register/invite/luckdraw）；`dedupe=True`
    时同一账号同券同来源只发一次；`ignore_user_limit` 用于抽奖奖品等特殊发放。
    """
    targets = account_ids if account_ids else await notify.user_account_ids()
    async with SessionLocal() as db:
        coupon = await db.get(MallCoupon, coupon_id)
        if not coupon:
            raise DomainError("MALL_COUPON_NOT_FOUND", "优惠券不存在", 404)
        coupon_data = _coupon_dict(coupon)
        valid_type = coupon.valid_type
        valid_days = coupon.valid_days
        ends_at = coupon.ends_at
        title = coupon.title
        claimed_map = dict(
            (
                await db.execute(
                    select(MallUserCoupon.account_id, func.count(MallUserCoupon.id))
                    .where(MallUserCoupon.coupon_id == coupon_id, MallUserCoupon.status != "expired")
                    .group_by(MallUserCoupon.account_id)
                )
            ).all()
        )
        already = set()
        if dedupe:
            already = set(
                (
                    await db.execute(
                        select(MallUserCoupon.account_id).where(
                            MallUserCoupon.coupon_id == coupon_id,
                            MallUserCoupon.source == source,
                            MallUserCoupon.account_id.in_(targets[:500]),
                        )
                    )
                ).scalars().all()
            )

    now = utcnow()
    expire_at = ends_at if valid_type == "fixed" else now + timedelta(days=max(1, valid_days))
    granted_ids: list[str] = []
    async with SessionLocal() as db:
        async with db.begin():
            for account_id in targets:
                if account_id in already:
                    continue
                if not ignore_user_limit and int(claimed_map.get(account_id, 0)) >= max(1, int(coupon_data["per_user_limit"])):
                    continue
                result = await db.execute(
                    update(MallCoupon)
                    .where(MallCoupon.id == coupon_id, (MallCoupon.total_quantity <= 0) | (MallCoupon.claimed_quantity < MallCoupon.total_quantity))
                    .values(claimed_quantity=MallCoupon.claimed_quantity + 1)
                )
                if result.rowcount == 0:
                    break
                db.add(
                    MallUserCoupon(
                        coupon_id=coupon_id,
                        account_id=account_id,
                        status="unused",
                        claimed_at=now,
                        expire_at=expire_at,
                        source=source,
                        granted_by=granted_by[:64],
                    )
                )
                granted_ids.append(account_id)

    for account_id in granted_ids:
        await notify.push_user_message(
            account_id,
            category="promotion",
            kind="coupon_granted",
            title="优惠券到账提醒",
            content=f"您获得一张「{title}」，快去商城选购心仪商品吧！",
            payload={"coupon_id": coupon_id, "title": title, "expire_at": expire_at.isoformat() if expire_at else ""},
            dedup_key=f"coupon_grant:{coupon_id}:{account_id}",
        )
    return {"coupon_id": coupon_id, "granted": len(granted_ids), "account_ids": granted_ids, "source": source}


async def list_user_coupons_admin(
    *,
    coupon_id: str = "",
    account_id: str = "",
    source: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """管理端发券明细：按用户券记录查询来源、状态与使用订单。"""
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallUserCoupon, MallCoupon).join(MallCoupon, MallCoupon.id == MallUserCoupon.coupon_id)
        if coupon_id:
            stmt = stmt.where(MallUserCoupon.coupon_id == coupon_id)
        if account_id:
            stmt = stmt.where(MallUserCoupon.account_id == account_id)
        if source:
            stmt = stmt.where(MallUserCoupon.source == source)
        if status:
            stmt = stmt.where(MallUserCoupon.status == status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallUserCoupon.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        items = []
        for user_coupon, coupon in rows:
            data = model_dict(user_coupon)
            data["coupon"] = _coupon_dict(coupon)
            items.append(data)
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def list_coupons_admin() -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallCoupon).order_by(MallCoupon.created_at.desc()).limit(200)
            )
        ).scalars().all()
        return [_coupon_dict(row) for row in rows]


async def expire_coupons() -> dict[str, Any]:
    """过期券任务：把未使用且已过期的用户券置为 expired（幂等）。"""
    now = utcnow()
    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(
                update(MallUserCoupon)
                .where(
                    MallUserCoupon.status == "unused",
                    MallUserCoupon.expire_at.is_not(None),
                    MallUserCoupon.expire_at <= now,
                )
                .values(status="expired")
            )
            return {"expired": int(result.rowcount or 0)}


# ---------- 收货地址簿 ----------

async def list_addresses(account_id: str) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallAddress).where(MallAddress.account_id == account_id).order_by(MallAddress.is_default.desc(), MallAddress.updated_at.desc())
            )
        ).scalars().all()
        return [_address_dict(row) for row in rows]


async def save_address(account_id: str, payload: dict[str, Any], address_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            total = await db.scalar(select(func.count()).select_from(MallAddress).where(MallAddress.account_id == account_id))
            row = await db.get(MallAddress, address_id) if address_id else None
            if address_id and (not row or row.account_id != account_id):
                raise DomainError("MALL_ADDRESS_NOT_FOUND", "收货地址不存在", 404)
            name = str(payload["receiver_name"] or "").strip() if "receiver_name" in payload else (row.receiver_name if row else "")
            phone = str(payload["receiver_phone"] or "").strip() if "receiver_phone" in payload else (row.receiver_phone if row else "")
            if "detail" in payload or "receiver_address" in payload:
                detail = str(payload.get("detail") or payload.get("receiver_address") or "").strip()
            else:
                detail = row.detail if row else ""
            if not (name and phone and detail):
                raise DomainError("VALIDATION_ERROR", "收货人、手机号与详细地址不能为空", 422)
            if row is None:
                if int(total or 0) >= 20:
                    raise DomainError("MALL_ADDRESS_LIMIT", "收货地址最多保存 20 条", 409)
                row = MallAddress(account_id=account_id)
                db.add(row)
            is_default = bool(payload.get("is_default", row.is_default))
            if is_default:
                await db.execute(update(MallAddress).where(MallAddress.account_id == account_id).values(is_default=False))
            row.receiver_name = name[:64]
            row.receiver_phone = phone[:32]
            row.region = str(payload.get("region") or "")[:128]
            row.detail = detail[:255]
            row.is_default = is_default
            await db.flush()
            return _address_dict(row)


async def delete_address(account_id: str, address_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallAddress, address_id)
            if not row or row.account_id != account_id:
                raise DomainError("MALL_ADDRESS_NOT_FOUND", "收货地址不存在", 404)
            await db.delete(row)
            return {"id": address_id, "deleted": True}


__all__ = [
    "category_tree",
    "claim_coupon",
    "create_coupon",
    "delete_address",
    "delete_banner",
    "delete_category",
    "delete_recommend",
    "expire_coupons",
    "grant_coupon",
    "list_addresses",
    "list_available_coupons",
    "list_banners",
    "list_my_coupons",
    "list_recommends",
    "list_coupons_admin",
    "list_user_coupons_admin",
    "save_address",
    "save_banner",
    "save_category",
    "save_recommend",
    "update_coupon",
]
