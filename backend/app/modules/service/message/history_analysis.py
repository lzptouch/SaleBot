"""消息历史 / 状态文本分析（components 共享能力 · 03 篇 §9 分层整理 第 63 批）。

这四个函数是**纯文本/状态分析**：只依赖正则与字典操作，
此前放在 ``graph/helpers.py``，导致 ``components/agent``（actor 等）
与 ``services``（funnel_analysis 等）必须**反向引用 graph 层**。
按分层规范下沉到 ``components/message``；``graph/helpers`` 再导出保持兼容。
"""

from __future__ import annotations

import re
from typing import Any

__all__ = [
    "detect_completed_actions",
    "detect_completed_actions_from_history",
    "extract_account_id_from_state",
]

_RE_HANDOVER = re.compile(
    # 助理联系方式链接：带协议或裸 wa.me、非聊天群的 whatsapp 链接、长串电话号码
    r"(?:https?://(?:www\.)?wa\.me/\S+|(?<![\w/])wa\.me/\S+|(?<!chat\.)whatsapp\.com/\S+|\+\d{8,})",
    re.IGNORECASE,
)
_RE_SELF_INTRODUCTION = re.compile(
    r"(?:"
    r"\bmy\s+name\s+is\b|"
    r"\bi(?:'|’)m\s+(?:your\s+)?(?:financial|investment|stock|market|trading|wealth)\s+"
    r"(?:advisor|adviser|consultant|analyst)\b|"
    r"\bi(?:'|’)m\s+(?!(?:sorry|glad|happy|afraid|unable|not|checking|looking)\b)"
    r"[^,.;!?\n]{1,45}[,，]\s+(?:i\s+(?:focus|speciali[sz]e|work|help|share|provide)\b|"
    r"(?:your|an?)\s+(?:financial|investment|stock|market|trading|wealth)\b)|"
    r"\bi\s+am\s+(?:your\s+)?(?:financial|investment|stock|market|trading|wealth)\s+"
    r"(?:advisor|adviser|consultant|analyst)\b|"
    r"\bthis\s+is\s+[^,.;!?\n]{1,45}[,，]?\s+(?:i\s+(?:focus|speciali[sz]e|work|help)\b|"
    r"(?:your|an?)\s+(?:financial|investment|stock|market|trading|wealth)\b)|"
    r"\bme\s+llamo\b|\bmi\s+nombre\s+es\b|"
    r"\bsoy\s+(?:tu|su)\s+(?:asesor|asesora|analista|consultor|consultora)\b|"
    r"\bsoy\s+[^,.;!?\n]{1,45}[,，]\s+(?:me\s+especializo|trabajo|ayudo|soy\s+tu)\b|"
    r"\bmeu\s+nome\s+[ée]\b|\bje\s+m['’]appelle\b|\bich\s+hei(?:ß|ss)e\b|"
    r"\bmi\s+chiamo\b|"
    r"我是.{0,18}(?:顾问|助理|老师|分析师)"
    r")",
    re.IGNORECASE,
)
_RE_US_MARKET_POSITIONING = re.compile(
    r"(?:"
    r"\bU\.?S\.?\s+(?:equities|stocks?|market)\b|"
    r"\bUnited\s+States\s+(?:equities|stocks?|market)\b|"
    r"\bacciones?\s+(?:estadounidenses?|de\s+EE\.?\s*UU\.?)\b|"
    r"\ba[cç][oõ]es\s+(?:americanas?|dos\s+EUA)\b|"
    r"\bactions?\s+am[ée]ricaines?\b|\bazioni\s+statunitensi\b|"
    r"\bUS-Aktien\b|美股|美国股票|美國股票|米国株"
    r")",
    re.IGNORECASE,
)

