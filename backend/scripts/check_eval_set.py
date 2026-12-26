"""评测集防篡改门禁（移植 SaleHelper `check_eval_set`）。

校验 JSONL 与 manifest.json 的 SHA-256 一致、ID 唯一、场景合法、必填字段
齐全、条数不低于下限。退出码 0 通过 / 1 失败。
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[1] / "tests" / "evals"
if str(EVAL_DIR.parents[1]) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR.parents[1]))

from app.platform.evaluation.service import SCENE_BY_ID  # noqa: E402


def check(eval_dir: Path = EVAL_DIR) -> list[str]:
    errors: list[str] = []
    manifest_path = eval_dir / "manifest.json"
    if not manifest_path.is_file():
        return ["缺少 tests/evals/manifest.json，请先运行 python -m scripts.export_eval_set"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    jsonl_path = eval_dir / manifest.get("file", "sales_eval.jsonl")
    if not jsonl_path.is_file():
        return [f"缺少评测文件 {jsonl_path.name}"]
    payload = jsonl_path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != manifest.get("sha256"):
        errors.append(f"SHA-256 不一致（可能被篡改）：实际 {digest[:16]}… != manifest {str(manifest.get('sha256'))[:16]}…")

    rows = [json.loads(line) for line in payload.decode("utf-8").splitlines() if line.strip()]
    if len(rows) < int(manifest.get("min_case_count", 1)):
        errors.append(f"用例数 {len(rows)} 低于下限 {manifest.get('min_case_count')}")
    if len(rows) != int(manifest.get("case_count", len(rows))):
        errors.append(f"用例数 {len(rows)} 与 manifest case_count={manifest.get('case_count')} 不一致")

    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        case_id = str(row.get("id") or "").strip()
        if not case_id:
            errors.append(f"第 {index} 行缺少 id")
        elif case_id in seen:
            errors.append(f"重复用例 id: {case_id}")
        seen.add(case_id)
        if row.get("scene") not in SCENE_BY_ID:
            errors.append(f"{case_id or index}: 非法场景 {row.get('scene')}")
        if not str(row.get("input") or "").strip():
            errors.append(f"{case_id or index}: input 为空")
        if not str(row.get("rubric") or "").strip():
            errors.append(f"{case_id or index}: rubric 为空")
        if not isinstance(row.get("expected_keywords"), list) or not row["expected_keywords"]:
            errors.append(f"{case_id or index}: expected_keywords 必须为非空数组")
    return errors


def main() -> int:
    errors = check()
    if errors:
        print(f"check_eval_set: FAIL（{len(errors)} 处）")
        for err in errors:
            print("  ERROR:", err)
        return 1
    print("check_eval_set: PASS（ID 唯一、字段齐全、条数达标、SHA-256 一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
