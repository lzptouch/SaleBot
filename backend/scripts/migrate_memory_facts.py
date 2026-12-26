"""旧表 `memory_facts` → 统一事实 `unified_facts` 一次性幂等补数。

默认 dry-run（只统计，不写库）；`--apply` 才把旧表有而 `unified_facts`
没有活跃同值版本的事实补进版本链。

用法：
    uv run python -m scripts.migrate_memory_facts
    uv run python -m scripts.migrate_memory_facts --apply
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.platform.memory.components.fact_store import FactStore  # noqa: E402
from app.schemas.agent.fact import FactOperation  # noqa: E402
from app.shared.db import engine  # noqa: E402
from app.shared.mongo import collection  # noqa: E402


async def plan_migration() -> dict[str, int]:
    store = FactStore()
    stats = {"scanned": 0, "already_active": 0, "to_insert": 0, "conflict_update": 0}
    cursor = collection("memory_facts").find({}, {"_id": 0})
    async for doc in cursor:
        stats["scanned"] += 1
        account_id = str(doc.get("account_id", "")).strip()
        key = str(doc.get("key", "")).strip()
        value = str(doc.get("value", "")).strip()
        if not account_id or not key or not value:
            continue
        active = await store._find_active("per_advocate", account_id, key)
        if active is not None and active.fact_value == value:
            stats["already_active"] += 1
        elif active is None:
            stats["to_insert"] += 1
        else:
            stats["conflict_update"] += 1
    return stats


async def apply_migration() -> dict[str, int]:
    store = FactStore()
    stats = {"scanned": 0, "already_active": 0, "inserted": 0, "updated": 0}
    cursor = collection("memory_facts").find({}, {"_id": 0})
    async for doc in cursor:
        stats["scanned"] += 1
        account_id = str(doc.get("account_id", "")).strip()
        key = str(doc.get("key", "")).strip()
        value = str(doc.get("value", "")).strip()
        if not account_id or not key or not value:
            continue
        active = await store._find_active("per_advocate", account_id, key)
        if active is not None and active.fact_value == value:
            stats["already_active"] += 1
            continue
        op = FactOperation.UPDATE if active is not None else FactOperation.ADD
        await store.apply(
            op,
            persona_id="per_advocate",
            fans_id=account_id,
            fact_key=key,
            fact_value=value,
            confidence=float(doc.get("confidence") or 0.8),
            source=doc.get("source") or "migration:memory_facts",
        )
        stats["updated" if op is FactOperation.UPDATE else "inserted"] += 1
    return stats


def _print_stats(title: str, stats: dict[str, Any]) -> None:
    print(title + " " + " ".join(f"{k}={v}" for k, v in stats.items()))


async def main() -> int:
    parser = argparse.ArgumentParser(description="迁移旧表 memory_facts 到 unified_facts")
    parser.add_argument("--apply", action="store_true", help="实际写入（默认 dry-run）")
    args = parser.parse_args()
    try:
        if args.apply:
            _print_stats("migrate_memory_facts(apply):", await apply_migration())
        else:
            _print_stats("migrate_memory_facts(dry-run):", await plan_migration())
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
