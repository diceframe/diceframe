"""S0-SP6: the first high-level single-target save spells, as data.

This slice exists because they are the only spells left in the 339-entry
catalog whose whole rule is "one target, one save, one damage roll".

The conditions are not the blocker: `restrained` and `frightened` both have
mechanics in the catalog's `conditions` registry (speed zero, attack modes, an
action-costed escape, "cannot approach the source").  What the other save
spells need instead is difficult terrain (no combat-layer implementation), an
escape check a spell can narrow (`entangle` allows only Strength (Athletics);
the registry offers Strength or Dexterity for every condition), a forced Dash
away from the source (`fear`), a per-turn tick, or a bolt measured from the
*first* target rather than from the caster (`chain_lightning`).

What this pins, and nothing else:

* a failed save takes the full roll, flat bonus included;
* a successful save halves the **total**, so ``7d8+30`` becomes 18 and not
  ``7d8//2+30`` = 33.  Halving the dice instead of the total is the mistake that
  keeps looking right on a d8-only spell and breaks on every one with a flat
  bonus;
* ``disintegrate`` deals nothing on a success -- it names no "half as much"
  clause, so the absence of ``half_on_success`` has to be read as zero, not as
  an oversight in the data;
* upcasting adds exactly the dice the text names, and ``finger_of_death`` adds
  nothing because its text has no higher-level clause at all.

The numbers come from ``srd_spell_descriptions.json``, not from memory:
``blight`` is 30 feet in the 2024 rules, not the 150 it had in 2014.

Known, deliberate gaps (not modelled here, recorded in GAP_REGISTER):

* ``blight``: a Plant creature automatically fails the save, and a nonmagical
  plant can be targeted without a save at all.  Both branches need a creature
  *type* the save path does not read.
* ``finger_of_death``: a Humanoid killed by it rises as a Zombie next turn.
  That is a summon, i.e. GAP-11's pipeline, not a damage rider.
* ``disintegrate``: a target reduced to 0 HP is disintegrated and can only come
  back through ``true_resurrection`` or ``wish``.  The revive path has no such
  restriction today.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.engine.modules import ruleset_runtime

from dnd2024_monk_common import SequenceRng

from test_dnd2024_combat import (
    _companion,
    _goblin,
    _instance,
    _seed_companion,
    _set_turn,
)

MIRA = "companion:mira"
GOBLIN = "enemy:goblin-1"
SAVE_DC = 17

#: 每条法术在规则书里的样子。`dice` 与 `bonus` 显式写出，不在测试里解析
#: 伤害字符串——测试自己的解析器一旦和被测算术同错，就再也发现不了。
DECLARATIONS: dict[str, dict[str, Any]] = {
    "spell:blight": {
        "level": 4, "save": "con", "damage": "8d8", "dice": 8, "bonus": 0,
        "type": "necrotic", "range": 30, "upcast": "1d8", "half": True,
    },
    "spell:disintegrate": {
        "level": 6, "save": "dex", "damage": "10d6+40", "dice": 10, "bonus": 40,
        "type": "force", "range": 60, "upcast": "3d6", "half": False,
    },
    "spell:finger_of_death": {
        "level": 7, "save": "con", "damage": "7d8+30", "dice": 7, "bonus": 30,
        "type": "necrotic", "range": 60, "upcast": None, "half": True,
    },
}


def _board(spell_ref: str, *, slot_level: int | None = None) -> tuple[Any, Any]:
    """A started combat with Mira holding one slot of this spell, on her turn."""

    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400,
        slots={slot_level or int(DECLARATIONS[spell_ref]["level"]): 1},
        prepared=[spell_ref],
    )
    # 豁免路径拒绝 DC 0；怪物夹具不带派生值，所以这里显式给一个。
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)

    started = engine.resolve_intent(instance, {
        "intent_id": "start-sp6", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        # 400 HP: these spells deal up to 74, and a dead goblin would emit
        # death events that make the damage assertion read like a kill test.
        "enemies": [{**_goblin(), "id": "goblin-1", "hp": 400, "max_hp": 400}],
    }, SequenceRng([20] + [1] * 40))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    _set_turn(engine, instance, MIRA)
    return engine, instance


def _cast(
    spell_ref: str, faces: list[int], *, slot_level: int | None = None,
) -> tuple[Any, dict[str, Any], list[dict[str, Any]]]:
    """One target, one save, one damage roll.  ``faces[0]`` is the d20."""

    engine, instance = _board(spell_ref, slot_level=slot_level)

    resolved = engine.resolve_intent(instance, {
        "intent_id": "cast-sp6", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": spell_ref,
        "slot_level": slot_level or int(DECLARATIONS[spell_ref]["level"]),
        "target_ids": [GOBLIN],
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng(faces + [1] * 400))
    assert resolved["ok"] is True, resolved
    return engine, resolved, resolved["event_batch"]["events"]


def _taken(events: list[dict[str, Any]]) -> tuple[int, int]:
    """``(total damage, number of dice rolled)`` for the one target."""

    hits = [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    ]
    assert len(hits) == 1, hits
    hit = hits[0]
    assert hit["target_id"] == GOBLIN
    return -int(hit["delta"]), len(hit.get("rolls") or [])


# --- the declaration the catalog carries ------------------------------------


@pytest.mark.parametrize("spell_ref", sorted(DECLARATIONS))
def test_the_declaration_matches_the_spell_text(spell_ref: str) -> None:
    engine, _, _ = _cast(spell_ref, [1] + [1] * 40)

    declared = DECLARATIONS[spell_ref]
    effect = engine.catalog.spell_effects[spell_ref.removeprefix("spell:")]
    assert effect["mode"] == "saving_throw"
    assert effect["save"] == declared["save"]
    assert effect["damage"] == declared["damage"]
    assert effect["damage_type"] == declared["type"]
    assert effect["range"] == declared["range"]
    assert effect.get("upcast_damage") == declared["upcast"]
    # 缺省即"成功无伤"；只有原文写了 "half as much" 的两条才显式为 true。
    assert bool(effect.get("half_on_success")) is declared["half"]
    # 单体：目标数与射程一起决定它能不能落到人身上。写在这里而不是另开
    # 一条"候选表能看到它"的用例——那一条能证明的只有夹具配得对。
    assert int(effect.get("target_count", 1) or 1) == 1


# --- the settlement ----------------------------------------------------------


def test_a_failed_save_takes_the_full_roll_flat_bonus_included() -> None:
    """The one spell here whose roll has a constant: 7d8+30 must land as 37."""

    _, _, events = _cast("spell:finger_of_death", [1] + [1] * 40)

    amount, dice = _taken(events)
    assert (amount, dice) == (37, 7)


@pytest.mark.parametrize(
    ("spell_ref", "expected"),
    [
        # 8d8 全部掷 1 → 8，减半 4。
        ("spell:blight", 4),
        # 7d8+30 全部掷 1 → 37。总数减半是 18；若先减半骰子再加常数会得 33。
        ("spell:finger_of_death", 18),
    ],
)
def test_a_successful_save_halves_the_total_not_the_dice(
    spell_ref: str, expected: int,
) -> None:
    _, _, events = _cast(spell_ref, [20] + [1] * 40)

    amount, _ = _taken(events)
    assert amount == expected


def test_disintegrate_deals_nothing_on_a_successful_save() -> None:
    """原文只写 "on a failed save, takes 10d6+40"，没有半伤条款。"""

    _, _, events = _cast("spell:disintegrate", [20] + [1] * 40)

    hits = [
        event for event in events
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
    ]
    assert hits == []


# --- upcasting ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("spell_ref", "slot_level", "expected"),
    [
        # 8d8 → 9d8，九颗骰全 1。
        ("spell:blight", 5, 9),
        # 10d6+40 → 13d6+40，十三颗骰全 1。
        ("spell:disintegrate", 7, 53),
        # 原文没有高环条款：升到 8 环仍然是 7d8+30。
        ("spell:finger_of_death", 8, 37),
    ],
)
def test_upcasting_adds_exactly_the_named_dice(
    spell_ref: str, slot_level: int, expected: int,
) -> None:
    _, _, events = _cast(spell_ref, [1] + [1] * 40, slot_level=slot_level)

    amount, _ = _taken(events)
    assert amount == expected
