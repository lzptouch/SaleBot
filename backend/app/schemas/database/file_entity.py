"""文件实体。

改造前没有文件实体：上传的附件只有聊天消息里的 ``ContentAttachment``
（``kind: 'image_ref' | 'audio_ref' | 'video_ref' | 'file_ref'``），
**没有落库记录**，也就没有"这个文件是谁传的、存在哪、多大、什么类型"。

本模块定义两个实体：

* :class:`UploadedFile` —— 上传后的文件元信息；
* :class:`FileChunk` —— 从文件解析出的可检索片段（指向向量库 / 关键词索引）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field


class FileKind(str, Enum):
    """附件类型（与前端 ``ContentAttachment.kind`` 对齐）。"""

    IMAGE = "image_ref"
    AUDIO = "audio_ref"
    VIDEO = "video_ref"
    FILE = "file_ref"


class FileStatus(str, Enum):
    """本地文件与外部索引的处理状态。"""

    #: 原文件已接收，等待外部摄入
    UPLOADED = "uploaded"
    #: 外部服务已接收或正在建立索引，尚不可视为可检索
    INDEXING = "indexing"
    #: 外部服务明确确认索引完成，可检索
    INDEXED = "indexed"
    #: 外部摄入失败；worker 可按重试字段继续处理
    FAILED = "failed"
    #: 正在删除外部索引与本地文件，失败时保留该状态以便重试
    DELETING = "deleting"
    #: 仅为读取历史记录保留，不代表外部索引可检索
    PARSED = "parsed"


class UploadedFile(BaseModel):
    """上传文件。"""

    model_config = ConfigDict(extra="allow")

    file_id: str = Field(..., description="文件 ID")
    #: 存储 key（FileStore 内的对象键）
    storage_key: str = Field(..., description="存储 key")
    #: 原始文件名
    filename: str = Field(default="", description="原始文件名")
    #: MIME 类型
    content_type: str = Field(default="application/octet-stream", description="MIME 类型")
    #: 字节数
    size_bytes: int = Field(default=0, ge=0, description="字节数")
    #: 附件类型
    kind: FileKind = Field(default=FileKind.FILE, description="附件类型")
    #: 处理状态
    status: FileStatus = Field(default=FileStatus.UPLOADED, description="处理状态")
    #: 租户 / 账号 / 部门（隔离用，均由受信业务上下文持久化）
    tenant_id: Optional[str] = Field(default=None, description="租户 ID")
    account_id: Optional[str] = Field(default=None, description="账号 ID")
    department_id: Optional[str] = Field(default=None, description="部门 ID")
    #: 外部 RAG 的稳定文档 ID；为空的历史记录使用 file_id
    external_document_id: Optional[str] = Field(
        default=None, description="外部 RAG 文档 ID"
    )
    #: 外部服务原始状态（accepted/indexing/indexed/failed 等）
    external_status: Optional[str] = Field(default=None, description="外部索引状态")
    #: 解析出的结构化字段（历史 VL 抽取结果）
    extracted: Optional[Dict[str, Any]] = Field(default=None, description="结构化抽取结果")
    #: 已重试次数（超过上限 → 进死信（P1-6 收尾））
    retry_count: int = Field(default=0, description="已重试次数")
    #: 最近一次失败原因
    last_error: str = Field(default="", description="最近一次失败原因")
    #: 下次可重试时间（ISO）；为空表示可立即重试
    next_retry_at: str = Field(default="", description="下次可重试时间")
    #: 错误信息
    error: Optional[str] = Field(default=None, description="错误信息")
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="创建时间",
    )

    def to_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")


class FileChunk(BaseModel):
    """文件解析出的可检索片段。"""

    model_config = ConfigDict(extra="allow")

    chunk_id: str = Field(..., description="片段 ID")
    file_id: str = Field(..., description="所属文件 ID")
    #: 片段序号
    index: int = Field(default=0, ge=0, description="片段序号")
    #: 片段文本
    text: str = Field(default="", description="片段文本")
    #: 所属知识类型（与 RAG 的 knowledge_type 对齐）
    knowledge_type: str = Field(default="FILE_CHUNK", description="知识类型")
    #: 附加元数据
    metadata: Dict[str, Any] = Field(default_factory=dict, description="元数据")
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="创建时间",
    )

    def to_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")


__all__ = ["FileChunk", "FileKind", "FileStatus", "UploadedFile"]
