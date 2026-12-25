"""LA-S0: monster ``legendary_actions`` / ``legendary_action_uses`` contract."""

from __future__ import annotations

import copy

import pytest

from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.statblock_schema import apply_statblock_overrides
from src.rulesets.dnd2024.statblock_validation import validate_enemy_profiles


def _enemy(**extra: object) -> dict:
    enemy: dict = {
        "id": "enemy-1", "name": "Enemy", "hp": 30, "armor_class": 13,
        "speeds": {"walk": 30}, "position": 0, "size": "medium",
        "abilities": {"str": 14, "dex": 12, "con": 13, "int": 8, "wis": 10, "cha": 8},
        "attacks": [{
            "id": "claw-0", "name": "Claw", "attack_bonus": 4,
            "damage": [{"dice": "1d6", "type": "slashing"}], "range": 5,
        }],
    }
    enemy.update(extra)
    return enemy


ATTACK = {"kind": "attack", "attack_ids": ["claw-0"]}
SAVE = {
    "kind": "save_action", "ability": "dex", "dc": 13,
    "on_fail": [{"damage": [{"dice": "2d6", "type": "fire"}]}],
    "on_success": [{"damage": [{"dice": "1d6", "type": "fire"}]}],
}
SPELL = {
    "kind": "spellcasting", "spell": "guiding_bolt",
    "ability": "cha", "save_dc": 15, "attack_bonus": 7,
    "requires_components": False,
}


def _option(**extra: object) -> dict:
    row: dict = {
        "id": "claw-swipe", "name": "Claw Swipe", "cost": 1,
        "description": "The enemy makes one Claw attack.", "effect": ATTACK,
    }
    row.update(extra)
    return row


def _passes(enemy: dict) -> None:
    validate_enemy_profiles([enemy])


def _rejects(enemy: dict, needle: str | None = None) -> None:
    with pytest.raises(CombatIntentError) as caught:
        validate_enemy_profiles([enemy])
    if needle is not None:
        assert needle in str(caught.value)


def test_valid_legendary_shapes_pass() -> None:
    _passes(_enemy(
        legendary_action_uses=3,
        legendary_actions=[
            _option(),
            _option(
                id="pounce", name="Pounce", option_limit="until_owner_turn_start",
                effect={
                    "kind": "attack", "attack_ids": ["claw-0"],
                    "displacement": {
                        "kind": "move", "fraction": "half", "provokes": True,
                    },
                },
            ),
            _option(
                id="blink-step", name="Blink Step",
                effect={
                    "kind": "attack", "attack_ids": ["claw-0"],
                    "displacement": {"kind": "teleport", "up_to_ft": 30},
                },
            ),
            _option(id="flames", name="Flames", effect=copy.deepcopy(SAVE)),
            _option(id="bolt", name="Bolt", effect=copy.deepcopy(SPELL)),
            _option(
                id="shield", name="Shield", option_limit="until_owner_turn_start",
                effect={"kind": "not_automated"},
            ),
        ],
    ))
    # A save effect without the optional success branch is valid too.
    save_fail_only = copy.deepcopy(SAVE)
    save_fail_only.pop("on_success")
    _passes(_enemy(
        legendary_action_uses=1,
        legendary_actions=[_option(effect=save_fail_only)],
    ))
    # Only the uses/actions fields are absent for creatures without LA.
    _passes(_enemy())
    _passes(_enemy(legendary_actions=[]))


@pytest.mark.parametrize(("extra", "needle"), [
    ({"legendary_action_uses": 3}, "legendary_action_uses requires legendary_actions"),
    ({"legendary_actions": [] , "legendary_action_uses": 3}, "requires legendary_actions"),
    ({"legendary_actions": "nope", "legendary_action_uses": 3}, "list"),
    ({"legendary_actions": [_option()]}, "legendary_action_uses"),
    ({"legendary_actions": [_option()], "legendary_action_uses": 0}, "legendary_action_uses"),
    ({"legendary_actions": [_option()], "legendary_action_uses": 10}, "legendary_action_uses"),
    ({"legendary_actions": [_option()], "legendary_action_uses": True}, "legendary_action_uses"),
    ({"legendary_actions": [_option()], "legendary_action_uses": 3, "extra": 1}, "unknown field"),
    ({"legendary_actions": [_option()] * 13, "legendary_action_uses": 3}, "0 to 12"),
])
def test_top_level_legendary_rejections(extra: dict, needle: str) -> None:
    _rejects(_enemy(**extra), needle)


