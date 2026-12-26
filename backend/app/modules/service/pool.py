"""客服池服务（移植自 KAiSupport `pool_service.py`）。

保留原实现的关键机制与缺陷修复：

1. `agents:online:{aid}` Hash（presence / current_load / last_heartbeat）
   + `agents:online:by_load` ZSet（score = max - load）；
2. 心跳在 key 不存在时自动重建在线态，避免 TTL 过期后永久无法恢复；
3. 显式离线直接删除 key，而非写入 presence=offline（防止阻断自愈）；
4. Lua 原子占用容量，满负荷返回 -1；
5. 分配互斥锁 `queue:lock:{task_id}` + 队列 ZSet `queue:{name}`；
6. 心跳超时自动离线，名下活跃会话回池并重新入队（同步回写 ZSet）。
"""

from __future__ import annotations

import sys
import time
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Account, HandoffEvent, HandoffTask, QueueEntry, ServiceSession
from app.shared.config import settings
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.redis_client import redis_client
from app.shared.ws import manager, ws_event

logger = get_logger(__name__)

AGENT_ONLINE_TTL = 120
QUEUE_PREFIX = "salebot:queue"
AGENT_KEY_PREFIX = "salebot:agents:online"


def agent_key(agent_id: str) -> str:
    return f"{AGENT_KEY_PREFIX}:{agent_id}"


def score_for(priority: int = 100, priority_score: float = 100.0) -> float:
    return float(priority) * 1e13 + float(priority_score)


