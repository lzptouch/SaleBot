"""合规域包入口。"""

from app.platform.compliance.service import (  # noqa: F401
    RULE_VERSION,
    classify,
    classify_with_llm,
    rules,
)

__all__ = ["RULE_VERSION", "classify", "classify_with_llm", "rules"]
