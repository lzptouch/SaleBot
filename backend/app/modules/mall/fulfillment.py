"""阶段 5 履约：运费模板、快递公司/发货单、订单日志/备注/改快递/软删/自动完成。

约定：
- 订单 `status` 仍是唯一主状态机，`shipping_status` 等同事务投影；
- 运费只作用于实物且非自提订单；商品未绑定模板按包邮（兼容历史商品）；
- 运费模板/规则变更只影响新订单，订单支付金额与运费快照落在 `order` 上。
"""

from __future__ import annotations

import csv
import io
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import Order, Product
from app.modules.mall import logistics, states
from app.modules.mall.models import (
    MallDelivery,
    MallExpressCompany,
    MallFreightRule,
    MallFreightTemplate,
    MallOrderLog,
)
from app.modules.mall.money import ZERO, money
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

FREIGHT_TYPES = {"free", "fixed", "region"}


# ---------------------------------------------------------------------------
# 订单日志
# ---------------------------------------------------------------------------


def add_order_log(db, order_id: str, action: str, content: str, *, actor_id: str = "", actor_role: str = "system", detail: dict[str, Any] | None = None) -> MallOrderLog:
    """同事务写订单日志；调用方负责 flush/commit。"""
    row = MallOrderLog(
        id=gen_id("molog"),
        order_id=order_id,
        action=action[:32],
        content=content[:255],
        actor_id=actor_id[:64],
        actor_role=actor_role[:16],
        detail=detail,
    )
    db.add(row)
    return row


async def list_order_logs(order_id: str, *, user_view: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallOrderLog).where(MallOrderLog.order_id == order_id).order_by(MallOrderLog.created_at, MallOrderLog.id)
            )
        ).scalars().all()
        items = []
        for row in rows:
            if user_view and row.action in {"admin_note", "deleted", "restored"}:
                continue
            data = model_dict(row)
            data.pop("actor_id", None)
            if user_view:
                data.pop("detail", None)
            items.append(data)
        return items


async def add_admin_note(order_id: str, note: str, actor_id: str, actor_role: str = "admin") -> dict[str, Any]:
    note = (note or "").strip()
    if not note:
        raise DomainError("VALIDATION_ERROR", "备注不能为空", 422)
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order or order.deleted_at is not None:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            before = order.admin_remark or ""
            order.admin_remark = note[:255]
            add_order_log(db, order.id, "admin_note", "管理员更新备注", actor_id=actor_id, actor_role=actor_role, detail={"before": before, "after": order.admin_remark})
            await db.flush()
            return {"order_id": order.id, "admin_remark": order.admin_remark}


# ---------------------------------------------------------------------------
# 运费模板
# ---------------------------------------------------------------------------


def _template_data(row: MallFreightTemplate, rules: list[MallFreightRule]) -> dict[str, Any]:
    data = model_dict(row)
    data["default_fee"] = float(row.default_fee or 0)
    data["free_threshold"] = float(row.free_threshold or 0)
    data["rules"] = [
        {**model_dict(rule), "fee": float(rule.fee or 0)} for rule in rules
    ]
    return data


async def list_freight_templates() -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        templates = (await db.execute(select(MallFreightTemplate).order_by(MallFreightTemplate.sort_order, MallFreightTemplate.created_at))).scalars().all()
        rule_rows = (await db.execute(select(MallFreightRule))).scalars().all()
        by_template: dict[str, list[MallFreightRule]] = {}
        for rule in rule_rows:
            by_template.setdefault(rule.template_id, []).append(rule)
        return [_template_data(t, sorted(by_template.get(t.id, []), key=lambda r: r.region_code)) for t in templates]


