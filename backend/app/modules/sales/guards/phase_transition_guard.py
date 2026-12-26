"""阶段流转守卫（Phase 1-6 进入/退出条件）。

集中定义所有阶段的进入/退出条件、后退拦截、停滞检测与确定性里程碑检测，
确保阶段之间只在满足明确条件时才推进，而不是仅依赖 Strategist 的语义判断。

设计要点：
- 阶段只能前进，且只允许“顺序推进”或 ACQUISITION -> INITIAL_CONVERSION 这种
  被业务允许的跳级；RETENTION 作为终态允许从任意阶段进入。
- ACQUISITION 的退出条件（进入 TRUST_BUILDING/INITIAL_CONVERSION 前的 onboarding
  门槛）由 apply_acquisition_exit_guard 负责。
- 其余目标阶段定义明确的进入条件（enter requirements），由 completed_actions
  中的确定性标志位或 primary_intent 枚举判定，由 apply_stage_entry_guard 校验。
- 里程碑（首次成交确认、重大承诺、执行准备）通过确定性文本检测写入
  completed_actions。
- apply_phase_transition_guards 将上述守卫编排为一个高内聚入口，供节点层调用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from app.modules.sales.guards.phase1_market_guard import (
    INVESTMENT_EXPERIENCE_ASKED_ACTION,
    US_MARKET_POSITIONED_ACTION,
    has_investment_experience,
)
from app.modules.sales.guards.phase_profiles import PhaseProfile, get_phase_profile
from app.schemas.enums import SalesPhase
from app.shared.logger import get_logger

logger = get_logger(__name__)

# completed_actions 里程碑标志位
FIRST_TRADE_CONFIRMED_ACTION = "first_trade_confirmed"
MAJOR_COMMITMENT_ACTION = "major_commitment"
EXECUTION_READINESS_ACTION = "execution_readiness"

# 所有需要确定性文本检测的里程碑标志位（检测到即持久化，后续跳过重扫）
MILESTONE_ACTION_KEYS = (
    FIRST_TRADE_CONFIRMED_ACTION,
    MAJOR_COMMITMENT_ACTION,
    EXECUTION_READINESS_ACTION,
)

# 进入 INITIAL_CONVERSION 所需的确定性执行准备意图
_EXECUTION_READY_INTENTS = {"ready_to_activate", "purchase"}

# 进入 RETENTION 所需的确定性触发意图（明确不满/投诉）
_RETENTION_TRIGGER_INTENTS = {"complaint"}

PHASE_ORDER = list(SalesPhase)

# 停滞检测阈值：连续停留该轮数后仍停留在当前阶段，则强制推进
_ANTI_LOOP_MAX_CONSECUTIVE = 3

# ===== 声明式合法流转路径表 =====
# 单一真相源：明确列出所有业务允许的阶段转移（自环除外）。
# 未列出的 (source, target) 一律视为非法（含后退、跨级跳转）。
# RETENTION 为终态，允许从任意阶段进入（进入条件见 _entry_conditions_met）。
VALID_TRANSITIONS: set[tuple[SalesPhase, SalesPhase]] = {
    (SalesPhase.ACQUISITION, SalesPhase.TRUST_BUILDING),
    (SalesPhase.ACQUISITION, SalesPhase.INITIAL_CONVERSION),  # 业务允许跳级
    (SalesPhase.ACQUISITION, SalesPhase.RETENTION),
    (SalesPhase.TRUST_BUILDING, SalesPhase.INITIAL_CONVERSION),
    (SalesPhase.TRUST_BUILDING, SalesPhase.RETENTION),
    (SalesPhase.INITIAL_CONVERSION, SalesPhase.VALUE_EXPANSION),
    (SalesPhase.INITIAL_CONVERSION, SalesPhase.RETENTION),
    (SalesPhase.VALUE_EXPANSION, SalesPhase.HIGH_STAKES),
    (SalesPhase.VALUE_EXPANSION, SalesPhase.RETENTION),
    (SalesPhase.HIGH_STAKES, SalesPhase.RETENTION),
}

# 首次成交确认：用户明确表示已成交/已买入/已建仓/执行完成。
# 注意：不包含“下单成功 / orden enviada”，下单不等于成交，避免过早放行进入 VALUE_EXPANSION。
_FIRST_TRADE_CONFIRMED_RE = re.compile(
    r"(?:"
    r"\bfilled\b|\bexecuted\b|\bbought\b|\bpurchased\b|"
    r"\bposition\s+is\s+open\b|"
    r"已(?:经)?(?:成交|买入|建仓)|成交了|建仓了|买入成功|买到了|"
    # 西语：已买/已成交/仓位已开；不含 orden enviada、no he comprado
    r"(?<!\bno\s)\bya\s+(?:lo\s+)?(?:compr[eé]|comprado)\b|"
    r"(?<!\bno\s)\bhe\s+comprado\b|"
    r"\b(?:orden\s+)?ejecutad[oa]\b|"
    r"\bposici[oó]n\s+(?:abierta|ya\s+abierta)\b|"
    r"\bya\s+est[áa]\s+(?:abierta|ejecutad[oa]|comprad[oa])\b|"
    # 葡语
    r"(?<!\bno\s)\bj[áa]\s+(?:comprei|executei)\b|"
    r"\bposi[cç][aã]o\s+aberta\b|"
    # 法语 / 意语
    r"\bj['’]ai\s+(?:achet[eé]|ex[eé]cut[eé])\b|"
    r"\bposition\s+ouverte\b|"
    r"\bho\s+(?:comprato|eseguito)\b|"
    r"\bposizione\s+aperta\b"
    r")",
    re.IGNORECASE,
)

# 执行准备：用户表达已入金/明确询问或准备下单等强信号（用于进入 INITIAL_CONVERSION）。
# 刻意排除“想买/要买/已开户 / quiero comprar / acabei de abrir conta”等弱信号。
_EXECUTION_READINESS_RE = re.compile(
    r"(?:"
    r"\bfund(?:ed|ing)?\s+(?:my\s+|the\s+)?account\b|"
    r"\bhow\s+to\s+(?:buy|trade|place\s+(?:an?\s+)?order)\b|"
    r"\bready\s+to\s+(?:buy|trade|invest|execute)\b|"
    r"已(?:入金|充值|到账)|入金了|"
    r"怎么(?:买|下单|交易)|如何(?:买|下单|交易)|"
    r"准备(?:买入|下单|交易|开仓)|打算(?:买入|下单)|"
    # 西语：已入金 / 怎么下单 / 准备交易
    r"\bya\s+(?:deposité|deposite|fonde[eé]|recargu[eé])\b|"
    r"\b(?:deposité|deposite|fonde[eé])\s+(?:en\s+)?(?:la\s+)?cuenta\b|"
    r"\bcuenta\s+(?:ya\s+)?(?:fondead[oa]|depositad[oa])\b|"
    r"\bc[oó]mo\s+(?:compro|comprar|operar|hacer(?:\s+una)?\s+orden)\b|"
    r"\blisto\s+para\s+(?:comprar|operar|invertir|ejecutar)\b|"
    # 葡语
    r"\bj[áa]\s+(?:depositei|recarreguei|caiu(?:\s+na\s+conta)?)\b|"
    r"\bcomo\s+(?:comprar|operar|enviar(?:\s+uma)?\s+ordem)\b|"
    r"\bpronto\s+para\s+(?:comprar|investir|operar)\b|"
    # 法语 / 意语
    r"\bj['’]ai\s+(?:d[eé]pos[eé]|aliment[eé]\s+(?:le\s+)?compte)\b|"
    r"\bcomment\s+(?:acheter|passer(?:\s+un)?\s+ordre|trader)\b|"
    r"\bpr[eê]t\s+[aà]\s+(?:acheter|investir|trader)\b|"
    r"\bho\s+depositato\b|"
    r"\bcome\s+(?:compro|comprare|operare|piazzare(?:\s+un['’])?ordine)\b|"
    r"\bpronto\s+a\s+(?:comprare|investire|operare)\b"
    r")",
    re.IGNORECASE,
)

# 重大承诺：用户表达大资金/满仓/全部投入/高级层级升级
_MAJOR_COMMITMENT_RE = re.compile(
    r"(?:"
    r"\ball\s*in\b|\bfull\s+position\b|\bmax\s+(?:position|capital)\b|"
    r"\bentire\s+(?:capital|savings|position)\b|\blarge\s+(?:capital|position)\b|"
    r"\bpremium\s+tier\b|\btier\s+upgrade\b|\bupgrade\s+(?:to|tier)\b|"
    r"全部(?:身家|资金|仓位|投入)|满仓|梭哈|重仓|大资金|"
    r"追加(?:资金|投资|仓位)|升级(?:会员|服务|层级)|高级(?:会员|层级)|"
    r"\btodo\s+(?:el|mi)\s+(?:capital|dinero|ahorro|posici[oó]n)\b|"
    r"\bposici[oó]n\s+(?:completa|m[aá]xima|completa)\b|"
    r"\bampli(?:ar|o)\s+(?:el\s+)?(?:capital|posici[oó]n|inversi[oó]n)\b|"
    r"\bsubir\s+de\s+(?:nivel|nivel|tier)\b|"
    r"\bnivel\s+premium\b|"
    r"\btodo\s+o\s+(?:capital|dinheiro|patrim[oô]nio)\b|"
    r"\bposi[cç][aã]o\s+(?:cheia|m[aá]xima)\b|"
    r"\btout\s+(?:mon|le)\s+capital\b|"
    r"\btutto\s+(?:il|mio)\s+capitale\b"
    r")",
    re.IGNORECASE,
)


def to_sales_phase(value: Any) -> SalesPhase | None:
    """字符串/枚举统一转为 SalesPhase 枚举。"""
    if isinstance(value, SalesPhase):
        return value
    if isinstance(value, str):
        try:
            return SalesPhase(value)
        except ValueError:
            return None
    return None


def as_bool(value: Any) -> bool:
    """将任意布尔型标志（bool / "true" / "1" 字符串等）统一为 bool。"""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("true", "1")


def _enum_value(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw or "").strip().lower()


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "dict"):
        return value.dict()
    return {}


def _message_text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, dict):
        return str(content.get("text") or "")
    return str(content or "")


def _message_has_image(message: dict) -> bool:
    if message.get("type") == "image_message" or message.get("attachments"):
        return True
    content = message.get("content")
    if isinstance(content, dict):
        return bool(content.get("image_url"))
    return False


_BUDGET_RE = re.compile(r"(?:预算|人数|\d+\s*(?:人|元|块)|price|budget)", re.IGNORECASE)
_USE_CASE_RE = re.compile(r"(?:团队|客服|销售|售后|工单|使用场景|续费|trial|use case)", re.IGNORECASE)
_QUOTE_RE = re.compile(r"(?:试用|报价|开通|购买|下单|多少钱|价格|quote|purchase|trial)", re.IGNORECASE)
_ORDER_PAID_RE = re.compile(r"(?:已下单|已支付|已付款|订单号|order\s+(?:paid|placed))", re.IGNORECASE)


def detect_phase_milestones(
    messages: Iterable[dict],
    current_phase: Any = None,
) -> dict[str, bool]:
    """从消息历史确定性检测阶段推进里程碑，返回 completed_actions 增量。

    仅扫描用户实际发送的消息（user_message），避免把 AI
    建议过但未实际发生的动作误判为已完成。当用户在 INITIAL_CONVERSION 阶段
    发送图片（截图）时，视为成交确认证据。
    """
    milestones: dict[str, bool] = {}
    current = to_sales_phase(current_phase)
    # 物化为 list：本函数会迭代 messages 两次（正则扫描 + 兜底检测），
    # 若传入生成器，第二次迭代将为空；同时满足 detect_completed_actions_from_history 的 list 参数类型
    messages = list(messages)
    for message in messages:
        if not isinstance(message, dict):
            continue
        if message.get("type") not in ("user_message", "image_message"):
            continue
        text = _message_text(message)
        if text:
            if _FIRST_TRADE_CONFIRMED_RE.search(text):
                milestones[FIRST_TRADE_CONFIRMED_ACTION] = True
            if _MAJOR_COMMITMENT_RE.search(text):
                milestones[MAJOR_COMMITMENT_ACTION] = True
            if _EXECUTION_READINESS_RE.search(text):
                milestones[EXECUTION_READINESS_ACTION] = True
            if _BUDGET_RE.search(text):
                milestones["budget_confirmed"] = True
            if _USE_CASE_RE.search(text):
                milestones["use_case_confirmed"] = True
            if _QUOTE_RE.search(text):
                milestones["trial_or_quote_requested"] = True
            if _ORDER_PAID_RE.search(text):
                milestones["order_paid"] = True
        if _message_has_image(message) and current == SalesPhase.INITIAL_CONVERSION:
            milestones[FIRST_TRADE_CONFIRMED_ACTION] = True
    # 实时兜底：函数内延迟导入，避免包级循环依赖
    from app.modules.service.message.history_analysis import detect_completed_actions_from_history


    milestones.update(detect_completed_actions_from_history(messages))
    return milestones


def apply_acquisition_exit_guard(
    previous_phase: Any,
    strategist_phase: SalesPhase | None,
    role_type: str,
    completed_actions: Any,
    manual_override: bool = False,
    user_profile: Any = None,
    profile: PhaseProfile | None = None,
) -> tuple[SalesPhase | None, bool]:
    """Phase 1 (ACQUISITION) 退出条件守卫。

    商品销售（commerce）不设置强制 onboarding 门槛；投顾（advisory）模式要求
    首席顾问（PRIMARY_ADVISOR）完成美股定位与投资经验问询后才允许退出。
    """
    prof = profile or get_phase_profile()
    if not prof.acquisition_exit_required:
        return strategist_phase, False
    if manual_override or str(role_type or "").strip().upper() != "PRIMARY_ADVISOR":
        return strategist_phase, False

    previous = to_sales_phase(previous_phase)
    if previous not in (None, SalesPhase.ACQUISITION):
        return strategist_phase, False
    if to_sales_phase(strategist_phase) == SalesPhase.ACQUISITION:
        return strategist_phase, False

    actions = _as_mapping(completed_actions)
    us_market_positioned = as_bool(actions.get(US_MARKET_POSITIONED_ACTION))
    # 经验问询完成：已问询（发送文本检测）或画像已记录投资经验（用户已作答）。
    # 二者缺一不可地作为退出门槛，避免从未问询美股经验就进入第二阶段。
    experience_known = as_bool(
        actions.get(INVESTMENT_EXPERIENCE_ASKED_ACTION)
    ) or has_investment_experience(user_profile)
    if us_market_positioned and experience_known:
        return strategist_phase, False

    logger.warning(
        "[AcquisitionExitGuard] Blocked premature phase advancement: "
        f"proposed={getattr(strategist_phase, 'value', strategist_phase)}, "
        f"us_market_positioned={us_market_positioned}, "
        f"investment_experience_asked={actions.get(INVESTMENT_EXPERIENCE_ASKED_ACTION)}, "
        f"profile_has_experience={has_investment_experience(user_profile)}"
    )
    return SalesPhase.ACQUISITION, True


@dataclass(frozen=True)
class TransitionContext:
    """transition_phase 的输入上下文。"""

    completed_actions: Any
    primary_intent: Any
    role_type: str
    manual_override: bool = False
    user_profile: Any = None


@dataclass
class TransitionResult:
    """transition_phase 的输出：最终阶段 + 是否允许 + 原因 + 拦截类型。"""

    phase: SalesPhase
    allowed: bool
    reason: str
    kind: str  # manual_override | same_phase | invalid_target | illegal_transition | acquisition_exit | stage_entry | ""


def _entry_conditions_met(
    target: SalesPhase,
    source: SalesPhase,
    completed_actions: Any,
    primary_intent: Any,
    profile: PhaseProfile | None = None,
) -> bool:
    """判断目标阶段的进入条件是否满足（不包含 ACQUISITION 的 onboarding 门槛）。"""
    prof = profile or get_phase_profile()
    actions = _as_mapping(completed_actions)
    intent = _enum_value(primary_intent)

    if target == SalesPhase.INITIAL_CONVERSION:
        return intent in prof.conversion_intents or as_bool(actions.get(prof.conversion_action))

    if target == SalesPhase.VALUE_EXPANSION:
        return as_bool(actions.get(prof.expansion_action)) or as_bool(actions.get(FIRST_TRADE_CONFIRMED_ACTION))

    if target == SalesPhase.HIGH_STAKES:
        return intent in prof.high_stakes_intents or as_bool(actions.get(MAJOR_COMMITMENT_ACTION))

    if target == SalesPhase.RETENTION:
        return intent in prof.retention_intents or source == SalesPhase.HIGH_STAKES

    return True


def transition_phase(
    current_phase: Any,
    target_phase: Any,
    context: TransitionContext,
    profile: PhaseProfile | None = None,
) -> TransitionResult:
    """单一状态变更入口：校验路径合法性 + 进入条件，返回最终阶段。

    这是所有阶段变更的唯一真相源入口：
    - manual_override 直接放行（受控例外，如人工阶段跳转）；
    - 首次（current 为空）归一化为 ACQUISITION 起步；
    - 未列入 VALID_TRANSITIONS 的转移（后退/跨级跳转）一律拦截；
    - ACQUISITION 源额外校验退出条件（onboarding），其余目标校验进入条件。
    """
    source = to_sales_phase(current_phase)
    if source is None:
        source = SalesPhase.ACQUISITION
    target = to_sales_phase(target_phase)

    if context.manual_override:
        # 手动跳转放行；目标不可解析时退回当前阶段，保证 phase 恒为有效枚举
        return TransitionResult(
            target if target is not None else source,
            True,
            "manual override",
            "manual_override",
        )
    if target is None:
        return TransitionResult(source, False, "invalid target phase", "invalid_target")
    if target == source:
        return TransitionResult(source, True, "already in phase", "same_phase")

    if (source, target) not in VALID_TRANSITIONS:
        return TransitionResult(
            source,
            False,
            f"illegal transition {source.value} -> {target.value}",
            "illegal_transition",
        )

    if source == SalesPhase.ACQUISITION:
        # 守卫被拦截时返回的恒为 ACQUISITION（== source），直接用 source 表达，
        # 未拦截时透传 target 由后续 entry check 与最终 return 处理
        _, blocked = apply_acquisition_exit_guard(
            source,
            target,
            context.role_type,
            context.completed_actions,
            context.manual_override,
            context.user_profile,
            profile,
        )
        if blocked:
            return TransitionResult(
                source,
                False,
                f"acquisition exit unmet for {target.value}",
                "acquisition_exit",
            )

    if not _entry_conditions_met(
        target, source, context.completed_actions, context.primary_intent, profile
    ):
        return TransitionResult(
            source,
            False,
            f"entry condition unmet for {target.value}",
            "stage_entry",
        )

    return TransitionResult(target, True, "", "")


def next_consecutive_phase_count(
    previous_phase: Any,
    strategist_phase: SalesPhase | None,
    consecutive_phase_count: int,
    counted_phase: Any,
) -> int:
    """计算本轮结束后的“当前阶段连续停留轮数”。

    计数必须绑定在当前阶段上，仅当以下条件同时满足时才累加：
    - 上一阶段可识别且与计数所属阶段一致（防止手动阶段跳转只改 current_phase
      而未清零计数导致的跨阶段累计）；
    - 本轮最终阶段与上一阶段一致（阶段未发生变化）。
    否则视为新阶段的第 1 轮，返回 1。
    """
    previous_phase_norm = to_sales_phase(previous_phase)
    counted_phase_norm = to_sales_phase(counted_phase)

    if (
        previous_phase_norm is not None
        and counted_phase_norm == previous_phase_norm
        and strategist_phase == previous_phase_norm
    ):
        return consecutive_phase_count + 1
    return 1


def apply_anti_loop(
    phase: SalesPhase,
    previous_phase: Any,
    acquisition_exit_guarded: bool,
    consecutive_count: int,
    *,
    entry_check: Callable[[SalesPhase], bool] | None = None,
) -> tuple[SalesPhase, int]:
    """防止阶段停滞：连续多轮停留在同一阶段时，强制推进到下一合法阶段。

    仅在未触发 ACQUISITION 退出闸门拦截（即核心里程碑已完成）时生效，
    避免业务里程碑尚未完成时被强行推进到后续阶段。

    阶段发生变化（含无法识别上一阶段）时，一律视为新阶段的第 1 轮，
    避免上一阶段的轮次跨阶段累计。若提供 entry_check，则只有在目标阶段
    进入条件满足时才强制推进，避免推进后被阶段进入守卫拦回。
    """
    if acquisition_exit_guarded or phase == SalesPhase.RETENTION:
        return phase, consecutive_count

    prev = to_sales_phase(previous_phase)
    if prev is None or phase != prev:
        return phase, 1
    if consecutive_count < _ANTI_LOOP_MAX_CONSECUTIVE:
        return phase, consecutive_count

    try:
        idx = PHASE_ORDER.index(phase)
        next_phase = PHASE_ORDER[idx + 1]
    except (ValueError, IndexError):
        return phase, consecutive_count

    if entry_check is not None and not entry_check(next_phase):
        return phase, consecutive_count

    logger.warning(
        f"[AntiLoop] 阶段连续停留 {consecutive_count} 轮: {phase.value}，"
        f"强制推进到 {next_phase.value}"
    )
    return next_phase, 1


@dataclass
class PhaseTransitionResult:
    """阶段守卫编排结果。"""

    phase: SalesPhase
    phase_guarded: bool
    acquisition_exit_guarded: bool
    stage_entry_guarded: bool
    anti_loop_advanced: bool
    consecutive_phase_count: int


def apply_phase_transition_guards(
    *,
    previous_phase: Any,
    strategist_phase: SalesPhase | None,
    role_type: str,
    effective_actions: Any,
    primary_intent: Any,
    manual_override: bool = False,
    consecutive_phase_count: Any = None,
    counted_phase: Any = None,
    user_profile: Any = None,
) -> PhaseTransitionResult:
    """顺序应用阶段守卫，返回最终阶段与各守卫标志。

    通过 transition_phase 单一入口完成基础转移校验（后退/跳级拦截 + ACQUISITION
    退出 + 进入条件），再叠加停滞计数与强制推进。
    """
    ctx = TransitionContext(
        completed_actions=effective_actions,
        primary_intent=primary_intent,
        role_type=role_type,
        manual_override=manual_override,
        user_profile=user_profile,
    )

    # 基础转移校验（合并原后退拦截 / ACQUISITION 退出 / Phase 2-6 进入三步）
    result = transition_phase(previous_phase, strategist_phase, ctx)
    phase = result.phase
    phase_guarded = not result.allowed
    acquisition_exit_guarded = result.kind == "acquisition_exit"
    stage_entry_guarded = result.kind == "stage_entry"

    raw_count = 0
    if consecutive_phase_count is not None:
        try:
            raw_count = int(consecutive_phase_count)
        except (TypeError, ValueError):
            raw_count = 0
    count = next_consecutive_phase_count(
        previous_phase=previous_phase,
        strategist_phase=phase,
        consecutive_phase_count=raw_count,
        counted_phase=counted_phase,
    )

    def _stage_entry_ok(next_phase: SalesPhase) -> bool:
        return transition_phase(previous_phase, next_phase, ctx).allowed

    phase_before_anti_loop = phase
    phase, count = apply_anti_loop(
        phase=phase,
        previous_phase=previous_phase,
        acquisition_exit_guarded=acquisition_exit_guarded,
        consecutive_count=count,
        entry_check=_stage_entry_ok,
    )
    anti_loop_advanced = phase != phase_before_anti_loop
    # 进入条件校验已由第一步 transition_phase 完成；anti-loop 推进时由
    # entry_check 复用同一 transition_phase 校验目标阶段，无需重复校验。
    anti_loop_advanced = anti_loop_advanced and not stage_entry_guarded

    return PhaseTransitionResult(
        phase=phase,
        phase_guarded=phase_guarded,
        acquisition_exit_guarded=acquisition_exit_guarded,
        stage_entry_guarded=stage_entry_guarded,
        anti_loop_advanced=anti_loop_advanced,
        consecutive_phase_count=count,
    )
