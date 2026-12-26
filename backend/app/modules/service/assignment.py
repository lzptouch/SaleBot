"""客服分配策略。

KAiSupport 的分配是「每秒扫队列头部 + load/idle/decline 加权 + jitter」，
SaleBot 早期版本退化成「第一个在线且未满负荷的客服」，既不公平也无法解释。
本模块把选择过程显式化：

* ``load``：当前进行中会话数 / 并发上限，越空闲得分越高；
* ``idle``：距离上次被分配的时间，久未接单者优先，避免「忙的忙死、闲的闲死」；
* ``decline``：历史拒接次数，拒接越多排序越靠后；
* ``jitter``：小随机扰动，打破同分僵局，避免所有请求都压到同一个客服。

每次分配把**全部候选的分项分**写进 ``assignment_records``，并标注策略版本，
便于复盘「为什么这单给了 A 而不是 B」。策略本身存在配置中心，可在线调整。
"""

from __future__ import annotations

import json
import random
import time
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Account, AssignmentRecord, HandoffTask, QueueEntry, ServiceSession
from app.shared.db import SessionLocal, iso_utc, utcnow
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client

STRATEGY_KEY = "assignment.strategy"
POLICY_VERSION = "v2-weighted"
DEFAULT_STRATEGY: dict[str, float] = {
    "load_weight": 0.5,
    "idle_weight": 0.3,
    "decline_weight": 0.2,
    "jitter": 0.05,
    "idle_cap_seconds": 600,
}


def _coerce_strategy(raw: dict[str, Any] | None) -> dict[str, float]:
    strategy = dict(DEFAULT_STRATEGY)
    for key in DEFAULT_STRATEGY:
        if raw and key in raw:
            try:
                value = float(raw[key])
            except (TypeError, ValueError):
                continue
            if key == "jitter":
                strategy[key] = min(max(value, 0.0), 0.5)
            elif key == "idle_cap_seconds":
                strategy[key] = min(max(value, 30.0), 7200.0)
            else:
                strategy[key] = min(max(value, 0.0), 1.0)
    weights = strategy["load_weight"] + strategy["idle_weight"] + strategy["decline_weight"]
    if weights <= 0:
        raise DomainError("ASSIGNMENT_STRATEGY_INVALID", "三项权重之和必须大于 0", 422)
    return strategy


async def load_strategy() -> dict[str, Any]:
    from app.bootstrap.models import SystemConfig


    async with SessionLocal() as db:
        config = await db.get(SystemConfig, STRATEGY_KEY)
    if not config:
        return {"strategy": dict(DEFAULT_STRATEGY), "version": 0, "policy_version": POLICY_VERSION}
    try:
        parsed = json.loads(config.config_value)
    except json.JSONDecodeError:
        parsed = {}
    return {
        "strategy": _coerce_strategy(parsed),
        "version": config.version,
        "policy_version": POLICY_VERSION,
    }


async def save_strategy(payload: dict[str, Any], actor_id: str) -> dict[str, Any]:
    from app.bootstrap.models import SystemConfig


    strategy = _coerce_strategy(payload)
    async with SessionLocal() as db:
        config = await db.get(SystemConfig, STRATEGY_KEY)
        if config:
            if payload.get("version") is not None and int(payload["version"]) != config.version:
                raise DomainError("CONFIG_VERSION_CONFLICT", "策略已被他人更新，请刷新后重试", 409)
            config.config_value = json.dumps(strategy, ensure_ascii=False)
            config.version += 1
            config.updated_by = actor_id
        else:
            config = SystemConfig(
                config_key=STRATEGY_KEY,
                config_value=json.dumps(strategy, ensure_ascii=False),
                category="service",
                description="客服分配权重",
                version=1,
                updated_by=actor_id,
            )
            db.add(config)
        await db.commit()
        await db.refresh(config)
        return {"strategy": strategy, "version": config.version, "policy_version": POLICY_VERSION}


