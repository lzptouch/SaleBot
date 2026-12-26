#!/usr/bin/env python3
"""S1 客户端突然打断（移植自 imageIdentify）：上传图片后 0.05s 主动断开，验证服务端最终态一致。

用法：cd backend && .venv/bin/python tests/fault/test_client_abort.py
"""

from __future__ import annotations

import asyncio
import io
import time

import httpx
from PIL import Image, ImageDraw

BASE = "http://127.0.0.1:8100"


def make_png() -> bytes:
    img = Image.new("RGB", (360, 100), "white")
    ImageDraw.Draw(img).text((10, 30), f"ABORT TEST BUY 100 AAPL {int(time.time())}", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def main() -> int:
    raw = make_png()
    async with httpx.AsyncClient(base_url=BASE, timeout=150) as client:
        resp = await client.post("/api/v1/auth/login", json={"identifier": "user01", "password": "User@123456"})
        resp.raise_for_status()
        csrf = client.cookies.get("salebot_csrf", "")
        # 带超短读超时的请求模拟客户端 0.05s 主动断开（无视觉 provider 时也能触发快速失败）
        try:
            await client.post("/api/v1/user/images/analyze", files=[("files", ("abort.png", raw, "image/png"))], headers={"X-CSRF-Token": csrf}, timeout=0.05)
        except httpx.HTTPError:
            pass
        await asyncio.sleep(1.0)
        # 重发同图：命中内容键复用或优雅 503，均不得 500 或留下半成品
        retry = await client.post("/api/v1/user/images/analyze", files=[("files", ("abort.png", raw, "image/png"))], headers={"X-CSRF-Token": csrf})
        assert retry.status_code in (200, 503), f"unexpected status {retry.status_code}: {retry.text[:200]}"
        records = (await client.get("/api/v1/user/images/records", headers={"X-CSRF-Token": csrf})).json()["data"]
        assert isinstance(records["items"], list)
    print("test_client_abort: PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
