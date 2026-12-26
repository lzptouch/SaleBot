"""Prompt 版本契约（W5-1）：提示词是带版本的资产，评测集按版本回归切片。

版本字符串格式 ``<domain>/<name>@vN``（如 ``sales/actor@v3``）：
- ``domain``：提示词所在目录（sales / service / image / platform）；
- ``name``：模板键（文件路径去 domain 前缀，允许子目录与下划线）；
- ``vN``：从 1 递增的整数版本，改模板即升版。

加载规则（``shared.prompts`` 执行）：
- YAML 声明 ``version`` → 校验格式，非法立即报错（开发者错误，不做静默兜底）；
- 未声明 → 登记为未版本化（``version=""``），不阻断加载，W1 将逐步补齐。
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

__all__ = ["PromptRef", "VERSION_PATTERN", "validate_version"]

#: ``<domain>/<name>@vN``；domain 与 name 允许字母数字、下划线、连字符与子目录
VERSION_PATTERN = re.compile(r"^[\w-]+/[\w/-]+@v\d+$")


def validate_version(version: str) -> str:
    """校验版本字符串格式，非法时抛 ValueError（加载期失败，快速暴露）。"""
    if not VERSION_PATTERN.match(version):
        raise ValueError(f"非法 prompt 版本格式: {version!r}（期望 <domain>/<name>@vN）")
    return version


class PromptRef(BaseModel):
    """提示词版本引用：评测集、用量落库与漏斗归因的统一切片键。"""

    domain: str = Field(..., examples=["sales"])
    name: str = Field(..., examples=["private_chat/primary_advisor/phase_1_acquisition"])
    version: str = Field("", description="完整声明串（<domain>/<name>@vN），未版本化为空串")
    versioned: bool = Field(False, description="YAML 是否声明了合法 version")

    @property
    def full_key(self) -> str:
        return f"{self.domain}/{self.name}"

    @property
    def ref(self) -> str:
        """完整版本引用（YAML 声明原样，如 sales/actor@v1）；未版本化返回 path_key。"""
        return self.version if self.versioned else self.full_key

    def to_dict(self) -> dict[str, Any]:
        return {"domain": self.domain, "name": self.name, "version": self.version, "versioned": self.versioned, "ref": self.ref}
