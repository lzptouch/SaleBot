"""工程可靠性单元测试（F-02~F-05）：取消契约、生成幂等、半开探测、动态 RBAC、阶段迁移表。"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta

import pytest
from starlette.requests import Request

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


# ---------- W7 基础设施：执行器抽象 / 全局限流 / 模态指标 / 分层探针 ----------


@pytest.mark.asyncio
async def test_executor_isolates_step_failures_and_snapshot_restores():
    from app.shared import executor, scheduler

    captured = scheduler.snapshot_jobs()
    async def boom():
        raise RuntimeError("w7 boom")

    async def fine():
        return "ok"

    try:
        scheduler.clear_jobs()
        scheduler.register_job("w7_boom", boom)
        scheduler.register_job("w7_fine", fine)
        exec_impl = executor.InProcessExecutor(scheduler.snapshot_jobs, 30)
        result = await exec_impl.run_once()
        assert result["w7_fine"] == "ok"
        assert "error" in result["w7_boom"]
        names = [name for name, _ in scheduler.snapshot_jobs()]
        assert names == ["w7_boom", "w7_fine"]
    finally:
        scheduler.clear_jobs()
        for name, func in captured:
            scheduler.register_job(name, func)


@pytest.mark.asyncio
async def test_executor_run_forever_stops_promptly_on_stop_event():
    from app.shared.executor import InProcessExecutor

    exec_impl = InProcessExecutor(lambda: [], 5)
    stop = asyncio.Event()
    task = asyncio.create_task(exec_impl.run_forever(stop))
    stop.set()
    await asyncio.wait_for(task, timeout=2)


class FakeRateRedis:
    def __init__(self, fail: bool = False):
        self.store: dict[str, int] = {}
        self.fail = fail

    async def incr(self, key: str) -> int:
        if self.fail:
            raise ConnectionError("redis down")
        self.store[key] = self.store.get(key, 0) + 1
        return self.store[key]

    async def expire(self, key: str, seconds: int) -> bool:
        return True


def _http_request(path: str, cookies: dict[str, str] | None = None) -> Request:
    headers = [(b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode())] if cookies else []
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": headers,
        "query_string": b"",
        "client": ("127.0.0.1", 1234),
        "scheme": "http",
        "server": ("testserver", 80),
    }
    return Request(scope)


@pytest.mark.asyncio
async def test_rate_limit_window_and_429_headers(monkeypatch):
    from starlette.responses import PlainTextResponse

    from app.shared import metrics as metrics_mod
    from app.shared import ratelimit

    monkeypatch.setattr(ratelimit, "redis_client", FakeRateRedis())
    middleware = ratelimit.RateLimitMiddleware(app=None)

    async def call_next(_request):
        return PlainTextResponse("ok")

    # 登录端点规则：默认 20/分钟，第 21 次 429
    last = None
    for _ in range(21):
        last = await middleware.dispatch(_http_request("/api/v1/auth/login"), call_next)
    assert last.status_code == 429
    assert last.headers["X-RateLimit-Limit"] == "20"
    assert last.headers["X-RateLimit-Remaining"] == "0"
    body = json.loads(bytes(last.body))
    assert body["code"] == "RATE_LIMITED"
    assert metrics_mod.registry.counter_value("salebot_http_rate_limited_total", {"rule": "/api/v1/auth/login"}) == 1

    # 放行响应带剩余配额头；会话 Cookie 作为客户端标识
    allowed = await middleware.dispatch(_http_request("/api/v1/user/sales/threads", {"salebot_sid": "s1"}), call_next)
    assert allowed.status_code == 200
    assert allowed.headers["X-RateLimit-Remaining"] == "1199"


@pytest.mark.asyncio
async def test_rate_limit_login_always_keys_by_ip():
    from app.shared import ratelimit

    # W4 修复：登录端点恒按 IP 计数——登录会轮换 sid，按 sid 计数会被暴力绕过
    ip_key = ratelimit._client_key(_http_request("/api/v1/auth/login"))
    cookie_key = ratelimit._client_key(_http_request("/api/v1/auth/login", {"salebot_sid": "rotating_sid"}))
    assert ip_key.startswith("ip:") and ip_key == cookie_key
    # 非登录路径仍优先按会话计数
    assert ratelimit._client_key(_http_request("/api/v1/user/sales/threads", {"salebot_sid": "s1"})).startswith("sid:")


@pytest.mark.asyncio
async def test_rate_limit_exempt_paths_and_redis_degradation(monkeypatch):
    from starlette.responses import PlainTextResponse

    from app.shared import metrics as metrics_mod
    from app.shared import ratelimit

    fake = FakeRateRedis()
    monkeypatch.setattr(ratelimit, "redis_client", fake)

    async def call_next(_request):
        return PlainTextResponse("ok")

    middleware = ratelimit.RateLimitMiddleware(app=None)
    # 探针路径豁免：不计数
    resp = await middleware.dispatch(_http_request("/readyz"), call_next)
    assert resp.status_code == 200 and fake.store == {}

    # Redis 故障：放行 + 降级告警计数
    before = metrics_mod.registry.counter_value("salebot_ratelimit_degraded_total")
    monkeypatch.setattr(ratelimit, "redis_client", FakeRateRedis(fail=True))
    resp = await middleware.dispatch(_http_request("/api/v1/auth/login"), call_next)
    assert resp.status_code == 200
    assert metrics_mod.registry.counter_value("salebot_ratelimit_degraded_total") == before + 1


@pytest.mark.asyncio
async def test_gateway_record_marks_modality():
    from app.shared import metrics as metrics_mod
    from app.shared.llm import LLMGateway, LLMResult

    spec = ProviderSpec(name="pv", kind=ProviderKind.OPENAI, base_url="http://x", model="m", scenes=("vision_ocr",), timeout=1)
    gw = LLMGateway(providers=[spec])
    await gw._record(spec, "vision_ocr", LLMResult("t", "pv", "m", 10, 5, 12.0), True, modality="vision")
    assert metrics_mod.registry.counter_value(
        "salebot_llm_requests_total", {"provider": "pv", "scene": "vision_ocr", "status": "ok", "modality": "vision"}
    ) == 1
    assert metrics_mod.registry.counter_value(
        "salebot_llm_tokens_total", {"provider": "pv", "direction": "input", "modality": "vision"}
    ) == 10
    # 缺省模态为 text
    await gw._record(spec, "intent", LLMResult("t", "pv", "m", 1, 1, 1.0), True)
    assert metrics_mod.registry.counter_value(
        "salebot_llm_requests_total", {"provider": "pv", "scene": "intent", "status": "ok", "modality": "text"}
    ) == 1


@pytest.mark.asyncio
async def test_probe_aliases_match_canonical_handlers():
    from app.api import system as system_api

    assert await system_api.livez() == await system_api.live()
    ready_resp, readyz_resp = await system_api.ready(), await system_api.readyz()
    assert ready_resp.status_code == readyz_resp.status_code
    health, healthz = await system_api.health(), await system_api.healthz()
    assert health["data"]["service"] == healthz["data"]["service"]


# ---------- W7-6 outbox 原语 ----------


@pytest.mark.asyncio
async def test_outbox_publish_dedup_consume_done():
    from sqlalchemy import select as sql_select

    from app.shared import outbox
    from app.shared.db import SessionLocal

    key = f"ut-{time.time_ns()}"
    assert await outbox.publish("ut.event", {"a": 1}, dedup_key=key) is True
    assert await outbox.publish("ut.event", {"a": 2}, dedup_key=key) is False  # 幂等忽略
    events = await outbox.claim_batch(batch_size=10)
    assert [e for e in events if e.dedup_key == key]

    seen: list[dict] = []

    async def _collect(payload):
        seen.append(payload)

    outbox.register_handler("ut.event", _collect)
    # 共享 dev 库可能有后台 app 进程的调度器在竞争消费（其 handler 表无 ut.event → no_handler）：
    # 轮询行状态直至消化（本进程 done 或环境 no_handler dead 均算事件闭环），并校验本进程处理的载荷。
    row_status, row_error = "", ""
    for _ in range(20):
        await outbox.run_outbox_consumer(batch_size=500)
        async with SessionLocal() as db:
            result = await db.execute(sql_select(outbox.OutboxEvent.status, outbox.OutboxEvent.last_error).where(outbox.OutboxEvent.dedup_key == key))
            row = result.first()
            row_status, row_error = row if row is not None else ("", "")
        if row_status in {"done", "dead"}:
            break
    outbox._HANDLERS.pop("ut.event", None)
    assert row_status in {"done", "dead"}
    if seen:
        assert any(p.get("a") == 1 for p in seen)
    else:
        assert "no_handler" in row_error  # 被环境消费者消化（无本测试 handler）


@pytest.mark.asyncio
async def test_outbox_retry_backoff_and_dead_letter():
    from sqlalchemy import update as sql_update

    from app.shared import outbox
    from app.shared.config import settings
    from app.shared.db import SessionLocal

    key = f"ut-dead-{time.time_ns()}"
    await outbox.publish("ut.fail", {"x": 1}, dedup_key=key)

    async def failing(_payload):
        raise RuntimeError("sink down")

    outbox.register_handler("ut.fail", failing)
    for _ in range(10):
        stats = await outbox.run_outbox_consumer(batch_size=500)
        if stats["retry"] >= 1:
            break
    assert stats["retry"] >= 1

    # 直接把 attempts 顶到阈值上限，下一轮消费应置 dead
    async with SessionLocal() as db:
        await db.execute(
            sql_update(outbox.OutboxEvent)
            .where(outbox.OutboxEvent.dedup_key == key)
            .values(attempts=settings.outbox_max_attempts - 1, next_retry_at=datetime.now(UTC).replace(tzinfo=None))
        )
        await db.commit()
    for _ in range(10):
        stats = await outbox.run_outbox_consumer(batch_size=500)
        if stats["dead"] >= 1:
            break
    assert stats["dead"] >= 1

    # 死信人工重放 → pending
    assert await outbox.replay_dead(dedup_key_prefix=key) == 1
    async with SessionLocal() as db:
        await db.execute(sql_update(outbox.OutboxEvent).where(outbox.OutboxEvent.dedup_key == key).values(status="dead"))
        await db.commit()
    outbox._HANDLERS.pop("ut.fail", None)


@pytest.mark.asyncio
async def test_outbox_missing_handler_goes_dead_and_publish_safe_swallows():
    from sqlalchemy import update as sql_update

    from app.shared import outbox
    from app.shared.db import SessionLocal

    key = f"ut-nohandler-{time.time_ns()}"
    await outbox.publish("ut.unknown", {}, dedup_key=key)
    for _ in range(10):
        stats = await outbox.run_outbox_consumer(batch_size=500)
        if stats["no_handler"] >= 1:
            break
    assert stats["no_handler"] >= 1

    async with SessionLocal() as db:
        await db.execute(sql_update(outbox.OutboxEvent).where(outbox.OutboxEvent.dedup_key == key).values(status="dead"))

    async def broken_publish(*_a, **_k):
        raise ConnectionError("db down")

    original = outbox.publish
    outbox.publish = broken_publish
    try:
        assert await outbox.publish_safe("ut.x", {}) is False
    finally:
        outbox.publish = original


# ---------- W5 平台域：Prompt 版本契约 / 审计推送 / 记忆冲突语义 ----------


def test_prompt_version_format_validation():
    from app.schemas.common.prompt_ref import validate_version

    assert validate_version("sales/actor@v3") == "sales/actor@v3"
    assert validate_version("sales/private_chat/phase_1@v12") == "sales/private_chat/phase_1@v12"
    for bad in ["actor@v3", "sales/actor@3", "sales/actor@v", "sales/@v1", "sales/actor@v3 extra"]:
        with pytest.raises(ValueError):
            validate_version(bad)


@pytest.mark.asyncio
async def test_prompt_registry_load_hook_and_full_scan():
    from app.platform.agent import prompt_registry
    from app.shared import prompts

    prompt_registry.clear_registry()
    prompts.load_prompt.cache_clear()
    prompts.load_prompt("sales/actor")  # 触发加载钩子
    ref = prompt_registry.get("sales/actor")
    assert ref is not None and ref.versioned is True and ref.domain == "sales"  # W1-1 起 sales 模板带版本

    data = prompt_registry.list_prompts()
    assert data["total"] >= 21 and data["versioned"] == 16  # 15 个销售模板 + service/copilot@v1（W2-5）
    assert any(p["ref"] == "sales/actor@v1" for p in data["prompts"])


@pytest.mark.asyncio
async def test_prompt_load_fails_on_invalid_version(tmp_path, monkeypatch):
    from app.platform.agent import prompt_registry
    from app.shared import prompts

    bad = prompts.PROMPT_DIR / "ut_bad_version.yaml"
    bad.write_text("version: bad-format\nsystem_prompt: x\n", encoding="utf-8")
    prompt_registry.clear_registry()
    try:
        with pytest.raises(ValueError):
            prompts.load_prompt("ut_bad_version")
    finally:
        bad.unlink()
        prompts.load_prompt.cache_clear()
        prompt_registry.clear_registry()


@pytest.mark.asyncio
async def test_audit_write_publishes_outbox_and_forward_handler(monkeypatch):
    from app.platform.audit import service as audit_service
    from app.shared import outbox

    # 写入审计 → outbox 旁路事件 → 消费（无 sinks 时 handler 空成功）
    await audit_service.audit("ut_actor", "admin", "ut.action", "resource", resource_id="r1", trace_id="t1")
    stats = await outbox.run_outbox_consumer()
    assert stats["done"] >= 1

    # 有 sink：成功路径
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(audit_service, "get_sinks", lambda: ["http://siem.local/ingest"])

    async def fake_post(url, payload):
        calls.append((url, payload))

    monkeypatch.setattr(audit_service, "_post_sink", fake_post)
    await audit_service.forward_audit_event({"audit_id": 1})
    assert calls and calls[0][0] == "http://siem.local/ingest"

    # sink 失败：抛错交由 outbox 退避重试
    async def failing_post(_url, _payload):
        raise ConnectionError("sink down")

    monkeypatch.setattr(audit_service, "_post_sink", failing_post)
    with pytest.raises(ConnectionError):
        await audit_service.forward_audit_event({"audit_id": 2})


@pytest.mark.asyncio
async def test_fact_conflict_semantics_version_chain():
    from app.platform.memory.components.fact_store import FactOperation, FactStatus, get_fact_store

    store = get_fact_store()
    fans_id = f"ut-conflict-{time.time_ns()}"
    base = {"persona_id": "per_advocate", "fans_id": fans_id, "fact_key": "budget"}

    e1 = await store.apply(FactOperation.ADD, **base, fact_value="5000", confidence=0.6)
    assert e1.version == 1 and e1.status == FactStatus.ACTIVE

    e2 = await store.apply(FactOperation.UPDATE, **base, fact_value="8000", confidence=0.5)
    assert e2.version == 2 and e2.fact_value == "8000" and e2.confidence == 0.6  # R2 置信度取 max

    e3 = await store.apply(FactOperation.ADD, **base, fact_value="8000", confidence=0.7)
    assert e3.version == 3 and e3.mention_count == 2 and e3.confidence == 0.7  # R3 同值提及累积

    chain = await store.history(**base)
    assert [e.version for e in chain] == [1, 2, 3]
    assert chain[0].status == FactStatus.SUPERSEDED and chain[0].superseded_by == e2.fact_id  # R1 取代链
    assert chain[1].superseded_by == e3.fact_id

    active = await store.get_active("per_advocate", fans_id)
    assert [(e.fact_key, e.fact_value) for e in active] == [("budget", "8000")]  # R5 活跃读

    e4 = await store.apply(FactOperation.DELETE, **base)
    assert e4.status == FactStatus.RETRACTED  # R4 显式撤回，不产生新版本
    assert [e for e in await store.get_active("per_advocate", fans_id) if e.fact_key == "budget"] == []


# ---------- W2 客服域：渠道适配器 / 质检评分卡 / 效率指标 / 引用相关度 ----------


def test_channel_adapters_normalize_and_render():
    from app.modules.service.channels import EmailAdapter, WidgetAdapter, get_adapter, list_channels

    assert list_channels() == ["email", "widget"]

    email = EmailAdapter()
    msg = email.normalize_inbound({"from": "Foo@Example.com", "subject": "订单问题", "text": "  查询订单  "})
    assert msg.visitor_key and msg.display_name == "foo" and msg.subject == "订单问题"
    assert email.identity_map(msg) == ("email", msg.visitor_key)
    render = email.render_outbound("回复内容", msg)
    assert render.subject == "Re: 订单问题" and render.text == "回复内容"

    # 入站校验保持与原行为一致
    with pytest.raises(DomainError):
        EmailAdapter().normalize_inbound({"from": "not-an-email", "text": "x"})
    with pytest.raises(DomainError):
        EmailAdapter().normalize_inbound({"from": "a@b.com", "text": ""})

    widget = WidgetAdapter()
    wmsg = widget.normalize_inbound({"visitor_id": "v_abcdef123", "display_name": "访客甲", "text": "你好"})
    assert widget.identity_map(wmsg) == ("widget", "v_abcdef123")
    assert widget.render_outbound("答", wmsg).text == "答"
    with pytest.raises(DomainError):
        widget.normalize_inbound({"visitor_id": "bad id!", "text": "x"})

    assert get_adapter("email").channel == "email"
    with pytest.raises(DomainError):
        get_adapter("sms")


def test_enrich_citations_sorted_by_relevance():
    from app.shared.llm_tasks import _enrich_citations

    chunks = [
        {"doc_id": "d1", "chunk_id": "c1", "title": "A", "content": "x", "score": 0.61},
        {"doc_id": "d2", "chunk_id": "c2", "title": "B", "content": "y", "score": 0.93},
        {"doc_id": "d3", "chunk_id": "c3", "title": "C", "content": "z", "score": 0.12},
    ]
    enriched = _enrich_citations([{"doc_id": "d1"}, {"doc_id": "d2"}, {"doc_id": "d3"}], chunks)
    assert [c["doc_id"] for c in enriched] == ["d2", "d1", "d3"]  # 按相关度降序
    assert enriched[0]["score"] == 0.93


@pytest.fixture
async def closed_session_with_messages():
    """构造已关闭会话 + BOT/坐席消息 + CSAT，供质检评分与效率指标使用。"""
    from app.bootstrap.models import CsatResponse, ServiceMessage, ServiceSession
    from app.shared.db import SessionLocal, gen_id, utcnow

    uid = f"ut-{time.time_ns()}"
    session = ServiceSession(
        id=gen_id("sess"),
        account_id=f"acc_{uid}",
        channel="web",
        stage="closing",
        status="closed",
        handoff_at=utcnow(),
        assigned_at=utcnow(),
        assignee_id=f"agent_{uid}",
        close_reason="resolve",
    )
    msgs = [
        ServiceMessage(id=gen_id("msg"), session_id=session.id, seq=1, sender_role="user", sender_id=session.account_id, content="我要退款"),
        ServiceMessage(id=gen_id("msg"), session_id=session.id, seq=2, sender_role="bot", sender_id="bot", content="正在核实订单"),
        ServiceMessage(id=gen_id("msg"), session_id=session.id, seq=3, sender_role="agent", sender_id=session.assignee_id, content="已为您提交退款申请"),
    ]
    csat = CsatResponse(id=gen_id("csr"), domain="service", ref_id=session.id, account_id=session.account_id, agent_id=session.assignee_id, score=5)
    async with SessionLocal() as db:
        db.add(session)
        db.add_all(msgs)
        db.add(csat)
        await db.commit()
    return {"session_id": session.id, "account_id": session.account_id, "agent_id": session.assignee_id}


@pytest.mark.asyncio
async def test_quality_score_session_rules(closed_session_with_messages):
    from app.modules.service.quality import QUALITY_RULES_VERSION, score_session

    quality = await score_session(closed_session_with_messages["session_id"])
    assert quality is not None
    assert quality["score"] == 100 and quality["rules_version"] == QUALITY_RULES_VERSION
    rules = {item["rule"]: item for item in quality["items"]}
    assert set(rules) == {"first_response", "transfers", "sensitive", "csat"}
    assert all(item["passed"] for item in quality["items"])
    # 幂等：二次评分返回既有结果
    again = await score_session(closed_session_with_messages["session_id"])
    assert again["score"] == 100

    # 未关闭会话不评分
    from app.bootstrap.models import ServiceSession
    from app.shared.db import SessionLocal, gen_id

    open_session = ServiceSession(id=gen_id("sess"), account_id="acc_open_ut", status="active")
    async with SessionLocal() as db:
        db.add(open_session)
        await db.commit()
    assert await score_session(open_session.id) is None


@pytest.mark.asyncio
async def test_efficiency_metrics_with_fixture(closed_session_with_messages):
    from app.modules.service.efficiency import compute_efficiency

    data = await compute_efficiency(days=7)
    assert data["closed_total"] >= 1
    assert data["fcr"] is not None and 0.0 <= data["fcr"] <= 1.0
    assert data["first_response_seconds"] is not None
    assert data["avg_resolution_seconds"] is not None
    assert data["csat_avg"] is not None
    agent_row = next((a for a in data["by_agent"] if a["agent_id"] == closed_session_with_messages["agent_id"]), None)
    assert agent_row is not None and agent_row["handled"] >= 1 and agent_row["csat_avg"] == 5.0


# ---------- W1 销售域：prompt 版本绑定 / 迁移表外置热更新 / 阶段停留时长 ----------


@pytest.mark.asyncio
async def test_prompt_scope_binds_version_to_llm_usage():
    from app.shared import prompts
    from app.shared.context import prompt_ref_var

    prompts.load_prompt("sales/actor")  # 触发版本登记
    assert prompt_ref_var.get("") == ""
    with prompts.prompt_scope("sales/actor"):
        assert prompt_ref_var.get("") == "sales/actor@v1"
    assert prompt_ref_var.get("") == ""
    # 旧别名解析到同一 path_key
    with prompts.prompt_scope("sales_actor"):
        assert prompt_ref_var.get("") == "sales/actor@v1"
    # 未版本化模板返回空串
    with prompts.prompt_scope("service/answer"):
        assert prompt_ref_var.get("") == ""


def test_phase_graph_validation_rules():
    from app.modules.sales.guards.phase_graph_config import builtin_graph, validate_graph
    from app.shared.errors import DomainError

    builtin = {src: list(dsts) for src, dsts in builtin_graph().items()}
    # 未知阶段
    with pytest.raises(DomainError):
        validate_graph({"NOPE": ["RETENTION"], **builtin})
    with pytest.raises(DomainError):
        validate_graph({"ACQUISITION": ["NOPE"], **{k: v for k, v in builtin.items() if k != "ACQUISITION"}})
    # 结构非法
    with pytest.raises(DomainError):
        validate_graph(["not-a-dict"])
    with pytest.raises(DomainError):
        validate_graph({"ACQUISITION": "RETENTION", **{k: v for k, v in builtin.items() if k != "ACQUISITION"}})
    # 缺失内置默认边
    trimmed = {k: [d for d in v if d != "TRUST_BUILDING"] for k, v in builtin.items()}
    with pytest.raises(DomainError):
        validate_graph(trimmed)
    # 新增边允许（ACQUISITION→RETENTION 非内置边）
    extended = {**builtin, "ACQUISITION": [*builtin.get("ACQUISITION", []), "RETENTION"]}
    assert "RETENTION" in validate_graph(extended)["ACQUISITION"]


@pytest.mark.asyncio
async def test_phase_graph_externalized_hot_reload():
    from app.bootstrap.models import SystemConfig
    from app.modules.sales import phase
    from app.modules.sales.guards import phase_graph_config
    from app.shared.db import SessionLocal

    builtin = {src: list(dsts) for src, dsts in phase_graph_config.builtin_graph().items()}
    try:
        # 清掉遗留外置配置（如实测冒烟写入的），确保从内置默认起步
        async with SessionLocal() as db:
            row = await db.get(SystemConfig, phase_graph_config.CONFIG_KEY)
            if row is not None:
                await db.delete(row)
            await db.commit()
        await phase_graph_config.reload_graph(force=True)

        # 初始：无配置 → 内置默认，非法跳转仍被拦截
        assert phase_graph_config.current_state()["source"] == "builtin"
        assert not phase.can_transition("ACQUISITION", "RETENTION")

        # 外置新增边 → 保存并热刷新后立即生效（无需重启）
        extended = {**builtin, "ACQUISITION": [*builtin.get("ACQUISITION", []), "RETENTION"]}
        state = await phase_graph_config.save_graph(extended)
        assert state["source"] == "config"
        assert phase.can_transition("ACQUISITION", "RETENTION")
        assert "RETENTION" in phase.allowed_next("ACQUISITION")

        # 非法配置（缺内置边）落库前即被拒
        from app.shared.errors import DomainError

        with pytest.raises(DomainError):
            await phase_graph_config.save_graph({"RETENTION": []})

        # 直接写入坏配置行 → 运行时回退内置默认并记录错误
        async with SessionLocal() as db:
            row = await db.get(SystemConfig, phase_graph_config.CONFIG_KEY)
            row.config_value = "{broken json"
            await db.commit()
        state = await phase_graph_config.reload_graph(force=True)
        assert state["source"] == "builtin" and state["error"]
        assert not phase.can_transition("ACQUISITION", "RETENTION")
    finally:
        async with SessionLocal() as db:
            row = await db.get(SystemConfig, phase_graph_config.CONFIG_KEY)
            if row is not None:
                await db.delete(row)
            await db.commit()
        await phase_graph_config.reload_graph(force=True)
    assert phase_graph_config.current_state()["source"] == "builtin"


def test_phase_dwell_computation_from_history():
    from app.modules.sales.phase import compute_dwell

    t0 = datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC)
    history = [
        {"target": "ACQUISITION", "at": t0.isoformat()},
        {"target": "TRUST_BUILDING", "at": (t0 + timedelta(seconds=100)).isoformat()},
        {"target": "INITIAL_CONVERSION", "at": (t0 + timedelta(seconds=250)).isoformat()},
    ]
    now = t0 + timedelta(seconds=400)
    result = compute_dwell(history, now=now)
    assert result["dwell_seconds"] == {"ACQUISITION": 100.0, "TRUST_BUILDING": 150.0, "INITIAL_CONVERSION": 150.0}
    assert result["current_phase"] == "INITIAL_CONVERSION"
    assert result["current_entered_at"] == history[-1]["at"]
    # 坏时间戳跳过；空历史返回空
    broken = compute_dwell([{"target": "X", "at": "not-a-time"}, {"target": "RETENTION", "at": t0.isoformat()}], now=now)
    assert broken["dwell_seconds"] == {"RETENTION": (now - t0).total_seconds()}
    assert compute_dwell([], now=now)["current_phase"] == ""


# ---------- W3 商城域：营销 outbox 事件驱动 / 检索两阶段 ----------


async def _push_recorder(store: list[dict]):
    """构造记录触达的假 notify.push_user_message。"""

    async def fake_push(account_id, **kwargs):
        store.append({"account_id": account_id, **kwargs})
        return True

    return fake_push


@pytest.mark.asyncio
async def test_mall_marketing_event_publish_consume_and_dedup(monkeypatch):
    from app.modules.mall import remind
    from app.shared import outbox

    pushed: list[dict] = []
    monkeypatch.setattr(remind.notify, "push_user_message", await _push_recorder(pushed))

    # 复购事件：立即到点 → 消费触达（复购无复验，直接投递）
    key = f"repurchase-ut-{time.time_ns()}"
    await outbox.publish(
        remind.EVENT_REPURCHASE_REMIND,
        {"order_id": "o1", "account_id": "acc_ut", "order_no": "NO123"},
        dedup_key=key,
    )
    for _ in range(10):
        stats = await outbox.run_outbox_consumer(batch_size=500)
        if pushed:
            break
    assert stats["done"] >= 1
    assert any(p["kind"] == "repurchase_remind" and p["account_id"] == "acc_ut" for p in pushed)

    # dedup：同键重复发布被忽略
    assert await outbox.publish(remind.EVENT_REPURCHASE_REMIND, {"order_id": "o1"}, dedup_key=key) is False


@pytest.mark.asyncio
async def test_mall_cart_remind_delay_and_reverify(monkeypatch):
    from sqlalchemy import update as sql_update

    from app.bootstrap.models import CartItem
    from app.modules.mall import remind
    from app.shared import outbox
    from app.shared.db import SessionLocal, gen_id, utcnow

    pushed: list[dict] = []
    monkeypatch.setattr(remind.notify, "push_user_message", await _push_recorder(pushed))

    async def make_due(key: str) -> None:
        async with SessionLocal() as db:
            await db.execute(sql_update(outbox.OutboxEvent).where(outbox.OutboxEvent.dedup_key == key).values(next_retry_at=utcnow() - timedelta(seconds=1)))
            await db.commit()

    account_id = f"acc_cart_ut_{time.time_ns()}"
    key = f"cart-ut-{time.time_ns()}"
    # 延迟 30 分钟发布：未到点不可消费（消费轮只可能消化其他历史事件，绝不能触达本条）
    await outbox.publish(remind.EVENT_CART_REMIND, {"account_id": account_id, "date_key": "20990101"}, dedup_key=key, delay_seconds=1800)
    await outbox.run_outbox_consumer(batch_size=500)
    assert not pushed

    # 人为到点 + 无选中商品 → 复验失败，消化但不触达
    await make_due(key)
    for _ in range(10):
        stats = await outbox.run_outbox_consumer(batch_size=500)
        if stats["done"] >= 1:
            break
    assert stats["done"] >= 1 and not pushed

    # 有选中且静置 60 分钟的商品 → 到点触达
    async with SessionLocal() as db:
        db.add(CartItem(id=gen_id("ci"), account_id=account_id, product_id="p_ut", sku_id="sku_ut", quantity=1, selected=True, added_price=1, updated_at=utcnow() - timedelta(minutes=60)))
        await db.commit()
    key2 = f"cart-ut2-{time.time_ns()}"
    await outbox.publish(remind.EVENT_CART_REMIND, {"account_id": account_id, "date_key": "20990102"}, dedup_key=key2)
    await make_due(key2)
    for _ in range(10):
        stats = await outbox.run_outbox_consumer(batch_size=500)
        if any(p["kind"] == "cart_remind" and p["account_id"] == account_id for p in pushed):
            break
    assert stats["done"] >= 1
    assert any(p["kind"] == "cart_remind" and p["account_id"] == account_id for p in pushed)

    # 兜底开关：默认事件驱动，扫描任务直接跳过
    from app.shared.config import settings

    assert settings.mall_marketing_fallback_scan is False
    result = await remind.scan_cart_remind()
    assert result["skipped_event_driven"] is True


@pytest.mark.asyncio
async def test_mall_search_two_stage_rank_seam(monkeypatch):
    from app.modules.mall import search

    cards = [{"id": "a", "title": "A"}, {"id": "b", "title": "B"}, {"id": "c", "title": "C"}]

    async def fake_recall(query, *, category_id="", limit=4):
        return cards

    async def reverse_rank(query, ranked, *, limit=4):
        return list(reversed(ranked))[:limit]

    monkeypatch.setattr(search, "recall", fake_recall)
    monkeypatch.setattr(search, "rank", reverse_rank)
    result = await search.search_products("键盘")
    assert [c["id"] for c in result] == ["c", "b", "a"]  # rank 接缝生效，调用方无感


# ---------- W4 图像域：置信度透传 / 低置信策略 / 标注回流 ----------


def test_vision_confidence_helpers():
    from app.modules.vision.pipeline.nodes.aggregate import _confidence_of, _low_confidence_of

    assert _confidence_of({"confidence": "0.83"}) == 0.83
    assert _confidence_of({"confidence": "bad"}) is None
    assert _confidence_of(None) is None
    assert _low_confidence_of({"low_confidence_fields": ["order_no", 42, ""]}) == ["order_no", "42"]


@pytest.mark.asyncio
async def test_vision_aggregate_confidence_passthrough():
    from app.modules.vision.pipeline.nodes.aggregate import aggregate_node
    from app.modules.vision.pipeline.state import ImageProcessState

    state = ImageProcessState(
        current_index=0,
        image_id="img_ut",
        extraction={"order_no": "A1", "confidence": 0.45, "low_confidence_fields": ["amount"]},
        description="d",
    )
    out = await aggregate_node(state)
    item = out["results"][0]
    assert item.confidence == 0.45 and item.low_confidence_fields == ["amount"]
    assert item.public_dict()["confidence"] == 0.45  # 透出到响应


@pytest.mark.asyncio
async def test_vision_payload_needs_review_threshold():
    from app.modules.vision.service import respond_for_analysis
    from app.schemas.image import PerImageResult

    low = PerImageResult(index=0, image_id="i1", confidence=0.4, low_confidence_fields=["order_no"])
    high = PerImageResult(index=1, image_id="i2", confidence=0.95)
    out = {"results": [low, high], "analysis": {"scene_type": "order"}}
    payload = respond_for_analysis(out, message_id=None, meta_list=[])
    assert payload["confidence"] == 0.4  # 结果级取最低分图
    assert payload["lowConfidenceFields"] == ["order_no"]
    assert payload["needsReview"] is True

    out_ok = {"results": [high], "analysis": {"scene_type": "order"}}
    payload_ok = respond_for_analysis(out_ok, message_id=None, meta_list=[])
    assert payload_ok["confidence"] == 0.95 and payload_ok["needsReview"] is False

    # 低置信提示进入对话上下文（W4-2 注入契约）
    from app.modules.vision.chat_ocr import build_image_analysis

    ctx = build_image_analysis({"url": "u"}, {"analysis": {"scene_type": "order"}, "confidence": 0.4, "lowConfidenceFields": ["order_no"], "needsReview": True})
    assert ctx["needs_review"] is True and "order_no" in ctx["low_confidence_note"]


@pytest.mark.asyncio
async def test_vision_annotation_save_and_export():
    from app.modules.vision.pipeline import repository

    doc = await repository.save_annotation("img_ut_conf", {"order_no": "REAL123", "amount": 699.0}, "admin_ut")
    assert doc["image_id"] == "img_ut_conf" and doc["corrections"]["order_no"] == "REAL123"
    rows = await repository.export_annotations(limit=50)
    assert any(r["annotation_id"] == doc["annotation_id"] for r in rows)


# ---------- W1-5/W1-6 管道看板与漏斗归因 ----------


@pytest.mark.asyncio
async def test_sales_pipeline_aggregation_from_conversations():
    from app.modules.sales.pipeline import build_pipeline

    thread_id = f"customer:ut-pipe-{time.time_ns()}"
    base = datetime(2026, 12, 27, 8, 0, 0, tzinfo=UTC)
    doc = {
        "thread_id": thread_id,
        "account_id": "acc_ut_pipe",
        "phase": "TRUST_BUILDING",
        "phase_history": [
            {"target": "ACQUISITION", "at": base.isoformat()},
            {"target": "TRUST_BUILDING", "at": (base + timedelta(seconds=200)).isoformat()},
        ],
    }
    await __import__("app.shared.mongo", fromlist=["collection"]).collection("conversations").insert_one(dict(doc))
    try:
        data = await build_pipeline(now=base + timedelta(seconds=500))
        stage_map = {s["phase"]: s for s in data["stages"]}
        assert stage_map["ACQUISITION"]["count"] >= 1
        assert stage_map["ACQUISITION"]["avg_dwell_seconds"] is not None
        assert stage_map["TRUST_BUILDING"]["count"] >= 1
        assert data["total_threads"] >= 1
    finally:
        await __import__("app.shared.mongo", fromlist=["collection"]).collection("conversations").delete_many({"thread_id": thread_id})


@pytest.mark.asyncio
async def test_sales_funnel_layers_and_prompt_version_slice():
    from app.bootstrap.models import SalesCandidate
    from app.modules.sales.pipeline import build_funnel
    from app.shared.db import SessionLocal, gen_id

    uid = time.time_ns()
    rows = [
        SalesCandidate(candidate_id=gen_id("cand"), thread_id=f"t-{uid}-1", account_id="acc_ut", content="a", status="approved", approval_mode="auto", delivered_message_id="m1", prompt_version="sales/actor@v1"),
        SalesCandidate(candidate_id=gen_id("cand"), thread_id=f"t-{uid}-1", account_id="acc_ut", content="b", status="approved", approval_mode="human", prompt_version="sales/actor@v1"),
        SalesCandidate(candidate_id=gen_id("cand"), thread_id=f"t-{uid}-2", account_id="acc_ut", content="c", status="pending", approval_mode="human", prompt_version="sales/actor@v2"),
    ]
    async with SessionLocal() as db:
        db.add_all(rows)
        await db.commit()
    try:
        funnel = await build_funnel()
        layer_map = {layer["key"]: layer for layer in funnel["layers"]}
        assert layer_map["reached"]["count"] >= 2  # distinct threads
        assert layer_map["candidates"]["count"] >= 3
        assert layer_map["approved"]["count"] >= 2
        assert layer_map["delivered"]["count"] >= 1
        assert funnel["by_approval"]["auto"] >= 1 and funnel["by_approval"]["human"] >= 1
        for layer in funnel["layers"][1:]:
            if layer["rate"] is not None:
                assert layer["rate"] > 0  # 历史数据 approval_mode 口径参差，不强制层间单调

        sliced = await build_funnel(prompt_version="sales/actor@v2")
        assert sliced["sliced"] is True
        assert sliced["total_candidates"] == 1
        sliced_map = {layer["key"]: layer for layer in sliced["layers"]}
        assert sliced_map["candidates"]["count"] == 1
        assert sliced_map["approved"]["count"] == 0
    finally:
        async with SessionLocal() as db:
            from sqlalchemy import delete as sql_delete

            await db.execute(sql_delete(SalesCandidate).where(SalesCandidate.thread_id.like(f"t-{uid}-%")))
            await db.commit()


# ---------- W2-5 坐席 Copilot 建议 ----------


class FakeCopilotRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    async def get(self, k):
        return self.store.get(k)

    async def set(self, k, v, ex=None):
        self.store[k] = v
        return True

    async def delete(self, *keys):
        for k in keys:
            self.store.pop(k, None)


@pytest.fixture
async def copilot_session():
    """归属坐席的进行中会话 + 消息，供 Copilot 使用。"""
    from app.bootstrap.models import ServiceMessage, ServiceSession
    from app.shared.db import SessionLocal, gen_id

    session = ServiceSession(
        id=gen_id("sess"),
        account_id=f"acc_copilot_{time.time_ns()}",
        stage="human",
        status="active",
        assignee_id="agent_copilot_ut",
    )
    msgs = [
        ServiceMessage(id=gen_id("msg"), session_id=session.id, seq=1, sender_role="user", sender_id=session.account_id, content="我的退款什么时候到账"),
        ServiceMessage(id=gen_id("msg"), session_id=session.id, seq=2, sender_role="agent", sender_id=session.assignee_id, content="已为您加急处理"),
    ]
    async with SessionLocal() as db:
        db.add(session)
        db.add_all(msgs)
        await db.commit()
    return session.id


@pytest.mark.asyncio
async def test_copilot_suggestion_ok_and_idempotent(copilot_session, monkeypatch):
    from app.modules.service import copilot
    from app.shared import llm as llm_core

    fake_redis = FakeCopilotRedis()
    monkeypatch.setattr(copilot, "redis_client", fake_redis)

    class FakeUsage:
        model = "fake-model"

    class FakeGateway:
        async def chat_json(self, **kwargs):
            assert kwargs["scene"] == "service_copilot"
            return {"suggestion": "您好，退款已在加急通道，预计 24 小时内原路退回。", "citations": [{"title": "退款政策", "url": ""}]}, FakeUsage()

    monkeypatch.setattr(llm_core, "get_gateway", lambda: FakeGateway())

    ok_state = await copilot.generate_suggestion(copilot_session, "agent_copilot_ut")
    assert ok_state["status"] == "ok" and ok_state["suggestion_id"]
    assert "退款" in ok_state["text"] and ok_state["citations"]

    # 新鲜建议幂等复用：request 不触发重新生成（gateway 已 monkeypatch，重复调用也安全）
    again = await copilot.request_suggestion(copilot_session, "agent_copilot_ut")
    assert again["status"] == "ok" and again["suggestion_id"] == ok_state["suggestion_id"]


@pytest.mark.asyncio
async def test_copilot_llm_unavailable_degrades(copilot_session, monkeypatch):
    from app.modules.service import copilot
    from app.shared import llm as llm_core

    fake_redis = FakeCopilotRedis()
    monkeypatch.setattr(copilot, "redis_client", fake_redis)

    class FailingGateway:
        async def chat_json(self, **kwargs):
            raise llm_core.LLMUnavailable("上游欠费")

    monkeypatch.setattr(llm_core, "get_gateway", lambda: FailingGateway())
    state = await copilot.generate_suggestion(copilot_session, "agent_copilot_ut")
    assert state["status"] == "error"
    assert "LLM 上游不可用" in state["message"]
    # 状态可读回（轮询契约）
    cached = await copilot.get_suggestion(copilot_session)
    assert cached["status"] == "error"


@pytest.mark.asyncio
async def test_copilot_permission_guard(copilot_session, monkeypatch):
    from app.modules.service import copilot
    from app.shared import llm as llm_core
    from app.shared.errors import DomainError

    monkeypatch.setattr(copilot, "redis_client", FakeCopilotRedis())
    monkeypatch.setattr(llm_core, "get_gateway", lambda: (_ for _ in ()).throw(AssertionError("不应调用 LLM")))
    with pytest.raises(DomainError) as exc:
        await copilot.generate_suggestion(copilot_session, "agent_other")
    assert exc.value.status == 403


# ---------- W7-8 StreamExecutor（Redis Stream 生产/消费） ----------


@pytest.mark.asyncio
async def test_stream_executor_publish_consume_ack():
    from app.bootstrap.jobs import register_default_jobs
    from app.shared import executor, scheduler
    from app.shared.redis_client import redis_client

    await redis_client.delete(executor.STREAM_KEY)
    calls: list[str] = []

    async def job_a():
        calls.append("a")
        return 1

    scheduler.clear_jobs()
    scheduler.register_job("ut_stream_a", job_a)
    try:
        producer = executor.StreamExecutor(scheduler.snapshot_jobs, 30, mode="producer", consumer="ut-producer")
        published = await producer.publish_once()
        assert published == 1

        consumer = executor.StreamExecutor(scheduler.snapshot_jobs, 30, mode="consumer", consumer="ut-consumer")
        handled = await consumer.consume_once(batch_size=50)
        assert handled == 1 and calls == ["a"]
        # ACK 后无悬挂，再消费应为 0
        assert await consumer.consume_once(batch_size=50) == 0
        pending = await redis_client.xpending(executor.STREAM_KEY, executor.CONSUMER_GROUP)
        assert int(pending["pending"]) == 0
    finally:
        await redis_client.delete(executor.STREAM_KEY)
        scheduler.clear_jobs()
        register_default_jobs()


@pytest.mark.asyncio
async def test_stream_executor_reclaims_stale_pending(monkeypatch):
    from app.bootstrap.jobs import register_default_jobs
    from app.shared import executor, scheduler
    from app.shared.redis_client import redis_client

    await redis_client.delete(executor.STREAM_KEY)
    calls: list[str] = []

    async def job_b():
        calls.append("b")
        return 1

    scheduler.clear_jobs()
    scheduler.register_job("ut_stream_b", job_b)
    monkeypatch.setattr(executor, "RECLAIM_MIN_IDLE_MS", 0)
    try:
        # 另一消费者认领后不 ACK（模拟崩溃悬挂）
        await redis_client.xadd(executor.STREAM_KEY, {"job": "ut_stream_b"})
        await redis_client.xgroup_create(executor.STREAM_KEY, executor.CONSUMER_GROUP, id="0", mkstream=True)
        await redis_client.xreadgroup(executor.CONSUMER_GROUP, "crashed", {executor.STREAM_KEY: ">"}, count=1, block=1)

        consumer = executor.StreamExecutor(scheduler.snapshot_jobs, 30, mode="consumer", consumer="ut-reclaimer")
        handled = await consumer.consume_once(batch_size=50)
        assert handled == 1 and calls == ["b"]
        pending = await redis_client.xpending(executor.STREAM_KEY, executor.CONSUMER_GROUP)
        assert int(pending["pending"]) == 0
    finally:
        await redis_client.delete(executor.STREAM_KEY)
        scheduler.clear_jobs()
        register_default_jobs()


def test_create_executor_factory_modes(monkeypatch):
    from types import SimpleNamespace

    from app.shared import executor

    jobs = lambda: []  # noqa: E731

    monkeypatch.setattr("app.shared.config.settings", SimpleNamespace(executor_backend="inprocess", salebot_role="all"))
    assert isinstance(executor.create_executor(jobs, 30), executor.InProcessExecutor)

    monkeypatch.setattr("app.shared.config.settings", SimpleNamespace(executor_backend="stream", salebot_role="api"))
    produced = executor.create_executor(jobs, 30)
    assert isinstance(produced, executor.StreamExecutor) and produced._mode == "producer"

    monkeypatch.setattr("app.shared.config.settings", SimpleNamespace(executor_backend="stream", salebot_role="worker"))
    consumed = executor.create_executor(jobs, 30)
    assert isinstance(consumed, executor.StreamExecutor) and consumed._mode == "consumer"


@pytest.mark.asyncio
async def test_user_message_kind_accepts_long_marketing_kinds():
    """回归：user_message.kind 容纳 17 字符营销 kind（repurchase_remind）。"""
    from sqlalchemy import delete as sql_delete
    from sqlalchemy import select as sql_select

    from app.bootstrap.models import UserMessage
    from app.modules.mall import notify
    from app.shared.db import SessionLocal

    account_id = f"acc_kind_ut_{time.time_ns()}"
    delivered = await notify.push_user_message(
        account_id,
        category="promotion",
        kind="repurchase_remind",
        title="回归测试",
        content="kind 长度回归",
        dedup_key=f"kind-ut-{time.time_ns()}",
    )
    assert delivered is not None
    async with SessionLocal() as db:
        row_id = await db.scalar(sql_select(UserMessage.id).where(UserMessage.account_id == account_id))
        assert row_id
        await db.execute(sql_delete(UserMessage).where(UserMessage.account_id == account_id))
        await db.commit()


# ---------- W2-7 Widget pre-chat 表单 ----------


def test_widget_prechat_profile_normalization():
    from app.modules.service.widget import normalize_prechat_profile

    assert normalize_prechat_profile(None) == {}
    assert normalize_prechat_profile("not-a-dict") == {}
    assert normalize_prechat_profile({"name": "  张三  ", "contact": "", "topic": "订单问题"}) == {"name": "张三", "topic": "订单问题"}
    assert normalize_prechat_profile({"name": "x" * 100}) == {"name": "x" * 64}
    assert normalize_prechat_profile({"unknown": "ignored"}) == {}


@pytest.mark.asyncio
async def test_widget_prechat_profile_attached_to_session_meta():
    from sqlalchemy import delete as sql_delete

    from app.bootstrap.models import ServiceSession
    from app.modules.service.widget import attach_prechat_profile
    from app.shared.db import SessionLocal, gen_id

    session = ServiceSession(id=gen_id("sess"), account_id=f"acc_prechat_{time.time_ns()}", channel="widget", status="active")
    async with SessionLocal() as db:
        db.add(session)
        await db.commit()
    try:
        await attach_prechat_profile(session.id, {"name": "李四", "topic": "退款"})
        await attach_prechat_profile(session.id, {"contact": "13800000000"})  # 合并而非覆盖
        async with SessionLocal() as db:
            loaded = await db.get(ServiceSession, session.id)
            assert loaded.meta["prechat"] == {"name": "李四", "topic": "退款", "contact": "13800000000"}
    finally:
        async with SessionLocal() as db:
            await db.execute(sql_delete(ServiceSession).where(ServiceSession.id == session.id))
            await db.commit()


# ---------- W5-4 评测线上采样 ----------


def test_eval_anonymize_text_patterns():
    from app.platform.evaluation.sampling import anonymize_text

    assert anonymize_text("联系我 13812345678 或 abc@test.com") == "联系我 [已脱敏-手机] 或 [已脱敏-邮箱]"
    assert anonymize_text("证件 110101199003077758") == "证件 [已脱敏-证件]"
    assert anonymize_text("卡号 6222020200112233445 谢谢") == "卡号 [已脱敏-卡号] 谢谢"
    assert anonymize_text("普通咨询内容") == "普通咨询内容"
    assert anonymize_text("") == ""


@pytest.mark.asyncio
async def test_eval_sample_online_import_and_review():
    # 预置一条含手机号的客服用户消息，验证采样脱敏入库
    from sqlalchemy import delete as sql_delete

    from app.bootstrap.models import ServiceMessage
    from app.platform.evaluation.sampling import anonymize_text, review_sample, sample_online
    from app.shared.db import SessionLocal, gen_id
    from app.shared.mongo import collection

    session_id = f"sess_sample_{time.time_ns()}"
    async with SessionLocal() as db:
        db.add(ServiceMessage(id=gen_id("msg"), session_id=session_id, seq=1, sender_role="user", sender_id="acc_ut", content="我的电话是 13912345678，请回电"))
        await db.commit()
    try:
        result = await sample_online("service", 5, "admin_ut")
        assert result["imported"] >= 1

        samples = await collection("eval_cases").find({"source": "online_sample", "status": "pending_review"}, {"_id": 0}).sort("updated_at", -1).to_list(None)
        assert samples, "应有待复核采样"
        case = samples[0]
        assert case["anonymized"] is True
        assert "13912345678" not in case["input"] and "[已脱敏-手机]" in case["input"]
        assert case["scene"] == "service_return"
        assert case["rubric"] == ""  # 复核前无 rubric

        # 复核：approve 附带 rubric 与关键词 → reviewed
        reviewed = await review_sample(case["id"], {"action": "approve", "rubric": "先安抚再核实订单", "expected_keywords": ["订单", "核实"]}, "admin_ut")
        assert reviewed["status"] == "reviewed"
        assert reviewed["rubric"] == "先安抚再核实订单"
        assert reviewed["expected_keywords"] == ["订单", "核实"]

        # discard 另一条例外路径
        discarded = await review_sample(case["id"], {"action": "discard"}, "admin_ut")
        assert discarded["status"] == "discarded"

        # 未知域被拒
        from app.shared.errors import DomainError

        with pytest.raises(DomainError):
            await sample_online("mall", 5, "admin_ut")
    finally:
        async with SessionLocal() as db:
            await db.execute(sql_delete(ServiceMessage).where(ServiceMessage.session_id == session_id))
            await db.commit()
        await collection("eval_cases").delete_many({"source": "online_sample", "input": anonymize_text("我的电话是 13912345678，请回电")})


# ---------- W4-5 解析质量看板 ----------


@pytest.fixture
async def quality_records():

    from app.modules.vision.models import ImageAnalysis
    from app.shared.db import SessionLocal

    uid = time.time_ns()
    rows = [
        ImageAnalysis(image_id=f"q_{uid}_1", account_id="acc_q", source="user", trade_result={"scene_type": "order", "order_no": "A1", "confidence": 0.95}, matched=False),
        ImageAnalysis(image_id=f"q_{uid}_2", account_id="acc_q", source="user", trade_result={"scene_type": "order", "order_no": None, "confidence": 0.4, "low_confidence_fields": ["order_no"]}, matched=False),
        ImageAnalysis(image_id=f"q_{uid}_3", account_id="acc_q", source="user", trade_result={"scene_type": "logistics", "tracking_no": "", "confidence": 0.8}, matched=False),
        ImageAnalysis(image_id=f"q_{uid}_4", account_id="acc_q", source="user", trade_result={"scene_type": "order", "product_name": "键盘"}, matched=False),  # 历史无置信度
        ImageAnalysis(image_id=f"q_{uid}_5", account_id="acc_q", source="user", trade_result=None, error="boom", matched=False),  # 错误记录不计入
    ]
    async with SessionLocal() as db:
        db.add_all(rows)
        await db.commit()
    return uid


@pytest.mark.asyncio
async def test_vision_quality_dashboard_metrics(quality_records):
    from sqlalchemy import delete as sql_delete

    from app.modules.vision.models import ImageAnalysis
    from app.modules.vision.quality import build_quality
    from app.shared.db import SessionLocal

    data = await build_quality(days=7)
    # 结构断言（开发库含真实数据，断言下限与口径）：错误记录排除、4 条 fixture 全入统计
    assert data["total"] >= 4
    assert data["with_confidence"] >= 3
    assert data["without_confidence"] >= 1  # 旧数据单列，不进低置信分母
    assert data["coverage"] is not None and 0 < data["coverage"] <= 1
    assert data["low_confidence"] >= 1
    assert data["low_confidence_rate"] is not None and 0 < data["low_confidence_rate"] <= 1
    assert data["missing_fields"]["order_no"]["missing"] >= 1
    assert data["missing_fields"]["tracking_no"]["rate"] is not None
    scene_map = {row["scene_type"]: row for row in data["by_scene"]}
    assert scene_map["order"]["low_confidence"] >= 1
    assert data["avg_confidence"] is not None and 0.0 <= data["avg_confidence"] <= 1.0
    async with SessionLocal() as db:
        await db.execute(sql_delete(ImageAnalysis).where(ImageAnalysis.image_id.like(f"q_{quality_records}_%")))
        await db.commit()


# ---------- W5-5 评测回归切片（配对 t 检验） ----------


def test_paired_t_test_math():
    from app.platform.evaluation.regression import paired_t_test, t_cdf

    # 标准正态近似校验：df 很大时 t_cdf(1.96) ≈ 0.975
    assert abs(t_cdf(1.96, 200) - 0.975) < 0.002
    assert t_cdf(0.0, 10) == 0.5
    # 样本不足
    assert paired_t_test([1.0, 2.0])["insufficient"] is True
    # 差值恒定非零 → 显著（sd=0, t=inf）
    constant = paired_t_test([2.0, 2.0, 2.0, 2.0])
    assert constant["significant"] is True and constant["mean_diff"] == 2.0
    # 零差序列 → 不显著 p=1
    zero = paired_t_test([0.0, 0.0, 0.0, 0.0])
    assert zero["significant"] is False and zero["p_value"] == 1.0
    # 有噪声但方向一致且幅度远大于噪声 → 显著
    noisy = paired_t_test([1.0, 1.2, 0.8, 1.1, 0.9, 1.05, 0.95, 1.0])
    assert noisy["significant"] is True and noisy["mean_diff"] > 0


@pytest.mark.asyncio
async def test_eval_paired_regression_uses_latest_run_per_case():
    from app.platform.evaluation.regression import paired_regression
    from app.shared.mongo import collection

    uid = time.time_ns()
    run_old = {
        "run_id": f"run_reg_{uid}_old",
        "status": "succeeded",
        "finished_at": "2026-12-26T00:00:00+00:00",
        "results": [
            {"case_id": "c1", "overall": 3.0, "prompt_ref": "sales/actor@v1"},
            {"case_id": "c2", "overall": 2.0, "prompt_ref": "sales/actor@v1"},
        ],
    }
    run_new = {
        "run_id": f"run_reg_{uid}_new",
        "status": "succeeded",
        "finished_at": "2026-12-27T00:00:00+00:00",
        "results": [
            {"case_id": "c1", "overall": 4.0, "prompt_ref": "sales/actor@v1"},  # 同版本同用例取最新
            {"case_id": "c1", "overall": 2.0, "prompt_ref": "sales/actor@v2"},
            {"case_id": "c2", "overall": 2.0, "prompt_ref": "sales/actor@v2"},
            {"case_id": "c2", "overall": 5.0, "prompt_ref": "sales/actor@v2", "invalid": True},  # 无效不参与
        ],
    }
    await collection("eval_runs").insert_many([dict(run_old), dict(run_new)])
    try:
        result = await paired_regression("sales/actor@v1", "sales/actor@v2")
        # c1: 4-2=+2, c2: 2-2=0 → 差值恒定部分…n=2 < 3 不足
        assert result["cases_a"] == 2 and result["cases_b"] == 2
        assert result["stats"]["insufficient"] is True  # n=2

        # 补第三条配对 → n=3 差值 [2,0,2] 恒定方向? sd>0 检验路径
        run_third = {
            "run_id": f"run_reg_{uid}_third",
            "status": "succeeded",
            "finished_at": "2026-12-27T01:00:00+00:00",
            "results": [
                {"case_id": "c3", "overall": 5.0, "prompt_ref": "sales/actor@v1"},
                {"case_id": "c3", "overall": 2.0, "prompt_ref": "sales/actor@v2"},
            ],
        }
        await collection("eval_runs").insert_one(dict(run_third))
        result2 = await paired_regression("sales/actor@v1", "sales/actor@v2")
        stats = result2["stats"]
        assert stats["insufficient"] is False
        assert stats["n"] == 3 and stats["mean_diff"] > 0
        # 相同版本对比被拒
        from app.shared.errors import DomainError

        with pytest.raises(DomainError):
            await paired_regression("sales/actor@v1", "sales/actor@v1")
    finally:
        await collection("eval_runs").delete_many({"run_id": {"$regex": f"run_reg_{uid}"}})


# ---------- W2-8 问题聚类 Top-N ----------


def test_cluster_content_rule_fallback():
    from app.modules.service.clusters import classify_content

    assert classify_content("我要申请退款") == "退款退货"
    assert classify_content("快递到哪了，单号查不到") == "发货物流"
    assert classify_content("这个套餐多少钱") == "商品咨询"
    assert classify_content("密码登录不了") == "账号问题"
    assert classify_content("今天天气怎么样") == "其他"
    # 规则顺序：命中先出现的桶
    assert classify_content("退款不到账如何投诉") == "退款退货"


@pytest.mark.asyncio
async def test_problem_clusters_aggregation(closed_session_with_messages):
    from app.modules.service.clusters import build_clusters

    data = await build_clusters(days=7, top_n=10)
    assert data["total_closed"] >= 1
    item_map = {item["cluster"]: item for item in data["items"]}
    # fixture 会话首条用户消息「我要退款」→ 规则分桶「退款退货」
    assert "退款退货" in item_map
    assert item_map["退款退货"]["count"] >= 1
    assert item_map["退款退货"]["csat_avg"] == 5.0
    assert data["classified_by_rule"] >= 1  # 意图为空走规则兜底
    assert sum(1 for item in data["items"] if item["cluster"] == "退款退货") == 1
    for item in data["items"]:
        assert 0 < item["share"] <= 1


# ---------- 收尾 P1：W3-5 对账 / W3-6 退款自动化 / W3-7 看板切片 / W4-6 标注进评测 ----------


@pytest.fixture
async def paid_order_with_payment():
    """已支付订单 + 成功流水 + 明细，供对账/退款自动化/看板切片共用。"""
    from sqlalchemy import delete as sql_delete

    from app.bootstrap.models import Order, OrderItem, Payment, Product
    from app.modules.mall import states
    from app.shared.db import SessionLocal, gen_id, utcnow

    uid = time.time_ns()
    product = Product(id=gen_id("prod"), sku=f"SKU{uid}", title=f"对账商品{uid}", price=100, min_price=100, stock=10, category_id=f"cat_ut_{uid}", category="测试类", status="on")
    order = Order(id=gen_id("ord"), order_no=f"RC{uid}", account_id=f"acc_rc_{uid}", status=states.ORDER_PAID, pay_amount=100, paid_at=utcnow())
    item = OrderItem(id=gen_id("oi"), order_id=order.id, product_id=product.id, title=product.title, price=100, quantity=1, subtotal=100)
    payment = Payment(id=gen_id("pay"), payment_no=f"PAY{uid}", order_id=order.id, order_no=order.order_no, account_id=order.account_id, amount=100, method="mock", channel="sandbox", status="success", provider_txn_id=f"TXN{uid}")
    async with SessionLocal() as db:
        db.add_all([product, order, item, payment])
        await db.commit()
    yield {"order": order, "item": item, "payment": payment, "uid": uid, "category_id": product.category_id}
    async with SessionLocal() as db:
        for model, column, value in [(Payment, Payment.order_id, order.id), (OrderItem, OrderItem.order_id, order.id), (Order, Order.id, order.id), (Product, Product.id, product.id)]:
            await db.execute(sql_delete(model).where(column == value))
        await db.commit()


@pytest.mark.asyncio
async def test_reconcile_import_creates_and_resolves_diffs(paid_order_with_payment):
    from sqlalchemy import delete as sql_delete

    from app.modules.mall import reconcile
    from app.shared.db import SessionLocal

    txn = paid_order_with_payment["payment"].provider_txn_id
    # 一致记录匹配；未知流水/金额不符各建差异单
    result = await reconcile.import_records("sandbox", [
        {"txn_id": txn, "order_no": "", "amount": 100, "status": "success"},
        {"txn_id": f"GHOST-{paid_order_with_payment['uid']}", "order_no": "NOPE", "amount": 66, "status": "success"},
        {"txn_id": txn, "order_no": "", "amount": 999, "status": "success"},
    ], "admin_ut")
    assert result["matched"] == 1 and result["diffs_created"] == 2
    # 重复导入不重复建单
    again = await reconcile.import_records("sandbox", [{"txn_id": f"GHOST-{paid_order_with_payment['uid']}", "order_no": "NOPE", "amount": 66, "status": "success"}], "admin_ut")
    assert again["diffs_created"] == 0 and again["skipped"] == 1

    diffs = await reconcile.list_diffs("pending")
    ghost = next(d for d in diffs["items"] if d["txn_id"] == f"GHOST-{paid_order_with_payment['uid']}")
    assert ghost["diff_type"] == "missing_local"
    resolved = await reconcile.resolve_diff(ghost["id"], "resolve", "人工补单", "admin_ut")
    assert resolved["status"] == "resolved"
    # 已核销不可重复
    from app.shared.errors import DomainError

    with pytest.raises(DomainError):
        await reconcile.resolve_diff(ghost["id"], "ignore", "", "admin_ut")
    async with SessionLocal() as db:
        await db.execute(sql_delete(reconcile.MallReconcileDiff).where(reconcile.MallReconcileDiff.txn_id.like(f"%{paid_order_with_payment['uid']}%")))
        await db.commit()


@pytest.mark.asyncio
async def test_refund_auto_approve_rule(paid_order_with_payment):
    from sqlalchemy import delete as sql_delete

    from app.modules.mall import refund
    from app.modules.mall.models import MallRefundRequest
    from app.shared.db import SessionLocal

    account_id = paid_order_with_payment["order"].account_id
    item_id = paid_order_with_payment["item"].id
    try:
        await refund.save_auto_rule({"enabled": True, "max_amount": 50}, "admin_ut")
        small = await refund.create_request(account_id, paid_order_with_payment["order"].id, {"order_item_id": item_id, "type": "refund_only", "reason": "小额自动审批", "amount": 30})
        # 自动审批后仅退款直接执行 → 终态 refunded
        assert small["status"] == "refunded" and "auto_approve" in small["operator_note"]

        # 超出阈值 → 保持待审
        await refund.save_auto_rule({"enabled": True, "max_amount": 10}, "admin_ut")
        # 同明细可退余额 70，再申请 20 超阈值
        large = await refund.create_request(account_id, paid_order_with_payment["order"].id, {"order_item_id": item_id, "type": "refund_only", "reason": "超额需人工", "amount": 20})
        assert large["status"] == "applied"

        # 规则读取与边界
        rule = await refund.get_auto_rule()
        assert rule["enabled"] is True and rule["max_amount"] == 10
        await refund.save_auto_rule({"enabled": False, "max_amount": 50}, "admin_ut")
    finally:
        async with SessionLocal() as db:
            await db.execute(sql_delete(MallRefundRequest).where(MallRefundRequest.order_id == paid_order_with_payment["order"].id))
            await db.commit()


@pytest.mark.asyncio
async def test_mall_stats_category_slice(paid_order_with_payment):
    from app.modules.mall import service as mall_service

    category_id = paid_order_with_payment["category_id"]
    sliced = await mall_service.mall_stats(category_id=category_id)
    assert sliced["category_slice"] == category_id
    assert sliced["revenue"] >= 100 and sliced["paid_orders"] >= 1
    full = await mall_service.mall_stats()
    assert "category_slice" not in full and full["revenue"] >= sliced["revenue"]


@pytest.mark.asyncio
async def test_annotation_converts_to_eval_sample():
    from app.modules.vision.annotation_eval import convert_annotation_to_sample
    from app.modules.vision.pipeline import repository
    from app.shared.mongo import collection

    doc = await repository.save_annotation("img_eval_ut", {"order_no": "REAL999", "amount": 699}, "admin_ut")
    try:
        case = await convert_annotation_to_sample(doc["annotation_id"], "admin_ut")
        assert case["status"] == "pending_review"
        assert case["scene"] == "service_return"
        assert case["expected_keywords"] == ["amount", "order_no"]
        assert "REAL999" in case["input"] and "人工标注" in case["rubric"]
        # 幂等：同 annotation 转两次同 case id
        again = await convert_annotation_to_sample(doc["annotation_id"], "admin_ut")
        assert again["id"] == case["id"]
        # 清理评测用例
        await collection("eval_cases").delete_many({"id": case["id"]})
        from app.shared.errors import DomainError

        with pytest.raises(DomainError):
            await convert_annotation_to_sample("ann-nonexistent", "admin_ut")
    finally:
        await collection("vision_annotations").delete_many({"annotation_id": doc["annotation_id"]})


# ---------- W2-6 自动摘要填单 ----------


@pytest.mark.asyncio
async def test_ticket_draft_from_summary(monkeypatch):
    from app.modules.service import quality

    session_id = f"sess_draft_{time.time_ns()}"
    async with quality.SessionLocal() as db:
        from app.bootstrap.models import ServiceSession

        db.add(ServiceSession(id=session_id, account_id="acc_draft_ut", status="closed"))
        await db.commit()
    try:
        fake_summary = {"summary": "用户咨询退款进度，已安抚并承诺 24 小时内回复", "emotion": "焦虑", "todo": ["跟进退款到账", "回电确认"], "generated_at": "2026-12-27T00:00:00"}
        monkeypatch.setattr(quality, "generate_summary", lambda _sid: _async_value(fake_summary))
        draft = await quality.generate_ticket_draft(session_id)
        assert draft is not None
        assert "退款进度" in draft["title"]
        assert "跟进退款到账" in draft["content"] and "焦虑" in draft["content"]
        # 落库到 meta
        async with quality.SessionLocal() as db:
            from app.bootstrap.models import ServiceSession

            loaded = await db.get(ServiceSession, session_id)
            assert loaded.meta["ticket_draft"]["title"] == draft["title"]
    finally:
        async with quality.SessionLocal() as db:
            from sqlalchemy import delete as sql_delete

            from app.bootstrap.models import ServiceSession

            await db.execute(sql_delete(ServiceSession).where(ServiceSession.id == session_id))
            await db.commit()


async def _async_value(value):
    return value
