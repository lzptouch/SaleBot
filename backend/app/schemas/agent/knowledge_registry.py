"""知识类型注册表（`01` F18：KnowledgeType 从硬编码枚举改为 metadata）。

改造前的问题
------------
知识类型只有 ``schemas/agent/knowledge.py`` 里的一个 :class:`KnowledgeType` 枚举：

* 新增一类知识（例如「产品说明书」「投顾协议」）必须改枚举 + 改所有 ``isinstance``
  分支，**代码与数据一起发版**；
* 枚举只能表达「叫什么」，表达不了「怎么检索 / 能不能上传 / 留多久 / 是否按部门隔离」——
  这些语义散落在 ``SALEHELPER_RAG_ROUTE_RULES``、``file_entity.py``、``retention.py``
  三处，互相不知道对方存在；
* 运行时其实已经在用枚举之外的值：长期记忆写 ``"user_memory"``、多模态抽取写
  ``"FILE_EXTRACTED"``——枚举**已经不再是**知识类型的唯一真相源，只是没人承认。

本模块把「知识类型」变成**数据**：

    KnowledgeTypeMeta(key, label, default_strategy, upload_allowed, retention_days, ...)

* :meth:`KnowledgeTypeRegistry.register` —— 注册/覆盖一条元数据（幂等，未声明
  ``override=True`` 时不覆盖已有条目）；
* :meth:`KnowledgeTypeRegistry.resolve` —— 别名归一（``user_memory`` /
  ``USER_MEMORY`` / ``用户记忆`` → 规范 key）；**未注册的值原样返回**，
  保证「先有数据、后注册类型」的灰度期不会因为注册表缺项而丢数据；
* :attr:`KnowledgeTypeMeta.default_strategy` —— 检索路由的兜底策略，让
  「合规条文靠 BM25、话术靠向量」这类判断跟着类型走，而不是写死在配置里。

与 :class:`~app.schemas.agent.knowledge.KnowledgeType` 的关系
-----------------------------------------------------------
枚举**保留**（大量代码用它做常量，且它确实是内置类型的清单），但枚举不再是校验
边界：``DocumentChunk.knowledge_type`` 接受任意已注册 key 与其别名，校验交给本注册表。
"""

from __future__ import annotations

import logging as _logging
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple


def get_logger(name=None):
    return _logging.getLogger(name or __name__)

logger = get_logger(__name__)

__all__ = [
    "KnowledgeTypeMeta",
    "KnowledgeTypeRegistry",
    "VALID_STRATEGIES",
    "get_knowledge_registry",
    "reset_knowledge_registry",
    "register_knowledge_type",
    "resolve_knowledge_type",
    "knowledge_type_default_strategy",
    "list_knowledge_types",
]

#: 历史检索策略标签；实际排序与混合召回由外部 RAG 服务负责。
VALID_STRATEGIES = ("hybrid", "vector", "bm25")


@dataclass(frozen=True)
class KnowledgeTypeMeta:
    """一类知识的元数据。

    Attributes:
        key: 规范 key —— **同时也是落库值**（Milvus ``knowledge_type`` 标量字段）。
        label: 人读名称（前端下拉、运营面板）。
        description: 用途说明，给运营与模型提示用。
        aliases: 输入别名（大小写、下划线/中划线、中文别名），只用于归一，不落库。
        default_strategy: 检索兜底策略 ``hybrid`` / ``vector`` / ``bm25``。
        department_scoped: 是否按 ``department_id`` 分集合写入/查询。
        upload_allowed: 是否允许由文件上传管线产出。
        retention_days: 建议保留期（``None`` = 不单独设 TTL，跟随全局保留策略）。
        enabled: 停用后 ``resolve`` 仍可命中（历史数据可读），但新写入应被拒绝。
    """

    key: str
    label: str
    description: str = ""
    aliases: Tuple[str, ...] = field(default_factory=tuple)
    default_strategy: str = "hybrid"
    department_scoped: bool = True
    upload_allowed: bool = True
    retention_days: Optional[int] = None
    enabled: bool = True

    def __post_init__(self) -> None:
        # dataclass(frozen=True) 下用 object.__setattr__ 做归一化
        key = str(self.key or "").strip()
        if not key:
            raise ValueError("knowledge_type key 不能为空")
        object.__setattr__(self, "key", key)
        strategy = str(self.default_strategy or "hybrid").strip().lower()
        if strategy not in VALID_STRATEGIES:
            raise ValueError(
                f"未知检索策略 {self.default_strategy!r}（knowledge_type={key}），"
                f"可选：{', '.join(VALID_STRATEGIES)}"
            )
        object.__setattr__(self, "default_strategy", strategy)
        aliases = tuple(
            str(a).strip() for a in (self.aliases or ()) if str(a or "").strip()
        )
        object.__setattr__(self, "aliases", aliases)

    def to_dict(self) -> Dict[str, Any]:
        """给管理面/前端用的扁平字典。"""
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "aliases": list(self.aliases),
            "default_strategy": self.default_strategy,
            "department_scoped": self.department_scoped,
            "upload_allowed": self.upload_allowed,
            "retention_days": self.retention_days,
            "enabled": self.enabled,
        }