async def save_freight_template(payload: dict[str, Any], template_id: str = "") -> dict[str, Any]:
    """新建/更新运费模板；更新时未传字段保留原值，rules 仅在显式传入时整体替换。"""
    rules_payload = payload.get("rules")
    rules: list[tuple[str, Decimal]] | None = None
    if rules_payload is not None:
        if not isinstance(rules_payload, list):
            raise DomainError("VALIDATION_ERROR", "rules 必须是数组", 422)
        rules = []
        seen: set[str] = set()
        for item in rules_payload[:100]:
            if not isinstance(item, dict):
                raise DomainError("VALIDATION_ERROR", "地区规则格式不正确", 422)
            region_code = str(item.get("region_code") or "").strip()[:64]
            if not region_code:
                raise DomainError("VALIDATION_ERROR", "地区规则必须填写地区编码/名称", 422)
            if region_code in seen:
                raise DomainError("MALL_FREIGHT_REGION_DUPLICATED", f"地区规则重复: {region_code}", 409)
            seen.add(region_code)
            fee = money(item.get("fee", 0))
            if fee < 0:
                raise DomainError("VALIDATION_ERROR", "地区运费不能为负数", 422)
            rules.append((region_code, fee))
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFreightTemplate, template_id) if template_id else None
            if template_id and row is None:
                raise DomainError("MALL_FREIGHT_TEMPLATE_NOT_FOUND", "运费模板不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            template_type = str(payload.get("type") or (row.type if row else "fixed"))
            if template_type not in FREIGHT_TYPES:
                raise DomainError("VALIDATION_ERROR", "运费模板类型只能是 free / fixed / region", 422)
            if not name:
                raise DomainError("VALIDATION_ERROR", "请填写运费模板名称", 422)
            try:
                default_fee = money(payload.get("default_fee", row.default_fee if row else 0))
                free_threshold = money(payload.get("free_threshold", row.free_threshold if row else 0))
            except Exception:  # noqa: BLE001
                raise DomainError("VALIDATION_ERROR", "运费金额格式不正确", 422) from None
            if default_fee < 0 or free_threshold < 0:
                raise DomainError("VALIDATION_ERROR", "运费与免运费门槛不能为负数", 422)
            if row is None:
                row = MallFreightTemplate(name=name)
                db.add(row)
            row.name = name[:128]
            row.type = template_type
            row.default_fee = default_fee
            row.free_threshold = free_threshold
            row.status = str(payload.get("status") or row.status or "on")
            if "sort_order" in payload:
                row.sort_order = int(payload.get("sort_order") or 0)
            await db.flush()
            if rules is not None:
                await db.execute(delete(MallFreightRule).where(MallFreightRule.template_id == row.id))
                for region_code, fee in rules:
                    db.add(MallFreightRule(template_id=row.id, region_code=region_code, fee=fee, status="on"))
                await db.flush()
            rule_rows = (await db.execute(select(MallFreightRule).where(MallFreightRule.template_id == row.id))).scalars().all()
            return _template_data(row, list(rule_rows))


async def delete_freight_template(template_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFreightTemplate, template_id)
            if row is None:
                raise DomainError("MALL_FREIGHT_TEMPLATE_NOT_FOUND", "运费模板不存在", 404)
            used = await db.scalar(select(func.count()).select_from(Product).where(Product.freight_template_id == template_id))
            if int(used or 0) > 0:
                raise DomainError("MALL_FREIGHT_TEMPLATE_IN_USE", "运费模板仍被商品引用，请先解除绑定", 409)
            await db.execute(delete(MallFreightRule).where(MallFreightRule.template_id == template_id))
            await db.delete(row)
            return {"id": template_id, "deleted": True}


def _region_matches(region_code: str, address: str) -> bool:
    code = (region_code or "").strip()
    text = (address or "").strip()
    if not code or not text:
        return False
    return code in text or text in code


async def calc_shipping_fee(db, resolved: list[dict[str, Any]], *, receiver_address: str = "", delivery_type: str = "express") -> dict[str, Any]:
    """计算整单运费：按模板分组取各模板费用最大值，避免多商品重复叠加。

    自提或虚拟商品运费为 0；商品未绑定模板/模板停用按包邮处理（兼容历史）。
    """
    if delivery_type == "selffetch":
        return {"fee": ZERO, "details": [], "free": True}
    template_ids = {
        entry["product"].freight_template_id
        for entry in resolved
        if entry["product"].delivery_type == states.DELIVERY_PHYSICAL and entry["product"].freight_template_id
    }
    if not template_ids:
        return {"fee": ZERO, "details": [], "free": True}
    templates = {
        row.id: row
        for row in (await db.execute(select(MallFreightTemplate).where(MallFreightTemplate.id.in_(template_ids)))).scalars().all()
    }
    rule_rows = (await db.execute(select(MallFreightRule).where(MallFreightRule.template_id.in_(template_ids)))).scalars().all()
    rules_by_template: dict[str, list[MallFreightRule]] = {}
    for rule in rule_rows:
        if rule.status == "on":
            rules_by_template.setdefault(rule.template_id, []).append(rule)
    subtotal_by_template: dict[str, Decimal] = {}
    for entry in resolved:
        product = entry["product"]
        if product.delivery_type != states.DELIVERY_PHYSICAL:
            continue
        template_id = product.freight_template_id
        if template_id and template_id in templates:
            subtotal_by_template[template_id] = subtotal_by_template.get(template_id, ZERO) + entry["subtotal"]
    details: list[dict[str, Any]] = []
    total = ZERO
    for template_id, subtotal in subtotal_by_template.items():
        template = templates[template_id]
        if template.status != "on":
            fee = ZERO
            reason = "模板停用，按包邮"
        elif template.free_threshold and subtotal >= money(template.free_threshold):
            fee = ZERO
            reason = "达到免运费门槛"
        elif template.type == "free":
            fee = ZERO
            reason = "包邮模板"
        elif template.type == "region":
            matched = [r for r in rules_by_template.get(template_id, []) if _region_matches(r.region_code, receiver_address)]
            fee = money(min((money(r.fee) for r in matched), default=money(template.default_fee)))
            reason = "地区规则" if matched else ("地址缺失用默认运费" if not receiver_address else "默认运费")
        else:
            fee = money(template.default_fee)
            reason = "统一运费"
        total = max(total, fee)
        details.append({"template_id": template_id, "template_name": template.name, "subtotal": float(subtotal), "fee": float(fee), "reason": reason})
    return {"fee": money(total), "details": details, "free": total == ZERO}


async def apply_freight_for_product(product_id: str, freight_template_id: str) -> dict[str, Any]:
    """商品绑定运费模板（后台商品编辑也会调用）。模板不存在时报错。"""
    async with SessionLocal() as db:
        async with db.begin():
            product = await db.get(Product, product_id)
            if product is None:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
            if freight_template_id and await db.get(MallFreightTemplate, freight_template_id) is None:
                raise DomainError("MALL_FREIGHT_TEMPLATE_NOT_FOUND", "运费模板不存在", 404)
            product.freight_template_id = freight_template_id[:64]
            await db.flush()
            return {"product_id": product.id, "freight_template_id": product.freight_template_id}


# ---------------------------------------------------------------------------
# 快递公司与发货单
# ---------------------------------------------------------------------------


async def list_express_companies(*, admin: bool = True) -> list[dict[str, Any]]:
    stmt = select(MallExpressCompany).order_by(MallExpressCompany.sort_order, MallExpressCompany.code)
    async with SessionLocal() as db:
        rows = (await db.execute(stmt)).scalars().all()
    if not rows:
        # 首次访问惰性补齐内置快递公司，便于新库直接选择；唯一键兜底并发。
        # 注意：必须用独立事务写入，避免已开始查询的 Session 再 begin() 触发 InvalidRequestError。
        try:
            async with SessionLocal() as seed_db:
                async with seed_db.begin():
                    for index, (code, name) in enumerate(logistics.COMPANIES.items()):
                        seed_db.add(MallExpressCompany(code=code, name=name, sort_order=index, status="on"))
        except IntegrityError:
            pass
        async with SessionLocal() as db:
            rows = (await db.execute(stmt)).scalars().all()
    items = [model_dict(row) for row in rows if admin or row.status == "on"]
    return items


async def save_express_company(payload: dict[str, Any], company_id: str = "") -> dict[str, Any]:
    code = str(payload.get("code") or "").strip().upper()[:32]
    name = str(payload.get("name") or "").strip()[:64]
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallExpressCompany, company_id) if company_id else None
            if company_id and row is None:
                raise DomainError("MALL_EXPRESS_COMPANY_NOT_FOUND", "快递公司不存在", 404)
            if row is None:
                if not code or not name:
                    raise DomainError("VALIDATION_ERROR", "请填写快递公司编码与名称", 422)
                duplicate = await db.scalar(select(MallExpressCompany.id).where(MallExpressCompany.code == code))
                if duplicate:
                    raise DomainError("MALL_EXPRESS_COMPANY_DUPLICATED", "快递公司编码已存在", 409)
                row = MallExpressCompany(code=code, name=name)
                db.add(row)
            else:
                if code and code != row.code:
                    duplicate = await db.scalar(select(MallExpressCompany.id).where(MallExpressCompany.code == code, MallExpressCompany.id != row.id))
                    if duplicate:
                        raise DomainError("MALL_EXPRESS_COMPANY_DUPLICATED", "快递公司编码已存在", 409)
                    row.code = code
                if name:
                    row.name = name
            if "logo_url" in payload:
                row.logo_url = str(payload.get("logo_url") or "")[:512]
            if "tracking_url" in payload:
                row.tracking_url = str(payload.get("tracking_url") or "")[:512]
            if "status" in payload:
                row.status = str(payload.get("status") or "on")
            if "sort_order" in payload:
                row.sort_order = int(payload.get("sort_order") or 0)
            await db.flush()
            return model_dict(row)


