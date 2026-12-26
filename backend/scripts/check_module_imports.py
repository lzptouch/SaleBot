"""逐模块导入检查：防止移植代码残留不可导入模块。退出码 0 通过 / 1 有失败。"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1] / "app"
    sys.path.insert(0, str(root.parent))
    failures: list[str] = []
    count = 0
    for path in sorted(root.rglob("*.py")):
        name = str(path.relative_to(root.parent).with_suffix("")).replace("/", ".")
        if name.endswith(".__init__"):
            name = name[:-9]
        count += 1
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{name}: {type(exc).__name__}: {exc}")
    print(f"check_module_imports: {count} modules, failures {len(failures)}")
    for item in failures:
        print("  FAIL:", item)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