class KnowledgeTypeRegistry:
    """知识类型元数据注册表（进程级单例，可注入替换便于测试）。"""

    def __init__(self) -> None:
        self._metas: Dict[str, KnowledgeTypeMeta] = {}
        self._alias_to_key: Dict[str, str] = {}

    # ------------------------------------------------------------------ 注册

    def register(
        self, meta: KnowledgeTypeMeta, *, override: bool = False
    ) -> KnowledgeTypeMeta:
        """注册一条元数据。

        Args:
            meta: 元数据。
            override: 已存在同 key 时是否覆盖。默认不覆盖（幂等注册，
                避免插件/测试重复注册把生产默认值改掉）。
        """
        if meta.key in self._metas and not override:
            logger.debug("knowledge_type %s 已注册，忽略重复注册", meta.key)
            return self._metas[meta.key]

        self._metas[meta.key] = meta
        # 别名表：key 自身 + 大小写变体 + 声明的别名，统一映射回规范 key
        candidates = {meta.key, meta.key.lower(), meta.key.upper(), *meta.aliases}
        for cand in candidates:
            alias = str(cand or "").strip()
            if not alias:
                continue
            owner = self._alias_to_key.get(alias)
            if owner and owner != meta.key:
                logger.warning(
                    "knowledge_type 别名 %r 已属于 %s，本次注册 %s 覆盖该别名",
                    alias,
                    owner,
                    meta.key,
                )
            self._alias_to_key[alias] = meta.key
        return meta

    def unregister(self, key: str) -> bool:
        """注销一条元数据（同时清掉指向它的别名）。"""
        meta = self._metas.pop(str(key or "").strip(), None)
        if meta is None:
            return False
        for alias, owner in list(self._alias_to_key.items()):
            if owner == meta.key:
                self._alias_to_key.pop(alias, None)
        return True

    def reset(self) -> None:
        """清空（测试用）。"""
        self._metas.clear()
        self._alias_to_key.clear()

    def load_builtins(self) -> "KnowledgeTypeRegistry":
        """注册内置知识类型（幂等）。"""
        for meta in BUILTIN_KNOWLEDGE_TYPES:
            self.register(meta, override=True)
        return self

    # ------------------------------------------------------------------ 查询

    def get(self, key_or_alias: Any) -> Optional[KnowledgeTypeMeta]:
        """按 key 或别名取元数据；未注册返回 ``None``。"""
        canonical = self._canonical(key_or_alias)
        if canonical is None:
            return None
        return self._metas.get(canonical)

    def resolve(self, value: Any, *, strict: bool = False) -> str:
        """把任意输入归一成规范 key。

        * 已注册（含别名）→ 规范 key；
        * 未注册 → **原样返回**（灰度期不丢数据）；``strict=True`` 时抛 ``ValueError``。
        """
        canonical = self._canonical(value)
        if canonical is not None:
            return canonical
        if strict:
            raise ValueError(f"未注册的 knowledge_type: {value!r}")
        text = str(value if value is not None else "").strip()
        return text

    def is_registered(self, value: Any) -> bool:
        return self._canonical(value) is not None

    def keys(self, *, enabled_only: bool = False) -> List[str]:
        return [
            key
            for key, meta in self._metas.items()
            if (meta.enabled or not enabled_only)
        ]

    def all(self, *, enabled_only: bool = False) -> List[KnowledgeTypeMeta]:
        return [
            meta
            for meta in self._metas.values()
            if (meta.enabled or not enabled_only)
        ]

    def list_dicts(self, *, enabled_only: bool = False) -> List[Dict[str, Any]]:
        return [meta.to_dict() for meta in self.all(enabled_only=enabled_only)]

    def default_strategy(self, value: Any, fallback: str = "hybrid") -> str:
        """取该类型的检索兜底策略（未注册时用 ``fallback``）。"""
        meta = self.get(value)
        return meta.default_strategy if meta is not None else fallback

    def __contains__(self, value: Any) -> bool:  # pragma: no cover - 语法糖
        return self.is_registered(value)

    def __iter__(self) -> Iterator[KnowledgeTypeMeta]:  # pragma: no cover - 语法糖
        return iter(self._metas.values())

    # ------------------------------------------------------------------ 内部

    def _canonical(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        raw = getattr(value, "value", value)
        text = str(raw or "").strip()
        if not text:
            return None
        if text in self._metas:
            return text
        return self._alias_to_key.get(text)


# ---------------------------------------------------------------------- 内置类型

BUILTIN_KNOWLEDGE_TYPES: Tuple[KnowledgeTypeMeta, ...] = (
    KnowledgeTypeMeta(
        key="MARKET_NEWS",
        label="市场资讯",
        description="研报、新闻快讯等时效性内容，过期即失效",
        aliases=("market_news", "market-news", "资讯", "市场新闻"),
        default_strategy="hybrid",
        retention_days=180,
    ),
    KnowledgeTypeMeta(
        key="COMPLIANCE_RULE",
        label="合规条文",
        description="监管条文与内部合规红线，关键词精确匹配优先",
        aliases=("compliance_rule", "compliance-rules", "COMPLIANCE_RULES", "合规"),
        default_strategy="hybrid",
        upload_allowed=False,
    ),
    KnowledgeTypeMeta(
        key="USER_FACT",
        label="用户事实",
        description="客户长期画像与偏好（也可由 fact_store 结构化存储）",
        aliases=("user_fact", "user-fact", "客户画像", "用户画像"),
        default_strategy="vector",
    ),
    KnowledgeTypeMeta(
        key="SCRIPT_TEMPLATE",
        label="话术模板",
        description="优秀话术与改写样本，语义相似度比关键词更重要",
        aliases=("script_template", "script-template", "话术"),
        default_strategy="vector",
    ),
    KnowledgeTypeMeta(
        key="SUCCESS_CASE",
        label="成功案例",
        description="已成交案例的说服路径，用于类比推荐",
        aliases=("success_case", "success-case", "案例"),
        default_strategy="hybrid",
    ),
    KnowledgeTypeMeta(
        key="TRADING_GUIDE",
        label="转化指南",
        description="交易操作步骤、会员权益等流程性说明",
        aliases=("trading_guide", "trading-guide", "转化指南"),
        default_strategy="hybrid",
    ),
    KnowledgeTypeMeta(
        key="FILE_CHUNK",
        label="文件切片",
        description="上传文件解析后的通用切片（默认上传落点）",
        aliases=("file_chunk", "file-chunk", "文件片段"),
        default_strategy="hybrid",
        retention_days=365,
    ),
    KnowledgeTypeMeta(
        key="FILE_EXTRACTED",
        label="文件抽取",
        description="多模态抽取出的结构化字段文本（图片/表格识别结果）",
        aliases=("file_extracted", "file-extracted", "抽取结果"),
        default_strategy="hybrid",
        retention_days=365,
    ),
    KnowledgeTypeMeta(
        key="user_memory",
        label="长期记忆",
        description="长期记忆向量（**落库值就是小写 user_memory**，勿改大小写，"
        "否则已有记忆检索不到）",
        aliases=("USER_MEMORY", "user-memory", "长期记忆"),
        default_strategy="vector",
        upload_allowed=False,
    ),
)

_REGISTRY = KnowledgeTypeRegistry().load_builtins()


# ---------------------------------------------------------------------- 便捷函数


def get_knowledge_registry() -> KnowledgeTypeRegistry:
    """取进程级注册表。"""
    return _REGISTRY


def reset_knowledge_registry() -> KnowledgeTypeRegistry:
    """重置为内置类型（测试用）。"""
    _REGISTRY.reset()
    return _REGISTRY.load_builtins()


def register_knowledge_type(
    key: str,
    label: str,
    *,
    description: str = "",
    aliases: Tuple[str, ...] = (),
    default_strategy: str = "hybrid",
    department_scoped: bool = True,
    upload_allowed: bool = True,
    retention_days: Optional[int] = None,
    enabled: bool = True,
    override: bool = False,
) -> KnowledgeTypeMeta:
    """注册一类知识（插件 / 部署期扩展入口）。"""
    meta = KnowledgeTypeMeta(
        key=key,
        label=label,
        description=description,
        aliases=aliases,
        default_strategy=default_strategy,
        department_scoped=department_scoped,
        upload_allowed=upload_allowed,
        retention_days=retention_days,
        enabled=enabled,
    )
    return _REGISTRY.register(meta, override=override)


def resolve_knowledge_type(value: Any, *, strict: bool = False) -> str:
    """把输入归一成规范 knowledge_type（未注册原样返回）。"""
    return _REGISTRY.resolve(value, strict=strict)


def knowledge_type_default_strategy(value: Any, fallback: str = "hybrid") -> str:
    """取该知识类型的检索兜底策略。"""
    return _REGISTRY.default_strategy(value, fallback=fallback)


def list_knowledge_types(*, enabled_only: bool = False) -> List[Dict[str, Any]]:
    """列出已注册类型（管理面用）。"""
    return _REGISTRY.list_dicts(enabled_only=enabled_only)
