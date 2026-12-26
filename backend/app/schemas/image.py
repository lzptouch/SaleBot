"""图像识别域 Pydantic 模型（购物场景结构化分析契约）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

OUTPUT_FIELDS = (
    "scene_type",
    "product_name",
    "order_no",
    "sku",
    "amount",
    "currency",
    "payment_status",
    "tracking_no",
    "issue_type",
    "urgency",
    "ocr_text",
    "reply_points",
    "description",
)

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "scene_type": ("type", "image_type"),
    "product_name": ("target", "product", "title"),
    "order_no": ("order_id", "order_number"),
    "sku": ("sku_id", "spec"),
    "amount": ("total_amount", "pay_amount"),
    "payment_status": ("pay_status",),
    "tracking_no": ("logistics_no", "express_no"),
    "issue_type": ("aftersale_type", "problem_type"),
    "description": ("summary", "analysis"),
}

SCENE_TYPES = ("product", "order", "payment", "logistics", "after_sales", "other")
URGENCY_LEVELS = ("low", "normal", "high")


def normalize_str_list_field(v: Any) -> list[str] | None:
    if v is None:
        return None
    if isinstance(v, str):
        return [v.strip()] if v.strip() else []
    if isinstance(v, list):
        return [x.strip() for x in v if isinstance(x, str) and x.strip()]
    return None


class ImageMeta(BaseModel):
    width: int | None = None
    height: int | None = None
    format: str | None = None
    file_size_bytes: int | None = None
    filename: str | None = None
    md5: str = ""


class PerImageResult(BaseModel):
    index: int
    image_id: str
    matched: bool = False
    description: str = ""
    extraction: dict[str, Any] | None = None
    trade_result: dict[str, Any] | None = None
    error: str | None = None
    # W4-1 解析置信度：模型自评 + 低置信字段列表（透出给前端「待确认」标记）
    confidence: float | None = None
    low_confidence_fields: list[str] = Field(default_factory=list)

    def public_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "image_id": self.image_id,
            "matched": self.matched,
            "description": self.description,
            "extraction": self.extraction,
            "confidence": self.confidence,
            "low_confidence_fields": list(self.low_confidence_fields),
            "error": self.error,
        }


class ImageAnalysisUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    trade_result: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> ImageAnalysisUpdateRequest:
        if self.description is None and self.trade_result is None:
            raise ValueError("description 与 trade_result 至少提供一个")
        return self


class ImageUrlRequest(BaseModel):
    image_urls: list[str] | None = None
    base64String: list[str] | None = None
    message_id: str | None = None
    thread_id: str | None = None
    user_text: str | None = None

    @field_validator("image_urls", "base64String", mode="before")
    @classmethod
    def _norm(cls, v: Any) -> list[str] | None:
        return normalize_str_list_field(v)

    @model_validator(mode="after")
    def _at_least_one_source(self) -> ImageUrlRequest:
        from app.shared.config import settings

        if not self.image_urls and not self.base64String:
            raise ValueError("image_urls 与 base64String 至少提供一个非空元素")
        max_items = settings.image.max_images_per_request
        if max_items > 0 and (len(self.image_urls or []) + len(self.base64String or [])) > max_items:
            raise ValueError(f"单次最多 {max_items} 张图片")
        if len(set(self.image_urls or [])) != len(self.image_urls or []):
            raise ValueError("image_urls 不允许重复")
        if not self.image_urls and self.base64String:
            total = sum(len(x) for x in self.base64String)
            if total > settings.image.max_base64_chars:
                raise ValueError("base64String 总长度超过上限")
        return self

    def prefilled_fields(self) -> dict[str, Any]:
        return {"user_text": self.user_text} if self.user_text else {}


class SimulateRequest(BaseModel):
    image_urls: list[str] | None = None
    base64String: list[str] | None = None
    call_llm: bool = False


class SwitchesRequest(BaseModel):
    cache_enabled: bool | None = None
    fail_cooldown_enabled: bool | None = None
    persist_enabled: bool | None = None