async def _idle_seconds(agent_id: str) -> float:
    raw = await redis_client.get(f"agent:last_assign:{agent_id}")
    if not raw:
        return DEFAULT_STRATEGY["idle_cap_seconds"]
    try:
        return max(0.0, time.time() - float(raw))
    except (TypeError, ValueError):
        return DEFAULT_STRATEGY["idle_cap_seconds"]


def _score(load: int, capacity: int, idle_seconds: float, decline: int, strategy: dict[str, float]) -> dict[str, Any]:
    capacity = max(1, capacity)
    load_score = max(0.0, 1 - load / capacity)
    idle_score = min(1.0, idle_seconds / max(1.0, strategy["idle_cap_seconds"]))
    decline_score = 1.0 / (1.0 + max(0, decline))
    base = (
        strategy["load_weight"] * load_score
        + strategy["idle_weight"] * idle_score
        + strategy["decline_weight"] * decline_score
    )
    jitter_value = random.uniform(0.0, strategy["jitter"])
    return {
        "load": load,
        "capacity": capacity,
        "idle_seconds": round(idle_seconds, 1),
        "decline_count": decline,
        "load_score": round(load_score, 4),
        "idle_score": round(idle_score, 4),
        "decline_score": round(decline_score, 4),
        "jitter": round(jitter_value, 4),
        "score": round(base + jitter_value, 4),
    }


async def candidates(exclude: set[str] | None = None) -> list[dict[str, Any]]:
    """返回所有在线且未满负荷客服的打分明细，按分数降序（负载与 Redis 占容同口径）。"""
    from app.modules.service.pool import pool_service


    excluded = exclude or set()
    strategy_info = await load_strategy()
    strategy = strategy_info["strategy"]
    online_rows = {row["agent_id"]: row for row in await pool_service.list_online()}
    async with SessionLocal() as db:
        agents = (await db.execute(select(Account).where(Account.primary_role == "agent", Account.status == 1))).scalars().all()
        output: list[dict[str, Any]] = []
        for agent in agents:
            if agent.id in excluded or agent.id not in online_rows:
                continue
            if await redis_client.exists(f"salebot:agents:decline:{agent.id}"):
                continue
            load = int(online_rows[agent.id].get("current_load") or 0)
            if load >= agent.max_concurrent:
                continue
            scored = _score(load, agent.max_concurrent, await _idle_seconds(agent.id), agent.decline_count, strategy)
            output.append({"agent": agent, "agent_id": agent.id, **scored})
    output.sort(key=lambda item: item["score"], reverse=True)
    return output


async def select_agent(exclude: set[str] | None = None) -> tuple[Account | None, list[dict[str, Any]], dict[str, Any]]:
    strategy_info = await load_strategy()
    scored = await candidates(exclude=exclude)
    if not scored:
        return None, [], strategy_info
    best = scored[0]
    await redis_client.set(f"agent:last_assign:{best['agent_id']}", str(time.time()))
    return best["agent"], scored, strategy_info


async def load_overview() -> list[dict[str, Any]]:
    from app.modules.service.pool import pool_service


    strategy_info = await load_strategy()
    strategy = strategy_info["strategy"]
    online_rows = {row["agent_id"]: row for row in await pool_service.list_online()}
    async with SessionLocal() as db:
        agents = (await db.execute(select(Account).where(Account.primary_role == "agent", Account.status == 1))).scalars().all()
        output = []
        for agent in agents:
            row = online_rows.get(agent.id)
            active = await db.scalar(
                select(func.count()).select_from(ServiceSession).where(
                    ServiceSession.assignee_id == agent.id,
                    ServiceSession.status == "active",
                    ServiceSession.stage.in_(["team", "closing"]),
                )
            )
            load = int(row["current_load"]) if row and row.get("current_load") is not None else int(active or 0)
            scored = _score(load, agent.max_concurrent, await _idle_seconds(agent.id), agent.decline_count, strategy)
            output.append({
                "agent_id": agent.id,
                "display_name": agent.display_name,
                "status": agent.status,
                "presence": row.get("presence", "offline") if row else "offline",
                **scored,
            })
    return output


