"""销售六阶段机。

源项目 SaleHelper 的阶段机只做字段透传，没有合法边校验，任何调用方都能把
会话直接写成任意阶段。本模块把阶段收敛为一张显式迁移图：

* ``PHASES`` 定义六个阶段的固定顺序；
* ``ALLOWED`` 定义**合法边**（允许为再谈价、再升级而回退，但不允许跨级跳跃）；
* ``next_phase`` 只沿合法边推进**一步**，让阶段随对话自然演进，而不是每次
  被意图重置；
* ``jump`` 供管理员强制跳转，必须显式声明 ``force``，并写入阶段历史与审计。

阶段是会话级状态，持久化在 Mongo ``conversations`` 文档上，历史追加在
``phase_history`` 数组里，便于复盘「这个客户为什么被判成高风险阶段」。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.modules.sales.guards import phase_graph_config
from app.modules.sales.guards.phase_flow_engine import PhaseFlowEngine
from app.modules.sales.guards.phase_transition_guard import (
    PhaseTransitionResult,
    TransitionContext,
    apply_phase_transition_guards,
    transition_phase,
)
from app.platform import memory
from app.schemas.enums import SalesPhase
from app.shared.errors import DomainError
from app.shared.mongo import collection
from app.shared.ws import manager, ws_event

PHASES: tuple[str, ...] = (
    "ACQUISITION",
    "TRUST_BUILDING",
    "INITIAL_CONVERSION",
    "VALUE_EXPANSION",
    "HIGH_STAKES",
    "RETENTION",
)

_PHASE_TO_SALEHELPER = {phase: SalesPhase(phase) for phase in PHASES}
_flow_engine = PhaseFlowEngine()

PHASE_LABELS: dict[str, str] = {
    "ACQUISITION": "获客",
    "TRUST_BUILDING": "建立信任",
    "INITIAL_CONVERSION": "首次转化",
    "VALUE_EXPANSION": "价值扩展",
    "HIGH_STAKES": "高风险决策",
    "RETENTION": "留存复购",
}

def _build_allowed() -> dict[str, tuple[str, ...]]:
    """以 `VALID_TRANSITIONS` 为唯一真相源派生（另保留高风险意图直达 HIGH_STAKES 入口）。"""
    from app.modules.sales.guards.phase_transition_guard import VALID_TRANSITIONS


    result: dict[str, list[str]] = {p.value: [] for p in SalesPhase}
    for src, dst in sorted(VALID_TRANSITIONS, key=lambda pair: (pair[0].value, pair[1].value)):
        if dst.value == "HIGH_STAKES" or (dst.value == "RETENTION" and src.value == "ACQUISITION"):
            continue
        result[src.value].append(dst.value)
    for src in ("TRUST_BUILDING", "INITIAL_CONVERSION", "VALUE_EXPANSION"):
        result[src].append("HIGH_STAKES")
    result["HIGH_STAKES"] = ["RETENTION"]
    result["RETENTION"] = []
    return {k: tuple(v) for k, v in result.items()}


ALLOWED: dict[str, tuple[str, ...]] = _build_allowed()

# W1-2：登记内置默认图（phase_graph_config 已随模块导入）
phase_graph_config.set_builtin(ALLOWED)

# 高风险意图直接落在 HIGH_STAKES；其余意图按当前阶段就地推进，避免回退。
HIGH_STAKES_INTENTS = {"complaint", "refund", "human", "legal"}

RETENTION_WORDS = ("续费", "复购", "再次购买", "升级套餐", "长期合作")

PHASE_JUMP_MESSAGE = "phase.jump"


def normalize(phase: str | None) -> str:
    return phase if phase in PHASES else PHASES[0]


def allowed_next(phase: str | None) -> list[str]:
    _maybe_refresh_graph()
    return list(ALLOWED[normalize(phase)])


def target_for_intent(intent: str, text: str, current: str | None = None) -> str:
    current = normalize(current)
    if any(word in text for word in RETENTION_WORDS) or intent == "renewal":
        return "RETENTION"
    if intent in HIGH_STAKES_INTENTS:
        return "HIGH_STAKES"
    if intent == "price":
        return "INITIAL_CONVERSION" if current in {"ACQUISITION", "TRUST_BUILDING"} else current
    if intent == "sales":
        return "VALUE_EXPANSION" if current in {"ACQUISITION", "TRUST_BUILDING", "INITIAL_CONVERSION"} else current
    if intent in {"greeting", "general", "shipping"}:
        return "TRUST_BUILDING" if current == "ACQUISITION" else current
    return current


def _shortest_next(current: str, target: str) -> str | None:
    """返回 current → target 最短合法路径上的第一步；不可达返回 None。"""
    _maybe_refresh_graph()
    current = normalize(current)
    target = normalize(target)
    if current == target:
        return current
    queue: list[tuple[str, list[str]]] = [(current, [current])]
    seen = {current}
    while queue:
        node, path = queue.pop(0)
        for nxt in ALLOWED[node]:
            if nxt in seen:
                continue
            if nxt == target:
                return path[1] if len(path) > 1 else nxt
            seen.add(nxt)
            queue.append((nxt, [*path, nxt]))
    return None


def next_phase(current: str | None, intent: str, text: str = "") -> tuple[str, str]:
    """按意图沿合法边推进一步，返回 (新阶段, 目标阶段)。

    不可达时保持当前阶段，避免把会话推到一个没有语义依据的状态。
    """
    current = normalize(current)
    target = target_for_intent(intent, text, current)
    step = _shortest_next(current, target)
    return (step or current), target


def can_transition(current: str | None, target: str) -> bool:
    _maybe_refresh_graph()
    return normalize(target) in ALLOWED[normalize(current)]


def _maybe_refresh_graph() -> None:
    """TTL 过期后在运行事件循环里异步热刷新（同步上下文静默跳过）。"""
    import asyncio

    if not phase_graph_config.is_stale():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(phase_graph_config.reload_graph(force=True))


def evaluate_transition(
    *,
    previous: str | None,
    proposed: str | None,
    role_type: str = "PEER_ADVOCATE",
    primary_intent: str = "general",
    completed_actions: dict[str, Any] | None = None,
    manual_override: bool = False,
    user_profile: dict[str, Any] | None = None,
) -> PhaseTransitionResult:
    """调用 SaleHelper 移植的守卫链，返回最终阶段与各守卫标志。"""
    proposed_enum = _PHASE_TO_SALEHELPER.get(normalize(proposed))
    return apply_phase_transition_guards(
        previous_phase=normalize(previous),
        strategist_phase=proposed_enum,
        role_type=role_type,
        effective_actions=completed_actions or {},
        primary_intent=primary_intent,
        manual_override=manual_override,
        user_profile=user_profile or {},
    )


def stage_patterns(phase: str | None, role_type: str = "PRIMARY_ADVISOR") -> str:
    """从 SaleHelper 阶段流 YAML 提取当前阶段的话术模式与动作契约。"""
    data = _flow_engine.get_available_patterns(normalize(phase), role_type)
    if isinstance(data, dict):
        return "\n".join(f"- {k}: {v}" for k, v in list(data.items())[:6])
    return str(data or "")


async def phase_of(thread_id: str) -> str:
    doc = await collection("conversations").find_one({"thread_id": thread_id}, {"phase": 1})
    return normalize((doc or {}).get("phase"))


async def record_transition(
    thread_id: str,
    previous: str | None,
    current: str,
    *,
    reason: str,
    source: str,
    actor_id: str = "",
    target: str = "",
    account_id: str = "",
) -> dict[str, Any]:
    """写入阶段迁移；幂等（阶段未变化时不写历史）。"""
    previous = normalize(previous)
    current = normalize(current)
    if previous == current:
        return {"thread_id": thread_id, "phase": current, "changed": False}
    entry = {
        "from": previous,
        "to": current,
        "target": target or current,
        "reason": reason,
        "source": source,
        "actor_id": actor_id,
        "at": datetime.now(UTC).isoformat(),
    }
    await collection("conversations").update_one(
        {"thread_id": thread_id},
        {
            "$set": {"phase": current, "phase_updated_at": entry["at"]},
            "$push": {"phase_history": entry},
        },
    )
    await manager.send_account(
        account_id or (thread_id.removeprefix("customer:") if thread_id.startswith("customer:") else ""),
        ws_event("phase.changed", "sales", {"thread_id": thread_id, "from": previous, "to": current}, ref={"thread_id": thread_id}),
    )
    await memory.record_event(
        domain="sales",
        ref_id=thread_id,
        account_id=account_id,
        event_type="phase_changed",
        content=f"{PHASE_LABELS.get(previous, previous)} → {PHASE_LABELS.get(current, current)}",
        payload={"from": previous, "to": current, "reason": reason, "source": source, "target": target},
        actor_role="system",
    )
    return {"thread_id": thread_id, "phase": current, "previous_phase": previous, "changed": True}


async def jump(
    thread_id: str,
    target: str,
    *,
    reason: str,
    actor_id: str,
    force: bool = False,
) -> dict[str, Any]:
    """管理员强制跳转。非相邻阶段必须显式 force。"""
    if target not in PHASES:
        raise DomainError("PHASE_INVALID", f"未知阶段 {target}", 422, {"phases": list(PHASES)})
    if not reason.strip():
        raise DomainError("VALIDATION_ERROR", "阶段跳转必须填写原因", 422)
    current = await phase_of(thread_id)
    doc = await collection("conversations").find_one({"thread_id": thread_id}, {"account_id": 1}) or {}
    if target == current:
        return {"thread_id": thread_id, "phase": current, "previous_phase": current, "changed": False}
    guard_result = transition_phase(
        normalize(current),
        _PHASE_TO_SALEHELPER[target],
        TransitionContext(completed_actions={}, primary_intent="general", role_type="PRIMARY_ADVISOR", manual_override=force),
    )
    if not guard_result.allowed:
        raise DomainError(
            "PHASE_TRANSITION_INVALID",
            f"阶段不能从 {current} 直接跳到 {target}（{guard_result.reason}）",
            409,
            {"current": current, "target": target, "allowed": allowed_next(current), "guard_reason": guard_result.reason, "forceable": True},
        )
    effective_target = guard_result.phase.value
    result = await record_transition(
        thread_id,
        current,
        effective_target,
        reason=reason.strip(),
        source="admin_force" if force else "admin",
        actor_id=actor_id,
        target=target,
        account_id=doc.get("account_id", ""),
    )
    await collection("sales_messages").insert_one(
        {
            "msg_id": f"msg_phase_{int(datetime.now(UTC).timestamp() * 1000)}",
            "thread_id": thread_id,
            "type": "system",
            "subtype": PHASE_JUMP_MESSAGE,
            "content": f"阶段调整为 {PHASE_LABELS.get(target, target)}：{reason.strip()}",
            "created_at": datetime.now(UTC).isoformat(),
            "actor_id": actor_id,
        }
    )
    return {**result, "forced": force and not can_transition(current, target)}


async def history(thread_id: str, limit: int = 50) -> dict[str, Any]:
    doc = await collection("conversations").find_one({"thread_id": thread_id}, {"phase": 1, "phase_history": 1})
    if not doc:
        return {"thread_id": thread_id, "phase": PHASES[0], "history": [], "allowed_next": allowed_next(PHASES[0])}
    entries = (doc.get("phase_history") or [])[-limit:]
    phase = normalize(doc.get("phase"))
    return {
        "thread_id": thread_id,
        "phase": phase,
        "phase_label": PHASE_LABELS.get(phase, phase),
        "allowed_next": allowed_next(phase),
        "history": entries,
    }


# ---------- W1-4 阶段停留时长统计 ----------


def compute_dwell(phase_history: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    """按 phase_history 计算各阶段累计停留秒数与当前阶段进入时刻。

    口径：每条 history 记录的 ``target`` 阶段占用从该记录 ``at`` 到下一记录 ``at``
    的区间；最后一条开放区间计到 ``now``（调用方按需传入会话关闭时间或当前时间）。
    无法解析的时间戳跳过该区间（不中断整体统计）。
    """
    now = now or datetime.now(UTC)
    dwell: dict[str, float] = {}
    entered_at: dict[str, str] = {}
    parsed: list[tuple[datetime, str]] = []
    for entry in phase_history or []:
        raw_at = str(entry.get("at") or "")
        target = str(entry.get("target") or "")
        if not target:
            continue
        try:
            ts = datetime.fromisoformat(raw_at.replace("Z", "+00:00"))
        except ValueError:
            continue
        parsed.append((ts, target))
        entered_at.setdefault(target, raw_at)
    for index, (ts, target) in enumerate(parsed):
        end = parsed[index + 1][0] if index + 1 < len(parsed) else now
        seconds = max(0.0, (end - ts).total_seconds())
        dwell[target] = round(dwell.get(target, 0.0) + seconds, 3)
    current = parsed[-1][1] if parsed else ""
    return {
        "dwell_seconds": dwell,
        "current_phase": current,
        "current_entered_at": entered_at.get(current, ""),
        "per_phase_entered_at": entered_at,
    }


async def dwell_for_thread(thread_id: str, now: datetime | None = None) -> dict[str, Any]:
    """读取会话 phase_history 并计算停留时长（管道看板数据源，W1-4）。"""
    doc = await collection("conversations").find_one({"thread_id": thread_id}, {"phase_history": 1})
    return compute_dwell((doc or {}).get("phase_history") or [], now=now)
