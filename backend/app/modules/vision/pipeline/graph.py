"""购物场景图像分析 LangGraph 工作流（无分类节点：预处理 → 内容键 → 汇总）。"""

from __future__ import annotations

from functools import lru_cache

from langgraph.graph import END, StateGraph

from app.modules.vision.pipeline.nodes.aggregate import aggregate_node
from app.modules.vision.pipeline.nodes.content_key import content_key_node
from app.modules.vision.pipeline.nodes.preprocess import preprocess_node
from app.modules.vision.pipeline.state import ImageProcessState


def _route_after_preprocess(state: ImageProcessState) -> str:
    """多图：命中 → aggregate，未命中 → 直接提取；单图：走 content_key 双保险。"""
    if (state.image_count or 1) > 1:
        return "aggregate"
    return "content_key"


def build_graph() -> StateGraph:
    workflow = StateGraph(ImageProcessState)
    workflow.add_node("preprocess", preprocess_node)
    workflow.add_node("content_key", content_key_node)
    workflow.add_node("aggregate", aggregate_node)

    workflow.set_entry_point("preprocess")
    workflow.add_conditional_edges(
        "preprocess",
        _route_after_preprocess,
        {"aggregate": "aggregate", "content_key": "content_key"},
    )
    workflow.add_edge("content_key", "aggregate")
    workflow.add_edge("aggregate", END)
    return workflow


@lru_cache(maxsize=1)
def get_compiled_graph():
    return build_graph().compile()
