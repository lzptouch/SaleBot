"""合规审查记录契约（第 51 批 · 16 篇 F13）。

改造前
------
合规只有**同步规则审查**：``core/security/output_auditor.audit_output`` 在候选生成
节点里被调一次，结果塞进 metadata 就完事 ——

* 没有「审查工作流」：规则跑完就结束，没有任何可插拔的第二道（模型判定）；
* 没有「审查队列」：一次请求卡住就整条链路卡住，深层审查（模型逐句看）不可能做；
* 没有「审查流水」：事后追查「这条话术当时为什么放行」只能翻日志。

本模块定义异步合规 Agent 的**记录契约**：

* :class:`ComplianceReviewRecord` —— 一次合规审查（输入正文 → 结论 + 证据）；
* :class:`ComplianceStatus` —— 工作流状态机（``pending`` → ``running`` →
  ``done`` / ``failed`` → ``dead_letter``）；
* :class:`ComplianceVerdict` —— 三态结论（``pass`` / ``review`` / ``block``）；
* :class:`ComplianceFinding` —— 一条证据（哪一道、命中什么、给谁看）。

关键约束：**结论只能升级不能降级** —— 规则拦下的内容，模型说「没问题」也不能放行
（:func:`worst_verdict`）；否则「多加一道模型审查」反而成了绕过规则的后门。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

__all__ = [
    "ComplianceFinding",
    "ComplianceReviewRecord",
    "ComplianceStatus",
    "ComplianceVerdict",
    "LAYER_LLM",
    "LAYER_RULES",
    "new_compliance_review",
    "worst_verdict",
]

#: 证据来源：规则层 / 模型层
LAYER_RULES = "rules"
LAYER_LLM = "llm"


class ComplianceStatus(str, Enum):
    """审查工作流状态。"""

    PENDING = "pending"          # 已受理，等待 Agent 处理
    RUNNING = "running"          # Agent 处理中
    DONE = "done"                # 已出结论
    FAILED = "failed"            # 本次失败（可能还会重试）
    DEAD_LETTER = "dead_letter"  # 重试耗尽，等人工介入


class ComplianceVerdict(str, Enum):
    """合规结论（三态）。"""

    PASS = "pass"      # 放行
    REVIEW = "review"  # 需人工复核
    BLOCK = "block"    # 拦截

    @property
    def severity(self) -> int:
        return _SEVERITY[self.value]


_SEVERITY: Dict[str, int] = {"pass": 0, "review": 1, "block": 2}


def worst_verdict(*verdicts: Any) -> ComplianceVerdict:
    """取最严重的一个结论（**只升不降**）。

    字符串 / 枚举都能传；未知值按 ``pass`` 处理（不因为拼错就误拦）。

    实现要点：以 ``pass``（severity=0）为起点逐个比较，
    只有更严重的结论才会替换当前结果，天然保证「只升不降」。
    """
    worst = ComplianceVerdict.PASS
    for item in verdicts:
        if item is None:
            continue  # 跳过未参与审查的层（如某一层未执行）
        # 统一成字符串再查表：枚举取 .value，其余（如历史字符串）直接 str()
        raw = item.value if isinstance(item, ComplianceVerdict) else str(item)
        # 未知值按 pass 兜底：宁可漏升一级，也不因拼写问题抛错或误拦
        verdict = ComplianceVerdict(raw) if raw in _SEVERITY else ComplianceVerdict.PASS
        if verdict.severity > worst.severity:  # 严格大于：同级保留先到者
            worst = verdict
    return worst


@dataclass
class ComplianceFinding:
    """一条合规证据。"""

    #: 来源层（``rules`` / ``llm``）
    layer: str = LAYER_RULES
    #: 规则名 / 模型给出的分类
    rule: str = ""
    #: 严重级别（与审计器一致：info / warn / review / block）
    level: str = "warn"
    #: 人类可读说明
    detail: str = ""
    #: 命中片段
    matches: List[str] = field(default_factory=list)
    #: 该证据对应的建议结论（缺省由 level 推导）
    verdict: str = ""

    def resolved_verdict(self) -> ComplianceVerdict:
        if self.verdict in _SEVERITY:
            return ComplianceVerdict(self.verdict)
        level = (self.level or "").lower()
        if level == "block":
            return ComplianceVerdict.BLOCK
        if level == "review":
            return ComplianceVerdict.REVIEW
        return ComplianceVerdict.PASS

    def to_dict(self) -> Dict[str, Any]:
        return {
            "layer": self.layer,
            "rule": self.rule,
            "level": self.level,
            "detail": self.detail,
            "matches": list(self.matches),
            "verdict": self.resolved_verdict().value,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "ComplianceFinding":
        raw = raw or {}
        return cls(
            layer=str(raw.get("layer") or LAYER_RULES),
            rule=str(raw.get("rule") or ""),
            level=str(raw.get("level") or "warn"),
            detail=str(raw.get("detail") or ""),
            matches=[str(item) for item in (raw.get("matches") or [])],
            verdict=str(raw.get("verdict") or ""),
        )


@dataclass
class ComplianceReviewRecord:
    """一次合规审查。"""

    review_id: str = ""
    candidate_id: str = ""
    thread_id: str = ""
    account_id: str = "unknown"
    #: 被审正文（截断到 :data:`MAX_CONTENT_LEN`）
    content: str = ""
    status: ComplianceStatus = ComplianceStatus.PENDING
    verdict: ComplianceVerdict = ComplianceVerdict.PASS
    #: 汇总级别（block / review / warn / pass）
    level: str = "pass"
    findings: List[ComplianceFinding] = field(default_factory=list)
    #: 已执行的审查层（``rules`` / ``llm``）
    stages: List[str] = field(default_factory=list)
    retry_count: int = 0
    last_error: str = ""
    next_retry_at: str = ""
    #: 处理耗时（毫秒）
    latency_ms: int = 0
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    # ------------------------------------------------------------------ 状态机

    def mark_running(self) -> None:
        self.status = ComplianceStatus.RUNNING
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def mark_done(
        self,
        *,
        verdict: ComplianceVerdict,
        level: str,
        findings: List[ComplianceFinding],
        stages: List[str],
        latency_ms: int = 0,
    ) -> None:
        self.status = ComplianceStatus.DONE
        self.verdict = verdict
        self.level = level
        self.findings = list(findings)
        self.stages = list(stages)
        self.latency_ms = int(latency_ms)
        self.last_error = ""
        self.next_retry_at = ""
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def mark_failed(self, reason: str) -> None:
        self.status = ComplianceStatus.FAILED
        self.last_error = str(reason)[:500]
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def mark_dead_letter(self, reason: str) -> None:
        self.status = ComplianceStatus.DEAD_LETTER
        self.last_error = str(reason)[:500]
        self.next_retry_at = ""
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def schedule_retry(
        self, reason: str, *, max_retries: int, backoff_s: int = 30
    ) -> bool:
        """安排重试；返回 False 表示重试耗尽（应进死信）。"""
        self.retry_count += 1
        self.last_error = str(reason)[:500]
        self.updated_at = datetime.now(timezone.utc).isoformat()
        if self.retry_count >= max_retries:
            self.mark_dead_letter(reason)
            return False
        delay = backoff_s * (2 ** (self.retry_count - 1))
        self.status = ComplianceStatus.PENDING
        self.next_retry_at = (
            datetime.now(timezone.utc) + timedelta(seconds=delay)
        ).isoformat()
        return True

    def retry_due(self, now: Optional[datetime] = None) -> bool:
        if not self.next_retry_at:
            return True
        now = now or datetime.now(timezone.utc)
        try:
            due = datetime.fromisoformat(self.next_retry_at)
        except ValueError:
            return True
        return due <= now

    # ------------------------------------------------------------------ 输出

    def to_dict(self) -> Dict[str, Any]:
        return {
            "review_id": self.review_id,
            "candidate_id": self.candidate_id,
            "thread_id": self.thread_id,
            "account_id": self.account_id,
            "content": self.content,
            "status": self.status.value,
            "verdict": self.verdict.value,
            "level": self.level,
            "findings": [finding.to_dict() for finding in self.findings],
            "stages": list(self.stages),
            "retry_count": self.retry_count,
            "last_error": self.last_error,
            "next_retry_at": self.next_retry_at,
            "latency_ms": self.latency_ms,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "ComplianceReviewRecord":
        raw = raw or {}
        status = str(raw.get("status") or ComplianceStatus.PENDING.value)
        verdict = str(raw.get("verdict") or ComplianceVerdict.PASS.value)
        return cls(
            review_id=str(raw.get("review_id") or ""),
            candidate_id=str(raw.get("candidate_id") or ""),
            thread_id=str(raw.get("thread_id") or ""),
            account_id=str(raw.get("account_id") or "unknown"),
            content=str(raw.get("content") or ""),
            status=(
                ComplianceStatus(status)
                if status in {item.value for item in ComplianceStatus}
                else ComplianceStatus.PENDING
            ),
            verdict=(
                ComplianceVerdict(verdict)
                if verdict in _SEVERITY
                else ComplianceVerdict.PASS
            ),
            level=str(raw.get("level") or "pass"),
            findings=[
                ComplianceFinding.from_dict(item)
                for item in (raw.get("findings") or [])
                if isinstance(item, dict)
            ],
            stages=[str(item) for item in (raw.get("stages") or [])],
            retry_count=int(raw.get("retry_count") or 0),
            last_error=str(raw.get("last_error") or ""),
            next_retry_at=str(raw.get("next_retry_at") or ""),
            latency_ms=int(raw.get("latency_ms") or 0),
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )


#: 单次审查正文长度上限（超长正文按前 N 字符审：合规风险几乎都出现在开头论述里）
MAX_CONTENT_LEN = 8000


def new_compliance_review(
    *,
    content: str,
    candidate_id: str = "",
    thread_id: str = "",
    account_id: str = "unknown",
) -> ComplianceReviewRecord:
    """创建一条待审记录（``review_id`` 即幂等键）。"""
    return ComplianceReviewRecord(
        review_id=f"cr-{uuid.uuid4().hex[:16]}",
        candidate_id=candidate_id,
        thread_id=thread_id,
        account_id=account_id,
        content=str(content or "")[:MAX_CONTENT_LEN],
    )
