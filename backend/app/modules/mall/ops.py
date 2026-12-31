"""阶段 6 运营支撑：白名单定时任务管理/锁/手动执行、缓存白名单清理、审计日志与 CSV 导出。"""

from __future__ import annotations

import csv
import io
import json
import time
import uuid
from datetime import datetime
from typing import Any, Awaitable, Callable

from sqlalchemy import func, select

from app.bootstrap.models import Account, Product
from app.modules.mall import fulfillment, service
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import (
    MallCronJob,
    MallDelivery,
    MallMemberLevel,
    MallMemberProfile,
)
from app.platform.audit.models import AuditLog
from app.shared import scheduler
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client

# 仅允许清理明确登记的缓存命名空间，禁止全库/通配清空，也不触碰验证码/任务锁/库存预占
CACHE_NAMESPACES: dict[str, str] = {
    "search_history": "mall:search_history:",
    "browse_history": "mall:browse:",
    "view_tokens": "mall:view:",
    "hot_product": "hot:product:",
    "wechat_token": "mall:wechat:mnp:access_token",
}
CRON_LOCK_PREFIX = "mall:cron:lock:"
_CRON_LOCK_TTL = 300


# ---------------------------------------------------------------------------
# cron 表达式（5 段：分 时 日 月 周；UTC；仅支持 *, a, a-b, */n, a-b/n, 列表）
# ---------------------------------------------------------------------------


def _field_match(field: str, value: int, *, low: int, high: int) -> bool:
    field = field.strip()
    if not field:
        return False
    for part in field.split(","):
        part = part.strip()
        step = 1
        if "/" in part:
            base, step_text = part.split("/", 1)
            try:
                step = max(1, int(step_text))
            except ValueError:
                return False
        else:
            base = part
        if base == "*":
            start, end = low, high
        elif "-" in base:
            pieces = base.split("-", 1)
            try:
                start, end = int(pieces[0]), int(pieces[1])
            except ValueError:
                return False
        else:
            try:
                start = end = int(base)
            except ValueError:
                return False
        if start < low or end > high or start > end:
            return False
        if any((value - start) % step == 0 and start <= value <= end for _ in (0,)):
            return True
    return False


def cron_matches(expression: str, moment: datetime) -> bool:
    parts = (expression or "").split()
    if len(parts) != 5:
        return False
    minute, hour, dom, month, dow = parts
    weekday = (moment.weekday() + 1) % 7  # cron: 0=Sunday
    return (
        _field_match(minute, moment.minute, low=0, high=59)
        and _field_match(hour, moment.hour, low=0, high=23)
        and _field_match(dom, moment.day, low=1, high=31)
        and _field_match(month, moment.month, low=1, high=12)
        and _field_match(dow, weekday, low=0, high=6)
    )


def validate_cron(expression: str) -> str:
    expression = " ".join(str(expression or "").split())
    if len(expression.split()) != 5 or not cron_matches(expression, utcnow()):
        # 不能仅用当前时间验证（例如 2 月 30 日永不匹配），逐段做格式校验
        parts = expression.split()
        if len(parts) != 5:
            raise DomainError("VALIDATION_ERROR", "cron 表达式需为 5 段（分 时 日 月 周）", 422)
        bounds = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 6)]
        for part, (low, high) in zip(parts, bounds, strict=True):
            if not _field_match(part, low, low=low, high=high):
                raise DomainError("VALIDATION_ERROR", f"cron 字段不合法: {part}", 422)
    return expression


# ---------------------------------------------------------------------------
# 任务列表/配置/手动执行
# ---------------------------------------------------------------------------


