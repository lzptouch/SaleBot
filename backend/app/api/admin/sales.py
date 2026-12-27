from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.bootstrap.models import (
    Account,
)
from app.modules.sales import actions as sales_actions
from app.modules.sales import phase
from app.modules.sales import service as sales
from app.modules.service import delivery
from app.platform.audit.service import audit
from app.platform.evaluation import service as evaluation
from app.platform.identity.auth import require_permission
from app.platform.operations import service as operations
from app.shared.errors import DomainError, ok
from app.shared.mongo import collection

router = APIRouter(prefix="/api/v1/admin", tags=["管理员端-销售"])


@router.get("/sales/threads/{thread_id}")
async def sales_thread(thread_id: str, account: Account = Depends(require_permission("sales:thread.read.all"))):
    doc = await collection("conversations").find_one({"thread_id": thread_id}, {"_id": 0, "account_id": 1, "phase": 1}) or {}
    account_id = doc.get("account_id") or (thread_id.removeprefix("customer:") if thread_id.startswith("customer:") else "")
    return ok({"thread_id": thread_id, "account_id": account_id, "phase": phase.normalize(doc.get("phase")), "messages": await sales.thread_messages(thread_id, internal=True)})


@router.post("/sales/threads/{thread_id}/messages")
async def admin_send_sales(thread_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("sales:thread.read.all"))):
    message = await sales.append_sales_message(thread_id, "human_sent", payload.get("text", ""), sender_id=account.id, sender_name=account.display_name)
    await delivery.push_or_store(
        thread_id.removeprefix("customer:"),
        domain="sales",
        ref_id=thread_id,
        msg_id=message["msg_id"],
        content=message["content"],
        message=message,
        ref={"thread_id": thread_id},
    )
    await audit(account.id, "admin", "sales.admin_message", "sales_thread", thread_id)
    return ok(message)


@router.get("/sales/threads/{thread_id}/phase")
async def sales_phase(thread_id: str, account: Account = Depends(require_permission("sales:thread.read.all"))):
    return ok(await phase.history(thread_id))


@router.post("/sales/threads/{thread_id}/phase")
async def sales_phase_jump(thread_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("sales:thread.read.all"))):
    result = await phase.jump(
        thread_id,
        str(payload.get("target_phase", "")),
        reason=str(payload.get("reason", "")),
        actor_id=account.id,
        force=bool(payload.get("force", False)),
    )
    await audit(account.id, "admin", "sales.phase_jump", "sales_thread", thread_id, after=result)
    return ok(result)


@router.get("/candidates")
async def candidates(status: str = "", approval_mode: str = "", account: Account = Depends(require_permission("candidate:read"))):
    return ok(await sales.list_candidates(status=status, approval_mode=approval_mode))


@router.get("/candidates/{candidate_id}")
async def candidate_detail(candidate_id: str, account: Account = Depends(require_permission("candidate:read"))):
    return ok(await sales.candidate_detail(candidate_id))


@router.post("/candidates/{candidate_id}/approve")
async def approve_candidate(candidate_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("candidate:approve"))):
    return ok(await sales.approve_candidate(candidate_id, account, payload.get("edited_content", "")))


@router.post("/candidates/{candidate_id}/reject")
async def reject_candidate(candidate_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("candidate:reject"))):
    return ok(await sales.reject_candidate(candidate_id, account, payload.get("reason", "")))


@router.post("/candidates/{candidate_id}/recall")
async def recall_candidate(candidate_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("candidate:approve"))):
    return ok(await sales.recall_candidate(candidate_id, account, payload.get("reason", "")))


@router.post("/candidates/{candidate_id}/redeliver")
async def redeliver_candidate(candidate_id: str, account: Account = Depends(require_permission("candidate:approve"))):
    result = await sales.redeliver_candidate(candidate_id)
    await audit(account.id, "admin", "candidate.redeliver", "sales_candidate", candidate_id, after=result)
    return ok(result)


@router.post("/eval/judge")
async def eval_judge(payload: dict[str, Any], account: Account = Depends(require_permission("eval:manage"))):
    return ok(await operations.eval_judge(payload.get("answer", ""), account, payload.get("case_id", "")))


@router.get("/eval/results")
async def eval_results(account: Account = Depends(require_permission("eval:manage"))):
    return ok(await operations.eval_results())


@router.get("/eval/scenes")
async def eval_scenes(account: Account = Depends(require_permission("eval:manage"))):
    return ok(evaluation.scenes())


@router.get("/eval/cases")
async def eval_cases(scene: str = "", account: Account = Depends(require_permission("eval:manage"))):
    return ok(await evaluation.list_db_cases(scene))


@router.post("/eval/cases")
async def eval_case_create(payload: dict[str, Any], account: Account = Depends(require_permission("eval:manage"))):
    return ok(await evaluation.save_db_case(payload, account.id))


@router.put("/eval/cases/{case_id}")
async def eval_case_update(case_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("eval:manage"))):
    return ok(await evaluation.save_db_case({**payload, "id": case_id}, account.id))


@router.post("/eval/runs")
async def eval_run_create(payload: dict[str, Any], account: Account = Depends(require_permission("eval:manage"))):
    case_ids = [str(x) for x in (payload.get("case_ids") or [])]
    if not case_ids:
        case_ids = [c["id"] for c in evaluation.cases()]
    return ok(await evaluation.start_batch_run(case_ids, account.id))