async def delete_express_company(company_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallExpressCompany, company_id)
            if row is None:
                raise DomainError("MALL_EXPRESS_COMPANY_NOT_FOUND", "快递公司不存在", 404)
            used = await db.scalar(select(func.count()).select_from(MallDelivery).where(MallDelivery.company_code == row.code))
            if int(used or 0) > 0:
                raise DomainError("MALL_EXPRESS_COMPANY_IN_USE", "快递公司已被发货单引用，请改为停用", 409)
            await db.delete(row)
            return {"id": company_id, "deleted": True}


async def _resolve_company(db, code: str, name: str = "") -> tuple[str, str]:
    code = (code or "").strip().upper()
    if not code:
        return "", ""
    row = await db.scalar(select(MallExpressCompany).where(MallExpressCompany.code == code))
    if row is not None:
        if row.status != "on":
            raise DomainError("MALL_EXPRESS_COMPANY_DISABLED", f"快递公司 {row.name} 已停用", 409)
        return row.code, row.name
    if code in logistics.COMPANIES:
        return code, logistics.COMPANIES[code]
    raise DomainError("MALL_EXPRESS_COMPANY_NOT_FOUND", "快递公司编码不存在", 422)


async def ship_order(
    order_id: str,
    logistics_no: str = "",
    *,
    company_code: str = "",
    tracking_no: str = "",
    actor_id: str = "",
    actor_role: str = "admin",
) -> dict[str, Any]:
    """发货：校验状态、写发货单、同步旧 logistics_no、写订单日志并推送通知。

    幂等：同一快递公司+单号重复提交返回已有发货单；不同单号需走改快递接口。
    """
    from app.modules.mall import notify

    tracking = (tracking_no or logistics_no or "").strip()[:64]
    if not tracking:
        raise DomainError("VALIDATION_ERROR", "请填写物流单号", 422)
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order or order.deleted_at is not None:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            if order.delivery_type == "selffetch":
                raise DomainError("MALL_ORDER_SELFFETCH", "自提订单无需发货，请走核销流程", 409)
            resolved_code, resolved_name = await _resolve_company(db, company_code or logistics.detect_company(tracking))
            existing_delivery = await db.scalar(
                select(MallDelivery).where(MallDelivery.order_id == order.id).order_by(MallDelivery.created_at.desc()).limit(1)
            )
            if order.status == states.ORDER_SHIPPED:
                if existing_delivery and existing_delivery.tracking_no == tracking and existing_delivery.company_code == resolved_code:
                    return {"order": model_dict(order), "delivery": model_dict(existing_delivery), "idempotent": True}
                raise DomainError("MALL_ORDER_ALREADY_SHIPPED", "订单已发货，如需修改请使用改快递接口", 409)
            states.assert_transition(order.status, states.ORDER_SHIPPED)
            now = utcnow()
            order.status = states.ORDER_SHIPPED
            order.shipped_at = now
            order.logistics_no = tracking
            order.shipping_status = "shipped"
            delivery = existing_delivery if existing_delivery and existing_delivery.status != "cancelled" else MallDelivery(order_id=order.id)
            if delivery.id is None:
                db.add(delivery)
            delivery.company_code = resolved_code
            delivery.company_name = resolved_name
            delivery.tracking_no = tracking
            delivery.status = "shipped"
            delivery.shipped_at = now
            delivery.operator_id = actor_id[:64]
            add_order_log(db, order.id, "shipped", f"订单发货：{resolved_name or resolved_code} {tracking}", actor_id=actor_id, actor_role=actor_role, detail={"company_code": resolved_code, "tracking_no": tracking})
            await db.flush()
            order_data = model_dict(order)
            delivery_data = model_dict(delivery)
    await notify.notify_order_event(order_data, "order_shipped")
    # 阶段 6 多渠道通知：失败仅记录日志，不回滚发货
    try:
        from app.modules.mall import messaging

        await messaging.send_scene_message(
            "order_shipped", order_data["account_id"], {"order_no": order_data.get("order_no", ""), "tracking_no": tracking, "company": resolved_name or resolved_code},
            idempotency_key=f"order_shipped:{order_data['id']}", channels=["sms", "wechat"],
        )
    except Exception:  # noqa: BLE001
        pass
    return {"order": order_data, "delivery": delivery_data, "idempotent": False}


