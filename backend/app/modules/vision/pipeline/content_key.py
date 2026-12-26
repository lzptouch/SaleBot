"""请求级 image_id 构造与解析（需求③：多图标识编码在 image_id 内，不改任何数据模型）。

- 单图请求：``image_id = 该图 md5``（32 hex，与现状逐字节一致）；
- 多图请求：``image_id = "m_{N}_" + 各图 md5 的平均``（32 hex），
  例如两张图 → ``m_2_<avg32>``。

前缀同时编码「是否多图」与「图像数量」：``is_multi_image`` / ``image_count``
均可由 ``parse_image_count`` 从 image_id 解析还原，**无需新增任何列/字段**，
多图与单图的数据模型完全一致（``image_id`` 列宽 VARCHAR(128) 不变）。

求和天然可交换 → 换顺序提交同一批图得到同一 image_id（幂等，upsert 落在同一行）。
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid

_MULTI_IMAGE_ID_RE = re.compile(r"^m_(\d+)_([0-9a-f]{32})$")
_SINGLE_IMAGE_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def build_image_id(
    image_md5s: list[str],
    *,
    request_id: int | None = None,
) -> tuple[str, list[str], bool]:
    """构造请求级 image_id。

    :param image_md5s: 该请求内每张图片的 md5（可含空串）。
    :param request_id: 降级用；None 时退化为随机值。
    :returns: ``(image_id, image_ids, is_multi_image)``。
        image_id：单图 = 该图 md5；多图 = ``m_{N}_{avg32}``；
        image_ids 为过滤空值后的真实 md5 列表（调用方据此判定降级）；
        is_multi_image 为「该请求是否多图」。
    """
    clean = [m for m in image_md5s if m]
    if not clean or len(clean) != len(image_md5s):
        return _degraded_image_id(request_id=request_id), clean, len(image_md5s) > 1
    if len(clean) == 1:
        return clean[0], clean, False
    avg = sum(int(m, 16) for m in clean) // len(clean)  # ≤ 2^128-1，必然装得下 32 hex
    return f"m_{len(clean)}_{avg:032x}", clean, True


def is_multi_image_id(image_id: str) -> bool:
    """image_id 是否为多图请求行（``m_{N}_{avg32}`` 前缀）。"""
    return _MULTI_IMAGE_ID_RE.match(image_id or "") is not None


def parse_image_count(image_id: str) -> int | None:
    """从 image_id 解析请求内图像数量。

    - ``m_{N}_{avg32}`` → N（多图请求行）；
    - 纯 32 hex（单图新行 / 存量行）→ 1；
    - 其他（降级 ``req-*`` 等无法识别的形态）→ None（调用方按单图口径处理）。
    """
    m = _MULTI_IMAGE_ID_RE.match(image_id or "")
    if m:
        return int(m.group(1))
    if _SINGLE_IMAGE_ID_RE.match(image_id or ""):
        return 1
    return None


def _degraded_image_id(*, request_id: int | None) -> str:
    """md5 缺失时的降级 image_id（幂等性受损，调用方会打 WARNING 日志并不落库）。"""
    if request_id is not None:
        return f"req-{request_id}"
    seed = f"{time.monotonic()}|{uuid.uuid4()}"
    return hashlib.md5(seed.encode("ascii")).hexdigest()
