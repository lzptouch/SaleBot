"""标注转评测采样（W4-6）：人工修正的解析字段生成待复核评测用例。

口径：标注（image_id + corrections）→ 评测用例草稿（service 域售后场景）——
输入为修正摘要文本，rubric 要求提取字段与人工标注一致，expected_keywords 为
被修正的字段名；进入 eval_cases pending_review 队列，由 W5-4 的复核流程转正。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.shared.errors import DomainError
from app.shared.mongo import collection


async def convert_annotation_to_sample(annotation_id: str, actor_id: str) -> dict[str, Any]:
    doc = await collection("vision_annotations").find_one({"annotation_id": annotation_id}, {"_id": 0})
    if not doc:
        raise DomainError("NOT_FOUND", "标注不存在", 404)
    corrections = doc.get("corrections") or {}
    if not corrections:
        raise DomainError("VALIDATION_ERROR", "标注无修正字段", 422)

    fields = sorted(str(key) for key in corrections)
    summary = "；".join(f"{key}={corrections[key]}" for key in fields)[:400]
    now = datetime.now(UTC).isoformat()
    case_id = f"vision_ann_{annotation_id.removeprefix('ann-')}"
    case = {
        "id": case_id,
        "scene": "service_return",
        "input": f"【图像解析纠正】内容键 {str(doc.get('image_id', ''))[:12]}… 人工标注：{summary}",
        "reference_answer": "",
        "expected_keywords": fields[:10],
        "rubric": f"购物场景图像解析的字段提取应与人工标注一致（重点字段：{'、'.join(fields)}）",
        "source": "vision_annotation",
        "status": "pending_review",
        "anonymized": True,
        "prompt_ref": "",
        "annotation_id": annotation_id,
        "updated_by": actor_id,
        "updated_at": now,
        "created_at": now,
    }
    await collection("eval_cases").update_one({"id": case_id}, {"$setOnInsert": case}, upsert=True)
    return case
