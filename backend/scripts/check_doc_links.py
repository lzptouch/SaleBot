"""文档相对链接死链校验（借鉴 SaleHelper）。退出码 0 通过 / 1 有死链。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"


def main() -> int:
    broken: list[str] = []
    checked = 0
    for md in DOCS.rglob("*.md"):
        text = md.read_text(encoding="utf-8")
        # 去掉代码块，避免把示例 JSON/bash 当链接
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        for link in re.findall(r"\]\(([^)\s#]+)(?:#[^)]*)?\)", text):
            if link.startswith(("http://", "https://", "mailto:")):
                continue
            checked += 1
            if not (md.parent / link).resolve().exists():
                broken.append(f"{md.relative_to(DOCS)} -> {link}")
    print(f"check_doc_links: 校验 {checked} 个相对链接，断链 {len(broken)} 处")
    for item in broken:
        print("  BROKEN:", item)
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