async def change_delivery(order_id: str, payload: dict[str, Any], actor_id: str = "", actor_role: str = "admin") -> dict[str, Any]:
    """修改快递：仅已发货订单，更新当前发货单与旧 logistics_no，并记录前后值。"""
    tracking = str(payload.get("tracking_no") or payload.get("logistics_no") or "").strip()[:64]
    if not tracking:
        raise DomainError("VALIDATION_ERROR", "请填写新的物流单号", 422)
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order or order.deleted_at is not None:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            if order.status != states.ORDER_SHIPPED:
                raise DomainError("MALL_ORDER_INVALID_TRANSITION", "仅已发货订单可修改快递", 409)
            code, name = await _resolve_company(db, str(payload.get("company_code") or "") or logistics.detect_company(tracking))
            delivery = await db.scalar(select(MallDelivery).where(MallDelivery.order_id == order.id).order_by(MallDelivery.created_at.desc()).limit(1))
            before = {"company_code": delivery.company_code if delivery else "", "tracking_no": delivery.tracking_no if delivery else order.logistics_no}
            if delivery:
                delivery.company_code = code
                delivery.company_name = name
                delivery.tracking_no = tracking
                delivery.operator_id = actor_id[:64]
            else:
                delivery = MallDelivery(order_id=order.id, company_code=code, company_name=name, tracking_no=tracking, status="shipped", shipped_at=order.shipped_at or utcnow(), operator_id=actor_id[:64])
                db.add(delivery)
            order.logistics_no = tracking
            add_order_log(db, order.id, "delivery_changed", f"修改快递：{name or code} {tracking}", actor_id=actor_id, actor_role=actor_role, detail={"before": before, "after": {"company_code": code, "tracking_no": tracking}})
            await db.flush()
            return {"order": model_dict(order), "delivery": model_dict(delivery)}


