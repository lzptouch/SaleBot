"""监控指标门禁（借鉴 SaleHelper）：校验 prometheus_client 指标的定义、标签与调用一致。

退出码：0 通过；1 存在未定义指标调用或标签不匹配。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"


def collect_definitions(app_dir: Path = APP) -> dict[str, tuple[str, set[str]]]:
    """返回 变量名 -> (指标名, 标签集合)。"""
    defs: dict[str, tuple[str, set[str]]] = {}
    for path in app_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                func = node.value.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name not in {"Counter", "Gauge", "Histogram", "Summary"} or not node.value.args:
                    continue
                metric_arg = node.value.args[0]
                if not isinstance(metric_arg, ast.Constant) or not isinstance(metric_arg.value, str):
                    continue
                labels: set[str] = set()
                if len(node.value.args) >= 3 and isinstance(node.value.args[2], ast.List):
                    labels = {e.value for e in node.value.args[2].elts if isinstance(e, ast.Constant)}
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        defs[target.id] = (metric_arg.value, labels)
    return defs


def check_calls(defs: dict[str, tuple[str, set[str]]], app_dir: Path = APP) -> list[str]:
    errors: list[str] = []
    for path in app_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            method = node.func.attr
            if method not in {"inc", "set", "observe"}:
                continue
            target = node.func.value
            # 形式一：METRIC.labels(...).inc()
            if isinstance(target, ast.Call) and isinstance(target.func, ast.Attribute) and target.func.attr == "labels":
                var = target.func.value
                if isinstance(var, ast.Name) and var.id in defs:
                    _, expected = defs[var.id]
                    got = {kw.arg for kw in target.keywords if kw.arg} | {ast.unparse(a) for a in target.args if isinstance(a, ast.Name)}
                    if expected and got != expected:
                        errors.append(f"{path.relative_to(app_dir)}:{node.lineno} {var.id}.{method} 标签不匹配: 期望 {sorted(expected)} 实际 {sorted(got)}")
                    elif not expected and got:
                        errors.append(f"{path.relative_to(app_dir)}:{node.lineno} {var.id}.{method} 声明无标签但调用带标签: 实际 {sorted(got)}")
            # 形式二：METRIC.inc()（带标签的指标禁止无标签直调）
            elif isinstance(target, ast.Name) and target.id in defs:
                _, expected = defs[target.id]
                if expected:
                    errors.append(f"{path.relative_to(app_dir)}:{node.lineno} {target.id}.{method} 缺少必需标签 {sorted(expected)}")
    return errors


def main() -> int:
    defs = collect_definitions()
    errors = check_calls(defs)
    print(f"check_monitoring_refs: 定义 {len(defs)} 个官方指标，错误 {len(errors)} 处")
    for err in errors:
        print("  ERROR:", err)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
