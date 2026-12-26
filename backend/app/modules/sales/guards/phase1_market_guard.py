"""Phase 1 美股业务定位守卫。"""

from __future__ import annotations

import re
from typing import Any, Mapping

US_MARKET_SCOPE_REQUIRED = "[US_MARKET_SCOPE_REQUIRED]"
US_MARKET_POSITIONED_ACTION = "us_market_positioned"
# 已向用户问询其美股/投资经验的确定性标志（发送文本检测提交）
INVESTMENT_EXPERIENCE_ASKED_ACTION = "investment_experience_asked"

_EMPTY_EXPERIENCE_VALUES = {"", "unknown", "***", "none", "null", "n/a", "n\\a", "无", "未知"}

_US_MARKET_REFERENCE_RE = re.compile(
    r"(?:\bUS\b|\bU\.S\.?|\bUnited States\b)",
    re.IGNORECASE,
)
_CURRENT_NEED_FIRST_INTENTS = {
    "account_info",
    "complaint",
    "consult",
    "distrust",
    "goodbye",
    "objection_money",
    "purchase",
    "ready_to_activate",
    "show_interest",
}
_SIMPLE_GREETING_RE = re.compile(
    r"^(?:hi|hello|hey|hola|buen(?:os|as)?(?:\s+d[ií]a(?:s)?|\s+tardes|\s+noches)?|"
    r"bonjour|ciao|ol[aá]|你好|您好|哈[喽啰]|嗨)[\s!,.?¿¡~]*$",
    re.IGNORECASE,
)
_DIRECT_QUESTION_RE = re.compile(
    r"(?:\?|\uFF1F|"
    r"^\s*(?:how|what|when|where|which|who|why|can|could|do|does|did|is|are|"
    r"cu[aá]ndo|c[oó]mo|qu[eé]|cu[aá]l|d[oó]nde|puedo|puedes|puede|"
    r"quanto|quando|come|dove|quale|posso|puoi|"
    r"怎么|如何|多少|几时|是否|能不能|可以吗)"
    r"\b)",
    re.IGNORECASE,
)

# 明确延期/受阻信号：用户在表达"现在无法参与/资金占用/之后再说"。
# 此时不该强制推进销售里程碑（美股定位/资质问卷），应把回合交回 Strategist
# 自然处理（关怀收尾或 objection_handling）。覆盖 es/it/pt/en 多语言消息。
# 含"还没计划/不打算/不想投资"等明确拒绝投资意愿的表述。
_DEFERRAL_BLOCKER_RE = re.compile(
    r"(?:"
    r"\bcan(?:'|no)?t?\s+(?:focus|participate|invest|trade|join)\b|"
    r"\b(?:no\s+puedo|non\s+posso|n[ãa]o\s+posso)\b|"
    r"\b(?:too\s+)?busy\b|\bocupad[oa]\b|\boccupat[oa]\b|"
    r"\b(?:no\s+tengo|sin)\s+tiempo\b|\bno\s+time\b|"
    r"\bnot\s+(?:now|yet)\b|\bahora\s+no\b|"
    r"\blater\b|\bm[áa]s\s+tarde\b|\bpi[ùú]\s+tardi\b|\bmais\s+tarde\b|"
    r"\bespera(?:r|ndo)?\b|\baspett(?:a|ando)\b|"
    r"\bnext\s+(?:round|week|month|time)\b|"
    r"\bpr[óo]xim[oa]\s+(?:ronda|vez|volta|giro|rodada|settimana)\b|"
    r"\b(?:until|hasta|fino\s+a|até)\b|"
    r"\b(?:funds?|money|capital|dinero|fondos?|fondi|soldi|capitale)\s+"
    r"(?:tied|locked|blocked|bloqueados?|ocupados?|atados?|bloccat[io]|in\s+use)\b|"
    r"\b(?:leveraged?|apalancamiento|apalancad[oa])\b|"
    # 否定投资意愿（en）：not/never/don't/haven't + plan/think/intend/want/ready + invest/trade/join
    r"\b(?:not|never|don'?t|do\s+not|doesn'?t|does\s+not|haven'?t|have\s+not|hasn'?t)\s+"
    r"(?:plan\w*|intend\w*|think\w*\s+(?:about|of|to)|consider\w*|want\w*|feel\w*\s+like|ready|prepared)\s+"
    r"(?:to\s+)?(?:invest|trade|join|participat)\w*\b|"
    # 否定投资意愿（es）：todavía no / aún no / ya no + he/estoy + planeado/pensado/listo + invertir
    r"\b(?:todav[íi]a|a[úu]n|ya)\s+no\s+"
    r"(?:he|hemos|estoy|tengo|est[áa])?\s*"
    r"(?:planead\w*|pensad\w*|decidid\w*|preparad\w*|querid\w*|considerad\w*|pensando\s+en|intenci[óo]n\s+de)\s+"
    r"(?:invertir|tradear|participar|unirme|entrar)\w*\b|"
    r"\bno\s+(?:planeo|pienso|decido|quiero|tengo\s+pensado|tengo\s+intenci[óo]n\s+de|tengo\s+planeado|estoy\s+list[oa]\s+para)\s+"
    r"(?:invertir|tradear|participar|unirme|entrar)\w*\b|"
    # 否定投资意愿（it）：non ho ancora / non intendo / non voglio + pianificato/investire
    r"\b(?:non\s+ho\s+ancora|non\s+intendo|non\s+penso\s+di|non\s+sono\s+ancora|non\s+voglio|non\s+ho\s+intenzione\s+di)\s+"
    r"(?:pianificat\w*|investire|partecipare|unirmi|entrare)\w*\b|"
    # 否定投资意愿（pt）：ainda não / não pretendo / não quero + planejei/investir
    r"\b(?:ainda\s+n[aã]o|n[aã]o\s+pretendo|n[aã]o\s+penso\s+em|n[aã]o\s+estou\s+pront|n[aã]o\s+quero|n[aã]o\s+tenho\s+inten[cç][aã]o\s+de)\s+"
    r"(?:planej\w*|investir|participar|entrar)\w*\b"
    r")",
    re.IGNORECASE,
)


