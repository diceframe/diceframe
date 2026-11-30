"""Item identity is canonical; display names are not keys (ADR-0015 §2/§3).

`WEAPON_DAMAGE` / `ARMOR_LITE` used to be keyed by display names — Chinese rows
with English and Japanese names hand-added as they came up. A German or Russian
game missed every hop and fell back to the default damage, which is a mechanic
changing with the game language, not a wording gap.

These tests pin the two directions: every spelling of one item resolves to the
same canonical key and the same mechanics, and an unknown spelling never invents
an identity.
"""

from __future__ import annotations

import pytest

from src.compat.item_names import ITEM_NAME_ALIASES, canonical_item_key
from src.engine.constants import ARMOR_LITE, WEAPON_DAMAGE, armor_spec, weapon_damage, weapon_damage_dice

#: One weapon and one armour, spelled the way each shipped language names it.
LONGSWORD = {
    "zh-CN": "长剑",
    "en": "longsword",
    "ja": "ロングソード",
    "de": "Langschwert",
    "ru": "длинный меч",
}
LEATHER_ARMOR = {
    "zh-CN": "皮甲",
    "en": "leather armor",
    "ja": "革鎧",
    "de": "Lederrüstung",
    "ru": "кожаный доспех",
}
DAGGER = {
    "zh-CN": "匕首",
    "en": "dagger",
    "ja": "短剣",
    "de": "Dolch",
    "ru": "кинжал",
}
SHIELD = {
    "zh-CN": "盾牌",
    "en": "shield",
    "ja": "盾",
    "de": "Schild",
    "ru": "щит",
}


@pytest.mark.parametrize("language", ["zh-CN", "en", "ja", "de", "ru"])
def test_every_language_resolves_the_same_weapon(language: str) -> None:
    assert canonical_item_key(LONGSWORD[language]) == "longsword"
    assert weapon_damage(LONGSWORD[language]) == WEAPON_DAMAGE["longsword"]
    assert weapon_damage_dice(LONGSWORD[language]) == "1d8"
    assert canonical_item_key(DAGGER[language]) == "dagger"
    assert weapon_damage(DAGGER[language]) == 4


@pytest.mark.parametrize("language", ["zh-CN", "en", "ja", "de", "ru"])
def test_every_language_resolves_the_same_armour(language: str) -> None:
    assert canonical_item_key(LEATHER_ARMOR[language]) == "leather_armor"
    assert armor_spec(LEATHER_ARMOR[language]) == ARMOR_LITE["leather_armor"]
    assert canonical_item_key(SHIELD[language]) == "shield"
    assert armor_spec(SHIELD[language])["category"] == "shield"


def test_a_canonical_key_is_its_own_identity() -> None:
    """Rules pass canonical keys; they must not need the alias table."""

    assert weapon_damage("longsword") == weapon_damage("长剑")
    assert weapon_damage_dice("greataxe") == "1d12"
    assert armor_spec("plate_armor")["ac_base"] == 18
    assert canonical_item_key("longsword") == "longsword"


def test_an_unknown_spelling_never_invents_an_identity() -> None:
    """No guessing: an unknown name resolves to "" and no mechanics."""

    assert canonical_item_key("mystery blade") == ""
    assert canonical_item_key("") == ""
    assert canonical_item_key(None) == ""
    assert weapon_damage("mystery blade") == 0
    assert weapon_damage_dice("mystery blade") == ""
    assert armor_spec("mystery blade") is None


def test_every_alias_target_is_a_canonical_identifier() -> None:
    """A display string must never become the target of an alias.

    Not every canonical item has mechanics (arrows, holy symbol, thieves' tools
    carry none), so the invariant is the spelling: an identity is a lowercase
    ASCII identifier, never a translated name.
    """

    bad = sorted(
        f"{alias!r}->{key!r}"
        for alias, key in ITEM_NAME_ALIASES.items()
        if not key or not key.isascii() or key != key.casefold().strip() or " " in key
    )
    assert not bad, bad


