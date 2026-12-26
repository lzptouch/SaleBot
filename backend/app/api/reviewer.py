from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.bootstrap.models import Account, SalesCandidate
from app.modules.sales import service as sales
from app.platform.identity.auth import require_permission
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok

router = APIRouter(prefix="/api/v1/reviewer", tags=["审核员端"])


@router.get("/candidates")
async def candidates(status: str = "", risk: str = "", persona: str = "", approval_mode: str = "", q: str = "", page: int = 1, account: Account = Depends(require_permission("candidate:read"))):
    return ok(await sales.list_candidates(status, risk, persona, approval_mode, q, mask_contacts=True))


@router.get("/candidates/{candidate_id}")
async def candidate(candidate_id: str, account: Account = Depends(require_permission("candidate:read"))):
    return ok(await sales.candidate_detail(candidate_id, mask_contacts=True))


@router.post("/candidates/{candidate_id}/claim")
async def claim(candidate_id: str, account: Account = Depends(require_permission("candidate:claim"))):
    return ok(await sales.claim_candidate(candidate_id, account))


@router.post("/candidates/{candidate_id}/release")
async def release(candidate_id: str, account: Account = Depends(require_permission("candidate:claim"))):
    return ok(await sales.release_candidate(candidate_id, account))


@router.post("/candidates/{candidate_id}/approve")
async def approve(candidate_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("candidate:approve"))):
    return ok(await sales.approve_candidate(candidate_id, account, payload.get("edited_content", "")))


@router.post("/candidates/{candidate_id}/reject")
async def reject(candidate_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("candidate:reject"))):
    return ok(await sales.reject_candidate(candidate_id, account, payload.get("reason", "")))


@router.get("/qa-samples")
async def qa_samples(account: Account = Depends(require_permission("candidate:read"))):
    return ok(await sales.qa_samples(mask_contacts=True))


@router.post("/qa-samples/{candidate_id}/verdict")
async def qa_verdict(candidate_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("candidate:read"))):
    return ok(await sales.qa_verdict(candidate_id, account, payload.get("verdict", "")))


@router.get("/threads/{thread_id}")
async def thread(thread_id: str, account: Account = Depends(require_permission("sales:thread.read.candidate"))):
    async with SessionLocal() as db:
        exists = await db.scalar(select(SalesCandidate).where(SalesCandidate.thread_id == thread_id))
        if not exists:
            raise DomainError("FORBIDDEN", "该线程没有候选记录", 403)
    return ok(await sales.thread_messages(thread_id, internal=True, mask_contacts=True))


@router.get("/history")
async def history(approval_mode: str = "", account: Account = Depends(require_permission("candidate:read"))):
    return ok(await sales.list_candidates(approval_mode=approval_mode, mask_contacts=True))


@router.get("/stats")
async def stats(account: Account = Depends(require_permission("candidate:stats"))):
    return ok(await sales.candidate_stats())
