"""销售管道看板数据出口（W1-5/W1-6）：阶段聚合 + 漏斗归因。

口径登记：
- 管道阶段数据来自 Mongo ``conversations`` 的 ``phase`` / ``phase_history``，
  停留时长按 ``phase.compute_dwell`` 同一口径（逐线程计算后聚合，当前开放区间计到 now）；
- 「转化」定义：当前阶段处于 VALUE_EXPANSION / HIGH_STAKES / RETENTION
  （已越过首次转化，进入扩展/高价值/留存区段）；
- 漏斗层：触达线程（有候选的 distinct thread）→ 候选总数 → 自动通过 → 人工通过 → 已投递；
  可按 ``prompt_version`` 切片（候选记录携带生成时绑定的 prompt 版本）。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import SalesCandidate
from app.modules.sales.phase import PHASE_LABELS, PHASES, compute_dwell
from app.shared.db import SessionLocal
from app.shared.mongo import collection

CONVERTED_PHASES = {"VALUE_EXPANSION", "HIGH_STAKES", "RETENTION"}


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[middle], 2)
    return round((ordered[middle - 1] + ordered[middle]) / 2, 2)


async def build_pipeline(now: datetime | None = None) -> dict[str, Any]:
    """按六阶段聚合全量销售线程：计数、平均/中位停留、转化数。"""
    now = now or datetime.now(UTC)
    docs = await collection("conversations").find({}, {"phase": 1, "phase_history": 1}).to_list(length=10_000)

    stage_rows: dict[str, dict[str, Any]] = {
        phase: {"count": 0, "dwell": [], "converted": 0} for phase in PHASES
    }
    dwell_totals: dict[str, list[float]] = {phase: [] for phase in PHASES}

    for doc in docs:
        current = doc.get("phase") if doc.get("phase") in PHASES else None
        dwell = compute_dwell(doc.get("phase_history") or [], now=now)["dwell_seconds"]
        for phase, seconds in dwell.items():
            if phase in stage_rows:
                stage_rows[phase]["dwell"].append(seconds)
                dwell_totals[phase].append(seconds)
        if current is None:
            continue
        stage_rows[current]["count"] += 1
        if current in CONVERTED_PHASES:
            stage_rows[current]["converted"] += 1

    stages = []
    for phase in PHASES:
        row = stage_rows[phase]
        dwell_values = row["dwell"]
        stages.append({
            "phase": phase,
            "label": PHASE_LABELS.get(phase, phase),
            "count": row["count"],
            "avg_dwell_seconds": round(sum(dwell_values) / len(dwell_values), 2) if dwell_values else None,
            "median_dwell_seconds": _median(dwell_values),
            "converted_count": row["converted"],
        })
    return {
        "stages": stages,
        "total_threads": len(docs),
        "generated_at": now.isoformat(),
    }


async def build_funnel(prompt_version: str = "") -> dict[str, Any]:
    """候选漏斗：触达 → 候选 → 自动通过 → 人工通过 → 已投递；可按 prompt 版本切片。"""
    async with SessionLocal() as db:
        stmt = select(SalesCandidate)
        if prompt_version:
            stmt = stmt.where(SalesCandidate.prompt_version == prompt_version)
        candidates = (await db.execute(stmt)).scalars().all()

        rows = [
            {
                "thread_id": c.thread_id,
                "approval_mode": c.approval_mode,
                "status": c.status,
                "delivered": bool(c.delivered_message_id),
            }
            for c in candidates
        ]

    reached_threads = len({c.thread_id for c in candidates}) if candidates else 0
    auto_approved = sum(1 for r in rows if r["approval_mode"] == "auto" and r["status"] in {"approved", "delivered"})
    human_approved = sum(1 for r in rows if r["approval_mode"] == "human" and r["status"] in {"approved", "delivered"})
    approved_total = auto_approved + human_approved
    delivered = sum(1 for r in rows if r["delivered"])

    layers = [
        {"key": "reached", "label": "触达线程", "count": reached_threads},
        {"key": "candidates", "label": "生成候选", "count": len(rows)},
        {"key": "approved", "label": "审核通过", "count": approved_total},
        {"key": "delivered", "label": "已投递", "count": delivered},
    ]
    for index, layer in enumerate(layers):
        previous = layers[index - 1]["count"] if index else 0
        layer["rate"] = round(layer["count"] / previous, 4) if index and previous else None
    return {
        "layers": layers,
        "by_approval": {"auto": auto_approved, "human": human_approved},
        "prompt_version": prompt_version,
        "sliced": bool(prompt_version),
        "total_candidates": len(rows),
    }
