"""LangGraph 状态定义（per-image，pydantic BaseModel）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.image import ImageMeta, PerImageResult


class ImageProcessState(BaseModel):
    model_config = ConfigDict(extra="ignore")

    request_id: int | None = None
    account_id: str = ""
    thread_id: str | None = None
    source: str = "user"
    trace_id: str = ""
    message_id: str | None = None
    form_fields: dict[str, Any] = Field(default_factory=dict)

    data_urls: list[str] = Field(default_factory=list)
    meta_list: list[ImageMeta] = Field(default_factory=list)
    image_count: int = 1

    current_index: int = 0
    data_url: str = ""
    image_id: str = ""
    meta: ImageMeta = Field(default_factory=ImageMeta)
    md5: str = ""

    matched: bool = False
    request_historical: dict[str, Any] | None = None

    skip_llm: bool = False
    description: str = ""
    parse_method: str = ""
    extraction: dict[str, Any] | None = None
    trade_result: dict[str, Any] | None = None
    error: str | None = None

    results: list[PerImageResult] = Field(default_factory=list)
    node_timings: dict[str, float] = Field(default_factory=dict)
