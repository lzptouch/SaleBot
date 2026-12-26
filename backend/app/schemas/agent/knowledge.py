from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.agent.knowledge_registry import resolve_knowledge_type


class KnowledgeType(str, Enum):
    """内置知识类型清单（`01` F18 起**不再是校验边界**）。

    真实的知识类型定义在 ``app.core.knowledge_registry``：那是一个可注册的
    metadata 表（含别名 / 默认检索策略 / 是否允许上传 / 保留期）。本枚举保留
    作为「内置常量清单」，让既有代码的 ``KnowledgeType.FILE_CHUNK`` 写法继续可用；
    新增类型应当用 :func:`app.core.knowledge_registry.register_knowledge_type`，
    **不需要**再改这里。
    """
    MARKET_NEWS = "MARKET_NEWS"         # 市场资讯 (研报、新闻)
    COMPLIANCE_RULE = "COMPLIANCE_RULE" # 合规条文
    USER_FACT = "USER_FACT"             # 用户事实 (长期记忆，如：客户不喜欢激进投资)
    SCRIPT_TEMPLATE = "SCRIPT_TEMPLATE" # 话术模板 (用于 志鹏 参考)
    SUCCESS_CASE = "SUCCESS_CASE"       # [Phase 2] 说服记忆：成功案例
    TRADING_GUIDE = "TRADING_GUIDE"     # [Phase 3] 转化指南：交易操作步骤、会员成就
    FILE_CHUNK = "FILE_CHUNK"           # 上传文件解析出的片段（P1-6）

class DocumentChunk(BaseModel):
    """
    文档切片模型：用于 RAG 检索的最小单元
    """
    model_config = ConfigDict(extra="ignore")

    chunk_id: str = Field(..., description="切片唯一 ID")
    content: str = Field(..., description="切片文本内容")
    embedding: Optional[List[float]] = Field(None, description="向量数据 (通常 float32 数组)")

    # 核心元数据
    source_id: str = Field(..., description="来源文档 ID (文件名/URL/数据库主键)")
    knowledge_type: str = Field(..., description="知识类型（注册表 key 或别名，写入前归一）")
    created_at: datetime = Field(default_factory=datetime.now)

    # 检索时动态注入的字段
    score: Optional[float] = Field(None, description="检索匹配时的相似度分数")

    # 扩展元数据
    metadata: Dict[str, Any] = Field(default_factory=dict, description="其他元数据 (如 page_num, author, valid_until)")

    @field_validator("knowledge_type", mode="before")
    @classmethod
    def _normalize_knowledge_type(cls, value: Any) -> str:
        """把枚举 / 别名 / 大小写变体归一成注册表里的规范 key。

        未注册的值**原样保留**：灰度期「先写数据、后注册类型」不应因为注册表
        缺项而让整条切片校验失败（与 ``resolve`` 的 fail-open 语义一致）。
        """
        if isinstance(value, KnowledgeType):
            value = value.value
        return resolve_knowledge_type(value)