def test_no_canonical_table_is_keyed_by_a_display_name() -> None:
    """The regression this task exists for: display names back in the tables."""

    # Only non-ASCII spellings: `dagger` is both a display name and a canonical
    # key, so an ASCII check could not tell them apart.
    display_names = {
        "长剑", "长弓", "匕首", "皮甲", "盾牌", "短剣", "ロングソード",
        "Dolch", "Langschwert", "кинжал", "длинный меч", "Lederrüstung", "кожаный доспех",
    }
    for table in (WEAPON_DAMAGE, ARMOR_LITE):
        offenders = sorted(display_names & set(table))
        assert not offenders, offenders


def test_an_unknown_custom_weapon_is_a_weapon_when_its_damage_is_declared() -> None:
    """No name heuristics: a declared damage is the caller's identity claim."""

    from src.commands.state_items import equipment_entry

    assert equipment_entry("血色魔剑", 15)["type"] == "weapon"
    assert equipment_entry("血色魔剑", 15)["damage"] == 15
    assert equipment_entry("Blutklinge", 15)["type"] == "weapon"
    # Nothing declared, nothing known: it is not guessed into a weapon.
    assert equipment_entry("血色魔剑")["type"] == "armor"
    assert equipment_entry("Blutklinge")["type"] == "armor"


def test_a_german_weapon_name_is_not_typed_as_armour() -> None:
    """The regression this holds: 「剑/刀/弓」 matched zh names only."""

    from src.commands.state_items import equipment_entry

    for name in ("Langschwert", "длинный меч", "longsword", "长剑"):
        entry = equipment_entry(name)
        assert entry["type"] == "weapon", name
        assert entry["damage"] == 7, name


def test_difficulty_is_an_identity_not_a_display_string() -> None:
    """Mechanics used to compare 轻松/标准/硬核 literally (ADR-0015 §2)."""

    from src.engine.difficulty import EASY, HARD, STANDARD, difficulty_code

    for spelling in ("轻松", "easy", "leicht", "лёгкий", "イージー"):
        assert difficulty_code(spelling) == EASY, spelling
    for spelling in ("标准", "normal", "mittel", "стандартный", "スタンダード", "standard"):
        assert difficulty_code(spelling) == STANDARD, spelling
    for spelling in ("硬核", "hard", "schwer", "сложный", "ハード"):
        assert difficulty_code(spelling) == HARD, spelling
    # Unknown spellings behave like a fresh table instead of raising mid-round.
    assert difficulty_code("nightmare") == STANDARD
    assert difficulty_code(None) == STANDARD


def test_a_rule_declaring_legacy_difficulty_names_still_works() -> None:
    """Templates may ship the legacy display keys; the lookup normalises them."""

    from src.rules.rule_system import RuleSystem

    rule = RuleSystem.load("templates/rules/dnd5e.json")
    assert rule.dc_for_difficulty("硬核") == rule.dc_for_difficulty("hard")
    assert rule.dc_for_difficulty("轻松") == rule.dc_for_difficulty("easy")


def test_quick_actions_follow_the_class_identity_not_the_language() -> None:
    """A German `Kämpfer` used to fall through to the generic button set."""

    from src.commands.round_helpers import default_quick_actions_by_class

    warrior = default_quick_actions_by_class("战士", "zh-CN")
    assert warrior == ["攻击", "防御", "冲锋", "威吓"]
    for spelling in ("Fighter", "Kämpfer", "воин", "戦士"):
        actions = default_quick_actions_by_class(spelling, "en")
        assert len(actions) == 4, (spelling, actions)
        assert actions == ["Attack", "Defend", "Charge", "Intimidate"], spelling


def test_quick_action_labels_are_rendered_in_the_game_language() -> None:
    from src.commands.round_helpers import default_quick_actions_by_class

    for language in ("zh-CN", "en", "ja", "de", "ru"):
        actions = default_quick_actions_by_class("Fighter", language)
        assert len(actions) == 4, language
        assert all(actions), language
    assert default_quick_actions_by_class("Fighter", "de")[0] == "Angreifen"
    assert default_quick_actions_by_class("Fighter", "ru")[0] == "Атаковать"


def test_an_unknown_class_falls_back_to_the_generic_set() -> None:
    from src.commands.round_helpers import default_quick_actions_by_class

    assert default_quick_actions_by_class("Wanderer", "en") == [
        "Observe", "Talk", "Explore", "Stand guard",
    ]
