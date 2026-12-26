"""客服效率指标（W2-3）：FCR / 首响 / 解决时长 / CSAT 及按坐席切片。

口径登记（与 align-w2-service §三契约一致）：
- FCR = 人工处理且「会话内不同坐席 sender_id 数 ≤ 1」的会话占比
  （无转接即视为一次解决；无 reopen 字段，转接是当前可审计的最强代理）；
- first_response_seconds = 全体会话首条应答（BOT 或坐席）相对会话创建的时延均值；
  human_first_response_seconds 为人工会话坐席首响相对 assigned_at 的均值（附加字段）；
- avg_resolution_seconds = 窗口内 closed 会话 created_at → updated_at 的均值；
- csat_avg = 窗口内服务域 CSAT 评分均值；
- 分母为 0 时返回 None（JSON null），前端展示「—」。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import CsatResponse, ServiceMessage, ServiceSession
from app.shared.db import SessionLocal

WINDOW_MAX_DAYS = 90


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


async def compute_efficiency(days: int = 7) -> dict[str, Any]:
    days = max(1, min(WINDOW_MAX_DAYS, days))
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)

    async with SessionLocal() as db:
        sessions = (
            await db.execute(
                select(ServiceSession)
                .where(ServiceSession.status == "closed", ServiceSession.created_at >= since)
            )
        ).scalars().all()
        session_ids = [s.id for s in sessions]
        messages: dict[str, list[ServiceMessage]] = {}
        if session_ids:
            rows = (
                await db.execute(
                    select(ServiceMessage)
                    .where(ServiceMessage.session_id.in_(session_ids))
                    .order_by(ServiceMessage.seq.asc())
                )
            ).scalars().all()
            for row in rows:
                messages.setdefault(row.session_id, []).append(row)
        csat_rows = (
            await db.execute(select(CsatResponse).where(CsatResponse.domain == "service", CsatResponse.created_at >= since))
        ).scalars().all()

    first_response: list[float] = []
    human_first_response: list[float] = []
    resolution: list[float] = []
    human_handled: list[dict[str, Any]] = []

    for session in sessions:
        msgs = messages.get(session.id, [])
        responders = [m for m in msgs if m.sender_role in {"bot", "agent"}]
        if responders:
            first_response.append(max(0.0, (responders[0].created_at - session.created_at).total_seconds()))
        if session.handoff_at is not None and session.assigned_at is not None:
            agent_msgs = [m for m in msgs if m.sender_role == "agent"]
            if agent_msgs:
                human_first_response.append(max(0.0, (agent_msgs[0].created_at - session.assigned_at).total_seconds()))
            agent_senders = {m.sender_id for m in agent_msgs if m.sender_id}
            human_handled.append({"session_id": session.id, "assignee_id": session.assignee_id or "", "transfer_free": len(agent_senders) <= 1})
        resolution.append(max(0.0, ((session.updated_at or session.created_at) - session.created_at).total_seconds()))

    fcr = None
    if human_handled:
        fcr = round(sum(1 for h in human_handled if h["transfer_free"]) / len(human_handled), 4)

    csat_by_ref = {c.ref_id: c for c in csat_rows}
    csat_scores = [c.score for c in csat_rows]
    by_agent: dict[str, dict[str, Any]] = {}
    for h in human_handled:
        agent_key = h["assignee_id"] or "unassigned"
        bucket = by_agent.setdefault(agent_key, {"agent_id": agent_key, "handled": 0, "transfer_free": 0, "csat_scores": []})
        bucket["handled"] += 1
        if h["transfer_free"]:
            bucket["transfer_free"] += 1
        csat = csat_by_ref.get(h["session_id"])
        if csat is not None:
            bucket["csat_scores"].append(csat.score)

    by_agent_list = []
    for bucket in sorted(by_agent.values(), key=lambda b: -b["handled"]):
        scores = bucket.pop("csat_scores")
        by_agent_list.append({
            "agent_id": bucket["agent_id"],
            "handled": bucket["handled"],
            "fcr": round(bucket["transfer_free"] / bucket["handled"], 4) if bucket["handled"] else None,
            "csat_avg": _avg([float(s) for s in scores]),
        })

    return {
        "days": days,
        "closed_total": len(sessions),
        "fcr": fcr,
        "first_response_seconds": _avg(first_response),
        "human_first_response_seconds": _avg(human_first_response),
        "avg_resolution_seconds": _avg(resolution),
        "csat_avg": _avg([float(s) for s in csat_scores]),
        "by_agent": by_agent_list,
    }
