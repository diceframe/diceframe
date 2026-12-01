"""Mechanics triggers must come from language resources, not from code.

ADR-0015 §6: a language trigger pattern lives in
``src/engine/intent/locales/<lang>/intents.json`` under a stable ID, and the
business module only consumes the ID. Before this, ``src/engine/constants.py``
carried three Chinese keyword tuples and ``src/engine/checks.py`` carried a
throwaway English regex, so a ja/de/ru game silently lost attack settlement,
puzzle interaction and semantic review — the locale changed the mechanics.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.engine.checks import (
    detect_advantage_mode,
    is_explicit_attack_action,
    is_non_combat_declaration,
)
from src.engine.intent.lexicon import intent_matches, intent_trigger_regex
from src.rules.rule_system import RuleSystem

LOCALES = ("zh-CN", "en", "ja", "de", "ru")
RESOURCE_ROOT = Path("src/engine/intent/locales")

#: ADR-0015 §6 IDs. ``attack_word`` may be empty: a language whose
#: ``combat_attack`` already covers every explicit verb does not need a second
#: list (zh-CN, ja, de and ru ship both, but en needs the split).
REQUIRED_TRIGGERS = {
    "actor_self_marker",
    "reported_content_marker",
    "skill_use_prefix",
    "concealed_or_hazardous",
    "combat_intent",
    "combat_attack",
    "attack_word",
    "combat_word",
    "negated_combat",
    "puzzle_action",
    "decision_marker",
    "advantage_declaration",
    "disadvantage_declaration",
    "bonus_die_declaration",
    "penalty_die_declaration",
}
OPTIONAL_EMPTY = {"attack_word"}

ATTACK = {
    "zh-CN": "我拔剑攻击哥布林",
    "en": "I attack the goblin with my sword",
    "ja": "ゴブリンを攻撃する",
    "de": "Ich schlage mit dem Schwert zu",
    "ru": "Я атакую гоблина",
}

DECLARED_NON_COMBAT = {
    "zh-CN": "我不会主动开火，只清点弹匣和确认保险。",
    "en": "I will not attack anyone, I just count my arrows.",
    "ja": "攻撃はしない、様子を見るだけだ",
    "de": "Ich werde niemanden angreifen, ich zähle nur meine Pfeile.",
    "ru": "Я не буду атаковать, я просто осмотрюсь.",
}

DECLARATION_THEN_ATTACK = {
    "zh-CN": "我不开枪，改用刀攻击哥布林",
    "en": "I don't shoot him, I stab him instead",
    "ja": "撃たずに斬りつける",
    "de": "Ich kämpfe nicht, ich schlage zu",
    "ru": "Я не стреляю, я бью его",
}

PUZZLE = {
    "zh-CN": "我调查墙上的血迹",
    "en": "I examine the wall for clues",
    "ja": "壁の血痕を調べる",
    "de": "Ich untersuche die Wand nach Hinweisen",
    "ru": "Я осмотрю стену в поисках улик",
}

DECISION = {
    "zh-CN": "我要么现在动手，要么等他离开",
    "en": "I have to decide whether to strike now",
    "ja": "どちらを選ぶか決める",
    "de": "Ich muss entscheiden, ob ich jetzt zuschlage",
    "ru": "Мне нужно решить, либо сейчас, либо потом",
}


def test_every_locale_declares_the_mechanics_triggers() -> None:
    locale_files = sorted(RESOURCE_ROOT.glob("*/intents.json"))
    assert {path.parent.name for path in locale_files} == set(LOCALES)
    for path in locale_files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        missing = REQUIRED_TRIGGERS - set(payload)
        assert not missing, (path, missing)
        for key in REQUIRED_TRIGGERS:
            assert isinstance(payload[key], list), (path, key)
        for key in REQUIRED_TRIGGERS - OPTIONAL_EMPTY:
            assert payload[key], (path, key)


@pytest.mark.parametrize("language", LOCALES)
def test_attack_settlement_recognizes_every_shipped_language(language: str) -> None:
    assert is_explicit_attack_action(ATTACK[language], language) is True


@pytest.mark.parametrize("language", LOCALES)
def test_declared_non_combat_suppresses_settlement_in_every_language(language: str) -> None:
    sentence = DECLARED_NON_COMBAT[language]
    assert is_non_combat_declaration(sentence, language) is True
    assert is_explicit_attack_action(sentence, language) is False


@pytest.mark.parametrize("language", LOCALES)
def test_a_declaration_that_turns_into_a_real_attack_keeps_the_check(language: str) -> None:
    """'I will not shoot him, I stab him' must still reach damage settlement."""

    assert is_explicit_attack_action(DECLARATION_THEN_ATTACK[language], language) is True


@pytest.mark.parametrize("language", LOCALES)
def test_puzzle_and_decision_triggers_are_language_neutral(language: str) -> None:
    assert intent_matches(language, "puzzle_action", PUZZLE[language]) is True
    assert intent_matches(language, "decision_marker", DECISION[language]) is True


def test_an_unknown_language_widens_to_every_locale() -> None:
    """A caller with no instance must not silently fall back to zh-CN only."""

    assert is_explicit_attack_action("ゴブリンを攻撃する") is True
    assert intent_matches("", "puzzle_action", "I examine the wall") is True


def test_an_unregistered_trigger_is_not_the_empty_pattern() -> None:
    """``re.compile("")`` matches everything; a missing resource must be None."""

    assert intent_trigger_regex("en", "not_a_registered_trigger") is None
    assert intent_matches("en", "not_a_registered_trigger", "anything") is False


def test_the_engine_no_longer_owns_language_keyword_tuples() -> None:
    forbidden = {"COMBAT_INTENT_KEYWORDS", "COMBAT_ATTACK_KEYWORDS", "PUZZLE_KEYWORDS"}
    offenders = [
        str(path)
        for path in Path("src").rglob("*.py")
        if any(name in path.read_text(encoding="utf-8") for name in forbidden)
    ]
    assert not offenders, offenders


ADVANTAGE_DECLARATION = {
    "zh-CN": "以优势检定",
    "en": "I roll with advantage",
    "ja": "有利で判定する",
    "de": "Ich würfle mit Vorteil",
    "ru": "бросаю с преимуществом",
}

DISADVANTAGE_DECLARATION = {
    "zh-CN": "以劣势检定",
    "en": "I attack with disadvantage",
    "ja": "不利で判定する",
    "de": "Ich würfle mit Nachteil",
    "ru": "бросаю с помехой",
}

BONUS_DIE_DECLARATION = {
    "zh-CN": "我要奖励骰",
    "en": "one bonus die please",
    "ja": "ボーナス・ダイスで判定",
    "de": "einen Bonuswürfel bitte",
    "ru": "бонусный кубик",
}

PENALTY_DIE_DECLARATION = {
    "zh-CN": "我要惩罚骰",
    "en": "one penalty die",
    "ja": "ペナルティ・ダイスで判定",
    "de": "einen Strafwürfel",
    "ru": "штрафной кубик",
}


@pytest.fixture(scope="module")
def rules() -> dict[str, RuleSystem]:
    return {
        "d20": RuleSystem.load(Path("templates/rules/dnd5e.json")),
        "coc": RuleSystem.load(Path("templates/rules/freeform_coc.json")),
    }


@pytest.mark.parametrize("language", LOCALES)
def test_explicit_advantage_declarations_are_recognized_in_every_language(
    language: str, rules: dict[str, RuleSystem]
) -> None:
    assert detect_advantage_mode(ADVANTAGE_DECLARATION[language], {}, rules["d20"], language)[0] == "advantage"
    assert detect_advantage_mode(DISADVANTAGE_DECLARATION[language], {}, rules["d20"], language)[0] == "disadvantage"
    assert detect_advantage_mode(BONUS_DIE_DECLARATION[language], {}, rules["coc"], language)[0] == "advantage"
    assert detect_advantage_mode(PENALTY_DIE_DECLARATION[language], {}, rules["coc"], language)[0] == "disadvantage"


@pytest.mark.parametrize("language", LOCALES)
def test_advantage_notes_are_rendered_in_the_game_language(
    language: str, rules: dict[str, RuleSystem]
) -> None:
    """The line a player reads next to the check follows the game locale."""

    _, note = detect_advantage_mode(ADVANTAGE_DECLARATION[language], {}, rules["d20"], language)
    assert note
    assert note != detect_advantage_mode(ADVANTAGE_DECLARATION["zh-CN"], {}, rules["d20"], "zh-CN")[1] or language == "zh-CN"


@pytest.mark.parametrize("language", LOCALES)
def test_opposing_declarations_cancel_in_every_language(
    language: str, rules: dict[str, RuleSystem]
) -> None:
    text = ADVANTAGE_DECLARATION[language] + " / " + DISADVANTAGE_DECLARATION[language]
    mode, note = detect_advantage_mode(text, {}, rules["d20"], language)
    assert mode == ""
    assert note

PLANNER_SUBJECT = {
    "zh-CN": "我使用侦查查看暗门",
    "en": "I use investigation to look for a hidden door",
    "ja": "私は探索で隠し扉を調べる",
    "de": "Ich benutze Wahrnehmung, um eine Geheimtür zu finden",
    "ru": "Я использую восприятие, чтобы найти потайная дверь",
}


@pytest.mark.parametrize("language", LOCALES)
def test_the_planner_safety_net_speaks_every_language(language: str) -> None:
    """The safety net used to recognise only Chinese subjects and cues."""

    from src.engine.intent.lexicon import intent_patterns

    assert intent_patterns(language, "actor_self_marker")
    assert intent_patterns(language, "reported_content_marker")
    assert intent_patterns(language, "skill_use_prefix")
    assert intent_matches(language, "concealed_or_hazardous", PLANNER_SUBJECT[language]) is True
