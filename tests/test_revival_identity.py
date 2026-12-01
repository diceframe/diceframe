"""Revival method is an identity, not a display string (ADR-0015 §2).

`revive_character` compared the method against 「法术」 / 「NPC」 / 「自然」 to pick
the healing (50% / 30% / 10% + XP cost), and `_normalize_revive_method` only knew
Chinese and English spellings. A Japanese or Russian GM command therefore fell
into the default branch: how much HP a revive restores depended on the language
it was typed in.
"""

from __future__ import annotations

import pytest

from src.engine.character_utils import revive_character
from src.engine.revival import NATURAL, NPC, SPELL, revival_method

METHOD_SPELLINGS = {
    SPELL: ("法术", "魔法", "spell", "magic", "заклинание", "магия", "呪文"),
    NPC: ("NPC", "NPC治疗", "治疗者", "healer", "лекарь", "целитель", "ヒーラー"),
    NATURAL: ("自然", "自然恢复", "rest", "natural", "отдых", "естественно", "自然回復"),
}


def _revived(method: str) -> dict:
    sheet = {"deceased": True, "max_hp": 20, "hp": 0, "xp": 100}
    assert revive_character(sheet, method) is True
    return sheet


@pytest.mark.parametrize("code", [SPELL, NPC, NATURAL])
def test_every_spelling_of_a_method_resolves_to_the_same_code(code: str) -> None:
    for spelling in METHOD_SPELLINGS[code]:
        assert revival_method(spelling) == code, spelling


def test_an_unknown_method_keeps_the_historical_default() -> None:
    """Fail-open the way the pre-identifier code did: unrecognised means spell."""

    assert revival_method("unknown-method") == SPELL
    assert revival_method("") == SPELL
    assert revival_method(None) == SPELL


@pytest.mark.parametrize("code", [SPELL, NPC, NATURAL])
def test_the_healing_is_the_same_for_every_spelling(code: str) -> None:
    """Magic 50%, NPC 30%, natural 10% plus an XP cost — per method, not per word."""

    expected = {SPELL: 10, NPC: 6, NATURAL: 2}[code]
    for spelling in METHOD_SPELLINGS[code]:
        sheet = _revived(spelling)
        assert sheet["hp"] == expected, spelling
        if code == NATURAL:
            assert sheet["xp"] == 80, spelling
        assert sheet["deceased"] is False, spelling


def test_a_revive_needs_a_deceased_character() -> None:
    assert revive_character({"deceased": False, "max_hp": 20, "hp": 20}, "spell") is False

def test_loot_classification_is_language_neutral() -> None:
    """The key-item keyword list was Chinese-only (ADR-0015 §2)."""

    from src.commands.state_items import classify_item

    for name in ("通行证", "badge", "Schlüssel", "пропуск", "地図", "access card"):
        assert classify_item(name, {}) == "key_item", name
    for name in ("护甲油", "Wetzstein", "armor oil"):
        assert classify_item(name, {}) == "misc", name
    # Rule-declared categories still win over nothing at all.
    assert classify_item("jade ring", {"jewelry_keywords": ["ring"]}) == "jewelry"
    assert classify_item("plain rock", {}) == ""


def test_gm_resource_names_are_language_neutral() -> None:
    """`_GM_RESOURCE_ALIASES` knew 生命值/hp but not Leben or здоровье (§2)."""

    from src.compat.resource_names import currency_generic_aliases, resource_name_aliases

    aliases = resource_name_aliases()
    for spelling in ("生命值", "hp", "Leben", "здоровье", "очки здоровья", "хиты", "体力"):
        assert aliases.get(spelling.casefold()) == "hp", spelling
    for spelling in ("金币", "gold", "Geld", "золото", "所持金"):
        assert aliases.get(spelling.casefold()) == "currency", spelling
    for spelling in ("stabilität", "geistige gesundheit", "vernunft"):
        assert aliases.get(spelling.casefold()) == "sanity", spelling
    # «Wahnsinn» is madness and «лечение» is healing; neither is the resource.
    assert "wahnsinn" not in aliases
    assert "лечение" not in aliases
    assert currency_generic_aliases()


