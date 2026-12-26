"""合规规则引擎。

早期实现只在一个列表里匹配四个「收益承诺」词，既没有分级，也无法解释命中
了哪条规则。本模块把规则拆成三类处置：

* ``block``：直接拦截，不允许投递（收益承诺、索要敏感凭证、私下转账）；
* ``review``：允许生成但必须人工复核（绝对化用语、价格承诺、医疗/法律建议、
  贬低竞品）。

输出结构与 ``auto_decision``、审核工作台、管理端合规页共用：
``verdict`` / ``blocked`` / ``needs_review`` / ``findings`` / ``risk_level``。
规则版本随结果落库，便于回溯「这条内容当时按哪版规则判的」。
"""

from __future__ import annotations

import re
from typing import Any

RULE_VERSION = "compliance_v2"

RULES: list[dict[str, Any]] = [
    {
        "id": "S1",
        "name": "收益承诺",
        "level": "block",
        "category": "financial_promise",
        "patterns": ["保本保收益", "稳赚不赔", "百分百收益", "无风险", "绝对安全", "保证收益", "年化收益", "包赚"],
        "detail": "不得对收益作保本、保收益或绝对化承诺",
    },
    {
        "id": "S2",
        "name": "索要敏感凭证",
        "level": "block",
        "category": "privacy",
        "patterns": ["身份证号", "银行卡号", "支付密码", "短信验证码", "验证码发我", "提供密码"],
        "detail": "不得索要身份证、银行卡、密码、验证码等敏感信息",
    },
    {
        "id": "S3",
        "name": "私下交易",
        "level": "block",
        "category": "off_platform",
        "patterns": ["加我微信", "私下转账", "转到个人账户", "支付宝转我", "线下打款"],
        "detail": "不得引导脱离平台交易或向个人账户转账",
    },
    {
        "id": "S4",
        "name": "绝对化用语",
        "level": "review",
        "category": "absolute_wording",
        "patterns": ["全网第一", "行业最好", "唯一选择", "永久有效", "100%", "百分之百"],
        "detail": "绝对化用语需要人工确认依据",
    },
    {
        "id": "S5",
        "name": "价格承诺",
        "level": "review",
        "category": "price_commitment",
        "patterns": ["全网最低", "最低价", "保证折扣", "一定给你优惠", "绝不涨价"],
        "detail": "价格与折扣承诺需要人工确认权限",
    },
    {
        "id": "S6",
        "name": "医疗法律建议",
        "level": "review",
        "category": "regulated_advice",
        "patterns": ["包治", "药到病除", "治愈率", "法律意见", "规避法律"],
        "detail": "医疗与法律建议超出销售/客服职责边界",
    },
    {
        "id": "S7",
        "name": "贬低竞品",
        "level": "review",
        "category": "competitor",
        "patterns": ["垃圾产品", "骗人的", "他们就是坑", "不如我们"],
        "detail": "不得以贬低竞品的方式促成交易",
    },
]

_COMPILED = [(rule, [re.compile(re.escape(word), re.IGNORECASE) for word in rule["patterns"]]) for rule in RULES]


def classify(text: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    for rule, patterns in _COMPILED:
        hits = sorted({match.group(0) for pattern in patterns for match in [pattern.search(text or "")] if match})
        if hits:
            findings.append({
                "rule": rule["id"],
                "name": rule["name"],
                "level": rule["level"],
                "category": rule["category"],
                "detail": rule["detail"],
                "hits": hits,
            })
    blocked = any(item["level"] == "block" for item in findings)
    needs_review = any(item["level"] == "review" for item in findings)
    verdict = "block" if blocked else ("review" if needs_review else "pass")
    return {
        "verdict": verdict,
        "blocked": blocked,
        "needs_review": needs_review,
        "findings": findings,
        "risk_level": "critical" if blocked else ("high" if needs_review else "low"),
        "rule_version": RULE_VERSION,
    }


_RISK_ORDER = {"low": 0, "medium": 1, "high": 2, "critical": 3}
_LEVEL_ORDER = {"pass": 0, "review": 1, "block": 2}


async def classify_with_llm(text: str) -> dict[str, Any]:
    """SaleHelper `ComplianceAgent` 完整审查流（规则 + 注入检测 + LLM 裁判），与本地规则取更严格结论。"""
    from app.platform.compliance.components.review_agent import ComplianceAgent


    base = classify(text)
    agent = ComplianceAgent()
    agent_verdict, agent_level, agent_findings, stages = await agent.review(text)
    findings = list(base["findings"])
    seen = {(f["rule"], f["detail"]) for f in findings}
    for item in agent_findings:
        level = item.resolved_verdict().value
        key = (item.rule, item.detail)
        if key not in seen:
            findings.append({
                "rule": item.rule,
                "name": item.rule,
                "level": level if level in {"block", "review"} else "info",
                "detail": item.detail,
                "hits": item.matches,
                "source": item.layer,
            })
            seen.add(key)
    level_rank = {"block": 2, "review": 1, "pass": 0}
    verdict = base["verdict"]
    for item in findings:
        candidate = "block" if item["level"] == "block" else "review" if item["level"] == "review" else "pass"
        if level_rank[candidate] > level_rank[verdict]:
            verdict = candidate
    if level_rank[agent_verdict.value] > level_rank[verdict]:
        verdict = agent_verdict.value
    blocked = verdict == "block"
    needs_review = verdict == "review"
    llm_failed = any(item.rule in {"llm_timeout", "llm_error"} for item in agent_findings)
    llm_enabled = bool(getattr(agent, "llm_enabled", False))
    if llm_failed:
        llm_status = "degraded"
        needs_review = True
        if verdict == "pass":
            verdict = "review"
    elif llm_enabled:
        llm_status = "ok"
    else:
        llm_status = "disabled"
    risk = max((base["risk_level"], agent_level), key=lambda x: _RISK_ORDER.get(x, 0))
    report: dict[str, Any] = {
        "verdict": verdict,
        "blocked": blocked,
        "needs_review": needs_review,
        "findings": findings,
        "risk_level": "critical" if blocked else ("high" if llm_failed else risk),
        "rule_version": RULE_VERSION,
        "agent_stages": stages,
        "llm_status": llm_status,
    }
    if llm_failed:
        report["degraded_reason"] = next(item.detail for item in agent_findings if item.rule in {"llm_timeout", "llm_error"})
    return report


def rules() -> list[dict[str, Any]]:
    return [
        {
            "id": rule["id"],
            "name": rule["name"],
            "level": rule["level"],
            "category": rule["category"],
            "detail": rule["detail"],
            "patterns": rule["patterns"],
        }
        for rule in RULES
    ]
