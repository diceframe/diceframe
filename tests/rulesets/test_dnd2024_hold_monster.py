"""Hold Monster (ACC-2): the same paralysis as Hold Person, with no creature-type gate.

`hold_person` carries `target_creature_types: ["humanoid"]`, so a fiend, an
undead or a dragon is not a legal target.  `hold_monster` is the same spell one
level band up, and the only mechanical difference in the SRD text is the gate:
"Choose a creature that you can see within range" -- no type restriction -- plus
the longer range (90 feet).

That makes it the cleanest possible ACC-2 entry: every key it needs is already
read by the `saving_throw` resolver, so this file is *data* plus a test, with no
engine change.  If a future edit adds `target_creature_types` to the monster
entry, the second test below stops being a contrast and both spells start
refusing the same targets -- which is the point.
"""

from __future__ import annotations

import pytest

import test_dnd2024_hold_person as hold_person

from test_dnd2024_hold_person import (
    canonical,
    cast,
    check_of,
    enemy,
    enemy_conditions,
    event_of,
    events_of,
    new_combat,
    spell_save_dc,
)

# --- a level-11 wizard, so a level-5 spell is inside the prepared prefix ----
#
# `wizard_choices` slices the two lists below by the level's own requirements, so
# both must stay ordered by spell level.  Spellbook prefixes must never contain a
# spell above that level's maximum.  Level 11 is the first level that both
# prepares 16 spells (so `hold_monster` at position 13 is in the prepared prefix)
# and allows 6th-level spells (so the 6th-level tail of the spellbook is legal).
SPELLBOOK = [
    # 1st (8)
    "spell:detect_magic",
    "spell:mage_armor",
    "spell:magic_missile",
    "spell:shield",
    "spell:burning_hands",
    "spell:charm_person",
    "spell:thunderwave",
    "spell:sleep",
    # 2nd (4)
    "spell:blur",
    "spell:mirror_image",
    "spell:hold_person",
    "spell:misty_step",
    # 3rd (4)
    "spell:fireball",
    "spell:counterspell",
    "spell:fly",
    "spell:haste",
    # 4th (4)
    "spell:blight",
    "spell:dimension_door",
    "spell:polymorph",
    "spell:wall_of_fire",
    # 5th (4)
    "spell:hold_monster",
    "spell:cone_of_cold",
    "spell:arcane_hand",
    "spell:animate_objects",
    # 6th (2)
    "spell:chain_lightning",
    "spell:disintegrate",
]
PREPARED = [
    "spell:detect_magic",
    "spell:mage_armor",
    "spell:magic_missile",
    "spell:shield",
    "spell:burning_hands",
    "spell:charm_person",
    "spell:hold_person",
    "spell:blur",
    "spell:mirror_image",
    "spell:fireball",
    "spell:blight",
    "spell:dimension_door",
    "spell:hold_monster",
    "spell:cone_of_cold",
    "spell:arcane_hand",
    "spell:chain_lightning",
]

CANTRIPS = [*hold_person.CANTRIPS, "spell:acid_splash"]  # level 11 asks for five


@pytest.fixture(scope="module", autouse=True)
def level_eleven_wizard():
    """Override the shared harness lists for this module only.

    `test_dnd2024_hold_person.py` slices its own module-level lists, so patching
    them globally would silently change *its* wizard.  Restore on the way out.
    """

    previous = (hold_person.SPELLBOOK, hold_person.PREPARED, hold_person.CANTRIPS)
    hold_person.SPELLBOOK = SPELLBOOK
    hold_person.PREPARED = PREPARED
    hold_person.CANTRIPS = CANTRIPS
    try:
        yield
    finally:
        hold_person.SPELLBOOK, hold_person.PREPARED, hold_person.CANTRIPS = previous


def fiend(creature_type: str = "fiend") -> dict:
    return enemy(creature_type=creature_type)


# --- #1 the monster half lands on a creature hold_person cannot touch -----

def test_hold_monster_paralyzes_a_fiend() -> None:
    _runtime, engine, instance = new_combat(level=11, enemies=[fiend()])

    result = cast(engine, instance, "spell:hold_monster", 5, ["enemy:goblin-1"], rolls=[1])

    check = check_of(result, "saving_throw")
    assert check["ability"] == "wis"
    assert check["success"] is False
    event_of(result, "condition.applied", condition="paralyzed")

    applied = enemy_conditions(instance)["paralyzed"]
    assert applied["duration"] == "concentration"
    assert applied["concentration_owner"] == "player:gm"
    assert applied["save_repeat"] == {
        "ability": "wis", "dc": spell_save_dc(instance),
    }


# --- #2 the humanoid half refuses the same target -------------------------

def test_hold_person_refuses_the_same_fiend() -> None:
    _runtime, engine, instance = new_combat(level=11, enemies=[fiend()])

    intent = hold_person.validate(
        engine, instance, type="cast_spell", actor_id="player:gm",
        spell_ref="spell:hold_person", slot_level=2, target_ids=["enemy:goblin-1"],
    )

    assert intent["ok"] is False
    assert "creature type" in intent["error"]
    assert "paralyzed" not in enemy_conditions(instance)


# --- #3 a successful save leaves nothing behind --------------------------

def test_hold_monster_does_nothing_on_a_successful_save() -> None:
    _runtime, engine, instance = new_combat(level=11, enemies=[fiend()])

    result = cast(engine, instance, "spell:hold_monster", 5, ["enemy:goblin-1"], rolls=[20])

    assert check_of(result, "saving_throw")["success"] is True
    assert not any(
        event["type"] == "condition.applied" for event in events_of(result)
    )
    assert "paralyzed" not in enemy_conditions(instance)


# --- #4 the repeat save ends the paralysis, not the concentration --------

def test_repeat_save_success_removes_paralyzed_and_keeps_concentration() -> None:
    _runtime, engine, instance = new_combat(level=11, enemies=[fiend()])
    cast(engine, instance, "spell:hold_monster", 5, ["enemy:goblin-1"], rolls=[1])

    result = hold_person.end_turn(engine, instance, "enemy:goblin-1", rolls=[20])

    repeat = check_of(result, "saving_throw")
    assert repeat["repeat_save"] is True
    assert repeat["success"] is True
    removed = event_of(result, "condition.removed", condition="paralyzed")
    assert removed["reason"] == "save_repeat"
    assert "paralyzed" not in enemy_conditions(instance)
    assert canonical(instance)["spellcasting"]["class"]["concentration"] is not None


# --- #5 the higher-level clause is one extra target per slot above 5 -----

def test_hold_monster_upcasts_to_a_second_target() -> None:
    _runtime, engine, instance = new_combat(
        level=11,
        enemies=[fiend("fiend"), enemy("goblin-2", position=9, creature_type="undead")],
    )

    result = cast(
        engine, instance, "spell:hold_monster", 6,
        ["enemy:goblin-1", "enemy:goblin-2"], rolls=[1, 1],
    )

    applied = [
        event for event in events_of(result)
        if event["type"] == "condition.applied" and event.get("condition") == "paralyzed"
    ]
    assert len(applied) == 2
    assert "paralyzed" in enemy_conditions(instance, "goblin-1")
    assert "paralyzed" in enemy_conditions(instance, "goblin-2")
