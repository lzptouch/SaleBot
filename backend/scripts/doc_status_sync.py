"""根据 analysis/README.md 状态矩阵同步各篇顶部 doc-status 块（借鉴 SaleHelper）。

默认只检查（不一致退出码 1）；`--apply` 写入。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
MATRIX_RE = re.compile(r"<!-- status-matrix:start -->(.*?)<!-- status-matrix:end -->", re.S)
BLOCK_RE = re.compile(r"<!-- doc-status:start -->.*?<!-- doc-status:end -->", re.S)


def render_block(topic: str, status: str, evidence: str, gap: str) -> str:
    icon = {"✅": "✅ 已实现", "🟡": "🟡 部分实现", "❌": "❌ 未实现", "📄": "📄 索引与基线"}.get(status, status)
    return (
        "<!-- doc-status:start -->\n"
        "> **实现状态（2026-12-13 按代码树核对）**\n>\n"
        f"> - 主题：{topic}\n"
        f"> - 状态：**{icon}**\n"
        f"> - 实现证据：{evidence}\n"
        f"> - 关键缺口 / 偏差：{gap}\n>\n"
        "> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。\n"
        "<!-- doc-status:end -->"
    )


def main() -> int:
    apply = "--apply" in sys.argv
    readme = (DOCS / "analysis" / "README.md").read_text(encoding="utf-8")
    match = MATRIX_RE.search(readme)
    if not match:
        print("status-matrix not found")
        return 1
    out_of_sync: list[str] = []
    for line in match.group(1).splitlines():
        if not line.startswith("|") or line.startswith("|---") or "| 文件 |" in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 5:
            continue
        fname, topic, status, evidence, gap = cells[:5]
        if fname.startswith("../"):
            continue
        target = (DOCS / "analysis" / fname) if fname[0].isdigit() and "-" in fname else (DOCS / "knowledge" / fname)
        if not target.is_file():
            continue
        text = target.read_text(encoding="utf-8")
        if not BLOCK_RE.search(text):
            continue
        # knowledge 目录链接需多一层 ../
        block = render_block(topic, status, evidence, gap)
        if "knowledge" in target.parts:
            block = block.replace("(./README.md)", "(../analysis/README.md)")
        if BLOCK_RE.search(text).group(0) != block:
            out_of_sync.append(str(target.relative_to(DOCS)))
            if apply:
                target.write_text(BLOCK_RE.sub(lambda _m, b=block: b, text, count=1), encoding="utf-8")
    print(f"doc_status_sync: 不同步 {len(out_of_sync)} 篇 ({'applied' if apply else 'check'})")
    for item in out_of_sync:
        print("  OUT_OF_SYNC:", item)
    return 1 if (out_of_sync and not apply) else 0


if __name__ == "__main__":
    sys.exit(main())
