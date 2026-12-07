"""回合处理中的纯辅助判断。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from src.engine.modules import game_config

from src.engine import module_hooks

import os
import re

from src.engine import check_verdict
from src.engine.game_instance import GameInstance
from src.engine.intent.lexicon import intent_matches, narration_patterns



def overreach_guard_enabled() -> bool:
    """顺带裁判开关：默认关，TRPG_OVERREACH_GUARD=1 启用。

    判定与回合处理的裁判一致；check planner 用它决定是否把 overreach
    分支保留在工具 schema 里。
    """
    return os.environ.get("TRPG_OVERREACH_GUARD", "") == "1"


def log_round(item: Any, default: int = -1) -> int:
    """Read a persisted log round without turning valid round 0 into -1.

    Shared by the round processor and the scene-media pipeline, which both scan
    ``instance.log`` for the entry a completed round left behind.
    """
    try:
        value = item.get("round") if isinstance(item, dict) else None
        return default if value is None or str(value).strip() == "" else int(value)
    except (TypeError, ValueError):
        return default


def should_multi_step(instance: GameInstance, actions_text: str) -> bool:
    """判断是否需要多步推理（仅 WebUI 模式）。

    多步分析只允许由“当前”确实存在的复杂条件触发；累计的历史 NPC 数
    （instance.npcs 包含全部历史 NPC）不代表当前局势复杂，不能据此增加模型调用。
    """
    if game_config.entry_point(instance) != "web":
        return False
    return should_semantic_review(instance, actions_text)


def should_semantic_review(instance: GameInstance, actions_text: str) -> bool:
    """Return whether this turn has enough active complexity for semantic review."""

    if instance.puzzle_manager and instance.puzzle_manager.get_active_puzzles():
        return True
    # 触发词是语言资源（combat_intent / decision_marker），不是词表常量：
    # 非中文局以前在这里静默丢掉语义复核。
    language = instance.language
    if intent_matches(language, "combat_intent", actions_text):
        return True
    if intent_matches(language, "decision_marker", actions_text):
        return True
    return _current_scene_has_multiple_npcs(instance)


def _current_scene_has_multiple_npcs(instance: GameInstance) -> bool:
    """当前场景描述中出现 ≥2 名已注册 NPC 的名字时，视为当前场景多名活跃 NPC。

    用当前场景文本而非累计 NPC 总数，避免历史 NPC 堆积触发多余的局势分析。
    名字长度不足 2 的单字名称容易与场景文本误匹配，不予计数。
    """
    scene_text = str(module_hooks.narrative_view(instance)["scene"] or "")
    if not scene_text:
        return False
    present = 0
    for key, npc in instance.npcs.items():
        name = str(npc.get("character_name") or npc.get("name") or key or "").strip()
        if len(name) < 2:
            continue
        if name in scene_text:
            present += 1
            if present >= 2:
                return True
    return False


def validate_dice_constraint(
    check_results: Sequence[Mapping[str, Any]],
    narration: str,
    *,
    language: str = "zh-CN",
) -> bool:
    """Check that the narration does not contradict a critical outcome.

    Returns ``True`` when the narration is acceptable, when nothing has to be
    checked, or when the game language ships no narration patterns: this is a
    soft quality gate, so an unsupported language degrades to "no opinion"
    instead of blocking the round.

    Attribution is structural. A sentence belongs to an actor when it names the
    character; pronouns are only used when a single player acted this round,
    because in a party the same "you" would otherwise validate every seat
    against one outcome. Verdicts come from :mod:`src.engine.check_verdict`
    codes, never from rendered text, so the check behaves the same in every
    language.
    """

    if not narration:
        return True
    patterns = narration_patterns(language)
    if not patterns:
        return True
    critical: list[tuple[str, str, str]] = []
    player_checks = 0
    for check in check_results or ():
        if not isinstance(check, Mapping):
            continue
        if str(check.get("actor_ref") or "").startswith("player:"):
            player_checks += 1
        code = check_verdict.code_of(check)
        if not (check_verdict.is_critical(code) or check_verdict.is_fumble(code)):
            continue
        actor = str(check.get("actor_name") or "").strip()
        if not actor:
            continue
        critical.append((actor, code, str(check.get("actor_uid") or "")))
    if not critical:
        return True

    pronouns = patterns.get("second_person", ())
    failure_words = patterns.get("failure_words", ())
    success_words = patterns.get("success_words", ())
    sentences = [part.strip() for part in re.split(r"[。！？!?\n]|(?<=\.)\s+", narration)]

    for actor, code, _uid in critical:
        words = failure_words if check_verdict.is_critical(code) else success_words
        use_pronoun = player_checks <= 1
        for sentence in sentences:
            if not sentence:
                continue
            addressed = actor in sentence
            if not addressed and use_pronoun:
                addressed = any(_mentions(sentence, token) for token in pronouns)
            if not addressed:
                continue
            if any(_mentions(sentence, word) for word in words):
                return False
    return True


def _mentions(text: str, token: str) -> bool:
    """Literal match for scripts without spaces; word match for Latin/Cyrillic.

    A substring test would let "miss" match "mission"; an always-bounded test
    would never match inside Chinese or Japanese prose.
    """

    needle = token.casefold()
    if not needle:
        return False
    haystack = text.casefold()
    if needle.isascii():
        return re.search(rf"(?<![0-9a-z]){re.escape(needle)}(?![0-9a-z])", haystack) is not None
    return needle in haystack


def default_quick_actions_by_class(class_name: str, language: object = "") -> list[str]:
    """该类在缺少模型建议时的默认快捷动作（按对局语言渲染）。

    以前用「战/法/盗/牧/游」这类中文字符匹配职业名，德语 `Kämpfer`、俄语
    `воин` 一律落到通用按钮；按钮文案本身也是中文常量（ADR-0015 §2/§6）。
    现在 archetype 来自 `src/compat/class_names.json`，文案来自语言资源。
    """

    from src.compat.class_names import class_archetype
    from src.engine.intent.locale_messages import locale_message

    archetype = class_archetype(class_name)
    actions = {
        "warrior": ("quick_action_attack", "quick_action_defend", "quick_action_charge", "quick_action_intimidate"),
        "arcane": ("quick_action_cast", "quick_action_chant", "quick_action_channel", "quick_action_counterspell"),
        "rogue": ("quick_action_sneak", "quick_action_scout", "quick_action_backstab", "quick_action_picklock"),
        "divine": ("quick_action_heal", "quick_action_bless", "quick_action_dispel", "quick_action_pray"),
        "ranger": ("quick_action_shoot", "quick_action_track", "quick_action_trap", "quick_action_scout"),
    }.get(archetype)
    if not actions:
        actions = ("quick_action_observe", "quick_action_talk", "quick_action_explore", "quick_action_guard")
    rendered: list[str] = []
    for key in actions:
        label = locale_message(language, key)
        if label and label not in rendered:
            rendered.append(label)
    return rendered
