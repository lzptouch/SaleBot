"""图像识别领域异常（映射到 SaleBot DomainError）。"""

from __future__ import annotations

from app.shared.errors import DomainError


class ImageError(DomainError):
    pass


class ExtractionError(ImageError):
    def __init__(self, message: str, status: int = 503) -> None:
        super().__init__("IMAGE_MODEL_UNAVAILABLE", message, status)