async def records(limit: int = 50, result: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(AssignmentRecord)
        if result:
            stmt = stmt.where(AssignmentRecord.result == result)
        rows = (await db.execute(stmt.order_by(AssignmentRecord.created_at.desc()).limit(min(limit, 200)))).scalars().all()
        output = []
        for row in rows:
            output.append({
                "id": row.id,
                "task_id": row.task_id,
                "candidates": row.candidates,
                "scores": row.scores,
                "policy_version": row.policy_version,
                "mode": row.mode,
                "result": row.result,
                "reason": row.reason,
                "operator_id": row.operator_id,
                "created_at": iso_utc(row.created_at),
            })
        return output


async def stats() -> dict[str, Any]:
    async with SessionLocal() as db:
        rows = (await db.execute(
            select(AssignmentRecord.result, AssignmentRecord.mode, func.count()).group_by(AssignmentRecord.result, AssignmentRecord.mode)
        )).all()
        by_result: dict[str, int] = {}
        by_mode: dict[str, int] = {}
        for result, mode, count in rows:
            by_result[result] = by_result.get(result, 0) + count
            by_mode[mode] = by_mode.get(mode, 0) + count
        total = sum(by_result.values())
        accepted = by_result.get("accepted", 0)
        return {
            "total": total,
            "by_result": by_result,
            "by_mode": by_mode,
            "accept_rate": round(accepted / total, 4) if total else 0,
            "policy_version": POLICY_VERSION,
        }


async def reassign(session_id: str, target_id: str, operator: Account) -> dict[str, Any]:
    from app.modules.service.pool import pool_service


    occupied = False
    async with SessionLocal() as db:
        session = await db.get(ServiceSession, session_id)
        if not session:
            raise DomainError("SERVICE_SESSION_NOT_FOUND", "会话不存在", 404)
        target = await db.get(Account, target_id)
        if not target or "agent" not in target.roles or target.status != 1 or not await pool_service.is_online(target_id):
            raise DomainError("HANDOFF_NO_AGENT", "目标客服不可用或不在线", 409)
        task = await db.scalar(
            select(HandoffTask).where(
                HandoffTask.domain == "service",
                HandoffTask.ref_id == session_id,
                HandoffTask.status.in_(["queued", "pending", "assigned", "accepted"]),
            )
        )
        if not task:
            raise DomainError("HANDOFF_NOT_FOUND", "会话没有进行中的转人工任务", 409)
        previous = task.assignee_id
        if previous != target_id and await pool_service.try_occupy_agent_capacity(target_id) < 0:
            raise DomainError("HANDOFF_NO_AGENT", "目标客服并发已达上限", 409)
        occupied = previous != target_id
        try:
            task.assignee_id = target_id
            task.status = "accepted"
            task.assigned_at = task.assigned_at or utcnow()
            task.accepted_at = utcnow()
            session.assignee_id = target_id
            session.stage = "team"
            session.assigned_at = utcnow()
            queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
            if queue:
                queue.status = "assigned"
                queue.assignee_id = target_id
                queue.assign_time = utcnow()
            db.add(AssignmentRecord(
                task_id=task.id,
                candidates=[target_id],
                scores={"mode": "manual", "previous_assignee": previous},
                policy_version=POLICY_VERSION,
                mode="manual",
                result="accepted",
                reason="管理员改派",
                operator_id=operator.id,
            ))
            await db.commit()
        except Exception:
            if occupied:
                await pool_service.release_agent_capacity(target_id)
            raise
        if previous and previous != target_id:
            await pool_service.release_agent_capacity(previous)
        await redis_client.set(f"agent:last_assign:{target_id}", str(time.time()))
        return {"session_id": session_id, "task_id": task.id, "assignee_id": target_id, "previous_assignee": previous}