@pytest.mark.parametrize(("option", "needle"), [
    (_option(extra=1), "unknown field"),
    (_option(id="Bad"), "id is invalid"),
    (_option(id="claw-swipe", effect={"kind": "attack", "attack_ids": ["claw-0", "claw-0"]}), "distinct"),
    (_option(name=""), "must not be empty"),
    (_option(description=" "), "must not be empty"),
    (_option(cost=0), "cost"),
    (_option(cost=4), "cost"),
    (_option(cost=True), "cost"),
    ({k: v for k, v in _option().items() if k != "cost"}, "cost"),
    (_option(option_limit="until_short_rest"), "option_limit"),
    ({k: v for k, v in _option().items() if k != "effect"}, "requires an effect"),
    (_option(effect={"kind": "roll_script"}), "effect kind is not supported"),
    (_option(effect={}), "effect kind is not supported"),
    (_option(effect={"kind": "attack"}), "attack_ids"),
    (_option(effect={"kind": "attack", "attack_ids": []}), "attack_ids"),
    (_option(effect={"kind": "attack", "attack_ids": ["ghost-0"]}), "does not exist"),
    (_option(effect={"kind": "attack", "attack_ids": ["claw-0"], "extra": 1}), "unknown field"),
    (_option(effect={"kind": "attack", "attack_ids": ["claw-0"],
                     "displacement": {"kind": "move", "fraction": "quarter", "provokes": True}}), "fraction"),
    (_option(effect={"kind": "attack", "attack_ids": ["claw-0"],
                     "displacement": {"kind": "move", "fraction": "half"}}), "displacement"),
    (_option(effect={"kind": "attack", "attack_ids": ["claw-0"],
                     "displacement": {"kind": "move", "fraction": "half", "provokes": "yes"}}), "provokes"),
    (_option(effect={"kind": "attack", "attack_ids": ["claw-0"],
                     "displacement": {"kind": "teleport", "up_to_ft": 0}}), "up_to_ft"),
    (_option(effect={"kind": "attack", "attack_ids": ["claw-0"],
                     "displacement": {"kind": "teleport", "up_to_ft": 121}}), "up_to_ft"),
    (_option(effect={"kind": "attack", "attack_ids": ["claw-0"],
                     "displacement": {"kind": "teleport", "up_to_ft": 30, "extra": 1}}), "displacement"),
    (_option(effect={"kind": "save_action", "ability": "dex", "dc": 13}), "on_fail"),
    (_option(effect={"kind": "save_action", "ability": "luck", "dc": 13, "on_fail": SAVE["on_fail"]}), "ability"),
    (_option(effect={"kind": "save_action", "ability": "dex", "dc": 99, "on_fail": SAVE["on_fail"]}), "DC"),
    (_option(effect={"kind": "save_action", "ability": "dex", "dc": 13,
                     "on_fail": SAVE["on_fail"], "target": {"mode": "one_creature"}}), "unknown field"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt"}), "missing"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "luck"}), "ability"),
    (_option(effect={"kind": "spellcasting", "spell": "spell:guiding_bolt", "ability": "cha"}), "bare spell slug"),
    (_option(effect={"kind": "spellcasting", "spell": "Guiding Bolt", "ability": "cha"}), "bare spell slug"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "cha", "slot_level": 0}), "slot_level"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "cha", "save_dc": 31}), "save_dc"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "cha", "attack_bonus": 21}), "attack_bonus"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "cha", "requires_components": "no"}), "requires_components"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "cha", "target_scope": "ally"}), "target_scope must be self"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "cha",
                     "displacement": {"kind": "move", "fraction": "quarter", "provokes": True}}), "fraction"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "cha",
                     "displacement": {"kind": "move", "fraction": "half"}}), "displacement"),
    (_option(effect={"kind": "spellcasting", "spell": "guiding_bolt", "ability": "cha",
                     "displacement": {"kind": "blink"}}), "displacement kind"),
    (_option(effect={"kind": "not_automated", "text": "x"}), "not_automated"),
])
def test_option_and_effect_rejections(option: dict, needle: str) -> None:
    _rejects(_enemy(legendary_actions=[option], legendary_action_uses=3), needle)


def test_duplicate_option_ids_are_rejected() -> None:
    _rejects(_enemy(
        legendary_actions=[_option(), _option()], legendary_action_uses=3,
    ), "duplicated")


def test_overrides_can_replace_legendary_fields() -> None:
    base = _enemy(legendary_actions=[_option()], legendary_action_uses=3)
    replaced = apply_statblock_overrides(base, {"legendary_action_uses": 2})
    _passes(replaced)
    added = apply_statblock_overrides(
        _enemy(),
        {
            "legendary_action_uses": 2,
            "legendary_actions": [_option()],
        },
    )
    _passes(added)
    cleared = apply_statblock_overrides(_enemy(), {"legendary_actions": []})
    _passes(cleared)
