"""Actor 角色契约校验（纯函数，不依赖 LLM 与 schema 包）。

只移植 SaleHelper `role_harness` 中可独立复用的部分：角色归一、人设禁用
话术与越权承诺检查。输出违规项与修正指令，供 `sales_role_validation` 触发
一次带修正指令的重写。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_ROLE_ALIASES = {
    "主顾问": "PRIMARY_ADVISOR",
    "资深主顾问": "PRIMARY_ADVISOR",
    "per_advisor": "PRIMARY_ADVISOR",
    "PRIMARY_ADVISOR": "PRIMARY_ADVISOR",
    "服务专员": "SERVICE_ASSOCIATE",
    "per_associate": "SERVICE_ASSOCIATE",
    "SERVICE_ASSOCIATE": "SERVICE_ASSOCIATE",
    "陪伴顾问": "PEER_ADVOCATE",
    "per_advocate": "PEER_ADVOCATE",
    "PEER_ADVOCATE": "PEER_ADVOCATE",
}

#: 人设层面的越界/串台话术（合规红线仍由 `domains/compliance.py` 统一拦截）。
ROLE_FORBIDDEN_PHRASES: dict[str, tuple[str, ...]] = {
    "SERVICE_ASSOCIATE": ("现在下单立享", "锁定优惠名额", "错过今天再涨价", "赶紧付款", "马上签约", "立减优惠"),
    "PEER_ADVOCATE": ("本顾问要求", "按公司规定必须", "我代表公司承诺", "听我的准没错", "我给您特批"),
    "PRIMARY_ADVISOR": ("包治百病", "保证收益", "稳赚不赔", "百分百收益", "很高兴为您服务"),
}

ROLE_DESCRIPTIONS: dict[str, str] = {
    "PRIMARY_ADVISOR": "资深主顾问：专业克制地解释方案与预算，不作收益承诺，不用模板客套开场",
    "SERVICE_ASSOCIATE": "服务专员：处理售后与异议，先共情澄清，不使用催单逼单话术",
    "PEER_ADVOCATE": "陪伴顾问：以平等口吻了解场景与顾虑，不冒充官方下达指令或私自特批",
}


@dataclass
class RoleContractResult:
    ok: bool
    role_type: str
    violations: list[str] = field(default_factory=list)
    correction_instruction: str = ""


def normalize_role_type(raw: str) -> str:
    return _ROLE_ALIASES.get((raw or "").strip(), "PEER_ADVOCATE")


def validate_role_answer(answer: str, role_type: str) -> RoleContractResult:
    normalized = normalize_role_type(role_type)
    text = (answer or "").strip()
    violations = [phrase for phrase in ROLE_FORBIDDEN_PHRASES.get(normalized, ()) if phrase in text]
    # 系统提示词与隔离标签泄露也属于角色契约破坏
    if re.search(r"untrusted_content|系统提示词", text):
        violations.append("泄露内部提示词或隔离标签")
    if not violations:
        return RoleContractResult(ok=True, role_type=normalized)
    detail = "、".join(f"「{item}」" for item in violations)
    instruction = f"上一版回答违反了{ROLE_DESCRIPTIONS[normalized]}：包含 {detail}。请保留对客户问题的直接回答，去掉越权承诺与串台口吻，重写为自然口语。"
    return RoleContractResult(ok=False, role_type=normalized, violations=violations, correction_instruction=instruction)
