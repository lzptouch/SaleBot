"""私聊角色 Harness 契约层：统一的角色、输出与校验 schema + hash 规范。

对应设计文档《私聊角色 Harness 设计文档》Stage 1（契约与观测）。
本文件仅定义结构化契约与确定性 hash，不包含任何 LLM 调用。
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, Literal

from pydantic import BaseModel, ConfigDict

# ===== 角色类型常量 =====
ROLE_PRIMARY_ADVISOR = "PRIMARY_ADVISOR"
ROLE_SERVICE_ASSOCIATE = "SERVICE_ASSOCIATE"
ROLE_PEER_ADVOCATE = "PEER_ADVOCATE"

# 外部上游（中文）到内部枚举角色类型的映射
ROLE_TYPE_MAP: Dict[str, str] = {
    "首席顾问": ROLE_PRIMARY_ADVISOR,
    "服务助理": ROLE_SERVICE_ASSOCIATE,
    "同事顾问": ROLE_PEER_ADVOCATE,
}

ROLE_CONTRACT_VERSION = "role_contract.v1"
ACTOR_OUTPUT_SCHEMA_VERSION = "actor.action.v1"

ViolationSeverity = Literal["blocking", "warning"]


def _sha16(payload: str) -> str:
    """对给定字符串做 sha256 并截断为 16 位 hex（兼顾唯一性与可读性）。"""
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class RoleViolation(BaseModel):
    """单条角色违规：稳定错误码 + 观测值 + 期望值。"""

    model_config = ConfigDict(extra="forbid")
    error_code: str
    severity: ViolationSeverity = "blocking"
    field: str = ""
    observed: Any = None
    expected: Any = None
    message: str = ""


