"""文档与代码漂移扫描（借鉴 SaleHelper）：核对文档中的源码路径与 IMAGE_* 配置项。

退出码 0 通过 / 1 存在失效源码路径或未定义 IMAGE_* 配置。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent


def known_image_keys() -> set[str]:
    text = (BACKEND / "app" / "shared" / "config.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'"(IMAGE_[A-Z0-9_]+)"', text))
    # 错误码与以 _ 结尾的前缀占位不属于配置项
    for py in (BACKEND / "app").rglob("*.py"):
        body = py.read_text(encoding="utf-8")
        for code in re.findall(r'(?:DomainError|super\(\)\.__init__)\(\s*"(IMAGE_[A-Z0-9_]+)"', body):
            keys.add(code)
    keys |= {"IMAGE_ENABLED", "IMAGE_PERSISTENCE_ENABLED", "IMAGE_PROMPT"}
    return keys


# 实施计划里声明、尚未创建的新文件。计划文档引用这些路径是预期行为，
# 不算「文档与代码漂移」；文件真正落地后从本清单移除即可。
PLANNED_PATHS: set[str] = {
    # 商城功能对齐 shop 计划（docs/dev/商城/02-商城功能对齐计划）中声明的待实现模块。
    "app/modules/mall/activity.py",
    "app/modules/mall/after_sale.py",
    "app/modules/mall/distribution.py",
    "app/modules/mall/fulfillment.py",
    "app/modules/mall/idempotency.py",
    "app/modules/mall/pickup.py",
    "app/modules/mall/printing.py",
    "app/modules/mall/refund_flow.py",
    "app/modules/mall/region.py",
    "app/modules/mall/rollback.py",
    "app/modules/mall/stats.py",
    "app/modules/mall/team.py",
    "app/modules/mall/transfer.py",
    "app/modules/platform/sms.py",
}


def main() -> int:
    docs_dir = ROOT / "docs"
    valid_image_keys = known_image_keys()
    # 对齐计划中声明、尚未落地的配置键；配置键真正加入 shared/config.py 后从本清单移除。
    legacy_ok: set[str] = set()
    bad_paths: list[str] = []
    bad_keys: list[str] = []
    for md in docs_dir.rglob("*.md"):
        if "interview" in md.parts:
            continue
        text = md.read_text(encoding="utf-8")
        for code in re.findall(r"`([^`\n]+)`", text):
            for m in re.finditer(r"\b(app/[\w/]+\.py|scripts/[\w/]+\.py)\b", code):
                rel = m.group(1)
                base = BACKEND if rel.startswith("app/") else BACKEND
                if not (base / rel).exists() and rel not in PLANNED_PATHS:
                    bad_paths.append(f"{md.relative_to(ROOT)} -> {rel}")
            for key in re.findall(r"\bIMAGE_[A-Z0-9_]+\b", code):
                if key not in valid_image_keys and key not in legacy_ok and not key.endswith("_"):
                    bad_keys.append(f"{md.relative_to(ROOT)} -> {key}")
    print(f"doc_code_scan: 失效路径 {len(bad_paths)} 处，未定义 IMAGE_* 配置 {len(bad_keys)} 处")
    for item in sorted(set(bad_paths)):
        print("  BAD_PATH:", item)
    for item in sorted(set(bad_keys)):
        print("  BAD_KEY:", item)
    return 1 if (bad_paths or bad_keys) else 0


if __name__ == "__main__":
    sys.exit(main())
