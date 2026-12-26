"""阶段迁移表外置配置（W1-2/W1-3）：SystemConfig 热更新 + 内置默认兜底。

规则：
- 代码内 ``VALID_TRANSITIONS`` 派生的图是**内置默认**（启动快照，不可变）；
- 外置配置存 ``SystemConfig.sales.phase_graph``（JSON：{src: [dst, ...]}），
  必须 ⊇ 内置默认边（只允许新增边，不允许删除内置边——防止把守卫体系改没）；
- 读取带 15s TTL，管理端 PUT 后立即强制刷新，无需重启；
- 外置配置非法时回退内置默认并记录错误（可用性优先，PUT 端点做严格 422 校验）。
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.bootstrap.models import SystemConfig
from app.schemas.enums import SalesPhase
from app.shared.db import SessionLocal
from app.shared.errors import DomainError

logger = logging.getLogger("salebot.phase_graph")

CONFIG_KEY = "sales.phase_graph"
_TTL_SECONDS = 15.0

_BUILTIN: dict[str, tuple[str, ...]] | None = None
_state: dict[str, Any] = {"graph": None, "source": "builtin", "loaded_at": 0.0, "error": ""}


def set_builtin(graph: dict[str, tuple[str, ...]]) -> None:
    """由 phase.py 在导入时登记内置默认图（只登记一次）。"""
    global _BUILTIN
    if _BUILTIN is None:
        _BUILTIN = {k: tuple(v) for k, v in graph.items()}


def builtin_graph() -> dict[str, tuple[str, ...]]:
    if _BUILTIN is None:  # pragma: no cover - phase 未导入的兜底
        from app.modules.sales.phase import _build_allowed

        set_builtin(_build_allowed())
    assert _BUILTIN is not None
    return _BUILTIN


def validate_graph(raw: Any) -> dict[str, tuple[str, ...]]:
    """校验外置图：阶段合法、结构正确、⊇ 内置默认边。非法抛 DomainError(422)。"""
    if not isinstance(raw, dict):
        raise DomainError("VALIDATION_ERROR", "graph 必须为 {src: [dst, ...]} 对象", 422)
    valid = {p.value for p in SalesPhase}
    graph: dict[str, tuple[str, ...]] = {}
    for src, dsts in raw.items():
        src_key = str(src)
        if src_key not in valid:
            raise DomainError("VALIDATION_ERROR", f"未知阶段: {src_key}", 422)
        if not isinstance(dsts, list):
            raise DomainError("VALIDATION_ERROR", f"{src_key} 的迁移目标必须为列表", 422)
        cleaned: list[str] = []
        for dst in dsts:
            dst_key = str(dst)
            if dst_key not in valid:
                raise DomainError("VALIDATION_ERROR", f"未知阶段: {dst_key}", 422)
            if dst_key not in cleaned:
                cleaned.append(dst_key)
        graph[src_key] = tuple(cleaned)
    missing = [(src, dst) for src, dsts in builtin_graph().items() for dst in dsts if dst not in graph.get(src, ())]
    if missing:
        raise DomainError("VALIDATION_ERROR", f"外置图必须包含内置默认边，缺失: {missing[:5]}", 422)
    return graph


async def _load_from_db() -> tuple[dict[str, tuple[str, ...]], str, str]:
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
    if row is None or not (row.config_value or "").strip():
        return dict(builtin_graph()), "builtin", ""
    try:
        graph = validate_graph(json.loads(row.config_value))
    except (json.JSONDecodeError, DomainError) as exc:
        logger.warning("phase graph config invalid, fallback builtin: %s", exc)
        return dict(builtin_graph()), "builtin", str(exc)[:200]
    return graph, "config", ""


def _apply(graph: dict[str, tuple[str, ...]], source: str, error: str) -> None:
    """原地更新 phase.ALLOWED（保持对象标识，既有消费方立即生效）。"""
    from app.modules.sales import phase as phase_mod

    phase_mod.ALLOWED.clear()
    phase_mod.ALLOWED.update(graph)
    _state.update({"graph": graph, "source": source, "loaded_at": time.monotonic(), "error": error})


def is_stale() -> bool:
    return _state["graph"] is None or time.monotonic() - float(_state["loaded_at"]) >= _TTL_SECONDS


_reload_lock: Any = None


async def reload_graph(force: bool = False) -> dict[str, Any]:
    """加载/刷新迁移表；force=True 跳过 TTL。并发调用双检锁串行化。"""
    global _reload_lock
    if _reload_lock is None:
        import asyncio

        _reload_lock = asyncio.Lock()
    if not force and not is_stale():
        return current_state()
    async with _reload_lock:
        if not force and not is_stale():
            return current_state()
        graph, source, error = await _load_from_db()
        _apply(graph, source, error)
        return current_state()


async def ensure_fresh() -> None:
    """读路径守卫：TTL 内直接用缓存，过期刷新。"""
    if is_stale():
        await reload_graph(force=True)


def current_state() -> dict[str, Any]:
    graph = _state["graph"] or dict(builtin_graph())
    return {
        "source": _state["source"],
        "graph": {src: list(dsts) for src, dsts in graph.items()},
        "builtin": {src: list(dsts) for src, dsts in builtin_graph().items()},
        "error": _state["error"],
        "loaded_at": _state["loaded_at"],
    }


async def save_graph(raw: Any) -> dict[str, Any]:
    """管理端保存：严格校验后落库并立即热刷新。"""
    graph = validate_graph(raw)
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
        if row is None:
            row = SystemConfig(config_key=CONFIG_KEY, config_value="", category="sales", description="销售阶段迁移表（外置，必须包含内置默认边）")
            db.add(row)
        row.config_value = json.dumps({src: list(dsts) for src, dsts in graph.items()}, ensure_ascii=False)
        await db.commit()
    return await reload_graph(force=True)