@router.get("/eval/regression")
async def eval_regression(a: str = "", b: str = "", account: Account = Depends(require_permission("eval:manage"))):
    """W5-5：两版 prompt 批量评测成绩配对对比（显著性检验）。"""
    from app.platform.evaluation import regression

    return ok(await regression.paired_regression(a, b))


@router.post("/eval/samples/import")
async def eval_samples_import(payload: dict[str, Any], account: Account = Depends(require_permission("eval:manage"))):
    """W5-4：线上采样导入（脱敏 → 待复核）。"""
    from app.platform.evaluation import sampling

    return ok(await sampling.sample_online(str(payload.get("domain") or "sales"), int(payload.get("limit") or 10), account.id))


@router.get("/eval/samples")
async def eval_samples(status: str = "pending_review", account: Account = Depends(require_permission("eval:manage"))):
    """W5-4：采样用例列表（默认待复核）。"""
    return ok({"items": await evaluation.list_db_cases(status=status), "status": status})


@router.post("/eval/samples/{case_id}/review")
async def eval_samples_review(case_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("eval:manage"))):
    """W5-4：复核 approve（可改场景/rubric/关键词）或 discard。"""
    from app.platform.evaluation import sampling

    return ok(await sampling.review_sample(case_id, payload, account.id))


@router.get("/eval/runs/{run_id}")
async def eval_run_detail(run_id: str, account: Account = Depends(require_permission("eval:manage"))):
    return ok(await evaluation.get_batch_run(run_id))


@router.get("/eval/history")
async def eval_history(account: Account = Depends(require_permission("eval:manage"))):
    return ok(await operations.eval_history())


@router.post("/compliance/reviews")
async def compliance_review(payload: dict[str, Any], account: Account = Depends(require_permission("compliance:read"))):
    return ok(await operations.compliance_review(payload.get("text", ""), account))


@router.post("/compliance/reviews/sync")
async def compliance_review_sync(payload: dict[str, Any], account: Account = Depends(require_permission("compliance:read"))):
    return ok(await operations.compliance_review(payload.get("text", ""), account))


@router.get("/compliance/reviews")
async def compliance_reviews(account: Account = Depends(require_permission("compliance:read"))):
    return ok(await operations.compliance_list())


@router.get("/compliance/reviews/{review_id}")
async def compliance_review_detail(review_id: str, account: Account = Depends(require_permission("compliance:read"))):
    doc = await collection("compliance_reviews").find_one({"review_id": review_id})
    if not doc:
        raise DomainError("REVIEW_NOT_FOUND", "审查记录不存在", 404)
    doc.pop("_id", None)
    return ok(doc)


@router.get("/compliance/stats")
async def compliance_stats(account: Account = Depends(require_permission("compliance:read"))):
    return ok(await operations.compliance_stats())


@router.get("/compliance/rules")
async def compliance_rules(account: Account = Depends(require_permission("compliance:read"))):
    return ok(operations.compliance_rules())


@router.post("/sales/quotes")
async def create_sales_quote(payload: dict[str, Any], account: Account = Depends(require_permission("service:session.write"))):
    return ok(await sales_actions.create_quote(payload, account))


@router.post("/sales/followups")
async def create_sales_followup(payload: dict[str, Any], account: Account = Depends(require_permission("service:session.write"))):
    return ok(await sales_actions.create_follow_up(payload, account))


@router.post("/sales/appointments")
async def create_sales_appointment(payload: dict[str, Any], account: Account = Depends(require_permission("service:session.write"))):
    return ok(await sales_actions.create_appointment(payload, account))


@router.get("/sales/actions/stats")
async def sales_action_stats(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await sales_actions.sales_action_stats())


@router.get("/sales/phase-graph")
async def sales_phase_graph(account: Account = Depends(require_permission("monitor:read"))):
    """阶段迁移表当前状态（W1-2）：source=builtin|config、外置图与内置默认。"""
    from app.modules.sales.guards import phase_graph_config

    return ok(phase_graph_config.current_state())


@router.put("/sales/phase-graph")
async def sales_phase_graph_save(payload: dict[str, Any], account: Account = Depends(require_permission("config:manage"))):
    """保存外置迁移表（W1-2）：严格校验（阶段合法、⊇ 内置默认边）后立即热刷新。"""
    from app.modules.sales.guards import phase_graph_config

    state = await phase_graph_config.save_graph(payload.get("graph"))
    await audit(account.id, "admin", "sales.phase_graph.update", "system_config", phase_graph_config.CONFIG_KEY, after={"source": state["source"]})
    return ok(state)


@router.get("/sales/pipeline")
async def sales_pipeline(account: Account = Depends(require_permission("sales:thread.read.all"))):
    """销售管道看板（W1-5）：六阶段计数 + 平均/中位停留时长 + 转化数。"""
    from app.modules.sales.pipeline import build_pipeline

    return ok(await build_pipeline())


@router.get("/sales/funnel")
async def sales_funnel(prompt_version: str = "", account: Account = Depends(require_permission("sales:thread.read.all"))):
    """候选漏斗（W1-6）：触达→候选→自动通过→人工通过→已投递，可按 prompt 版本切片。"""
    from app.modules.sales.pipeline import build_funnel

    return ok(await build_funnel(prompt_version=prompt_version))