async def list_deliveries(*, order_id: str = "", company_code: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallDelivery)
        if order_id:
            stmt = stmt.where(MallDelivery.order_id == order_id)
        if company_code:
            stmt = stmt.where(MallDelivery.company_code == company_code)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await db.execute(stmt.order_by(MallDelivery.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
        return {"items": [model_dict(r) for r in rows], "total": int(total or 0), "page": page, "page_size": page_size}


# ---------------------------------------------------------------------------
# 订单软删/恢复与自动完成
# ---------------------------------------------------------------------------


async def soft_delete_order(order_id: str, actor_id: str = "", actor_role: str = "admin") -> dict[str, Any]:
    from app.modules.mall.models import MallRefundRequest

    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            if order.deleted_at is not None:
                return {"id": order.id, "deleted": True, "idempotent": True}
            if order.status in {states.ORDER_PAID, states.ORDER_SHIPPED, states.ORDER_COMPLETED}:
                raise DomainError("MALL_ORDER_DELETE_NOT_ALLOWED", "已支付/履约中/已完成订单不可删除", 409)
            active = await db.scalar(
                select(func.count()).select_from(MallRefundRequest).where(MallRefundRequest.order_id == order.id, MallRefundRequest.status.in_(["applied", "approved", "received"]))
            )
            if int(active or 0) > 0:
                raise DomainError("MALL_ORDER_DELETE_NOT_ALLOWED", "订单存在进行中的售后，不可删除", 409)
            order.deleted_at = utcnow()
            add_order_log(db, order.id, "deleted", "管理员删除订单（软删）", actor_id=actor_id, actor_role=actor_role)
            await db.flush()
            return {"id": order.id, "deleted": True}


async def restore_order(order_id: str, actor_id: str = "", actor_role: str = "admin") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            if order.deleted_at is not None:
                order.deleted_at = None
                add_order_log(db, order.id, "restored", "管理员恢复订单", actor_id=actor_id, actor_role=actor_role)
                await db.flush()
            return {"id": order.id, "deleted": False}


async def auto_complete_orders() -> dict[str, Any]:
    """已发货超过配置天数自动完成（默认关闭，幂等按状态条件更新）。"""
    from app.modules.mall import notify
    from app.modules.mall import settings as mall_settings

    if not await mall_settings.get_setting("mall.trading.auto_complete_enabled", False):
        return {"auto_completed": 0, "enabled": False}
    days = int(await mall_settings.get_setting("mall.trading.auto_complete_days", 7) or 7)
    cutoff = utcnow() - timedelta(days=max(1, days))
    completed: list[dict[str, Any]] = []
    async with SessionLocal() as db:
        async with db.begin():
            rows = (
                await db.execute(
                    select(Order).where(
                        Order.status == states.ORDER_SHIPPED,
                        Order.delivery_type != "selffetch",
                        Order.deleted_at.is_(None),
                        Order.shipped_at.is_not(None),
                        Order.shipped_at < cutoff,
                    )
                )
            ).scalars().all()
            for order in rows:
                result = await db.execute(
                    update(Order)
                    .where(Order.id == order.id, Order.status == states.ORDER_SHIPPED)
                    .values(status=states.ORDER_COMPLETED, completed_at=utcnow(), shipping_status="delivered")
                )
                if result.rowcount == 0:
                    continue
                add_order_log(db, order.id, "auto_completed", f"发货超过 {days} 天自动确认收货", actor_role="system")
                await db.flush()
                await db.refresh(order)
                completed.append(model_dict(order))
    for order_data in completed:
        await notify.notify_order_event(order_data, "order_completed")
    return {"auto_completed": len(completed), "enabled": True, "days": days}


async def get_order_fulfillment_extras(order_id: str, *, user_view: bool = False) -> dict[str, Any]:
    """订单详情附加：日志、发货单、售后、支付/退款流水（管理端全量，用户端脱敏）。"""
    from app.bootstrap.models import Payment
    from app.modules.mall.models import MallRefundOrder, MallRefundRequest

    async with SessionLocal() as db:
        logs = (
            await db.execute(select(MallOrderLog).where(MallOrderLog.order_id == order_id).order_by(MallOrderLog.created_at, MallOrderLog.id))
        ).scalars().all()
        deliveries = (
            await db.execute(select(MallDelivery).where(MallDelivery.order_id == order_id).order_by(MallDelivery.created_at))
        ).scalars().all()
        refunds = (
            await db.execute(select(MallRefundRequest).where(MallRefundRequest.order_id == order_id).order_by(MallRefundRequest.created_at.desc()))
        ).scalars().all()
        refund_orders = (await db.execute(select(MallRefundOrder).where(MallRefundOrder.order_id == order_id))).scalars().all()
        payments = (await db.execute(select(Payment).where(Payment.order_id == order_id))).scalars().all()
    logs_data = []
    for row in logs:
        if user_view and row.action in {"admin_note", "deleted", "restored"}:
            continue
        item = model_dict(row)
        if user_view:
            item.pop("actor_id", None)
            item.pop("detail", None)
        logs_data.append(item)
    deliveries_data = [model_dict(d) for d in deliveries]
    for d in deliveries_data:
        d.pop("operator_id", None)
    result: dict[str, Any] = {
        "logs": logs_data,
        "deliveries": deliveries_data,
        "refund_requests": [model_dict(r) for r in refunds],
    }
    if not user_view:
        result["payments"] = [model_dict(p) for p in payments]
        result["refund_orders"] = [model_dict(r) for r in refund_orders]
    return result


def orders_to_csv(orders: list[dict[str, Any]]) -> str:
    """导出订单 CSV；不含任何支付凭证/完整地址之外的敏感信息。"""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["订单号", "用户ID", "状态", "订单类型", "来源", "配送方式", "商品总额", "运费", "优惠", "实付", "已退", "支付方式", "物流公司", "物流单号", "下单时间", "支付时间", "发货时间", "完成时间"])
    for o in orders:
        writer.writerow([
            o.get("order_no", ""), o.get("account_id", ""), o.get("status", ""), o.get("order_type", ""),
            o.get("order_source", ""), o.get("delivery_type", ""), o.get("total_amount", 0), o.get("shipping_fee", 0),
            o.get("discount_amount", 0), o.get("pay_amount", 0), o.get("refunded_amount", 0), o.get("pay_method", ""),
            o.get("_company_name", ""), o.get("logistics_no", ""), o.get("created_at", ""), o.get("paid_at", ""),
            o.get("shipped_at", ""), o.get("completed_at", ""),
        ])
    return "\ufeff" + buffer.getvalue()


__all__ = [
    "add_admin_note", "add_order_log", "apply_freight_for_product", "auto_complete_orders",
    "calc_shipping_fee", "change_delivery", "delete_express_company", "delete_freight_template",
    "get_order_fulfillment_extras", "list_deliveries", "list_express_companies", "list_freight_templates",
    "list_order_logs", "orders_to_csv", "restore_order", "save_express_company", "save_freight_template",
    "ship_order", "soft_delete_order",
]
