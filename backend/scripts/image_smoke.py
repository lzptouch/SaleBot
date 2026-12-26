"""图像识别域专项验收（不消耗视觉模型配额，覆盖内容键/幂等/权限/管理端/探针）。

运行：cd backend && .venv/bin/python -m scripts.image_smoke
前置：后端已在 127.0.0.1:8100 运行。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import os
import time

import httpx
from PIL import Image, ImageDraw
from sqlalchemy import delete, select

from app.modules.vision.models import ImageAnalysis
from app.modules.vision.pipeline.content_key import build_image_id
from app.shared.db import SessionLocal, utcnow

BASE = os.getenv("SMOKE_BASE", "http://127.0.0.1:8100")
RUN_ID = str(int(time.time()))


def make_png(text: str) -> bytes:
    img = Image.new("RGB", (480, 140), "white")
    ImageDraw.Draw(img).text((16, 50), text, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def login(identifier: str, password: str) -> httpx.AsyncClient:
    client = httpx.AsyncClient(base_url=BASE, timeout=120)
    resp = await client.post("/api/v1/auth/login", json={"identifier": identifier, "password": password})
    resp.raise_for_status()
    return client


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("salebot_csrf", "")}


async def main() -> int:
    failures: list[str] = []

    def check(cond: bool, label: str, extra: object = "") -> None:
        print(("PASS " if cond else "FAIL ") + label + ("" if cond else f" -> {str(extra)[:300]}"))
        if not cond:
            failures.append(label)

    user = await login("user01", "User@123456")
    admin = await login("admin", "Admin@123456")
    user2 = await login("user02", "User@123456")
    try:
        png_a = make_png(f"ORDER BUY AAPL:US SHARE 100 AMOUNT 18050 {RUN_ID}")
        png_b = make_png(f"CONFIRMATION NOTE PSIG:US PRICE 11.75 {RUN_ID}")
        md5_a = hashlib.md5(png_a).hexdigest()
        batch_id, _, _ = build_image_id([md5_a, hashlib.md5(png_b).hexdigest()])

        # 1. 预置单图与整批历史行（验证内容键复用，不依赖视觉模型）
        async with SessionLocal() as db:
            await db.execute(delete(ImageAnalysis).where(ImageAnalysis.image_id.in_([md5_a, batch_id])))
            for key, desc in ((md5_a, "单图历史结论"), (batch_id, "整批历史结论")):
                db.add(ImageAnalysis(
                    image_id=key, account_id="smoke_owner", source="user",
                    description=desc, trade_result={"scene_type": "order", "order_no": "SO20261219001", "product_name": "SaleBot 标准版", "amount": 699.0, "currency": "人民币", "payment_status": "已支付", "description": desc},
                    model_name="fixture", created_at=utcnow(), updated_at=utcnow(),
                ))
            await db.commit()

        # 2. 单图上传命中 + imageMetadata 与 PIL 实测一致
        r = await user.post("/api/v1/user/images/analyze", files=[("files", ("a.png", png_a, "image/png"))], headers=csrf(user))
        check(r.status_code == 200 and r.json()["data"]["matchedScore"] == 1.0, "单图内容键命中 matchedScore=1.0", r.text)
        meta = (r.json().get("data", {}).get("imageMetadata") or [{}])[0]
        with Image.open(io.BytesIO(png_a)) as _pil:
            pil_size = _pil.size
        check(
            meta.get("width") == pil_size[0] == 480
            and meta.get("height") == pil_size[1] == 140
            and meta.get("file_size_bytes") == len(png_a)
            and str(meta.get("format", "")).upper() == "PNG",
            "imageMetadata 与 PIL 实测宽高/大小/格式一致",
            meta,
        )

        # 3. 多图上传 + 换顺序幂等
        r1 = await user.post("/api/v1/user/images/analyze", files=[("files", ("a.png", png_a, "image/png")), ("files", ("b.png", png_b, "image/png"))], headers=csrf(user))
        r2 = await user.post("/api/v1/user/images/analyze", files=[("files", ("b.png", png_b, "image/png")), ("files", ("a.png", png_a, "image/png"))], headers=csrf(user))
        d1, d2 = r1.json().get("data", {}), r2.json().get("data", {})
        check(r1.status_code == 200 and d1.get("imageCount") == 2 and len(d1.get("results", [])) == 2, "多图上传 imageCount=2 且 results=2", r1.text)
        check(d1.get("matchedScore") == 1.0 and d2.get("matchedScore") == 1.0 and d1["results"][0]["image_id"] == d2["results"][0]["image_id"], "多图换顺序得到同一批次内容键", (r1.text, r2.text))
        async with SessionLocal() as db:
            rows = (await db.execute(select(ImageAnalysis).where(ImageAnalysis.image_id == batch_id))).scalars().all()
            check(len(rows) == 1, "重复提交后批次行仍唯一（1 行）", len(rows))

        # 4. base64 与 PDF 拆页
        r_b64 = await user.post("/api/v1/user/images/analyze-url", json={"base64String": [base64.b64encode(png_a).decode()]}, headers=csrf(user))
        check(r_b64.status_code == 200 and r_b64.json()["data"]["matchedScore"] == 1.0, "base64 输入命中内容键", r_b64.text)

        from app.modules.vision.pipeline.preprocess import pymupdf


        if pymupdf is not None:
            doc = pymupdf.open()
            for i in range(2):
                page = doc.new_page()
                page.insert_text((50, 50), f"PDF ORDER PAGE {i + 1} {RUN_ID}")
            pdf_bytes = doc.tobytes()
            r_pdf = await user.post("/api/v1/user/images/analyze", files=[("files", ("order.pdf", pdf_bytes, "application/pdf"))], headers=csrf(user))
            # PDF 拆出 2 张图（未预置批次）→ 无视觉 provider 时应为 503 领域错误而非 500
            check(r_pdf.status_code in (200, 503), "PDF 拆页进入工作流（无视觉 provider 时优雅 503）", r_pdf.text)
            if r_pdf.status_code == 503:
                check(r_pdf.json().get("code") == "IMAGE_MODEL_UNAVAILABLE", "无视觉 provider 返回 IMAGE_MODEL_UNAVAILABLE", r_pdf.text)

        # 5. 越权与写权限（D-6）
        r_forbid = await user2.get(f"/api/v1/user/images/records/{md5_a}", headers=csrf(user2))
        check(r_forbid.status_code == 403 and r_forbid.json()["code"] == "IMAGE_RECORD_FORBIDDEN", "他人记录读取返回 403", r_forbid.text)
        r_put = await user.put(f"/api/v1/admin/images/records/{md5_a}", json={"description": "篡改"}, headers=csrf(user))
        check(r_put.status_code == 403, "用户修改分析记录返回 403", r_put.text)
        r_del = await user.delete(f"/api/v1/admin/images/records/{md5_a}", headers=csrf(user))
        check(r_del.status_code == 403, "用户删除分析记录返回 403", r_del.text)

        # 6. 图像分析工具注册与 dry-run 零落库
        tools = (await admin.get("/api/v1/admin/tools")).json()["data"]
        check(any(t["name"] == "analyze_image" for t in tools), "工具注册表包含 analyze_image", tools)
        tool_res = await admin.post("/api/v1/admin/tools/analyze_image/invoke", json={"arguments": {"data_base64": base64.b64encode(png_a).decode(), "call_llm": False}}, headers=csrf(admin))
        check(tool_res.status_code == 200 and tool_res.json()["data"]["analysis"]["order_no"] == "SO20261219001", "analyze_image 工具返回结构化订单字段", tool_res.text)
        check("tradeInfo" not in tool_res.json()["data"] and "isBusiness" not in tool_res.json()["data"], "响应已移除金融/分类字段", tool_res.text)

        before = (await admin.get("/api/v1/admin/images/records")).json()["data"]["total"]
        await admin.post("/api/v1/admin/images/monitor/simulate", json={"call_llm": False}, headers=csrf(admin))
        after = (await admin.get("/api/v1/admin/images/records")).json()["data"]["total"]
        check(before == after, "simulate dry-run 默认零落库", (before, after))

        probes = (await admin.post("/api/v1/admin/images/monitor/probes/run", json={}, headers=csrf(admin))).json()["data"]
        check(len(probes) == 7 and all(p["ok"] for p in probes), "7 个依赖探针全部通过", probes)

        await admin.delete(f"/api/v1/admin/images/records/{batch_id}", headers=csrf(admin))
    finally:
        for c in (user, admin, user2):
            await c.aclose()

    print(f"\nimage_smoke: {'ALL PASSED' if not failures else f'{len(failures)} FAILED'}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