# 已向用户问询其美股/投资经验的发送文本检测。
# 只匹配明确的“问询对方经验”句式（含问询代词/问句词/经验词 + 投资语境），
# 避免把 AI 陈述自身经验或介绍团队时误判为已完成问询。
_RE_EXPERIENCE_QUESTION = re.compile(
    r"(?:"
    # 1) do/did/have/had you (ever) trade/invest...（宾语可省略，覆盖 "Do you trade?"）
    r"\b(?:do|did|have|had)\s+you\s+(?:ever\s+)?(?:trade|traded|invest|invested|buy|bought)"
    r"(?:(?:\s+in)?\s+(?:us|american|u\.?s\.?)?\s*(?:stocks?|equities|equity|shares|market)?)?\b|"
    # 2) what/how 's/is/about your {investing/trading/...} experience（投资词必选 + 兼容弯引号）
    r"\b(?:what|how)(?:'s|’s|\s+is|\s+about)\s+(?:your|ur)\s+"
    r"(?:trading|investing|investment|market)\s+experience\b|"
    # 3) your experience ... trade/invest（倒装兜底，投资动作词收尾）
    r"\b(?:your|ur)\s+(?:trading|investing|investment|market)?\s*experience\b"
    r".{0,30}?\b(?:trade|trading|invest|investing|stocks?|equities|us|american)\b|"
    # 4) how long have you/'ve been trading/investing（兼容弯引号）
    r"\bhow\s+long\s+(?:have\s+you|'ve\s+you|’ve\s+you)\s+been\s+(?:trading|investing)\b|"
    # 5) do you have / have you had (any) trading experience
    r"\b(?:do\s+you|have\s+you)\s+(?:have|had)\s+(?:any|some)?\s*"
    r"(?:trading|investing|investment)\s+experience\b|"
    # 6) do you have (any) experience ... trade/invest
    r"\b(?:do|have|had)\s+you\s+(?:ever\s+)?(?:have|had)\s+(?:any|some)?\s*"
    r"experience\b.{0,40}?\b(?:trade|trading|invest|investing|stocks?|equities|us|american)\b|"
    # 7) 西语：经验问询 / 是否交易过
    r"\btienes?\s+(?:alguna\s+)?experiencia\b.{0,40}?"
    r"\b(?:invertir|inversi[oó]n|acciones|mercado|trading|bolsa)\b|"
    r"\bhas\s+(?:invertido|operado|tradado|comprado)\b.{0,30}?"
    r"\b(?:antes|acciones|bolsa|mercado|us|ee\.?\s*uu)\b|"
    r"\bcu[aá]nto\s+tiempo\s+llevas?\s+(?:invirtiendo|operando|trad(?:eando|ing))\b|"
    r"\bhas\s+invertido\s+(?:antes|en\s+acciones|en\s+bolsa)\b|"
    # 8) 葡语
    r"\btem\s+(?:alguma\s+)?experi[êe]ncia\b.{0,30}?"
    r"\b(?:investir|invers[ãa]o|a[cç][oõ]es|mercado)\b|"
    r"\bj[áa]\s+investiu\b.{0,20}?\b(?:a[cç][oõ]es|bolsa|mercado)\b|"
    r"\bh[áa]\s+quanto\s+tempo\s+(?:investe|opera|faz\s+trade)\b|"
    # 9) 意大利语
    r"\bh[ai]i\s+(?:esperienza|mai\s+(?:investito|tradato))\b|"
    r"\bhai\s+mai\s+(?:investito|operato)\b|"
    # 10) 中文：你/您 有/买过/炒过/交易过 投资词 + 经验
    r"(?:你|您)(?:之前|以前|此前)?(?:有(?:过)?|买过|炒过|交易过)?"
    r"(?:美股|美国股票|股票|交易|投资|炒股|证券).{0,12}(?:经验|经历)|"
    # 11) 中文：你/您 ... 经验 ... 投资词（吗/么/怎么样）
    r"(?:你|您).{0,12}(?:经验|经历).{0,10}(?:美股|美国股票|股票|交易|投资|炒股|证券)(?:吗|么|怎么样|如何|有没有)?|"
    # 12) 中文：你/您 是否买过/炒过/交易过 美股（无"经验"字样）
    r"(?:你|您)(?:是否|有没有|有没)(?:买过|炒过|交易过|投资过|接触过|做过)"
    r"(?:美股|美国股票|股票|投资|炒股|证券|股)"
    r")",
    re.IGNORECASE,
)




def detect_completed_actions(text: str, source_text: str = "") -> dict[str, bool]:
    """从实际发送文本中确定性检测关键动作，返回需提交的 completed_actions 增量。

    仅在实际发送路径调用，确保只有已发送文本才触发状态提交。

    source_text 用于补充原 AI 输出语义（坐席改写后仍可按原文判定动作）。
    """
    if not text and not source_text:
        return {}
    evidence = "\n".join(value for value in (text, source_text) if value)
    actions: dict[str, bool] = {}
    if _RE_HANDOVER.search(text or ""):
        actions["handover_completed"] = True
    if _RE_SELF_INTRODUCTION.search(evidence):
        actions["self_introduced"] = True
    if _RE_US_MARKET_POSITIONING.search(evidence):
        actions["us_market_positioned"] = True
    if _RE_EXPERIENCE_QUESTION.search(evidence):
        actions["investment_experience_asked"] = True
    return actions




def detect_completed_actions_from_history(
    messages: list[dict[str, Any]],
) -> dict[str, bool]:
    """从完整的实际发送历史恢复阶段动作。

    只扫描 ai_sent/human_sent 上的投递动作，不使用未审核的 ai_candidate。
    """
    completed: dict[str, bool] = {}
    for message in messages:
        if not isinstance(message, dict):
            continue
        if message.get("type") not in ("ai_sent", "human_sent"):
            continue
        raw_content = message.get("content")
        text = str(raw_content.get("text") or "") if isinstance(raw_content, dict) else str(raw_content or "")
        for key, value in detect_completed_actions(text).items():
            if value:
                completed[key] = True
    return completed




def extract_account_id_from_state(state: dict) -> tuple[str | None, str]:
    """从 state 中提取 account_id

    统一的 account_id 提取逻辑，替代 intent_analysis / strategy_analysis /
    answer_generation 中的重复代码。

    优先级：
    1. user_info.account_id（最直接的来源）
    2. messages 中最近一条包含 account_id 的消息（从后往前扫描）

    Args:
        state: 工作流状态字典

    Returns:
        (account_id, source) 元组，source 表示来源（"user_info"、"messages[N]" 或 "not_found"）
    """
    # 1. 优先从 user_info 获取
    user_info = state.get("user_info", {})
    if user_info.get("account_id"):
        return user_info["account_id"], "user_info"

    # 2. 从 messages 中反向查找（最近的消息优先）
    messages = state.get("messages", [])
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if isinstance(msg, dict) and msg.get("account_id"):
            return msg["account_id"], f"messages[{idx}]"

    return None, "not_found"


