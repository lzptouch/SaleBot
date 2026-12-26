"""应用生命周期与基础种子数据装配。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import select

from app.bootstrap.jobs import register_default_jobs
from app.bootstrap.models import (
    CsatSurvey,
    HelpArticle,
    Permission,
    Persona,
    Role,
    RolePermission,
    SystemConfig,
)
from app.bootstrap.purge import register_default_purge_handlers
from app.modules.sales.persona import ensure_persona_speech_indexes
from app.modules.sales.service import ensure_mongo_indexes
from app.modules.service import help_center
from app.modules.vision.service import startup_check as image_startup_check
from app.platform.identity.auth import ROLE_PERMISSIONS
from app.platform.memory import ensure_indexes as ensure_memory_indexes
from app.shared import deferred, executor, scheduler
from app.shared.cancellation import CancelPolicy, cancel_all
from app.shared.config import settings
from app.shared.db import Base, SessionLocal, engine
from app.shared.llm import close_gateway
from app.shared.rag import close_rag_client
from app.shared.retention import ensure_retention_ttl_indexes
from app.shared.ws import manager, ws_event

logger = logging.getLogger("salebot.lifecycle")


async def seed_base() -> None:
    async with SessionLocal() as db:
        for code in ["user", "agent", "reviewer", "admin"]:
            role = await db.scalar(select(Role).where(Role.code == code))
            if not role:
                role = Role(code=code, name=code, description=f"内置角色 {code}")
                db.add(role)
                await db.flush()
            permission_codes = ROLE_PERMISSIONS.get(code, set())
            for permission_code in permission_codes:
                permission = await db.scalar(select(Permission).where(Permission.code == permission_code))
                if not permission:
                    resource, _, action = permission_code.partition(":")
                    permission = Permission(code=permission_code, resource=resource, action=action, name=permission_code)
                    db.add(permission)
                    await db.flush()
                exists = await db.scalar(select(RolePermission).where(RolePermission.role_id == role.id, RolePermission.permission_id == permission.id))
                if not exists:
                    db.add(RolePermission(role_id=role.id, permission_id=permission.id))
        for key, value, category in [
            ("candidate.auto_approve_enabled", str(settings.auto_approve).lower(), "sales"),
            ("candidate.auto_approve_qa_sample_rate", str(settings.auto_sample_rate), "sales"),
            ("candidate.auto_approve_daily_limit", str(settings.auto_daily_limit), "sales"),
            ("service.auto_transfer_enabled", str(settings.auto_transfer).lower(), "service"),
            (
                "assignment.strategy",
                '{"load_weight": 0.5, "idle_weight": 0.3, "decline_weight": 0.2, "jitter": 0.05, "idle_cap_seconds": 600}',
                "service",
            ),
            ("platform.env", settings.env, "platform"),
        ]:
            if not await db.get(SystemConfig, key):
                db.add(SystemConfig(config_key=key, config_value=value, category=category, description=key))
        persona_profiles = {
            "主顾问": ("PRIMARY_ADVISOR", "per_advisor", "资深主顾问：负责预算、人数、方案对比与成交推进，表达专业克制，不作任何收益或价格承诺。"),
            "服务专员": ("SERVICE_ASSOCIATE", "per_associate", "服务专员：处理投诉、退款与高风险异议，先共情与澄清事实，再明确升级路径。"),
            "陪伴顾问": ("PEER_ADVOCATE", "per_advocate", "陪伴顾问：通过提问了解场景、目标与顾虑，用通俗语言解释产品价值并维护长期关系。"),
        }
        for name, (role_type, persona_id, profile) in persona_profiles.items():
            persona = await db.scalar(select(Persona).where(Persona.name == name))
            if not persona:
                db.add(Persona(id=persona_id, name=name, role_type=role_type, prompt_profile=profile))
            elif not persona.prompt_profile:
                persona.prompt_profile = profile
        if not await db.scalar(select(CsatSurvey)):
            db.add(CsatSurvey(scene="service", title="请为本次服务评分"))
        if not await db.scalar(select(HelpArticle)):
            for item in help_center.DEFAULT_ARTICLES:
                db.add(HelpArticle(**item, created_by="system:seed"))
        await db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.env != "prod":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    await ensure_mongo_indexes()
    await ensure_memory_indexes()


    await ensure_persona_speech_indexes()


    await ensure_retention_ttl_indexes()
    await seed_base()
    await image_startup_check()


    register_default_jobs()
    register_default_purge_handlers()
    stop = asyncio.Event()
    # W7-1：调度循环经执行器抽象驱动，保持既有周期与异常隔离语义
    exec_impl = executor.create_executor(scheduler.snapshot_jobs, float(settings.scheduler_interval)) if settings.scheduler_enabled else None
    task = asyncio.create_task(exec_impl.run_forever(stop), name="salebot-scheduler") if exec_impl else None
    try:
        yield
    finally:
        stop.set()
        # W7-2 优雅停机：先通知在线 WS 客户端，再按 grace 等待 in-flight 调度任务，
        # 最后按固定顺序关闭组件（组件关闭顺序即依赖关闭顺序）。
        try:
            await manager.broadcast(ws_event("system.shutdown", data={"grace_seconds": settings.shutdown_grace_seconds}))
        except Exception as exc:  # noqa: BLE001 - 停机通知失败不阻断后续清理
            logger.warning("shutdown broadcast failed: %s", exc)
        if task:
            await cancel_all([task], CancelPolicy(drain=0.0, grace=float(settings.shutdown_grace_seconds)))
        await deferred.drain(settings.image.shutdown_drain_sec)
        await close_gateway()
        await close_rag_client()
        await engine.dispose()
