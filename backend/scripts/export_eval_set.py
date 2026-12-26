"""把 `domains/evaluation.py` 的硬编码评测用例导出为 JSONL + SHA-256 manifest。

只导出数据资产，不改变运行时读取逻辑。
用法：uv run python -m scripts.export_eval_set
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.platform.evaluation.service import SCENES  # noqa: E402

EVAL_DIR = BACKEND / "tests" / "evals"


def main() -> int:
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    jsonl_path = EVAL_DIR / "sales_eval.jsonl"
    rows: list[dict] = []
    for scene in SCENES:
        for case in scene["cases"]:
            rows.append({
                "id": case["id"],
                "scene": scene["id"],
                "input": case["input"],
                "expected_keywords": list(case["expected_keywords"]),
                "rubric": case["rubric"],
            })
    payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")
    jsonl_path.write_bytes(payload)
    manifest = {
        "file": jsonl_path.name,
        "case_count": len(rows),
        "min_case_count": len(rows),
        "scene_count": len(SCENES),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    (EVAL_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"export_eval_set: 导出 {len(rows)} 条用例 / {len(SCENES)} 场景 -> {jsonl_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
