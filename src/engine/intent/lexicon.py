"""Intent 语言资源加载器：稳定 ID → 触发模式。

语言资源（locales/<lang>/intents.json）描述"怎么识别"，逻辑只认稳定 ID
（purchase_intent / purchase_confirm / purchase_decline / purchase_offer /
free_purchase / deferred_payment / currency_labels，以及 purchase_target_*、
purchase_quantity_*、purchase_generic_target、purchase_balance），永不使用文本本身作为判断依据。

同一份目录也承载"机制触发词"：combat_intent（局势是否涉及战斗）、combat_attack
（能否进入伤害结算）、attack_word（明确攻击动作）、combat_word / negated_combat
（声明不战斗 vs. 句中转而发动）、puzzle_action（谜题交互）、decision_marker（需要
取舍的判断）。这些以前是散在 src/engine/constants.py 与 src/engine/checks.py 里的
中文字面量与临时英文正则，于是非中文局的机制被语言悄悄关掉。

加载采用 union 语义：游戏语言资源 + en + zh-CN 基准全部生效——多语言
混写（中文局里说 buy / 日文局里夹汉字）与单一大正则时代行为一致，同时
新语言只需新增资源文件。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
from typing import Any, Iterable

import json

from src.engine.language import SUPPORTED_LANGUAGES, normalize_language

_RESOURCE_DIR = Path(__file__).parent / "locales"
_BASE_LANGUAGES = ("en", "zh-CN")


@lru_cache(maxsize=None)
def _load_resource(language: str) -> dict[str, tuple[str, ...]]:
    path = _RESOURCE_DIR / language / "intents.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        return {}
    return {
        str(intent_id): tuple(
            str(pattern) for pattern in (patterns or []) if str(pattern)
        )
        for intent_id, patterns in data.items()
        if isinstance(patterns, list)
    }


def intent_languages(language: str) -> tuple[str, ...]:
    """给定游戏语言的资源解析序：语言本身 + en + zh-CN 基准（去重）。"""

    normalized = normalize_language(language or "")
    ordered: list[str] = []
    for candidate in (normalized, *_BASE_LANGUAGES):
        if candidate and candidate not in ordered:
            ordered.append(candidate)
    return tuple(ordered)


def intent_patterns(
    language: str,
    intent_id: str,
    extra_patterns: Iterable[str] | None = None,
) -> tuple[str, ...]:
    """Union 语义下某稳定 ID 的全部触发模式（规则投影经 extra_patterns 追加）。"""

    patterns: list[str] = []
    for resource_language in intent_languages(language):
        for pattern in _load_resource(resource_language).get(intent_id, ()):
            if pattern not in patterns:
                patterns.append(pattern)
    for pattern in extra_patterns or ():
        value = str(pattern)
        if value and value not in patterns:
            patterns.append(value)
    return tuple(patterns)


def _union_regex(patterns: Iterable[str]) -> re.Pattern[str] | None:
    """One IGNORECASE alternation, or None when nothing is registered.

    ``re.compile("|'.join([]))`` is the empty pattern, which matches every
    string. Callers treat a missing resource as "this language has no trigger",
    so the empty case has to stay distinguishable from a real match.
    """

    alternation = "|".join(patterns)
    if not alternation:
        return None
    return re.compile(alternation, re.IGNORECASE)


def intent_trigger_languages(language: object) -> tuple[str, ...]:
    """Resolution order for a mechanics trigger (attack, puzzle, decision).

    Same union as the economy parser, with one deliberate difference: an
    omitted language widens to *every* shipped locale instead of defaulting to
    zh-CN. These triggers gate settlement and quality checks, so a caller that
    has no instance in hand must not silently lose recognition for a ja/de/ru
    game. Precision stays in the patterns; recall fails open.
    """

    normalized = normalize_language(language or "") if str(language or "").strip() else ""
    if not normalized:
        return tuple(sorted(SUPPORTED_LANGUAGES))
    return intent_languages(normalized)


@lru_cache(maxsize=None)
def _cached_trigger_regex(
    languages: tuple[str, ...], intent_id: str
) -> re.Pattern[str] | None:
    patterns: list[str] = []
    for resource_language in languages:
        for pattern in _load_resource(resource_language).get(intent_id, ()):
            if pattern not in patterns:
                patterns.append(pattern)
    return _union_regex(patterns)


def intent_trigger_regex(language: object, intent_id: str) -> re.Pattern[str] | None:
    """Compiled union for one mechanics trigger, or None when unregistered."""

    return _cached_trigger_regex(intent_trigger_languages(language), intent_id)


def intent_matches(language: object, intent_id: str, text: object) -> bool:
    """True when ``text`` carries a resource-declared trigger for ``intent_id``."""

    pattern = intent_trigger_regex(language, intent_id)
    if pattern is None:
        return False
    return bool(pattern.search(str(text or "")))


def intent_regex(
    language: str,
    intent_id: str,
    extra_patterns: Iterable[str] | None = None,
) -> re.Pattern[str]:
    """Compile one intent's resource patterns into a single IGNORECASE regex.

    资源里的模式是正则片段（可含字符类/量词，如 deferred_payment 的
    ``[^。！？\\n]{0,12}``），因此不做 re.escape；资源写坏会在加载后
    compile 时立即报错（fail fast）。
    """

    return re.compile(
        "|".join(intent_patterns(language, intent_id, extra_patterns)),
        re.IGNORECASE,
    )


def currency_label_defaults(
    language: str,
    extra_labels: Iterable[str] | None = None,
) -> tuple[str, ...]:
    """Default currency labels for the language union plus rule projections."""

    labels: list[str] = []
    for resource_language in intent_languages(language):
        for label in _load_resource(resource_language).get("currency_labels", ()):
            if label not in labels:
                labels.append(label)
    for label in extra_labels or ():
        value = str(label or "").strip()
        if value and value not in labels:
            labels.append(value)
    return tuple(sorted(labels, key=len, reverse=True))


def instance_language(instance: Any) -> str:
    """Game language of an instance, normalized for the lexicon."""

    return normalize_language(getattr(instance, "language", "") or "")


#: narration.json 的稳定键。叙事一致性校验只读这些模式，不写死任何一种语言。
_NARRATION_KEYS = ("second_person", "failure_words", "success_words")


@lru_cache(maxsize=None)
def _load_narration(language: str) -> dict[str, tuple[str, ...]]:
    path = _RESOURCE_DIR / language / "narration.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8")) or {}
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        key: tuple(str(pattern) for pattern in (data.get(key) or []) if str(pattern))
        for key in _NARRATION_KEYS
        if isinstance(data.get(key), list)
    }


def narration_patterns(language: str) -> dict[str, tuple[str, ...]]:
    """Per-language narration-consistency patterns (chain, not union).

    A narration is written in exactly one language, so unlike intent matching
    this must not union every resource: foreign words inside quoted dialogue
    would attribute sentences to the wrong actor. Resolution is the requested
    language, then English. A language without a resource yields empty
    patterns, and the caller skips the heuristic instead of guessing.
    """

    normalized = normalize_language(language or "")
    for candidate in (normalized, "en"):
        patterns = _load_narration(candidate)
        if patterns:
            return patterns
    return {}
