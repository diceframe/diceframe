"""S0-SP fill: Animal Friendship is the third Charmed spell in `spell_effects`
(the first Beast-only one), sharing the shape of `charm_person`.

The 2024 text fits inside `saving_throw` with no engine change:

* one Beast within 30 feet makes a Wisdom save or has Charmed for 24 hours;
* "If you or one of your allies deals damage to the target, the spell ends"
  is exactly `ends_on_damage: "caster_or_allies"` (S0-SP #1155), and the
  `beast` gate is `target_creature_types`; a second Beast per slot above 1 is
  `upcast_target_count`.

The bard harness already prepares this spell (it sat in PREPARED as the next
candidate), so the casts run through the real sheet/casting path.
"""

from __future__ import annotations

from test_dnd2024_acc3_fills import new_combat

from test_dnd2024_hold_person import (
    cast,
    check_of,
    damage_to,
    enemy,
    enemy_conditions,
    events_of,
    validate,
)

CASTER = "player:gm"
BEAST = "enemy:goblin-1"


def beast(**kwargs) -> dict:
    return enemy(creature_type="beast", **kwargs)


def test_animal_friendship_charms_a_beast_for_a_day() -> None:
    _runtime, engine, instance = new_combat(enemies=[beast()])

    result = cast(engine, instance, "spell:animal_friendship", 1, [BEAST], rolls=[1])

    check = check_of(result, "saving_throw")
    assert check["ability"] == "wis"
    assert check["success"] is False
    applied = enemy_conditions(instance)["charmed"]
    assert applied["duration"] == "24_hour"
    # 2024 Animal Friendship: "If you or one of your allies deals damage to the
    # target, the spell ends" -- the same caster-side rule as the other charms.
    assert applied["ends_on_damage"] == "caster_or_allies"
    assert applied["source_actor_id"] == CASTER
    # Not a concentration spell: nothing but the clock (or caster-side damage)
    # ends it.
    assert not applied.get("concentration_owner")


def test_animal_friendship_refuses_a_non_beast() -> None:
    _runtime, engine, instance = new_combat()

    intent = validate(
        engine, instance, type="cast_spell", actor_id=CASTER,
        spell_ref="spell:animal_friendship", slot_level=1, target_ids=[BEAST],
    )

    assert intent["ok"] is False
    assert "creature type" in intent["error"]
    assert "charmed" not in enemy_conditions(instance)


def test_animal_friendship_upcasts_to_a_second_beast() -> None:
    _runtime, engine, instance = new_combat(
        enemies=[beast(), enemy("goblin-2", position=9, creature_type="beast")],
    )

    refused = validate(
        engine, instance, type="cast_spell", actor_id=CASTER,
        spell_ref="spell:animal_friendship", slot_level=1,
        target_ids=[BEAST, "enemy:goblin-2"],
    )
    assert refused["ok"] is False
    assert "1 to 1" in refused["error"]

    result = cast(
        engine, instance, "spell:animal_friendship", 2,
        [BEAST, "enemy:goblin-2"], rolls=[1, 1],
    )

    applied = [
        event for event in events_of(result)
        if event["type"] == "condition.applied" and event.get("condition") == "charmed"
    ]
    assert len(applied) == 2
    assert "charmed" in enemy_conditions(instance, "goblin-1")
    assert "charmed" in enemy_conditions(instance, "goblin-2")


def test_the_casters_damage_ends_the_friendship() -> None:
    _runtime, engine, instance = new_combat(enemies=[beast()])
    cast(engine, instance, "spell:animal_friendship", 1, [BEAST], rolls=[1])
    assert "charmed" in enemy_conditions(instance)

    result = cast(
        engine, instance, "spell:dissonant_whispers", 1, [BEAST],
        rolls=[1, 1, 1, 1],
    )

    assert damage_to(result, BEAST)["source_actor_id"] == CASTER
    assert "charmed" not in enemy_conditions(instance)
