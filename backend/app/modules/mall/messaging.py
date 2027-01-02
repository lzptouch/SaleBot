"""阶段 6 消息模板与多渠道投递：站内信/短信/小程序订阅消息，outbox 式幂等日志。

任何外部渠道未配置/失败只记录 skipped/failed，不阻塞主业务（发货/退款等）；
同一业务幂等键 + 渠道只尝试一次（mall_notify_log.idempotency_key 唯一）。
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import Account
from app.modules.mall import notify, sms, wechat
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import MallMessageTemplate, MallNotifyLog
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

CHANNELS = ("site", "sms", "wechat")

DEFAULT_TEMPLATES: dict[str, dict[str, Any]] = {
    "order_paid": {"name": "订单支付成功", "channels": ["sms", "wechat"], "title": "订单支付成功", "content": "订单 {order_no} 已支付，实付 {pay_amount} 元"},
    "order_shipped": {"name": "订单发货", "channels": ["sms", "wechat"], "title": "订单已发货", "content": "订单 {order_no} 已发货，{company} {tracking_no}"},
    "order_refunded": {"name": "订单退款", "channels": ["site", "sms"], "title": "退款已完成", "content": "订单 {order_no} 退款 {amount} 元已完成"},
    "selffetch_verified": {"name": "自提核销", "channels": ["site"], "title": "自提核销完成", "content": "订单 {order_no} 已完成自提核销"},
    "withdraw_result": {"name": "提现结果", "channels": ["site", "sms"], "title": "提现状态更新", "content": "提现单 {withdraw_no} 状态：{status}"},
}


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def render(text: str, params: dict[str, Any]) -> str:
    try:
        return str(text or "").format_map(_SafeDict({**params, **(params.get("data") or {})}))
    except (ValueError, IndexError):
        return str(text or "")


def _template_data(row: MallMessageTemplate) -> dict[str, Any]:
    data = model_dict(row)
    data["channels"] = list(row.channels or [])
    data["is_default"] = False
    return data


def _default_data(scene: str) -> dict[str, Any] | None:
    preset = DEFAULT_TEMPLATES.get(scene)
    if preset is None:
        return None
    return {"id": "", "scene": scene, "status": "on", "sort_order": 0, "is_default": True, **{k: list(v) if isinstance(v, list) else v for k, v in preset.items()}}


async def list_templates() -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (await db.execute(select(MallMessageTemplate).order_by(MallMessageTemplate.sort_order, MallMessageTemplate.scene))).scalars().all()
    saved = {row.scene: _template_data(row) for row in rows}
    items = list(saved.values())
    for scene in DEFAULT_TEMPLATES:
        if scene not in saved:
            items.append(_default_data(scene))
    return items


async def save_template(payload: dict[str, Any], template_id: str = "") -> dict[str, Any]:
    scene = str(payload.get("scene") or "").strip()[:64]
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallMessageTemplate, template_id) if template_id else None
            if template_id and row is None:
                raise DomainError("MALL_MESSAGE_TEMPLATE_NOT_FOUND", "消息模板不存在", 404)
            if row is None:
                if not scene:
                    raise DomainError("VALIDATION_ERROR", "请填写模板场景", 422)
                row = await db.scalar(select(MallMessageTemplate).where(MallMessageTemplate.scene == scene))
                if row is None:
                    row = MallMessageTemplate(scene=scene, channels=["site"], title="", content="")
                    db.add(row)
            if scene and scene != row.scene:
                dup = await db.scalar(select(MallMessageTemplate.id).where(MallMessageTemplate.scene == scene, MallMessageTemplate.id != row.id))
                if dup:
                    raise DomainError("MALL_MESSAGE_TEMPLATE_DUPLICATED", "消息场景已存在", 409)
                row.scene = scene
            if "name" in payload:
                row.name = str(payload.get("name") or "")[:64]
            if "channels" in payload:
                channels = payload.get("channels")
                if not isinstance(channels, list) or not channels:
                    raise DomainError("VALIDATION_ERROR", "channels 至少包含一个渠道", 422)
                invalid = [c for c in channels if c not in CHANNELS]
                if invalid:
                    raise DomainError("VALIDATION_ERROR", f"不支持的渠道: {', '.join(map(str, invalid))}", 422)
                row.channels = list(dict.fromkeys(str(c) for c in channels))
            if "title" in payload:
                row.title = str(payload.get("title") or "")[:128]
            if "content" in payload:
                content = str(payload.get("content") or "")
                if not content.strip():
                    raise DomainError("VALIDATION_ERROR", "模板内容不能为空", 422)
                row.content = content[:4000]
            if "status" in payload:
                row.status = str(payload.get("status") or "on")
            if "sort_order" in payload:
                row.sort_order = int(payload.get("sort_order") or 0)
            if not (row.content or "").strip():
                raise DomainError("VALIDATION_ERROR", "模板内容不能为空", 422)
            await db.flush()
            return _template_data(row)


async def delete_template(template_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallMessageTemplate, template_id)
            if not row:
                raise DomainError("MALL_MESSAGE_TEMPLATE_NOT_FOUND", "消息模板不存在", 404)
            await db.delete(row)
            return {"id": template_id, "deleted": True}


async def _record_log(**fields: Any) -> dict[str, Any] | None:
    async with SessionLocal() as db:
        async with db.begin():
            row = MallNotifyLog(**fields)
            db.add(row)
            try:
                await db.flush()
            except IntegrityError:
                return None
            return model_dict(row)


async def _existing_log(key: str) -> dict[str, Any] | None:
    if not key:
        return None
    async with SessionLocal() as db:
        row = await db.scalar(select(MallNotifyLog).where(MallNotifyLog.idempotency_key == key))
        return model_dict(row) if row else None


async def send_scene_message(
    scene: str, account_id: str, params: dict[str, Any] | None = None, *, idempotency_key: str = "",
    channels: list[str] | None = None, payload: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    params = params or {}
    async with SessionLocal() as db:
        row = await db.scalar(select(MallMessageTemplate).where(MallMessageTemplate.scene == scene, MallMessageTemplate.status == "on"))
        template = _template_data(row) if row else _default_data(scene)
    if template is None:
        template = {"scene": scene, "title": scene, "content": "{content}", "channels": ["site"], "status": "on"}
    if not template.get("content"):
        template["content"] = "{content}"
    chosen = channels or template.get("channels") or ["site"]
    chosen = [c for c in chosen if c in CHANNELS]
    title = render(str(template.get("title") or scene), params)[:128]
    content = render(str(template.get("content") or ""), params)[:2000]
    base_key = idempotency_key or f"notify:{scene}:{account_id}:{uuid.uuid4().hex}"
    results: list[dict[str, Any]] = []
    async with SessionLocal() as db:
        account = await db.get(Account, account_id) if account_id else None
    mobile = str((account.phone if account else "") or params.get("mobile") or "")
    for channel in chosen:
        key = f"{base_key}:{channel}"
        existing = await _existing_log(key)
        if existing:
            results.append({**existing, "skipped": True})
            continue
        status = "skipped"
        error = ""
        provider_msg_id = ""
        target = account_id
        try:
            if channel == "site":
                if not await mall_settings.get_setting("mall.message.site_enabled", True):
                    error = "站内信渠道未启用"
                elif not account_id:
                    error = "缺少接收账号"
                else:
                    message = await notify.push_user_message(
                        account_id, category="system", kind=scene, title=title, content=content,
                        payload=payload or params, dedup_key=key,
                    )
                    status = "sent" if message else "duplicate"
            elif channel == "sms":
                if not await mall_settings.get_setting("mall.message.sms_enabled", False):
                    error = "通知短信开关未启用"
                elif not mobile:
                    error = "账号未绑定手机号"
                else:
                    result = await sms.send_notice(mobile, template_code="", params={"content": content[:60]}, scene=scene)
                    status = "sent"
                    provider_msg_id = str(result.get("provider_msg_id") or "")
                    target = mobile[:3] + "****" + mobile[-4:] if len(mobile) >= 7 else "***"
            elif channel == "wechat":
                if not await mall_settings.get_setting("mall.message.wechat_enabled", False):
                    error = "微信通知渠道未启用"
                else:
                    result = await wechat.send_subscribe_message(
                        account_id,
                        title=title,
                        content=content,
                        page=str(params.get("page") or ""),
                        scene=scene,
                        params={**params, "title": title, "content": content},
                    )
                    status = "sent"
                    provider_msg_id = str(result.get("provider_msg_id") or "")
                    target = f"wechat:{account_id}"
        except DomainError as exc:
            status, error = "failed", exc.message
        except Exception as exc:  # noqa: BLE001
            status, error = "failed", str(exc)[:255]
        log = await _record_log(**{
            "scene": scene[:64], "channel": channel, "account_id": account_id, "target": target[:128],
            "title": title, "content": content, "status": status, "provider_msg_id": provider_msg_id[:128],
            "error": error[:255], "idempotency_key": key, "payload": payload or params,
        })
        if log:
            results.append(log)
    return results


async def list_logs(*, scene: str = "", channel: str = "", status: str = "", account_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallNotifyLog)
        if scene:
            stmt = stmt.where(MallNotifyLog.scene == scene)
        if channel:
            stmt = stmt.where(MallNotifyLog.channel == channel)
        if status:
            stmt = stmt.where(MallNotifyLog.status == status)
        if account_id:
            stmt = stmt.where(MallNotifyLog.account_id == account_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await db.execute(stmt.order_by(MallNotifyLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
        return {"items": [model_dict(r) for r in rows], "total": int(total or 0), "page": page, "page_size": page_size}


__all__ = [
    "CHANNELS", "DEFAULT_TEMPLATES", "delete_template", "list_logs", "list_templates", "render",
    "save_template", "send_scene_message",
]
