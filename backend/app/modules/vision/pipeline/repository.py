"""图像识别仓储（PostgreSQL → MySQL 改写：upsert、唯一索引、部分唯一索引语义）。"""

from __future__ import annotations

import secrets
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.modules.vision.models import ImageAnalysis, ImageRequestLog, ImageResponseLog
from app.modules.vision.pipeline import cache, monitor
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.logger import get_logger

logger = get_logger(__name__)


def to_dict(obj: Any, *, create_alias: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in obj.__table__.columns:
        val = getattr(obj, col.name)
        if isinstance(val, Decimal):
            val = float(val)
        elif isinstance(val, datetime):
            val = val.isoformat()
        out[col.name] = val
    if create_alias:
        out["create_time"] = out.get("created_at")
        out["update_time"] = out.get("updated_at")
    return out


def _analysis_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "image_id": row["image_id"],
        "description": row["description"],
        "trade_result": row["trade_result"],
        "model_name": row["model_name"],
    }


async def get_analysis(image_id: str, *, account_id: str | None = None) -> dict[str, Any] | None:
    cached = await cache.get_analysis(image_id)
    if cached is not None and (account_id is None or cached.get("account_id") in (None, account_id)):
        return cached
    async with SessionLocal() as db:
        row = await db.scalar(select(ImageAnalysis).where(ImageAnalysis.image_id == image_id))
        if row is None:
            return None
        data = to_dict(row)
    await cache.set_analysis(image_id, data)
    return data


async def save_analysis(row: dict[str, Any]) -> int:
    """MySQL upsert；返回行 id（冲突时通过 LAST_INSERT_ID 保留原 id）。"""
    if not settings_persistence():
        return 0
    payload = dict(row)
    payload.setdefault("created_at", utcnow())
    payload["updated_at"] = utcnow()
    stmt = mysql_insert(ImageAnalysis).values(**payload)
    stmt = stmt.on_duplicate_key_update(
        description=stmt.inserted.description,
        trade_result=stmt.inserted.trade_result,
        model_name=stmt.inserted.model_name,
        matched=stmt.inserted.matched,
        duration_ms=stmt.inserted.duration_ms,
        error=stmt.inserted.error,
        id=func.last_insert_id(ImageAnalysis.id),
    )
    async with SessionLocal() as db:
        try:
            result = await db.execute(stmt)
            await db.commit()
        except Exception as exc:
            await db.rollback()
            raise DomainError("IMAGE_PERSIST_FAILED", f"分析结果写入失败: {exc}", 500) from exc
    analysis_id = int(result.lastrowid or 0)
    full = await get_analysis(row["image_id"])
    if full is not None:
        await cache.set_analysis(row["image_id"], full)
    monitor.metrics.inc(monitor.PERSIST_TOTAL, {"table": "image_analysis"})
    return analysis_id


def settings_persistence() -> bool:
    from app.shared.config import settings


    return settings.image.persistence_enabled and monitor.switches.get("persist_enabled")