def _row_data(row: MallCronJob | None, key: str, registered: bool) -> dict[str, Any]:
    if row is None:
        return {
            "id": "", "key": key, "name": key, "cron": "* * * * *", "enabled": True,
            "registered": registered, "last_run_at": None, "last_result": "", "last_error": "",
            "run_count": 0, "fail_count": 0, "configured": False,
        }
    data = {
        "id": row.id, "key": row.key, "name": row.name or row.key, "cron": row.cron or "* * * * *",
        "enabled": bool(row.enabled), "registered": registered,
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
        "last_result": row.last_result or "", "last_error": row.last_error or "",
        "run_count": int(row.run_count or 0), "fail_count": int(row.fail_count or 0), "configured": True,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    return data


async def list_jobs() -> dict[str, Any]:
    whitelist = scheduler.registered_jobs()
    async with SessionLocal() as db:
        rows = (await db.execute(select(MallCronJob).order_by(MallCronJob.key))).scalars().all()
    by_key = {row.key: row for row in rows}
    items = [_row_data(by_key.get(key), key, True) for key in whitelist]
    # 已配置但未注册的旧 key 也展示为未注册（不可手动执行），便于排查
    items.extend(_row_data(row, row.key, False) for row in rows if row.key not in whitelist)
    return {"items": items, "total": len(items), "whitelist": whitelist}


async def save_job(key: str, payload: dict[str, Any]) -> dict[str, Any]:
    key = str(key or "").strip()
    if key not in scheduler.registered_jobs():
        raise DomainError("MALL_CRON_NOT_REGISTERED", "任务不在已注册白名单中", 404)
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.scalar(select(MallCronJob).where(MallCronJob.key == key))
            if row is None:
                row = MallCronJob(key=key, name=str(payload.get("name") or key)[:128], cron="* * * * *", enabled=True)
                db.add(row)
            if "name" in payload and str(payload.get("name") or "").strip():
                row.name = str(payload.get("name"))[:128]
            if "cron" in payload:
                row.cron = validate_cron(str(payload.get("cron") or "* * * * *"))
            if "enabled" in payload:
                row.enabled = bool(payload.get("enabled"))
            await db.flush()
            await db.refresh(row)
            return _row_data(row, key, True)


async def _record_run(key: str, *, result: Any, error: str, started_at: datetime) -> None:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.scalar(select(MallCronJob).where(MallCronJob.key == key))
            if row is None:
                row = MallCronJob(key=key, name=key, cron="* * * * *", enabled=True)
                db.add(row)
            row.last_run_at = started_at
            try:
                text = json.dumps(result, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                text = str(result)
            row.last_result = text[:4000]
            row.last_error = (error or "")[:255]
            row.run_count = int(row.run_count or 0) + 1
            if error:
                row.fail_count = int(row.fail_count or 0) + 1
            await db.flush()


async def _acquire_lock(key: str, ttl: int = _CRON_LOCK_TTL) -> str | None:
    token = uuid.uuid4().hex
    try:
        acquired = await redis_client.set(f"{CRON_LOCK_PREFIX}{key}", token, ex=ttl, nx=True)
    except Exception:  # noqa: BLE001 - Redis 不可用时不以锁为由阻断任务
        return token
    return token if acquired else None


async def _release_lock(key: str, token: str) -> None:
    try:
        if await redis_client.get(f"{CRON_LOCK_PREFIX}{key}") == token:
            await redis_client.delete(f"{CRON_LOCK_PREFIX}{key}")
    except Exception:  # noqa: BLE001
        pass


_FUNCS: dict[str, Callable[[], Awaitable[Any]]] = {}


def _current_funcs() -> dict[str, Callable[[], Awaitable[Any]]]:
    return dict(scheduler.snapshot_jobs())


async def run_job(key: str, actor_id: str = "", actor_role: str = "admin") -> dict[str, Any]:
    """手动执行白名单任务：权限由路由校验；任务锁 + 同事务外记录结果与耗时。"""
    functions = _current_funcs()
    func = functions.get(key)
    if func is None:
        raise DomainError("MALL_CRON_NOT_REGISTERED", "任务不在已注册白名单中", 404)
    token = await _acquire_lock(key)
    if token is None:
        raise DomainError("MALL_CRON_LOCKED", "任务正在执行中，请稍后再试", 409)
    started_at = utcnow()
    started = time.monotonic()
    try:
        result = await func()
    except Exception as exc:  # noqa: BLE001
        await _record_run(key, result=None, error=str(exc), started_at=started_at)
        raise DomainError("MALL_CRON_FAILED", f"任务执行失败: {str(exc)[:180]}", 500) from None
    finally:
        await _release_lock(key, token)
    duration_ms = int((time.monotonic() - started) * 1000)
    await _record_run(key, result=result, error="", started_at=started_at)
    return {"key": key, "ok": True, "duration_ms": duration_ms, "result": result, "actor_id": actor_id}


async def guarded_job(key: str, func: Callable[[], Awaitable[Any]]) -> Any:
    """调度器包装：读取 mall_cron_job 的启用/cron，并加任务锁避免并发重入。"""
    row = None
    try:
        async with SessionLocal() as db:
            row = await db.scalar(select(MallCronJob).where(MallCronJob.key == key))
    except Exception:  # noqa: BLE001 - 读取配置失败按默认执行
        row = None
    now = utcnow()
    if row is not None:
        if not row.enabled:
            return {"skipped": "disabled", "key": key}
        if not cron_matches(row.cron or "* * * * *", now):
            return {"skipped": "cron_not_due", "key": key}
        if row.last_run_at and row.last_run_at.strftime("%Y%m%d%H%M") == now.strftime("%Y%m%d%H%M"):
            return {"skipped": "already_ran_this_minute", "key": key}
    token = await _acquire_lock(key)
    if token is None:
        return {"skipped": "locked", "key": key}
    started_at = now
    try:
        result = await func()
    except Exception as exc:  # noqa: BLE001
        await _record_run(key, result=None, error=str(exc), started_at=started_at)
        raise
    finally:
        await _release_lock(key, token)
    try:
        await _record_run(key, result=result, error="", started_at=started_at)
    except Exception:  # noqa: BLE001 - 记录失败不阻断任务结果
        pass
    return result


# ---------------------------------------------------------------------------
# 缓存清理
# ---------------------------------------------------------------------------


async def clear_cache(namespace: str) -> dict[str, Any]:
    namespace = str(namespace or "").strip()
    prefix = CACHE_NAMESPACES.get(namespace)
    if prefix is None:
        raise DomainError("VALIDATION_ERROR", f"缓存命名空间必须是 {', '.join(CACHE_NAMESPACES)} 之一", 422)
    deleted = 0
    truncated = False
    try:
        keys: list[str] = []
        async for key in redis_client.scan_iter(match=f"{prefix}*", count=500):
            keys.append(key)
            if len(keys) >= 5000:
                truncated = True
                break
        for start in range(0, len(keys), 500):
            batch = keys[start:start + 500]
            if batch:
                deleted += int(await redis_client.delete(*batch) or 0)
    except Exception as exc:  # noqa: BLE001
        raise DomainError("MALL_CACHE_UNAVAILABLE", f"缓存服务不可用: {str(exc)[:80]}", 503) from None
    return {"namespace": namespace, "prefix": prefix, "deleted": deleted, "truncated": truncated}


# ---------------------------------------------------------------------------
# 审计日志与导出
# ---------------------------------------------------------------------------


async def list_mall_logs(*, action: str = "", actor_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(AuditLog)
        if action:
            stmt = stmt.where(AuditLog.action.like(f"{action}%"))
        else:
            stmt = stmt.where(AuditLog.action.like("mall.%"))
        if actor_id:
            stmt = stmt.where(AuditLog.actor_id == actor_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await db.execute(stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
        items = []
        for row in rows:
            items.append({
                "id": row.id, "actor_id": row.actor_id, "actor_role": row.actor_role, "action": row.action,
                "resource_type": row.resource_type, "resource_id": row.resource_id,
                "before_data": row.before_data, "after_data": row.after_data,
                "ip": row.ip, "created_at": row.created_at.isoformat() if row.created_at else None,
            })
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def export_mall_logs(action: str = "") -> str:
    data = await list_mall_logs(action=action, page=1, page_size=100)
    # 分页拉全量（最多 5000）
    rows = list(data["items"])
    page = 2
    while len(rows) < 5000 and len(data["items"]) == 100:
        data = await list_mall_logs(action=action, page=page, page_size=100)
        rows.extend(data["items"])
        page += 1
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["时间", "操作者", "角色", "动作", "资源类型", "资源ID", "变更摘要"])
    for row in rows:
        writer.writerow([
            row.get("created_at", ""), row.get("actor_id", ""), row.get("actor_role", ""), row.get("action", ""),
            row.get("resource_type", ""), row.get("resource_id", ""),
            json.dumps(row.get("after_data") or {}, ensure_ascii=False, default=str)[:1000],
        ])
    return "\ufeff" + buffer.getvalue()


async def export_orders(filters: dict[str, Any] | None = None) -> str:
    filters = dict(filters or {})
    limit = int(await mall_settings.get_setting("mall.trading.order_export_limit", 5000) or 5000)
    orders: list[dict[str, Any]] = []
    page = 1
    while len(orders) < limit:
        data = await service.list_orders("", admin_view=True, page=page, page_size=100, **(filters or {}))
        items = data.get("items") or []
        if not items:
            break
        orders.extend(items)
        if len(items) < 100:
            break
        page += 1
    orders = orders[:limit]
    async with SessionLocal() as db:
        deliveries = (await db.execute(select(MallDelivery).order_by(MallDelivery.created_at))).scalars().all()
    company_by_order: dict[str, str] = {}
    for delivery in deliveries:
        company_by_order[delivery.order_id] = delivery.company_name or delivery.company_code
    for order in orders:
        order["_company_name"] = company_by_order.get(order.get("id", ""), "")
    return fulfillment.orders_to_csv(orders)


def _csv(header: list[str], rows: list[list[Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    writer.writerows(rows)
    return "\ufeff" + buffer.getvalue()


async def export_members(keyword: str = "") -> str:
    async with SessionLocal() as db:
        stmt = (
            select(Account, MallMemberProfile, MallMemberLevel)
            .outerjoin(MallMemberProfile, MallMemberProfile.account_id == Account.id)
            .outerjoin(MallMemberLevel, MallMemberLevel.id == MallMemberProfile.level_id)
            .where(Account.primary_role == "user")
        )
        if keyword:
            like = f"%{keyword.strip()}%"
            stmt = stmt.where(Account.username.like(like) | Account.display_name.like(like))
        rows = (await db.execute(stmt.order_by(Account.created_at.desc()).limit(5000))).all()
    out = []
    for account, profile, level in rows:
        phone = account.phone or ""
        masked = phone[:3] + "****" + phone[-4:] if len(phone) >= 7 else ("***" if phone else "")
        out.append([account.id, account.username, account.display_name or "", masked, level.name if level else "", int(profile.growth_value or 0) if profile else 0, account.created_at.isoformat() if account.created_at else ""])
    return _csv(["账号ID", "用户名", "昵称", "手机号", "会员等级", "成长值", "注册时间"], out)


async def export_products() -> str:
    async with SessionLocal() as db:
        rows = (await db.execute(select(Product).where(Product.deleted_at.is_(None)).order_by(Product.created_at.desc()).limit(5000))).scalars().all()
    out = []
    for p in rows:
        out.append([p.id, p.title, p.category or "", float(p.price or 0), int(p.stock or 0), int(p.sales or 0), p.status, p.delivery_type or "", float(p.min_price or 0), p.created_at.isoformat() if p.created_at else ""])
    return _csv(["商品ID", "标题", "分类", "展示价", "库存", "销量", "状态", "配送方式", "最低价", "创建时间"], out)


__all__ = [
    "CACHE_NAMESPACES", "clear_cache", "cron_matches", "export_mall_logs", "export_members",
    "export_orders", "export_products", "guarded_job", "list_jobs", "list_mall_logs", "run_job",
    "save_job", "validate_cron",
]
