"""阶段 5 电子面单与云打印：发件人/模板、打印机配置（加密）、打印幂等与日志。

外部打印/面单服务未配置或非 mock 时返回明确不可用错误并记录失败日志，不返回伪成功。
配置 provider=mock 是显式的演示/沙箱选择（日志 detail 标记 mock）。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Order
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import (
    MallDelivery,
    MallFaceSheetSender,
    MallFaceSheetTemplate,
    MallPrinter,
    MallPrintLog,
)
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

_SECRET_HINTS = ("secret", "password", "token", "key", "aes")


def _mask_config(config: Any) -> Any:
    if isinstance(config, dict):
        return {k: ("******" if any(h in str(k).lower() for h in _SECRET_HINTS) and v not in (None, "") else _mask_config(v)) for k, v in config.items()}
    if isinstance(config, list):
        return [_mask_config(v) for v in config]
    return config


def _printer_data(row: MallPrinter) -> dict[str, Any]:
    raw = row.config_encrypted or "{}"
    try:
        from app.platform.identity.auth import decrypt_text

        raw = decrypt_text(raw) if raw and raw != "{}" else "{}"
    except Exception:  # noqa: BLE001 - 兼容历史明文配置
        pass
    try:
        config = json.loads(raw)
    except (TypeError, ValueError):
        config = {}
    return {
        **model_dict(row), "config": _mask_config(config), "config_encrypted": "", "has_config": bool(row.config_encrypted),
    }


# ---------------------------------------------------------------------------
# 发件人
# ---------------------------------------------------------------------------


async def list_senders() -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (await db.execute(select(MallFaceSheetSender).order_by(MallFaceSheetSender.created_at))).scalars().all()
        return [model_dict(r) for r in rows]


async def save_sender(payload: dict[str, Any], sender_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFaceSheetSender, sender_id) if sender_id else None
            if sender_id and row is None:
                raise DomainError("MALL_FACE_SHEET_SENDER_NOT_FOUND", "面单发件人不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "请填写发件人名称", 422)
            if row is None:
                row = MallFaceSheetSender(name=name)
                db.add(row)
            row.name = name[:64]
            for field, limit in (("mobile", 32), ("address", 255), ("company_code", 32)):
                if field in payload:
                    value = str(payload.get(field) or "")
                    setattr(row, field, value.upper()[:limit] if field == "company_code" else value[:limit])
            if "is_default" in payload:
                if bool(payload.get("is_default")):
                    await db.execute(MallFaceSheetSender.__table__.update().values(is_default=False))
                row.is_default = bool(payload.get("is_default"))
            if "status" in payload:
                row.status = str(payload.get("status") or "on")
            await db.flush()
            return model_dict(row)


async def delete_sender(sender_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFaceSheetSender, sender_id)
            if not row:
                raise DomainError("MALL_FACE_SHEET_SENDER_NOT_FOUND", "面单发件人不存在", 404)
            await db.delete(row)
            return {"id": sender_id, "deleted": True}


# ---------------------------------------------------------------------------
# 面单模板
# ---------------------------------------------------------------------------


async def list_templates() -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (await db.execute(select(MallFaceSheetTemplate).order_by(MallFaceSheetTemplate.created_at))).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            data["config"] = _mask_config(row.config or {})
            items.append(data)
        return items


async def save_template(payload: dict[str, Any], template_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFaceSheetTemplate, template_id) if template_id else None
            if template_id and row is None:
                raise DomainError("MALL_FACE_SHEET_TEMPLATE_NOT_FOUND", "面单模板不存在", 404)
            company_code = str(payload.get("company_code") or (row.company_code if row else "")).upper()[:32]
            if not company_code:
                raise DomainError("VALIDATION_ERROR", "请填写快递公司编码", 422)
            if row is None:
                duplicate = await db.scalar(select(MallFaceSheetTemplate.id).where(MallFaceSheetTemplate.company_code == company_code))
                if duplicate:
                    raise DomainError("MALL_FACE_SHEET_TEMPLATE_DUPLICATED", "该快递公司已有面单模板", 409)
                row = MallFaceSheetTemplate(company_code=company_code, template_id=str(payload.get("template_id") or "")[:128], provider=str(payload.get("provider") or "mock")[:32], config=payload.get("config") if isinstance(payload.get("config"), dict) else {})
                db.add(row)
            else:
                row.company_code = company_code
                if "template_id" in payload:
                    row.template_id = str(payload.get("template_id") or "")[:128]
                if "provider" in payload:
                    row.provider = str(payload.get("provider") or "mock")[:32]
                if "config" in payload:
                    config = payload.get("config")
                    row.config = config if isinstance(config, dict) else {}
            if "status" in payload:
                row.status = str(payload.get("status") or "on")
            await db.flush()
            data = model_dict(row)
            data["config"] = _mask_config(row.config or {})
            return data


async def delete_template(template_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFaceSheetTemplate, template_id)
            if not row:
                raise DomainError("MALL_FACE_SHEET_TEMPLATE_NOT_FOUND", "面单模板不存在", 404)
            await db.delete(row)
            return {"id": template_id, "deleted": True}


# ---------------------------------------------------------------------------
# 打印机
# ---------------------------------------------------------------------------


async def list_printers() -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (await db.execute(select(MallPrinter).order_by(MallPrinter.sort_order, MallPrinter.created_at))).scalars().all()
        return [_printer_data(row) for row in rows]


async def save_printer(payload: dict[str, Any], printer_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallPrinter, printer_id) if printer_id else None
            if printer_id and row is None:
                raise DomainError("MALL_PRINTER_NOT_FOUND", "打印机不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "请填写打印机名称", 422)
            if row is None:
                row = MallPrinter(name=name, config_encrypted="")
                db.add(row)
            row.name = name[:128]
            if "sn" in payload:
                row.sn = str(payload.get("sn") or "")[:128]
            if "provider" in payload:
                provider = str(payload.get("provider") or "mock")[:32]
                if provider not in {"mock", "feie", "yuntong"}:
                    raise DomainError("VALIDATION_ERROR", "不支持的打印机服务商", 422)
                row.provider = provider
            if "config" in payload:
                config = payload.get("config")
                if isinstance(config, str) and config in {"", "<KEEP_EXISTING>", "******"}:
                    pass
                elif config == "__CLEAR__":
                    row.config_encrypted = ""
                elif isinstance(config, dict):
                    raw = json.dumps(config, ensure_ascii=False)
                    from app.platform.identity.auth import encrypt_text

                    row.config_encrypted = encrypt_text(raw)
            if "status" in payload:
                row.status = str(payload.get("status") or "on")
            if "sort_order" in payload:
                row.sort_order = int(payload.get("sort_order") or 0)
            await db.flush()
            return _printer_data(row)


async def delete_printer(printer_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallPrinter, printer_id)
            if not row:
                raise DomainError("MALL_PRINTER_NOT_FOUND", "打印机不存在", 404)
            await db.delete(row)
            return {"id": printer_id, "deleted": True}


def _dispatch(printer: MallPrinter, payload: dict[str, Any]) -> dict[str, Any]:
    """内置适配：mock 显式成功；feie/yuntong 未接入时明确失败（真实接入点）。"""
    if printer.provider != "mock":
        raise DomainError("MALL_PRINT_PROVIDER_UNAVAILABLE", f"打印机服务商 {printer.provider} 未配置接入，请改用 mock 或联系运维", 503)
    if not printer.sn and payload.get("kind") != "test":
        raise DomainError("MALL_PRINTER_NOT_CONFIGURED", "打印机未配置设备 sn", 409)
    return {"mock": True, "job_id": f"MOCKJOB-{utcnow().strftime('%Y%m%d%H%M%S')}", "printer": printer.name, "kind": payload.get("kind") or "print"}


async def _write_log(payload: dict[str, Any]) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = MallPrintLog(**payload)
            db.add(row)
            await db.flush()
            return model_dict(row)


async def _find_log(key: str) -> dict[str, Any] | None:
    if not key:
        return None
    async with SessionLocal() as db:
        row = await db.scalar(select(MallPrintLog).where(MallPrintLog.idempotency_key == key))
        return model_dict(row) if row else None


async def print_order(printer_id: str, order_id: str, *, request_id: str = "", operator_id: str = "") -> dict[str, Any]:
    await mall_settings.ensure_feature("print", "云打印功能未开启")
    key = f"print:{printer_id}:{order_id}:{request_id.strip()}" if request_id.strip() else ""
    existing = await _find_log(key)
    if existing:
        return {"log": existing, "idempotent": True}
    error_message = ""
    log_payload: dict[str, Any] = {}
    async with SessionLocal() as db:
        printer = await db.get(MallPrinter, printer_id)
        if not printer:
            raise DomainError("MALL_PRINTER_NOT_FOUND", "打印机不存在", 404)
        if printer.status != "on":
            raise DomainError("MALL_PRINTER_DISABLED", "打印机已停用", 409)
        order = await db.get(Order, order_id)
        if not order or order.deleted_at is not None:
            raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
        if order.status in {"created", "cancelled", "refunded"}:
            raise DomainError("MALL_ORDER_INVALID_TRANSITION", "当前订单状态不可打印", 409)
    async with SessionLocal() as db:
        printer = await db.get(MallPrinter, printer_id)
        try:
            result = _dispatch(printer, {"kind": "print", "order_id": order_id, "order_no": order.order_no})
            log_payload = {"status": "success", "detail": result}
        except DomainError as exc:
            error_message = exc.message
            log_payload = {"status": "failed", "error": exc.message[:255]}
    log = await _write_log({
        "order_id": order_id, "printer_id": printer_id, "kind": "print", "request_id": request_id[:128],
        "idempotency_key": key or None, "operator_id": operator_id[:64], **log_payload,
    })
    if error_message:
        raise DomainError("MALL_PRINT_FAILED", error_message, 409)
    return {"log": log, "idempotent": False}


async def batch_print(printer_id: str, order_ids: list[str], *, request_id: str = "", operator_id: str = "") -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    failed = 0
    for order_id in order_ids[:50]:
        try:
            result = await print_order(printer_id, order_id, request_id=f"{request_id}:{order_id}" if request_id else "", operator_id=operator_id)
            items.append({"order_id": order_id, "ok": True, "log": result["log"]})
        except DomainError as exc:
            failed += 1
            items.append({"order_id": order_id, "ok": False, "code": exc.code, "message": exc.message})
    return {"items": items, "total": len(items), "failed": failed}


async def test_print(printer_id: str, content: str = "", operator_id: str = "") -> dict[str, Any]:
    await mall_settings.ensure_feature("print", "云打印功能未开启")
    async with SessionLocal() as db:
        printer = await db.get(MallPrinter, printer_id)
        if not printer:
            raise DomainError("MALL_PRINTER_NOT_FOUND", "打印机不存在", 404)
    async with SessionLocal() as db:
        async with db.begin():
            printer = await db.get(MallPrinter, printer_id)
            try:
                result = _dispatch(printer, {"kind": "test", "content": content[:200]})
                status, error = "success", ""
            except DomainError as exc:
                result, status, error = {}, "failed", exc.message
            printer.last_test_at = utcnow()
            printer.last_error = error[:255]
            log = MallPrintLog(order_id="", printer_id=printer_id, kind="test", status=status, error=error[:255], operator_id=operator_id[:64], detail=result or None)
            db.add(log)
            await db.flush()
            data = model_dict(log)
    if error:
        raise DomainError("MALL_PRINT_FAILED", error, 409)
    return {"log": data}


async def list_print_logs(*, order_id: str = "", printer_id: str = "", status: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallPrintLog)
        if order_id:
            stmt = stmt.where(MallPrintLog.order_id == order_id)
        if printer_id:
            stmt = stmt.where(MallPrintLog.printer_id == printer_id)
        if status:
            stmt = stmt.where(MallPrintLog.status == status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await db.execute(stmt.order_by(MallPrintLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
        return {"items": [model_dict(r) for r in rows], "total": int(total or 0), "page": page, "page_size": page_size}


async def generate_face_sheet(order_id: str, *, sender_id: str = "", request_id: str = "", operator_id: str = "") -> dict[str, Any]:
    """生成电子面单数据：必须显式配置发件人与 mock 模板，否则明确不可用。"""
    await mall_settings.ensure_feature("face_sheet", "电子面单功能未开启")
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
        if not order or order.deleted_at is not None:
            raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
        if order.status not in {"paid", "shipped"}:
            raise DomainError("MALL_ORDER_INVALID_TRANSITION", "仅已支付/已发货订单可生成面单", 409)
        sender = await db.get(MallFaceSheetSender, sender_id) if sender_id else await db.scalar(
            select(MallFaceSheetSender).where(MallFaceSheetSender.status == "on").order_by(MallFaceSheetSender.is_default.desc(), MallFaceSheetSender.created_at).limit(1)
        )
        if not sender or sender.status != "on":
            raise DomainError("MALL_FACE_SHEET_SENDER_NOT_FOUND", "未配置可用发件人", 409)
        delivery = await db.scalar(select(MallDelivery).where(MallDelivery.order_id == order.id).order_by(MallDelivery.created_at.desc()).limit(1))
        company_code = (delivery.company_code if delivery else "") or (sender.company_code or "")
        template = await db.scalar(select(MallFaceSheetTemplate).where(MallFaceSheetTemplate.company_code == company_code, MallFaceSheetTemplate.status == "on"))
        if not template:
            raise DomainError("MALL_FACE_SHEET_UNCONFIGURED", f"快递公司 {company_code or '未指定'} 未配置面单模板，电子面单不可用", 409)
        if template.provider != "mock":
            raise DomainError("MALL_FACE_SHEET_PROVIDER_UNAVAILABLE", f"面单服务商 {template.provider} 未接入，电子面单不可用", 503)
        data = {
            "mock": True, "provider": template.provider,
            "order": {"id": order.id, "order_no": order.order_no, "receiver_name": order.receiver_name, "receiver_phone": order.receiver_phone, "receiver_address": order.receiver_address},
            "sender": {"name": sender.name, "mobile": sender.mobile, "address": sender.address, "company_code": sender.company_code},
            "company_code": company_code, "template_id": template.template_id,
            "tracking_no": order.logistics_no or (delivery.tracking_no if delivery else ""),
        }
        log = MallPrintLog(order_id=order.id, kind="face_sheet", status="success", request_id=request_id[:128], operator_id=operator_id[:64], detail=data)
        db.add(log)
        await db.flush()
        log_id = log.id
        await db.commit()
        data["log_id"] = log_id
        return data


__all__ = [
    "batch_print", "delete_printer", "delete_sender", "delete_template", "generate_face_sheet",
    "list_print_logs", "list_printers", "list_senders", "list_templates", "print_order",
    "save_printer", "save_sender", "save_template", "test_print",
]
