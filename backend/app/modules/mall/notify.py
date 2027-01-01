"""商城与用户收件箱：系统通知、优惠活动推送与全站公告扇出。

设计要点：
- 统一写入 `user_message`（`category` 区分 `system` / `promotion`），在线用户通过 WS `message.pushed` 实时触达，
  离线用户下次进入消息中心通过 REST 拉取补齐；
- `dedup_key` 保证同一业务事件（如 `order:{id}:paid`、公告 `notice:{id}`）对同一用户只投递一次；
- 推送失败不影响主业务事务（先提交数据库，再发 WS）。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import delete, func, select

from app.bootstrap.models import Account, UserMessage
from app.shared.db import SessionLocal, utcnow
from app.shared.serialization import json_value, model_dict
from app.shared.ws import manager, ws_event

logger = logging.getLogger("salebot.mall.notify")

_ORDER_PUSH_TITLES = {
    "order_paid": "订单支付成功",
    "order_shipped": "订单已发货",
    "order_refunded": "退款处理完成",
    "order_cancelled": "订单已取消",
}


async def _enqueue_push_for_message(db, row: UserMessage, *, category: str, kind: str, payload: dict[str, Any] | None) -> None:
    """站内消息写入同事务时排入最小化推送事件；营销需单独偏好。"""
    from app.platform.push import service as mobile_push

    data = payload or {}
    push_category = ""
    title = "SaleBot 通知"
    body = "点击查看详情"
    deep_link = "/messages"
    if category == "promotion":
        push_category = "marketing"
        title = "SaleBot 优惠活动"
        body = "点击查看活动详情"
        deep_link = str(data.get("link") or data.get("deep_link") or "/messages/inbox/promotion")
    elif category == "system":
        if kind.startswith("order_"):
            if kind not in _ORDER_PUSH_TITLES:
                return
            push_category = "order"
            title = _ORDER_PUSH_TITLES[kind]
            body = "点击查看订单详情"
            order_id = str(data.get("order_id") or "")
            deep_link = f"/orders/{order_id}" if order_id else "/orders"
        else:
            push_category = "system"
            title = "系统通知"
            body = "点击查看新通知"
            deep_link = str(data.get("deep_link") or data.get("link") or "/messages/inbox/system")
    else:
        return
    await mobile_push.enqueue_push(
        account_id=row.account_id,
        category=push_category,
        title=title,
        body=body,
        deep_link=deep_link,
        dedup_key=f"user-message:{row.id}",
        db=db,
    )


async def user_account_ids() -> list[str]:
    """枚举所有用户角色账号（全量推送对象）。"""
    async with SessionLocal() as db:
        rows = (await db.execute(select(Account.id, Account.roles, Account.primary_role))).all()
    result: list[str] = []
    for account_id, roles, primary_role in rows:
        role_list = list(roles or [])
        if primary_role == "user" or "user" in role_list:
            result.append(account_id)
    return result


async def push_user_message(
    account_id: str,
    *,
    category: str,
    kind: str,
    title: str,
    content: str,
    payload: dict[str, Any] | None = None,
    dedup_key: str = "",
) -> dict[str, Any] | None:
    """向单个用户投递一条站内消息；命中 `dedup_key` 幂等返回 None。"""
    if not account_id:
        return None
    safe_payload = json_value(payload) if payload is not None else None
    now = utcnow()
    async with SessionLocal() as db:
        async with db.begin():
            if dedup_key:
                existing = await db.scalar(
                    select(UserMessage.id).where(
                        UserMessage.account_id == account_id,
                        UserMessage.dedup_key == dedup_key,
                        UserMessage.status == "published",
                    )
                )
                if existing:
                    return None
            row = UserMessage(
                account_id=account_id,
                category=category,
                kind=kind,
                title=title[:128],
                content=content,
                payload=safe_payload,
                status="published",
                dedup_key=dedup_key[:128],
                published_at=now,
            )
            db.add(row)
            await db.flush()
            await _enqueue_push_for_message(db, row, category=category, kind=kind, payload=safe_payload)
            data = {
                **model_dict(row),
                "payload": safe_payload,
                "read": False,
            }

    await _push_ws(account_id, data)
    return data


async def fanout_message(
    *,
    category: str,
    kind: str,
    title: str,
    content: str,
    payload: dict[str, Any] | None = None,
    dedup_key: str = "",
    account_ids: list[str] | None = None,
) -> int:
    """批量投递消息（默认全量用户），返回新投递条数。"""
    targets = account_ids if account_ids is not None else await user_account_ids()
    if not targets:
        return 0
    safe_payload = json_value(payload) if payload is not None else None
    now = utcnow()
    delivered: list[dict[str, Any]] = []
    async with SessionLocal() as db:
        async with db.begin():
            existing_accounts: set[str] = set()
            if dedup_key:
                existing_accounts = set(
                    (
                        await db.execute(
                            select(UserMessage.account_id).where(
                                UserMessage.dedup_key == dedup_key,
                                UserMessage.status == "published",
                                UserMessage.account_id.in_(targets),
                            )
                        )
                    ).scalars().all()
                )
            pending: list[tuple[str, UserMessage]] = []
            for account_id in targets:
                if account_id in existing_accounts:
                    continue
                row = UserMessage(
                    account_id=account_id,
                    category=category,
                    kind=kind,
                    title=title[:128],
                    content=content,
                    payload=safe_payload,
                    status="published",
                    dedup_key=dedup_key[:128],
                    published_at=now,
                )
                db.add(row)
                pending.append((account_id, row))
            if pending:
                await db.flush()
                for account_id, row in pending:
                    await _enqueue_push_for_message(db, row, category=category, kind=kind, payload=safe_payload)
                    delivered.append(
                        {
                            "message_id": row.id,
                            "account_id": account_id,
                            "category": category,
                            "kind": kind,
                            "title": row.title,
                            "content": content,
                            "payload": safe_payload,
                        }
                    )

    for item in delivered:
        account_id = item.pop("account_id")
        await _push_ws(account_id, item)
    return len(delivered)


async def revoke_by_dedup_key(dedup_key: str) -> int:
    """撤回公告时清理对应的用户站内信，避免用户点开已失效内容。"""
    async with SessionLocal() as db:
        result = await db.execute(delete(UserMessage).where(UserMessage.dedup_key == dedup_key))
        await db.commit()
        return int(result.rowcount or 0)


async def _push_ws(account_id: str, data: dict[str, Any]) -> None:
    try:
        await manager.send_account(
            account_id,
            ws_event("message.pushed", domain="user", data=data),
        )
    except Exception as exc:  # noqa: BLE001 —— 在线推送失败不影响落库结果
        logger.warning("push user message ws failed for %s: %s", account_id, exc)


_ORDER_EVENT_TEXT: dict[str, tuple[str, str]] = {
    "order_created": ("订单创建成功", "订单 {order_no} 已创建，应付 ¥{pay_amount:.2f}，请在 30 分钟内完成支付。"),
    "order_paid": ("订单支付成功", "订单 {order_no} 已支付 ¥{pay_amount:.2f}，我们将尽快为您安排发货/交付。"),
    "order_shipped": ("订单已发货", "订单 {order_no} 已发货{logistics}，请注意查收。"),
    "order_cancelled": ("订单已取消", "订单 {order_no} 已取消{reason}，冻结库存与优惠券已释放。"),
    "order_refunded": ("订单退款完成", "订单 {order_no} 已完成退款 ¥{pay_amount:.2f}{refund_hint}。"),
}


async def notify_order_event(order: Any, event: str, *, reason: str = "") -> None:
    """订单状态变更通知：按订单维度幂等写入系统消息（兼容 ORM 对象与字典快照）。"""
    template = _ORDER_EVENT_TEXT.get(event)
    getter = order.get if isinstance(order, dict) else lambda key, default=None: getattr(order, key, default)
    account_id = getter("account_id", "") or ""
    if not template or not account_id:
        return
    title, body_tpl = template
    pay_amount = float(getter("pay_amount", 0) or getter("total_amount", 0) or 0)
    order_id = getter("id", "") or ""
    order_no = getter("order_no", "") or ""
    logistics_no = str(getter("logistics_no", "") or "")
    pay_method = str(getter("pay_method", "") or "")
    body = body_tpl.format(
        order_no=order_no,
        pay_amount=pay_amount,
        logistics=f"（物流单号：{logistics_no}）" if logistics_no else "",
        reason=f"（{reason}）" if reason else "",
        refund_hint="，余额支付已原路退回钱包" if pay_method == "balance" else "",
    )
    await push_user_message(
        account_id,
        category="system",
        kind=event,
        title=title,
        content=body,
        payload={
            "order_id": order_id,
            "order_no": order_no,
            "status": getter("status", "") or "",
            "pay_amount": pay_amount,
            "pay_method": pay_method,
            "logistics_no": logistics_no,
        },
        dedup_key=f"order:{order_id}:{event}",
    )


async def inbox_counts(account_id: str) -> dict[str, int]:
    """统计系统消息与优惠活动的未读数。"""
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(UserMessage.category, func.count(UserMessage.id))
                .where(
                    UserMessage.account_id == account_id,
                    UserMessage.status == "published",
                    UserMessage.read_at.is_(None),
                )
                .group_by(UserMessage.category)
            )
        ).all()
    counts = {"system_unread": 0, "promotion_unread": 0}
    for category, count in rows:
        if category == "system":
            counts["system_unread"] = int(count or 0)
        elif category == "promotion":
            counts["promotion_unread"] = int(count or 0)
    return counts


async def latest_message_preview(account_id: str, category: str) -> dict[str, Any] | None:
    async with SessionLocal() as db:
        row = await db.scalar(
            select(UserMessage)
            .where(UserMessage.account_id == account_id, UserMessage.category == category, UserMessage.status == "published")
            .order_by(UserMessage.published_at.desc(), UserMessage.created_at.desc())
            .limit(1)
        )
        if not row:
            return None
        return {
            "title": row.title,
            "last_text": (row.content or "")[:60],
            "last_at": model_dict(row)["published_at"] or model_dict(row)["created_at"],
        }


__all__ = [
    "fanout_message",
    "inbox_counts",
    "latest_message_preview",
    "notify_order_event",
    "push_user_message",
    "revoke_by_dedup_key",
    "user_account_ids",
]