async def update_analysis(image_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    async with SessionLocal() as db:
        row = await db.scalar(select(ImageAnalysis).where(ImageAnalysis.image_id == image_id))
        if row is None:
            return None
        for key in ("description", "trade_result"):
            if key in fields and fields[key] is not None:
                setattr(row, key, fields[key])
        row.updated_at = utcnow()
        await db.commit()
        await db.refresh(row)
        data = to_dict(row)
    await cache.set_analysis(image_id, data)
    return data


async def delete_everywhere(image_id: str) -> dict[str, Any]:
    """两端一致删除：先 MySQL（Fail-Hard），成功后重试删 Redis。"""
    async with SessionLocal() as db:
        try:
            result = await db.execute(delete(ImageAnalysis).where(ImageAnalysis.image_id == image_id))
            await db.commit()
            pg_deleted = (result.rowcount or 0) > 0
        except Exception as exc:
            await db.rollback()
            return {"image_id": image_id, "pg_deleted": False, "cache_deleted": False, "cache_attempts": 0, "complete": False, "error": str(exc)}
    cache_deleted, attempts = await cache.delete_analysis(image_id)
    return {
        "image_id": image_id,
        "pg_deleted": pg_deleted,
        "cache_deleted": cache_deleted,
        "cache_attempts": attempts,
        "complete": bool(pg_deleted and cache_deleted),
    }


async def list_analysis(
    *,
    account_id: str | None = None,
    source: str = "",
    keyword: str = "",
    start: datetime | None = None,
    end: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(200, page_size))
    conds = []
    if account_id:
        conds.append(ImageAnalysis.account_id == account_id)
    if source:
        conds.append(ImageAnalysis.source == source)
    if keyword:
        conds.append(or_(ImageAnalysis.description.contains(keyword), ImageAnalysis.image_id.contains(keyword)))
    if start:
        conds.append(ImageAnalysis.created_at >= start)
    if end:
        conds.append(ImageAnalysis.created_at <= end)
    async with SessionLocal() as db:
        total = await db.scalar(select(func.count()).select_from(ImageAnalysis).where(*conds))
        rows = (
            await db.execute(
                select(ImageAnalysis)
                .where(*conds)
                .order_by(ImageAnalysis.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
    items = [to_dict(r) for r in rows]
    return {"total": int(total or 0), "page": page, "page_size": page_size, "truncated": (page - 1) * page_size + len(items) < (total or 0), "items": items}


# ================= 审计日志 =================


async def insert_request_log(data: dict[str, Any]) -> int:
    if not settings_persistence():
        return 0
    async with SessionLocal() as db:
        row = ImageRequestLog(**data)
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return row.id


async def insert_response_log(data: dict[str, Any]) -> None:
    if not settings_persistence():
        return
    async with SessionLocal() as db:
        try:
            db.add(ImageResponseLog(**data))
            await db.commit()
            monitor.metrics.inc(monitor.PERSIST_TOTAL, {"table": "image_response_logs"})
        except Exception as exc:
            await db.rollback()
            logger.error("响应审计日志写失败: %s", exc)
            monitor.error_store.record(stage="deferred", message=str(exc), level="ERROR")


async def list_logs(kind: str, *, message_id: str = "", request_id: int | None = None, is_success: bool | None = None, account_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    model = ImageRequestLog if kind == "request" else ImageResponseLog
    page = max(1, page)
    page_size = max(1, min(200, page_size))
    conds = []
    if message_id and kind == "request":
        conds.append(ImageRequestLog.message_id == message_id)
    if request_id and kind == "response":
        conds.append(ImageResponseLog.request_id == request_id)
    if is_success is not None and kind == "response":
        conds.append(ImageResponseLog.is_success == is_success)
    if account_id and kind == "request":
        conds.append(ImageRequestLog.account_id == account_id)
    async with SessionLocal() as db:
        total = await db.scalar(select(func.count()).select_from(model).where(*conds))
        rows = (
            await db.execute(
                select(model)
                .where(*conds)
                .order_by(model.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
    return {"total": int(total or 0), "page": page, "page_size": page_size, "items": [to_dict(r, create_alias=False) for r in rows]}


async def get_log(kind: str, log_id: int) -> dict[str, Any] | None:
    model = ImageRequestLog if kind == "request" else ImageResponseLog
    async with SessionLocal() as db:
        row = await db.get(model, log_id)
        return to_dict(row, create_alias=False) if row else None


async def count_today(account_id: str) -> int:
    from app.shared.db import utcnow


    start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    async with SessionLocal() as db:
        val = await db.scalar(
            select(func.count())
            .select_from(ImageRequestLog)
            .where(and_(ImageRequestLog.account_id == account_id, ImageRequestLog.created_at >= start))
        )
        return int(val or 0)


async def purge_old_logs(before: datetime) -> dict[str, int]:
    async with SessionLocal() as db:
        r1 = await db.execute(delete(ImageRequestLog).where(ImageRequestLog.created_at < before))
        r2 = await db.execute(delete(ImageResponseLog).where(ImageResponseLog.created_at < before))
        await db.commit()
        return {"request_logs": r1.rowcount or 0, "response_logs": r2.rowcount or 0}


# ---------- W4-4 标注回流（人工修正 → 评测样本） ----------


async def save_annotation(image_id: str, corrections: dict[str, Any], actor_id: str) -> dict[str, Any]:
    """保存一条人工标注：修正字段关联内容键，供导出为评测样本（Mongo，无需迁移）。"""
    from app.shared.db import utcnow as _utcnow
    from app.shared.mongo import collection

    doc = {
        "annotation_id": f"ann-{_utcnow().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4)}",
        "image_id": image_id,
        "corrections": {str(k)[:64]: (str(v)[:500] if not isinstance(v, (int, float, bool, list, dict)) else v) for k, v in (corrections or {}).items()},
        "actor_id": actor_id,
        "created_at": _utcnow(),
    }
    await collection("vision_annotations").insert_one(dict(doc))
    return doc


async def export_annotations(limit: int = 500) -> list[dict[str, Any]]:
    """导出标注（评测采样输入，W4-4/W5-4 契约：JSONL 每行一条）。"""
    from app.shared.mongo import collection

    cursor = collection("vision_annotations").find({}, {"_id": 0}).sort("created_at", -1).limit(max(1, min(2000, limit)))
    return [dict(doc) async for doc in cursor]
