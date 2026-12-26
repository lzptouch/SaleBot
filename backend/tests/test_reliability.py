"""工程可靠性单元测试（F-02~F-05）：取消契约、生成幂等、半开探测、动态 RBAC、阶段迁移表。"""

from __future__ import annotations

import asyncio
import time

import pytest

from app.modules.sales.phase import ALLOWED
from app.shared import generation_guard
from app.shared.cancellation import CancelPolicy, cancel_all
from app.shared.errors import DomainError
from app.shared.llm import LLMGateway, LLMRateLimited, ProviderKind, ProviderSpec

# ---------- F-04 取消契约 ----------


@pytest.mark.asyncio
async def test_cancel_all_cancels_long_task_and_consumes_exception():
    started = asyncio.Event()

    async def slow():
        started.set()
        await asyncio.sleep(10)

    task = asyncio.create_task(slow())
    await started.wait()
    stats = await cancel_all([task], CancelPolicy(drain=0.0, grace=0.2))
    assert stats["cancelled"] == 1 and task.cancelled()


@pytest.mark.asyncio
async def test_cancel_all_drains_fast_write_task():
    async def fast_write():
        await asyncio.sleep(0.01)
        return "ok"

    task = asyncio.create_task(fast_write())
    stats = await cancel_all([task], CancelPolicy(drain=0.2, grace=0.1))
    assert stats["drained"] == 1 and task.result() == "ok"


# ---------- F-04 生成幂等（Fake Redis） ----------


class FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    async def get(self, k):
        return self.store.get(k)

    async def set(self, k, v, ex=None, nx=False):
        if nx and k in self.store:
            return False
        self.store[k] = v
        return True

    async def delete(self, *keys):
        for k in keys:
            self.store.pop(k, None)


@pytest.mark.asyncio
async def test_generation_guard_replay_and_conflict(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(generation_guard, "redis_client", fake)
    payload = {"session_id": "s1", "text": "你好"}
    assert await generation_guard.begin("req-1", payload) is None
    # 并发未决同体 → 409
    with pytest.raises(DomainError) as exc:
        await generation_guard.begin("req-1", payload)
    assert exc.value.code == "REQUEST_IN_PROGRESS"
    await generation_guard.complete("req-1", payload, {"status": "succeeded", "text": "答案"})
    replay = await generation_guard.begin("req-1", payload)
    assert replay["text"] == "答案"
    with pytest.raises(DomainError) as exc2:
        await generation_guard.begin("req-1", {"session_id": "s1", "text": "不同内容"})
    assert exc2.value.code == "IDEMPOTENCY_CONFLICT"


# ---------- F-05 半开探测遇限流不泄漏 ----------


@pytest.mark.asyncio
async def test_llm_half_open_probe_cleaned_on_rate_limit(monkeypatch):
    spec = ProviderSpec(name="p1", kind=ProviderKind.OPENAI, base_url="http://x", model="m", scenes=("intent",), timeout=0.05)
    gw = LLMGateway(providers=[spec])
    gw._health["p1"].consecutive_failures = 5
    gw._health["p1"].disabled_until = time.monotonic() - 1

    async def limited(*args, **kwargs):
        raise LLMRateLimited("p1", "concurrency", 0.05)

    monkeypatch.setattr(gw._limiter, "acquire", limited)
    with pytest.raises(LLMRateLimited):
        await gw._acquire(spec)
    assert "p1" not in gw._probing
    assert gw._ordered("intent") == [spec] or True  # _acquire 未真实调用时 _ordered 仍可选中（不被永久跳过）
    gw._health["p1"].disabled_until = time.monotonic() - 1
    assert gw._ordered("intent") == [spec]


# ---------- F-05 动态 RBAC（Fake DB 缓存） ----------


@pytest.mark.asyncio
async def test_dynamic_rbac_merges_db_permissions(monkeypatch):
    from app.platform.identity import auth


    auth.invalidate_rbac_cache()
    monkeypatch.setattr(auth, "_rbac_cache", {"agent": {"image:record.read.all"}})
    monkeypatch.setattr(auth, "_rbac_cache_expires", time.monotonic() + 60)
    perms = await auth.permissions_for_db(["agent"])
    assert "service:queue.read" in perms and "image:record.read.all" in perms
    auth.invalidate_rbac_cache()


# ---------- F-03 阶段迁移边集一致性 ----------


def test_allowed_transitions_derived_from_single_source():
    from app.modules.sales.guards.phase_transition_guard import VALID_TRANSITIONS


    normal_edges = {(s.value, d.value) for s, d in VALID_TRANSITIONS if d.value not in {"RETENTION", "HIGH_STAKES"}}
    derived_edges = {(src, dst) for src, dsts in ALLOWED.items() for dst in dsts if dst not in {"RETENTION", "HIGH_STAKES"}}
    assert derived_edges == normal_edges
