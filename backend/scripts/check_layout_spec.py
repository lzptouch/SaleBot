"""工程分层、跨域依赖与异常吞噬门禁。

规则：
1. `app/schemas/**` 不得 import `app.api` / `app.modules` / `app.platform` / `app.bootstrap`；
2. `app/shared/**` 不得 import `app.modules` / `app.platform` / `app.api` / `app.bootstrap`；
3. `app/modules/<a>/**` 不得直接依赖 `app.modules/<b>/` 的内部实现（仅放行公共契约：
   `service.handoff`、`service.delivery`、`service.message`、`vision.chat_ocr`）；
4. 禁止 `except: pass` 或 `except Exception: pass` 完全吞异常。
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
FORBIDDEN_IN_SCHEMAS = {"api", "modules", "platform", "bootstrap"}
FORBIDDEN_IN_SHARED = {"api", "modules", "platform", "bootstrap"}
ALLOWED_CROSS_MODULE = {
    ("sales", "service.handoff"),
    ("sales", "service.delivery"),
    ("sales", "vision.chat_ocr"),
    ("service", "vision.chat_ocr"),
    ("sales", "service.message"),
    # 商城域：既有 product / order / cart_item 四表的 ORM 定义仍物理位于 sales 域
    # （见 docs/plan 商城计划 §6.2）。商城是独立业务域，不依赖销售 / 客服的实现。
    ("mall", "sales.models"),
    # P0 商城×AI 双域联动（见 docs/plan/mall-benchmark-and-feature-plan §5.1~5.2）：
    # 销售/客服域只读取商城快照并复用下单编排，禁止写商城表。
    ("sales", "mall.search"),    # 检索式推荐公共契约（统一商品卡）
    ("sales", "mall.checkout"),  # 对话式下单编排复用（条件扣库存 + 幂等）
    ("sales", "mall.states"),    # 订单状态常量与中文标签
    ("service", "mall.search"),  # 客服商品卡统一检索
    ("service", "mall.states"),  # 订单卡状态常量与中文标签
    ("service", "mall.models"),  # 订单/支付流水只读快照（客服售后工具）
    ("service", "mall.logistics"),  # 订单卡物流状态（mock/快递100 同一口径）
}


def _resolve_import(node: ast.AST, pkg: str) -> list[str]:
    if isinstance(node, ast.ImportFrom):
        base = importlib.util.resolve_name("." * node.level + (node.module or ""), pkg) if node.level else (node.module or "")
        if not (base == "app" or base.startswith("app.")):
            return []
        targets = []
        for alias in node.names:
            child = f"{base}.{alias.name}"
            if (APP / (child.removeprefix("app.").replace(".", "/") + ".py")).exists() or (APP / child.removeprefix("app.").replace(".", "/") / "__init__.py").exists():
                targets.append(child)
        if not targets:
            targets.append(base)
        return targets
    if isinstance(node, ast.Import):
        return [a.name for a in node.names if a.name == "app" or a.name.startswith("app.")]
    return []


def check_file(rel: Path, tree: ast.Module, old_pkg: str) -> list[str]:
    violations: list[str] = []
    parts = rel.parts
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
            violations.append(f"{rel}:{node.lineno} 裸 except: pass 吞异常")
            continue
        for target in _resolve_import(node, old_pkg):
            tparts = target.split(".")
            if len(tparts) < 2 or tparts[0] != "app":
                continue
            top = tparts[1]
            if parts[0] == "schemas" and top in FORBIDDEN_IN_SCHEMAS:
                violations.append(f"{rel}:{node.lineno} schemas 反向依赖 {target}")
            elif parts[0] == "shared" and top in FORBIDDEN_IN_SHARED:
                violations.append(f"{rel}:{node.lineno} shared 反向依赖业务层 {target}")
            elif parts[0] == "modules" and len(parts) >= 2 and top == "modules" and len(tparts) >= 3:
                src_dom, dst_dom = parts[1], tparts[2]
                if src_dom != dst_dom and dst_dom != "graph_common":
                    public_target = f"{dst_dom}.{tparts[3]}" if len(tparts) >= 4 else dst_dom
                    if (src_dom, public_target) not in ALLOWED_CROSS_MODULE:
                        violations.append(f"{rel}:{node.lineno} 跨域私连 {src_dom} -> {target}（非公共契约）")
    return violations


def main() -> int:
    violations: list[str] = []
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP)
        dotted = ".".join(rel.with_suffix("").parts)
        if dotted.endswith(".__init__"):
            dotted = dotted[:-9]
        pkg = dotted if path.name == "__init__.py" else dotted.rsplit(".", 1)[0]
        tree = ast.parse(path.read_text(encoding="utf-8"))
        violations.extend(check_file(rel, tree, pkg))
    print(f"check_layout_spec: 违规 {len(violations)} 处")
    for v in violations:
        print("  VIOLATION:", v)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
