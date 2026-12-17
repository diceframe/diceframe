"""ACC-3: three spells that needed a key, not a primitive.

The slice was scoped as "reuse what already exists".  Ten candidates were read
against their SRD text; three of them fit inside keys the resolver already
consumes, and the other seven are catalogued in the task spec with the exact
key each one would have needed.  This file pins the three.

**Bard, not wizard.**  All three spells are on the bard list and none of them is
on the wizard list together (`mass_healing_word` is bard/cleric,
`animal_friendship` is bard/druid/ranger).  A bard prepares from one list, so
the sheet below is a level-9 bard -- the first level with a 5th-level slot,
which the upcast cases need.

**Why these three and not the ones the spec named:** `remove_curse` and
`lesser_restoration` were proposed as `dispel`/`removes_conditions` reuses, but
`dispel` carries an empty payload (`{"dispel": {}}` -- "it happened") and
`removes_conditions` is a `buff` key whose `condition` is mandatory since
ACC-5.  `aid` and `death_ward` were proposed against `temp_hp`, which is a
different resource (temporary Hit Points never stack and are spent first).
`prayer_of_healing`'s short-rest clause has no key at all.  Each rejection is
recorded with the text that caused it.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    monk_draft,
    monk_instance,
    monk_sheet,
)

from test_dnd2024_hold_person import (
    attack,
    cast,
    check_of,
    damage_to,
    enemy,
    enemy_conditions,
    end_turn,
    event_of,
    events_of,
    spell_save_dc,
    validate,
)

LOCALE = "en"
BARD_ABILITIES = {"str": 8, "dex": 14, "con": 13, "int": 10, "wis": 12, "cha": 15}
CANTRIPS = ["spell:dancing_lights", "spell:light", "spell:mage_hand"]
#: Ordered only for slicing; every entry is at or below the level-9 cap (5).
PREPARED = [
    "spell:animal_friendship",
    "spell:bane",
    "spell:charm_person",
    "spell:color_spray",
    "spell:cure_wounds",
    "spell:detect_magic",
    "spell:healing_word",
    "spell:heroism",
    "spell:dissonant_whispers",
    "spell:faerie_fire",
    "spell:feather_fall",
    "spell:mass_healing_word",
    "spell:charm_monster",
    "spell:phantasmal_killer",
]


def bard_choices(runtime: Dnd2024Runtime, level: int) -> dict:
    requirements = Dnd2024SpellSelection(runtime.load_bundle(LOCALE)).requirements(
        "class:bard", level
    )
    prepared = PREPARED[: int(requirements["prepared_spell_count"])]
    return {
        "cantrip_refs": CANTRIPS[: int(requirements["cantrip_count"])],
        "prepared_spell_refs": prepared,
        "spellbook_refs": [],
    }


def bard_sheet(runtime: Dnd2024Runtime, *, level: int = 9) -> dict:
    draft = monk_draft(runtime, LOCALE)
    draft.update(
        class_ref="class:bard",
        class_skill_refs=["skill:performance", "skill:persuasion", "skill:stealth"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:bard_a",
        base_abilities=BARD_ABILITIES,
    )
    builder = runtime.builder_choices(None, draft)
    draft["class_tool_refs"] = [row["ref"] for row in builder["class_tools"]][
        : builder["class_tool_count"]
    ]
    draft["class_spell_choices"] = bard_choices(runtime, 1)
    sheet = runtime.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < level:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = runtime.preview_advancement(None, sheet, {})
        picks = advancement_choices(preview)
        picks["class_spell_choices"] = bard_choices(runtime, next_level)
        preview = runtime.preview_advancement(None, sheet, picks)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, picks)
    return sheet


def new_combat(*, level: int = 9, allies=(), enemies=None) -> tuple:
    runtime = Dnd2024Runtime()
    gm_sheet = bard_sheet(runtime, level=level)
    sheets = {"gm": gm_sheet}
    for uid in allies:
        sheets[uid] = monk_sheet(runtime, level=level)
    engine, instance = monk_instance(runtime, gm_sheet, locale=LOCALE, uid="gm")
    for uid, sheet in sheets.items():
        if uid != "gm":
            instance.players[uid] = {
                "character_name": uid.title(), "character_sheet": sheet,
            }
    enemy_list = list(enemies) if enemies is not None else [enemy()]
    # sorted(players) puts every ally before "gm"; the GM keeps the initiative.
    player_rolls = [1 for _ in sorted(sheets)]
    player_rolls[sorted(sheets).index("gm")] = 20
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemy_list,
    }, SequenceRng([*player_rolls, *[1 for _ in enemy_list]]))
    assert resolved["ok"], resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]
    return runtime, engine, instance


def fiend(creature_type: str = "fiend") -> dict:
    return enemy(creature_type=creature_type)


# ---------------------------------------------------------------------------
# Charm Monster -- the same charm as Charm Person with the gate removed
# ---------------------------------------------------------------------------


def test_charm_monster_charms_a_fiend_for_an_hour() -> None:
    _runtime, engine, instance = new_combat(enemies=[fiend()])

    result = cast(engine, instance, "spell:charm_monster", 4, ["enemy:goblin-1"], rolls=[1])

    check = check_of(result, "saving_throw")
    assert check["ability"] == "wis"
    assert check["success"] is False
    applied = enemy_conditions(instance)["charmed"]
    assert applied["duration"] == "1_hour"
    # 2024 Charm Monster: "until the spell ends or until you or your allies
    # damage it" -- the same caster-side rule as Charm Person.
    assert applied["ends_on_damage"] == "caster_or_allies"
    assert applied["source_actor_id"] == "player:gm"
    # Not a concentration spell: no owner, so nothing ends it but the clock.
    assert not applied.get("concentration_owner")


def test_charm_person_refuses_the_same_fiend() -> None:
    """The contrast that makes Charm Monster a spell instead of a copy.

    `charm_person` said "One Humanoid" in the text but carried no
    `target_creature_types` until this slice, so the pair used to be
    mechanically identical.  Both entries are one line apart in the catalog;
    this test is what keeps them apart.
    """

    _runtime, engine, instance = new_combat(enemies=[fiend()])

    intent = validate(
        engine, instance, type="cast_spell", actor_id="player:gm",
        spell_ref="spell:charm_person", slot_level=1, target_ids=["enemy:goblin-1"],
    )

    assert intent["ok"] is False
    assert "creature type" in intent["error"]
    assert "charmed" not in enemy_conditions(instance)


def test_charm_person_upcasts_to_a_second_humanoid() -> None:
    """Charm Person upcasts like Charm Monster: one more target per slot above 1.

    Both entries are one line apart in the catalog, but only Charm Monster
    carried `target_count` + `upcast_target_count`; a 2nd-level Charm Person
    was refused at validation ("spell requires 1 to 1 unique targets").
    """

    _runtime, engine, instance = new_combat(
        enemies=[enemy(), enemy("goblin-2", position=9)],
    )

    refused = validate(
        engine, instance, type="cast_spell", actor_id="player:gm",
        spell_ref="spell:charm_person", slot_level=1,
        target_ids=["enemy:goblin-1", "enemy:goblin-2"],
    )
    assert refused["ok"] is False
    assert "1 to 1" in refused["error"]

    result = cast(
        engine, instance, "spell:charm_person", 2,
        ["enemy:goblin-1", "enemy:goblin-2"], rolls=[1, 1],
    )

    applied = [
        event for event in events_of(result)
        if event["type"] == "condition.applied" and event.get("condition") == "charmed"
    ]
    assert len(applied) == 2
    assert "charmed" in enemy_conditions(instance, "goblin-1")
    assert "charmed" in enemy_conditions(instance, "goblin-2")


def test_charm_monster_upcasts_to_a_second_target() -> None:
    _runtime, engine, instance = new_combat(
        enemies=[fiend(), enemy("goblin-2", position=9, creature_type="undead")],
    )

    result = cast(
        engine, instance, "spell:charm_monster", 5,
        ["enemy:goblin-1", "enemy:goblin-2"], rolls=[1, 1],
    )

    applied = [
        event for event in events_of(result)
        if event["type"] == "condition.applied" and event.get("condition") == "charmed"
    ]
    assert len(applied) == 2
    assert "charmed" in enemy_conditions(instance, "goblin-1")
    assert "charmed" in enemy_conditions(instance, "goblin-2")


# ---------------------------------------------------------------------------
# Mass Healing Word -- the first multi-target healing spell
# ---------------------------------------------------------------------------


def test_mass_healing_word_heals_six_creatures() -> None:
    allies = ["a1", "a2", "a3", "a4", "a5"]
    _runtime, engine, instance = new_combat(allies=allies)
    targets = ["player:gm", *[f"player:{uid}" for uid in allies]]

    result = cast(engine, instance, "spell:mass_healing_word", 3, targets, rolls=[1] * 12)

    healed = [
        event for event in events_of(result)
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and event.get("healing")
    ]
    assert len(healed) == 6
    # 2d4 (all ones) plus the bard's Charisma modifier (+2).
    assert {event["amount"] for event in healed} == {4}
    assert {event["target_id"] for event in healed} == set(targets)


def test_mass_healing_word_refuses_a_seventh_target() -> None:
    allies = ["a1", "a2", "a3", "a4", "a5"]
    _runtime, engine, instance = new_combat(allies=allies)
    six = ["player:gm", *[f"player:{uid}" for uid in allies]]

    intent = validate(
        engine, instance, type="cast_spell", actor_id="player:gm",
        spell_ref="spell:mass_healing_word", slot_level=3, target_ids=[*six, "player:gm"],
    )

    assert intent["ok"] is False
    assert "1 to 6" in intent["error"]


def test_mass_healing_word_upcast_adds_one_die() -> None:
    _runtime, engine, instance = new_combat()

    result = cast(engine, instance, "spell:mass_healing_word", 4, ["player:gm"], rolls=[1, 1, 1])

    # 2d4 + 1d4 (all ones) + Charisma +2.
    healed = [
        event for event in events_of(result)
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and event.get("healing")
    ]
    assert [event["amount"] for event in healed] == [5]


# ---------------------------------------------------------------------------
# Phantasmal Killer -- damage now, then a save-or-pay-again every turn
# ---------------------------------------------------------------------------


def test_phantasmal_killer_deals_psychic_and_applies_the_nightmare() -> None:
    _runtime, engine, instance = new_combat(enemies=[enemy()])

    result = cast(
        engine, instance, "spell:phantasmal_killer", 4, ["enemy:goblin-1"], rolls=[1, 1, 1, 1, 1],
    )

    assert check_of(result, "saving_throw")["success"] is False
    # 4d10, every die a one.
    assert damage_to(result, "enemy:goblin-1")["delta"] == -4
    applied = enemy_conditions(instance)["phantasmal_killer_nightmare"]
    assert applied["duration"] == "concentration"
    assert applied["save_repeat"] == {
        "ability": "wis", "dc": spell_save_dc(instance), "at": "holder_turn_end",
    }


def test_a_successful_save_takes_half_and_leaves_no_nightmare() -> None:
    _runtime, engine, instance = new_combat(enemies=[enemy()])

    result = cast(
        engine, instance, "spell:phantasmal_killer", 4, ["enemy:goblin-1"], rolls=[20, 1, 1, 1, 1],
    )

    assert check_of(result, "saving_throw")["success"] is True
    # Half of 4d10 = 2, rounded down.
    assert damage_to(result, "enemy:goblin-1")["delta"] == -2
    assert not any(
        event["type"] == "condition.applied" for event in events_of(result)
    )
    assert "phantasmal_killer_nightmare" not in enemy_conditions(instance)


def test_a_failed_repeat_save_pays_the_damage_again() -> None:
    _runtime, engine, instance = new_combat(enemies=[enemy()])
    cast(engine, instance, "spell:phantasmal_killer", 4, ["enemy:goblin-1"], rolls=[1, 1, 1, 1, 1])

    result = end_turn(engine, instance, "enemy:goblin-1", rolls=[1, 1, 1, 1, 1])

    repeat = check_of(result, "saving_throw")
    assert repeat["repeat_save"] is True
    assert repeat["success"] is False
    assert damage_to(result, "enemy:goblin-1")["delta"] == -4
    assert "phantasmal_killer_nightmare" in enemy_conditions(instance)


def test_a_successful_repeat_save_ends_it_without_paying() -> None:
    """The save runs before the tick: a save that ended it is not paid.

    That order is stated in `turn_start.py` and is the whole reason this spell
    can be data: "at the end of each of its turns" prints the save first, and a
    tick that paid first would burn the target on the turn it escaped.
    """

    _runtime, engine, instance = new_combat(enemies=[enemy()])
    cast(engine, instance, "spell:phantasmal_killer", 4, ["enemy:goblin-1"], rolls=[1, 1, 1, 1, 1])

    result = end_turn(engine, instance, "enemy:goblin-1", rolls=[20])

    assert check_of(result, "saving_throw")["success"] is True
    removed = event_of(result, "condition.removed", condition="phantasmal_killer_nightmare")
    assert removed["reason"] == "save_repeat"
    assert not [
        event for event in events_of(result)
        if event["type"] == "resource.changed" and event.get("target_id") == "enemy:goblin-1"
    ]
    assert "phantasmal_killer_nightmare" not in enemy_conditions(instance)


def test_the_nightmare_puts_disadvantage_on_the_targets_attacks() -> None:
    """The declaration is read by the attack path, not just stored.

    A disadvantaged attack rolls twice and keeps the lower; the check record
    carries both dice, so the count is the observable.
    """

    _runtime, engine, instance = new_combat(enemies=[enemy()])
    cast(engine, instance, "spell:phantasmal_killer", 4, ["enemy:goblin-1"], rolls=[1, 1, 1, 1, 1])

    result = attack(
        engine, instance, actor_id="enemy:goblin-1", target_id="player:gm",
        attack_id="scimitar", rolls=[15, 3],
    )

    check = check_of(result, "attack")
    # Two dice were rolled and the lower one was kept; without the disposition
    # the same input would settle on the 15.
    assert check["rolls"] == [15, 3]
    assert check["natural"] == 3


def test_phantasmal_killer_upcast_raises_both_the_hit_and_the_tick() -> None:
    _runtime, engine, instance = new_combat(enemies=[enemy()])

    result = cast(
        engine, instance, "spell:phantasmal_killer", 5, ["enemy:goblin-1"],
        rolls=[1, 1, 1, 1, 1, 1],
    )

    # 5d10, every die a one.
    assert damage_to(result, "enemy:goblin-1")["delta"] == -5

    tick = end_turn(engine, instance, "enemy:goblin-1", rolls=[1, 1, 1, 1, 1, 1])
    assert damage_to(tick, "enemy:goblin-1")["delta"] == -5
