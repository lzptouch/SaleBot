"""统一工具注册表与执行器。

参考 SaleHelper `components/tool/` 的目录/注册/执行分层：
- `ToolSpec` 声明工具名、描述、必填/可选参数、允许角色与是否写审计；
- `execute_tool` 统一做存在性检查（404）、参数校验（422）、角色范围（403）、
  耗时指标与审计记录，再分发到真实实现，禁止返回 `accepted` 占位。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from app.platform.audit.service import audit
from app.shared.errors import DomainError
from app.shared.metrics import inc, observe


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    roles: frozenset[str] = frozenset({"user", "agent", "reviewer", "admin"})
    audit_required: bool = False


_SPECS = [
    ToolSpec("calculator", "四则运算计算器", ("expression",), (), audit_required=False),
    ToolSpec("date_diff", "计算两个 ISO 时间之间的差值", ("start", "end")),
    ToolSpec("unit_convert", "长度/重量/存储/温度单位换算", ("value", "from_unit", "to_unit")),
    ToolSpec("memory_recall", "按语义召回客户历史记忆", ("query",), ("account_id", "limit")),
    ToolSpec("profile_update", "更新客户资料（昵称/备注/标签/VIP）", (), ("account_id", "nickname", "remark", "tags", "vip_level"), frozenset({"agent", "admin"}), True),
    ToolSpec("rag_query", "查询外部知识库", ("query",)),
    ToolSpec("session_timeline", "查看销售线程或客服会话时间线", ("ref_id",)),
    ToolSpec("text_stats", "统计文本字符数与词数", ("text",)),
    ToolSpec("time_now", "获取当前 UTC 时间"),
    ToolSpec("top_n", "对数值列表降序取前 N 项", ("values",), ("n",)),
    ToolSpec("search_products", "按关键词搜索在售商品", (), ("q",)),
    ToolSpec("product_search", "按关键词搜索在售商品（别名）", (), ("q",)),
    ToolSpec("get_product_detail", "按 ID 或 SKU 查询商品详情", ("product_id",)),
    ToolSpec("get_my_orders", "查询客户订单列表", (), ("account_id",)),
    ToolSpec("get_order_detail", "查询订单及明细", ("order_id",), ("account_id",)),
    ToolSpec("get_my_cart", "查询客户购物车", (), ("account_id",)),
    ToolSpec("create_quote", "为客户生成商品报价单并推送会话", ("account_id", "items"), ("title", "note"), frozenset({"agent", "admin"}), True),
    ToolSpec("schedule_follow_up", "创建客户跟进任务", ("account_id", "title"), ("due_at", "note"), frozenset({"agent", "admin"}), True),
    ToolSpec("book_meeting", "为客户预约产品演示", ("account_id", "start_at"), ("title", "duration_minutes", "note"), frozenset({"agent", "admin"}), True),
    ToolSpec(
        "analyze_image",
        "分析购物场景图片（商品、订单截图、支付凭证、物流、售后问题），提取结构化字段并关联订单状态，供销售与客服对话回复",
        (),
        ("file_path", "image_urls", "data_base64", "user_text", "thread_id", "message_id", "call_llm", "dry_run"),
        frozenset({"user", "agent", "admin"}),
        False,
    ),
]
REGISTRY: dict[str, ToolSpec] = {spec.name: spec for spec in _SPECS}

ALIAS = {"product_search": "search_products"}


def list_tools(role: str = "admin") -> list[dict[str, Any]]:
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "required": list(spec.required),
            "optional": list(spec.optional),
            "audit_required": spec.audit_required,
        }
        for spec in REGISTRY.values()
        if role in spec.roles
    ]


async def execute_tool(name: str, arguments: dict[str, Any], account: Any) -> Any:
    from app.platform.operations.service import _invoke_tool_impl


    spec = REGISTRY.get(name)
    if not spec:
        raise DomainError("TOOL_NOT_FOUND", f"工具不存在: {name}", 404)
    if account.primary_role not in spec.roles:
        raise DomainError("FORBIDDEN", "当前角色无权调用该工具", 403)
    args = arguments if isinstance(arguments, dict) else {}
    missing = [key for key in spec.required if args.get(key) is None or args.get(key) == ""]
    if missing:
        raise DomainError("VALIDATION_ERROR", f"缺少必填参数: {', '.join(missing)}", 422)

    started = time.perf_counter()
    canonical = ALIAS.get(name, name)
    try:
        result = await _invoke_tool_impl(canonical, args, account)
    except Exception:
        inc("salebot_tool_invocations_total", {"tool": canonical, "status": "error"})
        raise
    elapsed = time.perf_counter() - started
    inc("salebot_tool_invocations_total", {"tool": canonical, "status": "ok"})
    observe("salebot_tool_duration_seconds", elapsed, {"tool": canonical})
    await audit(account.id, account.primary_role, f"tool.{canonical}", "tool", canonical, after={"args_keys": sorted(args.keys()), "elapsed_ms": round(elapsed * 1000, 2)})
    return result