class PoolService:
    async def set_presence(self, agent_id: str, presence: str) -> dict[str, Any]:
        if presence not in {"online", "busy", "away", "offline"}:
            raise DomainError("VALIDATION_ERROR", "非法的在线状态", 422)
        async with SessionLocal() as db:
            account = await db.get(Account, agent_id)
            if not account or account.status != 1:
                raise DomainError("ACCOUNT_DISABLED", "账号不存在或已停用", 403)
            max_c = account.max_concurrent
        r = redis_client
        if presence == "offline":
            await self.force_offline(agent_id)
            return {"agent_id": agent_id, "presence": "offline"}
        raw_load = await r.hget(agent_key(agent_id), "current_load")
        await r.hset(agent_key(agent_id), mapping={
            "presence": presence,
            "current_load": raw_load if raw_load is not None else "0",
            "last_heartbeat": int(time.time()),
        })
        await r.expire(agent_key(agent_id), AGENT_ONLINE_TTL)
        load = int(raw_load or 0)
        if presence == "online":
            await r.zadd(f"{AGENT_KEY_PREFIX}:by_load", {agent_id: max(0, max_c - load)})
        else:
            await r.zrem(f"{AGENT_KEY_PREFIX}:by_load", agent_id)
        if presence == "online":
            await self.dispatch_queued()
        return {"agent_id": agent_id, "presence": presence}

    async def heartbeat(self, agent_id: str) -> dict[str, Any]:
        r = redis_client
        recreated = False
        if not await r.exists(agent_key(agent_id)):
            await self.set_presence(agent_id, "online")
            recreated = True
        await r.hset(agent_key(agent_id), "last_heartbeat", int(time.time()))
        await r.expire(agent_key(agent_id), AGENT_ONLINE_TTL)
        return {"ok": True, "presence": "online", "recreated": recreated, "ttl": AGENT_ONLINE_TTL}

    async def force_offline(self, agent_id: str) -> None:
        r = redis_client
        await r.delete(agent_key(agent_id))
        await r.zrem(f"{AGENT_KEY_PREFIX}:by_load", agent_id)

    async def is_online(self, agent_id: str) -> bool:
        return bool(await redis_client.zscore(f"{AGENT_KEY_PREFIX}:by_load", agent_id) is not None)

    async def list_online(self) -> list[dict[str, Any]]:
        r = redis_client
        ids = await r.zrange(f"{AGENT_KEY_PREFIX}:by_load", 0, -1)
        out = []
        for aid in ids:
            data = await r.hgetall(agent_key(aid))
            out.append({"agent_id": aid, **data})
        return out

    async def _capacity(self, agent_id: str) -> tuple[int, int]:
        raw = await redis_client.hget(agent_key(agent_id), "current_load")
        async with SessionLocal() as db:
            account = await db.get(Account, agent_id)
        return int(raw or 0), (account.max_concurrent if account else 3)

    async def _write_capacity(self, agent_id: str, load: int, max_c: int) -> None:
        r = redis_client
        load = max(0, load)
        if await r.exists(agent_key(agent_id)):
            await r.hset(agent_key(agent_id), "current_load", load)
        await r.zadd(f"{AGENT_KEY_PREFIX}:by_load", {agent_id: max(0, max_c - load)})

    async def try_occupy_agent_capacity(self, agent_id: str) -> int:
        _, max_c = await self._capacity(agent_id)
        r = redis_client
        if not await r.exists(agent_key(agent_id)):
            return -1
        script = (
            "local cur=tonumber(redis.call('HGET',KEYS[1],'current_load') or '0');"
            "local max=tonumber(ARGV[1]);"
            "if cur >= max then return -1 end;"
            "return redis.call('HINCRBY',KEYS[1],'current_load',1);"
        )
        new_load = int(await r.eval(script, 1, agent_key(agent_id), max_c))
        if new_load < 0:
            return -1
        await self._write_capacity(agent_id, new_load, max_c)
        return new_load

    async def release_agent_capacity(self, agent_id: str) -> int:
        if not agent_id or not await redis_client.exists(agent_key(agent_id)):
            return 0
        load, max_c = await self._capacity(agent_id)
        load = max(0, load - 1)
        await self._write_capacity(agent_id, load, max_c)
        return load

    async def enqueue(self, task: HandoffTask, queue: QueueEntry) -> None:
        await redis_client.zadd(
            f"{QUEUE_PREFIX}:{queue.queue_name}",
            {task.id: score_for(queue.priority, queue.priority_score)},
        )

    async def dequeue(self, task_id: str, queue_name: str = "default") -> None:
        await redis_client.zrem(f"{QUEUE_PREFIX}:{queue_name}", task_id)

    async def commit_assignment(self, task: HandoffTask, agent: Account, *, mode: str = "auto_accept") -> bool:
        """互斥锁 → 原子预占容量 → MySQL 落库 → 出队 → 事件与推送。"""
        r = redis_client
        lock_key = f"{QUEUE_PREFIX}:lock:{task.id}"
        if not await r.set(lock_key, "1", ex=60, nx=True):
            return False
        occupied = False
        try:
            if await self.try_occupy_agent_capacity(agent.id) < 0:
                return False
            occupied = True
            now = utcnow()
            deadline = now + timedelta(seconds=settings.agent_accept_timeout) if mode == "confirm_accept" else None
            async with SessionLocal() as db:
                locked_task = await db.get(HandoffTask, task.id)
                if not locked_task or locked_task.status not in {"queued", "pending", "assigned"}:
                    raise DomainError("HANDOFF_ALREADY_ACCEPTED", "任务状态已变更，取消本次分配", 409)
                locked_task.status = "assigned" if mode == "confirm_accept" else "accepted"
                locked_task.assignee_id = agent.id
                locked_task.assigned_at = now
                locked_task.accepted_at = None if mode == "confirm_accept" else now
                queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
                if queue:
                    queue.status = "assigned"
                    queue.assignee_id = agent.id
                    queue.assign_time = now
                    queue.accept_deadline = deadline
                if locked_task.domain == "service":
                    session = await db.get(ServiceSession, locked_task.ref_id)
                    if session:
                        session.stage = "transferring" if mode == "confirm_accept" else "team"
                        session.assignee_id = agent.id
                        session.assigned_at = now
                db.add(HandoffEvent(
                    task_id=task.id,
                    event_type="assigned",
                    payload={"agent_id": agent.id, "mode": mode, "score": task.extra.get("score") if task.extra else None},
                    operator_role="system",
                    operator_id="",
                ))
                await db.commit()
            await self.dequeue(task.id)
            await manager.send_account(agent.id, ws_event("agent.assigned", task.domain, {"task_id": task.id, "ref_id": task.ref_id, "mode": mode}))
            await manager.send_account(task.account_id, ws_event("handoff.updated", task.domain, {"task_id": task.id, "status": locked_task.status, "agent_id": agent.id}))
            return True
        except Exception:
            if occupied:
                await self.release_agent_capacity(agent.id)
            if isinstance(sys.exc_info()[1], DomainError):
                return False
            raise
        finally:
            await r.delete(lock_key)

    async def reclaim_expired_accept(self) -> dict[str, int]:
        """回收超过 accept_deadline 仍未接单的分配，释放容量并回池。"""
        now = utcnow()
        reclaimed = 0
        async with SessionLocal() as db:
            rows = (
                await db.execute(
                    select(QueueEntry).where(
                        QueueEntry.status == "assigned",
                        QueueEntry.accept_deadline.is_not(None),
                        QueueEntry.accept_deadline < now,
                    )
                )
            ).scalars().all()
            for q in rows:
                task = await db.get(HandoffTask, q.task_id)
                if task and task.status == "assigned" and task.assignee_id:
                    await self.release_agent_capacity(task.assignee_id)
                    if task.domain == "service":
                        session = await db.get(ServiceSession, task.ref_id)
                        if session and session.assignee_id == task.assignee_id:
                            session.assignee_id = ""
                            session.stage = "transferring"
                    task.status = "queued"
                    task.assignee_id = ""
                    q.status = "waiting"
                    q.assignee_id = ""
                    q.accept_deadline = None
                    reclaimed += 1
            await db.commit()
        if reclaimed:
            await self.dispatch_queued()
        return {"reclaimed": reclaimed}

    async def reconcile_capacity(self) -> dict[str, int]:
        """以 MySQL 活跃人工会话数校准 Redis current_load，消除历史泄漏。"""
        from app.bootstrap.models import ServiceSession


        fixed = 0
        async with SessionLocal() as db:
            rows = await db.execute(
                select(ServiceSession.assignee_id, func.count())
                .where(
                    ServiceSession.status == "active",
                    ServiceSession.assignee_id != "",
                    ServiceSession.stage.in_(["team", "closing", "transferring"]),
                )
                .group_by(ServiceSession.assignee_id)
            )
            active_map = {aid: int(cnt) for aid, cnt in rows.all() if aid}
        online = await self.list_online()
        for item in online:
            aid = item["agent_id"]
            expected = active_map.get(aid, 0)
            _, max_c = await self._capacity(aid)
            if int(item.get("current_load") or 0) != expected:
                await self._write_capacity(aid, expected, max_c)
                fixed += 1
        return {"checked": len(online), "fixed": fixed}

    async def sweep_offline_agents(self) -> dict[str, int]:
        """心跳超时的客服置离线，名下活跃会话回池重排。"""
        r = redis_client
        cutoff = int(time.time()) - AGENT_ONLINE_TTL
        stale: list[str] = []
        async for key in r.scan_iter(match=f"{AGENT_KEY_PREFIX}:*", count=200):
            k = key if isinstance(key, str) else key.decode()
            if k.endswith(":by_load"):
                continue
            hb = await r.hget(k, "last_heartbeat")
            if hb is None or int(hb) < cutoff:
                stale.append(k.split(":")[-1])
        requeued = 0
        for aid in stale:
            try:
                await self.force_offline(aid)
                async with SessionLocal() as db:
                    sessions = (await db.execute(
                        select(ServiceSession).where(ServiceSession.assignee_id == aid, ServiceSession.status == "active")
                    )).scalars().all()
                    for session in sessions:
                        task = await db.scalar(
                            select(HandoffTask).where(
                                HandoffTask.domain == "service",
                                HandoffTask.ref_id == session.id,
                                HandoffTask.status.in_(["assigned", "accepted"]),
                            )
                        )
                        if task:
                            task.status = "queued"
                            task.assignee_id = ""
                            queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
                            if queue:
                                queue.status = "waiting"
                                queue.assignee_id = ""
                                await self.enqueue(task, queue)
                        session.stage = "transferring"
                        session.assignee_id = ""
                        db.add(HandoffEvent(task_id=task.id if task else "", event_type="reclaim", payload={"agent_id": aid, "reason": "agent_offline"}, operator_role="system", operator_id=""))
                        requeued += 1
                    await db.commit()
            except Exception as exc:
                logger.warning("sweep agent %s failed: %s", aid, exc)
        return {"offline_agents": len(stale), "requeued": requeued}

    async def dispatch_queued(self) -> int:
        """客服上线或释放容量后，按 ZSet 分数从低到高补充分配排队任务。"""
        from app.modules.service import assignment


        r = redis_client
        task_ids = await r.zrange(f"{QUEUE_PREFIX}:default", 0, 9)
        if not task_ids:
            async with SessionLocal() as db:
                rows = (await db.execute(select(QueueEntry).where(QueueEntry.status == "waiting").order_by(QueueEntry.enqueue_time).limit(10))).scalars().all()
                for q in rows:
                    task = await db.get(HandoffTask, q.task_id)
                    if task:
                        await self.enqueue(task, q)
            task_ids = await r.zrange(f"{QUEUE_PREFIX}:default", 0, 9)
        assigned = 0
        for task_id in task_ids:
            async with SessionLocal() as db:
                task = await db.get(HandoffTask, task_id)
                if not task or task.status not in {"queued", "pending"}:
                    await self.dequeue(task_id)
                    continue
            excluded: set[str] = set()
            for _attempt in range(5):
                selected, scored, _ = await assignment.select_agent(exclude=excluded)
                if not selected:
                    break
                if await self.commit_assignment(task, selected):
                    assigned += 1
                    async with SessionLocal() as db:
                        locked = await db.get(HandoffTask, task_id)
                        if locked and scored:
                            locked.extra = {**(locked.extra or {}), "score": scored[0]["score"], "candidates": len(scored)}
                            await db.commit()
                    break
                excluded.add(selected.id)
        return assigned


pool_service = PoolService()
