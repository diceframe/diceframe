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
