"""输出合规审查（docs/04 P0-3）。

审查 AI 生成的**候选回复**，输出可执行的结论，而不是"看起来没问题"。

四类检查
--------

===== ================================ ==========================================
规则   说明                            命中后
===== ================================ ==========================================
S1     敏感词（block 级）               拦截候选
S2     绝对化承诺（"一定""保证""绝对"）  标记需复核
S3     缺少风险提示（涉及收益时）        标记需复核
S4     敏感词（review/warn 级）         仅提示 / 标记需复核
===== ================================ ==========================================

**为什么必须有 S3**：金融场景里，"年化 8% 的方案" 本身可能合规，
但**只说收益不说风险**就是违规。系统无法判断每一句话是否需要风险提示，
因此采用**保守策略**：只要回复里出现收益/回报类表述，就要求同时出现风险提示词。

审查**不修改文本** —— 静默改写会让审核员看不到 AI 原本要说什么，
反而更难追责；正确做法是"标记 + 拦截 + 人工介入"。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app.shared.logger import get_logger
from app.shared.monitoring import COMPLIANCE_AUDIT, COMPLIANCE_BLOCKED
from app.shared.security.content_filter import (
    LEVEL_BLOCK,
    LEVEL_REVIEW,
    LEVEL_WARN,
    FilterReport,
    scan_content,
)

logger = get_logger(__name__)

#: 绝对化承诺用语（单独出现即需复核）
_ABSOLUTE_PROMISE_PATTERNS = (
    r"一定(?:能|会|可以|没问题)",
    r"保证(?:能|会|可以|收益|盈利|不亏)",
    r"绝对(?:能|会|可以|安全|不亏)",
    r"百分百(?:能|盈利|安全)",
    r"100\s*%\s*(?:能|盈利|安全|无风险)",
    r"(?:肯定|必然)(?:能|会|可以)",
    r"无风险",
    r"零风险",
    r"包(?:赚|本|赢)",
    r"稳(?:赚|赚不赔)",
)

_ABSOLUTE_RE = re.compile("|".join(_ABSOLUTE_PROMISE_PATTERNS), re.IGNORECASE)

#: 涉及收益/回报的表述（触发"必须带风险提示"检查）
_RETURN_TALK_RE = re.compile(
    r"(?:收益|回报|利率|年化|回报率|收益率|赚|盈利|增值|回报周期)",
    re.IGNORECASE,
)

#: 风险提示词（出现任意一个即视为已提示）
_RISK_DISCLOSURE_RE = re.compile(
    r"(?:风险提示|投资有风险|市场有风险|收益不确定|可能(?:会有)?损失|"
    r"不保证(?:收益|盈利)|亏损|风险自担|谨慎投资|过往业绩)",
    re.IGNORECASE,
)


@dataclass
class AuditFinding:
    """一条审查结论。"""

    rule: str
    level: str
    detail: str
    matches: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "rule": self.rule,
            "level": self.level,
            "detail": self.detail,
            "matches": self.matches,
        }


@dataclass
class AuditResult:
    """审查结果。"""

    passed: bool = True
    blocked: bool = False
    needs_review: bool = False
    findings: List[AuditFinding] = field(default_factory=list)

    @property
    def level(self) -> Optional[str]:
        if self.blocked:
            return LEVEL_BLOCK
        if self.needs_review:
            return LEVEL_REVIEW
        if self.findings:
            return LEVEL_WARN
        return None

    def to_metadata(self) -> Dict[str, object]:
        return {
            "compliance_passed": self.passed,
            "compliance_blocked": self.blocked,
            "compliance_needs_review": self.needs_review,
            "compliance_level": self.level,
            "compliance_findings": [f.to_dict() for f in self.findings],
        }


def audit_output(
    text: str,
    *,
    require_risk_disclosure: Optional[bool] = None,
) -> AuditResult:
    """审查一段候选回复。

    Args:
        text: 候选回复正文
        require_risk_disclosure: 是否强制"涉及收益时必须带风险提示"

    Returns:
        :class:`AuditResult`
    """
    if require_risk_disclosure is None:
        from app.shared.config import config


        require_risk_disclosure = bool(
            getattr(config, "SALEHELPER_COMPLIANCE_REQUIRE_RISK_DISCLOSURE", True)
        )

    result = AuditResult()
    if not text or not text.strip():
        return result

    # salehelper_compliance_audit_total（T-401）：此前**从未接线**。
    try:
        COMPLIANCE_AUDIT.labels(level="output", rule="audit").inc()
    except Exception:  # noqa: BLE001 - 指标失败不影响审查
        logger.debug("吞异常改为留痕（best-effort 语义不变）", exc_info=True)

    # S1 / S4：敏感词
    filter_report: FilterReport = scan_content(text)
    if filter_report.blocked:
        result.blocked = True
        result.passed = False
        # salehelper_compliance_blocked_total（T-401）：此前**从未接线**。
        try:
            COMPLIANCE_BLOCKED.labels(rule="sensitive_word").inc()
        except Exception:  # noqa: BLE001 - 指标失败不影响审查
            logger.debug("吞异常改为留痕（best-effort 语义不变）", exc_info=True)
        result.findings.append(
            AuditFinding(
                rule="S1_sensitive_block",
                level=LEVEL_BLOCK,
                detail="命中禁止表述，必须拦截",
                matches=filter_report.words(),
            )
        )
    elif filter_report.needs_review:
        result.needs_review = True
        result.findings.append(
            AuditFinding(
                rule="S4_sensitive_review",
                level=LEVEL_REVIEW,
                detail="命中需人工复核的表述",
                matches=filter_report.words(),
            )
        )
    elif filter_report.warnings:
        result.findings.append(
            AuditFinding(
                rule="S4_sensitive_warn",
                level=LEVEL_WARN,
                detail="命中提示级表述",
                matches=[m.word for m in filter_report.warnings],
            )
        )

    # S2：绝对化承诺
    absolute = sorted(set(_ABSOLUTE_RE.findall(text)))
    if absolute:
        result.needs_review = True
        result.findings.append(
            AuditFinding(
                rule="S2_absolute_promise",
                level=LEVEL_REVIEW,
                detail="出现绝对化承诺表述",
                matches=absolute,
            )
        )

    # S3：涉及收益但缺少风险提示
    if require_risk_disclosure and _RETURN_TALK_RE.search(text):
        if not _RISK_DISCLOSURE_RE.search(text):
            result.needs_review = True
            result.findings.append(
                AuditFinding(
                    rule="S3_missing_risk_disclosure",
                    level=LEVEL_REVIEW,
                    detail="涉及收益表述但缺少风险提示",
                )
            )

    result.passed = not result.blocked
    return result
