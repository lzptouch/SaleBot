"""评测回归切片（W5-5）：按 prompt 版本对比批量评测成绩显著性。

口径：
- 批量评测（eval_runs）每条结果携带生成时的 ``prompt_ref``（W1-1 起由
  ``generate_sales_answer`` 绑定）；无效结果（invalid）不参与统计；
- 同一 (prompt_ref, case_id) 取**最近一次**成绩；两版本交集形成配对样本；
- 配对 t 检验（差值序列）：t = mean(d) / (sd(d)/√n)，df = n-1，
  p 值用 Simpson 数值积分求 t 分布 CDF（无 scipy 依赖，精度足够做版本判定）；
- 判定：p < 0.05 认为两版本成绩差异显著，mean_diff > 0 表示 A 优于 B。
"""

from __future__ import annotations

import math
from typing import Any

from app.shared.errors import DomainError
from app.shared.mongo import collection

MIN_PAIRS = 3


def _t_pdf(value: float, df: int) -> float:
    coefficient = math.gamma((df + 1) / 2) / (math.sqrt(df * math.pi) * math.gamma(df / 2))
    return coefficient * (1 + value * value / df) ** (-(df + 1) / 2)


def t_cdf(value: float, df: int, steps: int = 2000) -> float:
    """t 分布 CDF（Simpson 积分，利用对称性从 0 积到 |t|）。"""
    if df < 1:
        raise ValueError("df 必须 >= 1")
    if value == 0:
        return 0.5
    sign = 1.0 if value > 0 else -1.0
    upper = abs(value)
    h = upper / steps
    total = _t_pdf(0.0, df) + _t_pdf(upper, df)
    for index in range(1, steps):
        total += (4 if index % 2 else 2) * _t_pdf(index * h, df)
    integral = h / 3 * total
    cdf = 0.5 + integral
    return min(1.0, cdf) * sign if value < 0 else min(1.0, cdf)


def paired_t_test(differences: list[float]) -> dict[str, Any]:
    """配对 t 检验；n < MIN_PAIRS 返回 insufficient。"""
    n = len(differences)
    if n < MIN_PAIRS:
        return {"n": n, "insufficient": True, "min_required": MIN_PAIRS}
    mean_diff = sum(differences) / n
    variance = sum((d - mean_diff) ** 2 for d in differences) / (n - 1)
    sd = math.sqrt(variance)
    if sd == 0:
        # 所有差值相同：t 无穷（或零差序列 t=0）
        t_stat = math.inf if mean_diff != 0 else 0.0
        p_value = 0.0 if mean_diff != 0 else 1.0
    else:
        t_stat = mean_diff / (sd / math.sqrt(n))
        p_value = min(1.0, 2 * (1 - t_cdf(abs(t_stat), n - 1)))
    return {
        "n": n,
        "insufficient": False,
        "mean_diff": round(mean_diff, 4),
        "sd_diff": round(sd, 4),
        "t_stat": round(t_stat, 4) if math.isfinite(t_stat) else "inf",
        "df": n - 1,
        "p_value": round(p_value, 6),
        "cohens_d": round(mean_diff / sd, 4) if sd else None,
        "significant": p_value < 0.05,
        "better": "A" if (p_value < 0.05 and mean_diff > 0) else ("B" if (p_value < 0.05 and mean_diff < 0) else None),
    }


async def _latest_scores_by_ref() -> dict[str, dict[str, float]]:
    """prompt_ref → {case_id: overall}（按 run 完成时间新→旧取首次出现）。"""
    cursor = collection("eval_runs").find({"status": "succeeded"}, {"_id": 0, "results": 1, "finished_at": 1}).sort("finished_at", -1)
    scores: dict[str, dict[str, float]] = {}
    async for run in cursor:
        for item in run.get("results") or []:
            if not isinstance(item, dict) or item.get("invalid"):
                continue
            prompt_ref = str(item.get("prompt_ref") or "")
            case_id = str(item.get("case_id") or "")
            try:
                overall = float(item.get("overall"))
            except (TypeError, ValueError):
                continue
            if prompt_ref and case_id:
                scores.setdefault(prompt_ref, {}).setdefault(case_id, overall)
    return scores


async def paired_regression(prompt_ref_a: str, prompt_ref_b: str) -> dict[str, Any]:
    """两版本配对对比；正 mean_diff 表示 A 优于 B。"""
    if not prompt_ref_a or not prompt_ref_b:
        raise DomainError("VALIDATION_ERROR", "prompt_ref_a / prompt_ref_b 必填", 422)
    if prompt_ref_a == prompt_ref_b:
        raise DomainError("VALIDATION_ERROR", "两个版本必须不同", 422)
    by_ref = await _latest_scores_by_ref()
    scores_a = by_ref.get(prompt_ref_a, {})
    scores_b = by_ref.get(prompt_ref_b, {})
    common = sorted(set(scores_a) & set(scores_b))
    differences = [scores_a[case_id] - scores_b[case_id] for case_id in common]
    stats = paired_t_test(differences)
    return {
        "prompt_ref_a": prompt_ref_a,
        "prompt_ref_b": prompt_ref_b,
        "cases_a": len(scores_a),
        "cases_b": len(scores_b),
        "paired_cases": common,
        "stats": stats,
    }
