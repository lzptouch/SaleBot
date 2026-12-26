"""合规审查异步 Agent（第 51 批 · 16 篇 F13）。

分工
----
* :class:`ComplianceAgent` —— **审查工作流**本身：规则层 → 模型层 → 汇总结论。
  纯函数式（输入正文，输出证据 + 结论），不碰存储、不碰队列，便于单测与复用。
* :class:`ComplianceService` —— 围绕 Agent 的**异步外壳**：受理（入队）→ 后台
  worker 消费 → 落库 → 重试 / 死信 → 查询与统计。

为什么必须异步
--------------
同步审查只能做「关键词 + 正则」这一档（毫秒级、零依赖）。而「有没有暗示保本」
「话术是否诱导」这类判断必须让模型逐句读 —— 一次几百毫秒到几秒。放在候选生成的
请求链路里做，会把回复延迟直接拉高一个量级；放在后台做，前端体验不变，还能重试。

关键设计
--------
1. **只升不降**：规则层判 ``block``，模型层说 ``pass`` 也不会放行（``worst_verdict``）。
2. **失败不阻断**：模型层异常 → 只记 warn 证据，结论退化为规则层结论；
   落库异常 → 内存镜像兜底，受理照常返回。
3. **有界队列 + 指数退避 + 死信**：不让坏输入把 worker 拖死，也不静默丢单。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.schemas.database.compliance_review import (
    LAYER_LLM,
    LAYER_RULES,
    ComplianceFinding,
    ComplianceReviewRecord,
    ComplianceStatus,
    ComplianceVerdict,
    new_compliance_review,
    worst_verdict,
)
from app.shared.config import config

logger = logging.getLogger(__name__)

__all__ = [
    "ComplianceAgent",
    "ComplianceService",
    "ComplianceStore",
    "get_compliance_service",
    "reset_compliance_service",
]

#: 模型判定器的签名：``(正文) -> {"verdict": str, "reasons": [str]}``
LLMJudge = Callable[[str], Awaitable[Dict[str, Any]]]

_LEVEL_BY_VERDICT = {
    "pass": "pass",
    "review": "review",
    "block": "block",
}


class ComplianceAgent:
    """合规审查工作流（规则层 + 可选模型层）。

    Args:
        llm_enabled: 是否启用模型层。缺省读 ``SALEHELPER_COMPLIANCE_AGENT_LLM_ENABLED``
            （默认 **关闭**：模型审查有成本，且会把结论从「确定性」变成「概率性」，
            生产应由运维显式打开）。
        llm_judge: 注入的判定器（测试 / 私有化自研模型）；None 时用默认 LLM。
        llm_timeout_s: 模型层超时，超时按「模型层不可用」处理（fail-open）。
    """

    def __init__(
        self,
        *,
        llm_enabled: Optional[bool] = None,
        llm_judge: Optional[LLMJudge] = None,
        llm_timeout_s: Optional[float] = None,
    ) -> None:
        self._llm_enabled = (
            bool(
                getattr(config, "SALEHELPER_COMPLIANCE_AGENT_LLM_ENABLED", False)
                or getattr(config, "SALEHELPER_COMPLIANCE_LLM_JUDGE_ENABLED", False)
            )
            if llm_enabled is None
            else bool(llm_enabled)
        )
        self._llm_judge = llm_judge
        self._llm_timeout_s = float(
            llm_timeout_s
            if llm_timeout_s is not None
            else getattr(
                config,
                "SALEHELPER_COMPLIANCE_LLM_JUDGE_TIMEOUT_S",
                getattr(config, "SALEHELPER_COMPLIANCE_AGENT_LLM_TIMEOUT_S", 15),
            )
        )

    @property
    def llm_enabled(self) -> bool:
        return self._llm_enabled

    # ------------------------------------------------------------------ 规则层

    @staticmethod
    def rules_findings(text: str) -> List[ComplianceFinding]:
        """规则层：敏感词 / 收益承诺 / 风险披露 + 提示词注入。"""
        findings: List[ComplianceFinding] = []
        try:
            from app.shared.security.output_auditor import audit_output


            audit = audit_output(text)
            for item in audit.findings:
                findings.append(
                    ComplianceFinding(
                        layer=LAYER_RULES,
                        rule=item.rule,
                        level=item.level,
                        detail=item.detail,
                        matches=list(item.matches),
                    )
                )
        except Exception as exc:  # noqa: BLE001 - 规则层异常不应阻断审查
            logger.warning("[Compliance] 规则审查失败：%s", exc)
            findings.append(
                ComplianceFinding(
                    layer=LAYER_RULES,
                    rule="rules_error",
                    level="warn",
                    detail=f"规则审查执行失败：{exc}"[:300],
                )
            )

        try:
            from app.shared.security.injection_detector import detect_injection


            report = detect_injection(text)
            if report.is_injection:
                findings.append(
                    ComplianceFinding(
                        layer=LAYER_RULES,
                        rule="injection_detected",
                        level="review",
                        detail=f"疑似提示词注入（score={report.score:.2f}）",
                        matches=[match.label for match in report.matches][:5],
                        verdict=ComplianceVerdict.REVIEW.value,
                    )
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Compliance] 注入检测失败：%s", exc)

        return findings

    # ------------------------------------------------------------------ 模型层

    async def llm_findings(self, text: str) -> List[ComplianceFinding]:
        if not self._llm_enabled:
            return []
        judge = self._llm_judge or _default_judge
        try:
            raw = await asyncio.wait_for(judge(text), timeout=self._llm_timeout_s)
        except asyncio.TimeoutError:
            logger.warning(
                "[Compliance] 模型层超时（%.1fs），按不可用处理", self._llm_timeout_s
            )
            return [
                ComplianceFinding(
                    layer=LAYER_LLM,
                    rule="llm_timeout",
                    level="warn",
                    detail="模型审查超时，已退化为规则结论",
                )
            ]
        except Exception as exc:  # noqa: BLE001 - 模型层失败不阻断
            logger.warning("[Compliance] 模型层失败：%s", exc)
            return [
                ComplianceFinding(
                    layer=LAYER_LLM,
                    rule="llm_error",
                    level="warn",
                    detail=f"模型审查失败：{exc}"[:300],
                )
            ]

        verdict = str((raw or {}).get("verdict") or "pass").lower()
        if verdict not in _LEVEL_BY_VERDICT:
            verdict = "pass"
        reasons = [str(item) for item in ((raw or {}).get("reasons") or [])][:8]
        if verdict == "pass" and not reasons:
            return []
        return [
            ComplianceFinding(
                layer=LAYER_LLM,
                rule=f"llm_{verdict}",
                level=_LEVEL_BY_VERDICT[verdict],
                detail="；".join(reasons)[:600] or "模型判定",
                matches=reasons[:5],
                verdict=verdict,
            )
        ]

    # ------------------------------------------------------------------ 工作流

    async def review(
        self, text: str
    ) -> tuple[ComplianceVerdict, str, List[ComplianceFinding], List[str]]:
        """跑完整审查工作流，返回 ``(verdict, level, findings, stages)``。"""
        findings: List[ComplianceFinding] = []
        stages: List[str] = []

        findings.extend(self.rules_findings(text))
        stages.append(LAYER_RULES)

        # 规则层已经判 block 时**不再调模型**：既省钱，也避免模型「洗白」结论
        current = worst_verdict(*[item.resolved_verdict() for item in findings])
        if self._llm_enabled and current is not ComplianceVerdict.BLOCK:
            llm_items = await self.llm_findings(text)
            if llm_items:
                findings.extend(llm_items)
                stages.append(LAYER_LLM)

        verdict = worst_verdict(*[item.resolved_verdict() for item in findings])
        return verdict, _LEVEL_BY_VERDICT[verdict.value], findings, stages


async def _default_judge(text: str) -> Dict[str, Any]:
    """默认模型判定器：委托给 :mod:`app.core.security.llm_judge`。

    第 57 批：判定逻辑（prompt / JSON 解析 / 超时 / 缓存 / 指标）抽到独立模块，
    这样「异步合规 Agent」（本文件）与「同步候选复核」（主链路）共用同一套判定，
    不会出现两处 prompt 漂移。这里只保留向后兼容的函数签名。
    """
    from app.shared.security.llm_judge import invoke_judge_api


    return await invoke_judge_api(text)


class ComplianceStore:
    """审查记录存储：内存镜像 + Mongo 尽力持久化。

    为什么内存也留一份：Mongo 不可用时接口不该 500（合规审查是「旁路能力」，
    主链路不能因为它挂掉），而且单实例部署下内存镜像就够查询用。
    """

    def __init__(
        self,
        *,
        collection_factory: Optional[Callable[[], Any]] = None,
        retention_days: Optional[int] = None,
    ) -> None:
        self._collection_factory = collection_factory
        self._memory: Dict[str, ComplianceReviewRecord] = {}
        self._retention_days = int(
            retention_days
            if retention_days is not None
            else getattr(config, "SALEHELPER_COMPLIANCE_AGENT_RETENTION_DAYS", 90)
        )
        self.persist_errors = 0

    def _collection(self) -> Any:
        if self._collection_factory is not None:
            return self._collection_factory()
        from app.infrastructure.connector.mongo_manager import get_collection


        return get_collection("compliance_reviews")

    @staticmethod
    def _expire_at(retention_days: int) -> datetime:
        from datetime import timedelta

        return datetime.now(timezone.utc) + timedelta(days=max(1, retention_days))

    async def save(self, record: ComplianceReviewRecord) -> None:
        self._memory[record.review_id] = record
        doc = record.to_dict()
        doc["_id"] = record.review_id
        doc["expire_at"] = self._expire_at(self._retention_days)
        try:
            collection = self._collection()
            await collection.update_one(
                {"_id": record.review_id}, {"$set": doc}, upsert=True
            )
        except Exception as exc:  # noqa: BLE001 - 落库失败不阻断
            self.persist_errors += 1
            logger.warning("[Compliance] 审查记录落库失败（已内存兜底）：%s", exc)

    async def get(self, review_id: str) -> Optional[ComplianceReviewRecord]:
        cached = self._memory.get(review_id)
        if cached is not None:
            return cached
        try:
            collection = self._collection()
            doc = await collection.find_one({"_id": review_id})
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Compliance] 读取审查记录失败：%s", exc)
            return None
        if not doc:
            return None
        record = ComplianceReviewRecord.from_dict(doc)
        self._memory[record.review_id] = record
        return record

    async def list_reviews(
        self, *, status: Optional[str] = None, limit: int = 50
    ) -> List[ComplianceReviewRecord]:
        limit = max(1, min(int(limit), 200))
        # 内存镜像按更新时间倒序（单实例即最新真相）
        items = list(self._memory.values())
        if status:
            items = [item for item in items if item.status.value == status]
        items.sort(key=lambda item: item.updated_at, reverse=True)
        if items:
            return items[:limit]
        try:
            collection = self._collection()
            query: Dict[str, Any] = {}
            if status:
                query["status"] = status
            cursor = collection.find(query).sort("updated_at", -1).limit(limit)
            docs = await cursor.to_list(length=limit)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Compliance] 列出审查记录失败：%s", exc)
            return []
        return [ComplianceReviewRecord.from_dict(doc) for doc in docs]

    async def list_unfinished(self) -> List[ComplianceReviewRecord]:
        """直接扫描 Mongo 中需继续执行的记录，不走内存镜像快捷路径。

        ``retry`` 兼容外部/历史记录；模型内的退避重试仍统一使用 ``pending``。
        ``failed`` 也属于未完结状态，避免旧版本记录永久滞留。
        """
        try:
            cursor = self._collection().find(
                {"status": {"$in": ["pending", "running", "retry", "failed"]}}
            )
            sort = getattr(cursor, "sort", None)
            if callable(sort):
                cursor = sort("updated_at", 1)
            docs = await cursor.to_list(length=None)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Compliance] 扫描未完结审查失败：%s", exc)
            return []
        records: List[ComplianceReviewRecord] = []
        for doc in docs or []:
            try:
                record = ComplianceReviewRecord.from_dict(doc)
                if not record.review_id:
                    continue
                self._memory[record.review_id] = record
                records.append(record)
            except Exception as exc:  # noqa: BLE001 - 单条坏数据不阻塞恢复
                logger.warning("[Compliance] 未完结审查记录损坏，跳过：%s", exc)
        return records

    async def stats(self) -> Dict[str, Any]:
        records = list(self._memory.values())
        by_status: Dict[str, int] = {}
        by_verdict: Dict[str, int] = {}
        for record in records:
            by_status[record.status.value] = by_status.get(record.status.value, 0) + 1
            if record.status is ComplianceStatus.DONE:
                by_verdict[record.verdict.value] = (
                    by_verdict.get(record.verdict.value, 0) + 1
                )
        return {
            "total": len(records),
            "by_status": by_status,
            "by_verdict": by_verdict,
        }


class ComplianceService:
    """合规审查异步服务：受理 → 有界队列 → 后台 worker → 落库。"""

    def __init__(
        self,
        *,
        store: Optional[ComplianceStore] = None,
        agent: Optional[ComplianceAgent] = None,
        max_queue_size: Optional[int] = None,
        max_retries: Optional[int] = None,
        retry_backoff_s: Optional[int] = None,
        batch_size: Optional[int] = None,
    ) -> None:
        self._store = store or ComplianceStore()
        self._agent = agent or ComplianceAgent()
        self._max_queue = int(
            max_queue_size
            if max_queue_size is not None
            else getattr(config, "SALEHELPER_COMPLIANCE_AGENT_QUEUE_SIZE", 200)
        )
        self._max_retries = int(
            max_retries
            if max_retries is not None
            else getattr(config, "SALEHELPER_COMPLIANCE_AGENT_MAX_RETRIES", 3)
        )
        self._retry_backoff_s = int(
            retry_backoff_s
            if retry_backoff_s is not None
            else getattr(config, "SALEHELPER_COMPLIANCE_AGENT_RETRY_BACKOFF_S", 30)
        )
        self._batch_size = int(batch_size or 10)
        self._queue: asyncio.Queue[str] = asyncio.Queue(maxsize=max(1, self._max_queue))
        self._pending: Dict[str, ComplianceReviewRecord] = {}
        self._queued_ids: set[str] = set()
        self._requeue_backlog: deque[str] = deque()
        self._backlog_ids: set[str] = set()
        self._worker_task: Optional[asyncio.Task[None]] = None
        self._running = False
        self.processed = 0
        self.failed = 0
        self.dead_letters = 0

    # ------------------------------------------------------------------ 属性

    @property
    def queue_depth(self) -> int:
        return self._queue.qsize() + len(self._requeue_backlog)

    @property
    def agent(self) -> ComplianceAgent:
        return self._agent

    @property
    def store(self) -> ComplianceStore:
        return self._store

    # ------------------------------------------------------------------ 受理

    async def submit(
        self,
        content: str,
        *,
        candidate_id: str = "",
        thread_id: str = "",
        account_id: str = "unknown",
    ) -> ComplianceReviewRecord:
        """受理一次审查；队列满时抛 :class:`RuntimeError`（调用方决定降级）。"""
        if self._queue.full():
            raise RuntimeError("合规审查队列已满")
        record = new_compliance_review(
            content=content,
            candidate_id=candidate_id,
            thread_id=thread_id,
            account_id=account_id,
        )
        self._pending[record.review_id] = record
        await self._store.save(record)
        self._queue.put_nowait(record.review_id)
        self._queued_ids.add(record.review_id)
        return record

    async def review_now(
        self, content: str, *, candidate_id: str = "", thread_id: str = ""
    ) -> ComplianceReviewRecord:
        """同步跑一次（供「先看结论再决定要不要发」的调用方），不经过队列。"""
        record = new_compliance_review(
            content=content, candidate_id=candidate_id, thread_id=thread_id
        )
        started = time.perf_counter()
        record.mark_running()
        verdict, level, findings, stages = await self._agent.review(record.content)
        record.mark_done(
            verdict=verdict,
            level=level,
            findings=findings,
            stages=stages,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        await self._store.save(record)
        return record

    # ------------------------------------------------------------------ 消费

    async def run_once(self, *, limit: int = 0) -> int:
        """消费一批待审任务（测试 / 手动驱动用），返回成功处理数。"""
        limit = int(limit or self._batch_size)
        processed = 0
        for _ in range(max(1, limit)):
            if self._queue.empty():
                break
            review_id = self._queue.get_nowait()
            self._queued_ids.discard(review_id)
            self._fill_queue()
            record = self._pending.get(review_id)
            if record is None:
                continue
            ok = await self._process(record)
            if ok:
                processed += 1
        return processed

    async def _process(self, record: ComplianceReviewRecord) -> bool:
        if not record.retry_due():
            # 退避未到期：放回队列尾部，等下一个 tick
            self._requeue(record.review_id)
            return False
        started = time.perf_counter()
        record.mark_running()
        record.next_retry_at = ""
        await self._store.save(record)
        try:
            verdict, level, findings, stages = await self._agent.review(record.content)
        except Exception as exc:  # noqa: BLE001 - 任何异常都走重试/死信
            self.failed += 1
            keep = record.schedule_retry(
                str(exc), max_retries=self._max_retries, backoff_s=self._retry_backoff_s
            )
            await self._store.save(record)
            if keep:
                self._requeue(record.review_id)
            else:
                self.dead_letters += 1
                self._pending.pop(record.review_id, None)
            logger.warning("[Compliance] 审查 %s 失败：%s", record.review_id, exc)
            return False

        record.mark_done(
            verdict=verdict,
            level=level,
            findings=findings,
            stages=stages,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        await self._store.save(record)
        self._pending.pop(record.review_id, None)
        self.processed += 1
        return True

    def _requeue(self, review_id: str) -> None:
        if review_id in self._queued_ids or review_id in self._backlog_ids:
            return
        try:
            self._queue.put_nowait(review_id)
            self._queued_ids.add(review_id)
        except asyncio.QueueFull:
            # Mongo 中的未完结记录可能多于本地容量，不能只恢复前一页。
            self._requeue_backlog.append(review_id)
            self._backlog_ids.add(review_id)

    def _fill_queue(self) -> None:
        while self._requeue_backlog and not self._queue.full():
            review_id = self._requeue_backlog.popleft()
            self._backlog_ids.discard(review_id)
            if review_id not in self._pending or review_id in self._queued_ids:
                continue
            self._queue.put_nowait(review_id)
            self._queued_ids.add(review_id)

    async def _recover_unfinished(self) -> None:
        records = await self._store.list_unfinished()
        for record in records:
            if record.status is ComplianceStatus.RUNNING:
                # running 只可能是上次中断留下的；显式回到 pending 再执行一次。
                record.status = ComplianceStatus.PENDING
                record.next_retry_at = ""
                await self._store.save(record)
            self._pending[record.review_id] = record
            self._requeue(record.review_id)
        if records:
            logger.info("[Compliance] 从 Mongo 恢复 %d 条未完结审查", len(records))

    # ------------------------------------------------------------------ worker

    async def start_worker(self, *, idle_sleep_s: float = 0.5) -> None:
        if self._worker_task and not self._worker_task.done():
            return
        await self._recover_unfinished()
        self._running = True
        self._worker_task = asyncio.create_task(self._worker_loop(idle_sleep_s))

    async def stop_worker(self) -> None:
        self._running = False
        if self._worker_task:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                logger.debug("吞异常改为留痕（best-effort 语义不变）", exc_info=True)
            self._worker_task = None

    async def _worker_loop(self, idle_sleep_s: float) -> None:
        while self._running:
            try:
                processed = await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - worker 不能死
                logger.warning("[Compliance] worker 循环异常：%s", exc)
                processed = 0
            await asyncio.sleep(0 if processed else idle_sleep_s)

    # ------------------------------------------------------------------ 查询

    async def get(self, review_id: str) -> Optional[ComplianceReviewRecord]:
        return await self._store.get(review_id)

    async def list_reviews(
        self, *, status: Optional[str] = None, limit: int = 50
    ) -> List[ComplianceReviewRecord]:
        return await self._store.list_reviews(status=status, limit=limit)

    async def stats(self) -> Dict[str, Any]:
        data = await self._store.stats()
        data.update(
            {
                "queue_depth": self.queue_depth,
                "processed": self.processed,
                "failed": self.failed,
                "dead_letters": self.dead_letters,
                "llm_enabled": self._agent.llm_enabled,
            }
        )
        return data

    def describe(self) -> Dict[str, Any]:
        return {
            "queue_size": self._max_queue,
            "max_retries": self._max_retries,
            "retry_backoff_s": self._retry_backoff_s,
            "batch_size": self._batch_size,
            "llm_enabled": self._agent.llm_enabled,
        }


_service: Optional[ComplianceService] = None


def get_compliance_service() -> ComplianceService:
    global _service
    if _service is None:
        _service = ComplianceService()
    return _service


def reset_compliance_service(service: Optional[ComplianceService] = None) -> None:
    global _service
    _service = service
