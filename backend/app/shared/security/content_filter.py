"""敏感词过滤与内容分级（docs/04 P0-3）。

面向金融销售场景：AI 的回复里出现"保本""稳赚""零风险"这类表述，
无论真实与否都是**合规事故**（客户据此购买并亏损 → 投诉与监管风险）。

设计要点
--------

* **分级而非二元拦截**：
  ``block``（必须拦截，如"保本保收益"）、``review``（放行但需人工复核，
  如"年化收益"）、``warn``（仅提示，如"满仓"）。
  把所有词都当 block 会让 AI 什么都不敢说，把所有词都当 review 则形同虚设。
* **词库外置 + 热更新**：``security/sensitive_words.json``，
  改词库不需要发版（60s 内生效），运营可自行维护。
* **变体归一**：全角/半角、简繁之外的常见变体（"保 本"、"保-本"）归一后再匹配；
  数字/字母之间的分隔符（"p0rt"）同样处理。
* **Aho-Corasick**：词库较大时用自动机做**一次扫描**多模式匹配，
  复杂度 O(文本长度 + 命中数)，而不是逐词 O(N×M)。
"""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from app.shared.config import BACKEND_DIR
from app.shared.logger import get_logger

logger = get_logger(__name__)

#: 分级
LEVEL_BLOCK = "block"
LEVEL_REVIEW = "review"
LEVEL_WARN = "warn"

LEVELS = (LEVEL_BLOCK, LEVEL_REVIEW, LEVEL_WARN)

#: 分级严重度（数字越大越严重）
LEVEL_SEVERITY = {LEVEL_BLOCK: 3, LEVEL_REVIEW: 2, LEVEL_WARN: 1}

_DEFAULT_WORDS_PATH = BACKEND_DIR / "security" / "sensitive_words.json"

#: 归一化时移除的字符（零宽、空格、连字符等 —— 防止 "保 本" 绕过）
_STRIP_CHARS = re.compile(r"[\s\-_·•.\u200b-\u200f\ufeff]+")

_lock = threading.Lock()
_cache: Optional["_WordIndex"] = None
_cache_loaded_at: float = 0.0


def _normalize(text: str) -> str:
    """归一化：NFKC（全角→半角）+ 去除分隔符 + 小写。"""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _STRIP_CHARS.sub("", normalized)
    return normalized.lower()


@dataclass
class _WordIndex:
    """词库索引（归一化后的词 → 原始词 + 分级）。"""

    version: str = ""
    words: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    automaton: Optional[object] = None
    plain_words: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    #: 正则模式（用于表达"间隔变体"，如"预期年化收益"）→ (模式, 分级)
    patterns: List[Tuple[re.Pattern, str, str]] = field(default_factory=list)

    def match(self, normalized: str) -> List[Tuple[str, str, str]]:
        """返回命中的 (原始词, 分级, 归一化词)。"""
        hits: List[Tuple[str, str, str]] = []
        seen: set[str] = set()

        if self.automaton is not None:
            # automaton 的 value 就是 (原始词, 分级)
            for _end_index, (word, level) in self.automaton.iter(normalized):
                if word in seen:
                    continue
                seen.add(word)
                hits.append((word, level, _normalize(word)))
            return hits

        for norm_word, (word, level) in self.plain_words.items():
            if norm_word in normalized and word not in seen:
                seen.add(word)
                hits.append((word, level, norm_word))
        return hits

    def match_patterns(self, normalized: str) -> List[Tuple[str, str, str]]:
        """正则模式命中（连续词库覆盖不到的"间隔变体"）。"""
        hits: List[Tuple[str, str, str]] = []
        for pattern, level, label in self.patterns:
            try:
                if pattern.search(normalized):
                    hits.append((label, level, pattern.pattern))
            except re.error:  # noqa: PERF203 - 词库写错不应影响服务
                continue
        return hits


def _load_index() -> _WordIndex:
    """加载词库（带缓存与热更新）。"""
    global _cache, _cache_loaded_at

    ttl = 60.0
    with _lock:
        now = time.monotonic()
        if _cache is not None and (now - _cache_loaded_at) < ttl:
            return _cache

        index = _WordIndex()
        path = _DEFAULT_WORDS_PATH
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - 词库缺失不应导致服务不可用
            logger.error("敏感词库加载失败（%s），本轮不做敏感词过滤: %s", path, exc)
            _cache = index
            _cache_loaded_at = now
            return index

        index.version = str(payload.get("version") or "")
        for level in LEVELS:
            for word in payload.get(level) or []:
                word = str(word).strip()
                if not word:
                    continue
                norm = _normalize(word)
                if not norm:
                    continue
                index.words[norm] = (word, level)
                index.plain_words[norm] = (word, level)

        for level in LEVELS:
            for raw_pattern in (payload.get("patterns") or {}).get(level) or []:
                raw_pattern = str(raw_pattern).strip()
                if not raw_pattern:
                    continue
                try:
                    compiled = re.compile(raw_pattern, re.IGNORECASE)
                except re.error as exc:
                    logger.error("敏感词正则模式编译失败，已忽略: %r (%s)", raw_pattern, exc)
                    continue
                index.patterns.append((compiled, level, raw_pattern))

        try:
            import ahocorasick

            automaton = ahocorasick.Automaton()
            for norm, (word, level) in index.words.items():
                automaton.add_word(norm, (word, level))
            automaton.make_automaton()
            index.automaton = automaton
        except Exception as exc:  # noqa: BLE001 - 没有 AC 就退回朴素匹配
            logger.warning("Aho-Corasick 不可用，退回朴素匹配: %s", exc)
            index.automaton = None

        _cache = index
        _cache_loaded_at = now
        logger.info(
            "敏感词库已加载: version=%s, 词条=%d, AC=%s",
            index.version,
            len(index.words),
            index.automaton is not None,
        )
        return index


@dataclass
class ContentMatch:
    """一次命中。"""

    word: str
    level: str
    start: int = -1
    end: int = -1

    def to_dict(self) -> Dict[str, object]:
        return {"word": self.word, "level": self.level}


@dataclass
class FilterReport:
    """过滤结果。"""

    matches: List[ContentMatch] = field(default_factory=list)
    blocked: bool = False
    needs_review: bool = False
    warnings: List[ContentMatch] = field(default_factory=list)

    @property
    def highest_level(self) -> Optional[str]:
        if self.blocked:
            return LEVEL_BLOCK
        if self.needs_review:
            return LEVEL_REVIEW
        if self.warnings:
            return LEVEL_WARN
        return None

    def words(self) -> List[str]:
        return [m.word for m in self.matches]

    def to_metadata(self) -> Dict[str, object]:
        return {
            "compliance_blocked": self.blocked,
            "compliance_needs_review": self.needs_review,
            "compliance_level": self.highest_level,
            "compliance_matches": [m.to_dict() for m in self.matches],
        }


def scan_content(text: str) -> FilterReport:
    """扫描文本，返回敏感词命中报告。"""
    report = FilterReport()
    if not text or not text.strip():
        return report

    normalized = _normalize(text)
    if not normalized:
        return report

    index = _load_index()
    hits = list(index.match(normalized))
    hits.extend(index.match_patterns(normalized))

    for word, level, _norm in hits:
        match = ContentMatch(word=word, level=level)
        report.matches.append(match)
        if level == LEVEL_BLOCK:
            report.blocked = True
        elif level == LEVEL_REVIEW:
            report.needs_review = True
        else:
            report.warnings.append(match)

    return report