def test_narration_budget_uses_the_combat_trigger_resource() -> None:
    """`round_llm` kept a private Chinese combat-word list after §6 migrated it."""

    from src.engine.intent.lexicon import intent_matches

    assert intent_matches("de", "combat_intent", "Ich greife den Goblin an")
    assert intent_matches("ru", "combat_intent", "Я атакую гоблина")
    assert intent_matches("ja", "combat_intent", "ゴブリンを攻撃する")
    assert intent_matches("en", "combat_intent", "I attack the goblin")
    assert intent_matches("zh-CN", "combat_intent", "我攻击哥布林")


def test_generated_content_cleanup_covers_every_language() -> None:
    """The post-filter only knew Chinese and English banned terms."""

    from src.generation.creator import _banned_race_terms, _banned_skill_terms

    for term in ("无敌", "instant kill", "無敵", "unbesiegbar", "бессмертный"):
        assert term.casefold() in _banned_skill_terms(), term
    for term in ("半神", "demigod", "魔神", "halbgott", "полубог"):
        assert term.casefold() in _banned_race_terms(), term


class _GmSheetInstance:
    """Minimal instance stub for ``_parse_gm_resource_change``."""

    def __init__(self, character_name: str, sheet: dict) -> None:
        self.players = {"p1": {"character_name": character_name}}
        self._sheet = sheet

    def get_character_sheet(self, user_id: str) -> dict:
        return self._sheet


def test_gm_resource_commands_match_multiword_aliases_in_every_language() -> None:
    """``hit points`` / ``очки здоровья`` contain spaces; the parser compacts them.

    Before the spelling was compacted on both sides, the alias became
    ``hit\\ points`` and never matched the whitespace-free command, so the GM
    correction was silently dropped.
    """

    from src.webui.services.game_master import _parse_gm_resource_change

    english = _parse_gm_resource_change(
        _GmSheetInstance("Alice", {"hp": 20, "max_hp": 20}),
        "Alice hit points -5",
        None,
    )
    assert english is not None
    assert (english["resource"], english["requested_delta"], english["after"]) == (
        "hp", -5, 15,
    )

    russian = _parse_gm_resource_change(
        _GmSheetInstance("Иван", {"hp": 20, "max_hp": 20}),
        "Иван очки здоровья -5",
        None,
    )
    assert russian is not None
    assert (russian["resource"], russian["after"]) == ("hp", 15)

    german = _parse_gm_resource_change(
        _GmSheetInstance("Hans", {"sanity": 10}),
        "Hans Stabilität -3",
        None,
    )
    assert german is not None
    assert (german["resource"], german["after"]) == ("sanity", 7)

    # «Wahnsinn» means madness — the opposite of sanity — and must not alias it.
    assert _parse_gm_resource_change(
        _GmSheetInstance("Hans", {"sanity": 10}),
        "Hans Wahnsinn +5",
        None,
    ) is None


def test_german_separable_verbs_recognize_attacks_but_not_proposals() -> None:
    """`vorschlagen` (to propose) must not be read as `zuschlagen` (to strike)."""

    from src.engine.intent.lexicon import intent_matches

    for proposal in (
        "Ich schlage vor, die Tür zu öffnen",
        "Ich schlage vor zu warten",
    ):
        assert intent_matches("de", "combat_intent", proposal) is False, proposal
        assert intent_matches("de", "combat_attack", proposal) is False, proposal

    for attack in (
        "Ich schlage mit dem Schwert zu",
        "Er schlägt zu",
        "Er greift den Goblin an",
        "Du greifst den Goblin an",
    ):
        assert intent_matches("de", "combat_intent", attack) is True, attack
        assert intent_matches("de", "combat_attack", attack) is True, attack


def test_generated_race_cleanup_has_a_russian_fallback_without_false_positives() -> None:
    """Russian «бог» (god) is a prefix of «богатырь» (a mortal hero)."""

    from src.generation.creator import _sanitize_race

    assert _sanitize_race("полубог", "ru") == "Человек"
    assert _sanitize_race("Бог грома", "ru") == "Человек"
    assert _sanitize_race("богатырь", "ru") == "богатырь"