def _is_deferral_or_blocker(latest_user_message: str) -> bool:
    """用户本条消息是否在明确延期或受阻（资金占用/没时间/之后再说）。

    goodbye/objection_money/complaint 等意图已由调用方 _CURRENT_NEED_FIRST_INTENTS
    放行，这里只兜底文本信号（chit_chat/unknown/show_interest 等非当前需求意图）。
    """
    text = str(latest_user_message or "").strip()
    return bool(text) and bool(_DEFERRAL_BLOCKER_RE.search(text))


# 关系轮信号：致谢/晚安/积极情绪。此时不应强制任何销售里程碑（经验摸底/美股定位），
# 交回 Strategist 自然处理（温暖收尾或至多一个关系性单点，如"参与过几次"）。
_RELATIONAL_TURN_RE = re.compile(
    r"(?:"
    r"\b(?:gracias|thanks|thank\s+you|thank\s+u|merci|grazie|danke|obrigad[oa])\b|"
    r"\b(?:buenas\s+noches|good\s*nights?|bonne\s+nuit|buona\s+notte|boa\s+noite)\b|"
    r"\b(?:very\s+happy|so\s+happy|glad|delighted|satisfied)\b|"
    r"谢谢|多谢|感谢|晚安|很开心|很高兴|挺满意|很满意"
    r")",
    re.IGNORECASE,
)


def _is_relational_turn(latest_user_message: str) -> bool:
    """用户本条消息是否为纯关系轮（致谢/晚安/积极情绪），应放行给 Strategist。"""
    text = str(latest_user_message or "").strip()
    return bool(text) and bool(_RELATIONAL_TURN_RE.search(text))


def _is_direct_question(latest_user_message: str) -> bool:
    """用户本条消息是否仍是一个需要优先回答的明确问题。"""
    text = str(latest_user_message or "").strip()
    return bool(text) and bool(_DIRECT_QUESTION_RE.search(text))


def _enum_value(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw or "").strip().lower()


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("true", "1")


def _as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "dict"):
        return value.dict()
    return {}


def has_us_market_reference(text: str) -> bool:
    """判断候选回复是否包含可审计的美股市场标识。"""
    return bool(_US_MARKET_REFERENCE_RE.search(text or ""))


def has_investment_experience(user_profile: Any) -> bool:
    """判断用户画像中是否已明确记录其投资/美股经验。

    与 has_qualification_context 不同：后者只要任一画像字段非空即返回 True，
    而 Phase 1 的“问询美股经验”里程碑必须以 investment_experience 已获知为准，
    避免 occupation 等其它字段已填时跳过经验问询。
    """
    profile = _as_mapping(user_profile)
    value = profile.get("investment_experience")
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return (
        value is not None
        and str(value).strip().lower() not in _EMPTY_EXPERIENCE_VALUES
    )


