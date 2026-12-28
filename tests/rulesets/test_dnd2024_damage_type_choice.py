"""Cast-time damage type choice: projection, validation and resolution."""

from __future__ import annotations

import pytest

from dnd2024_monk_common import SequenceRng
from test_dnd2024_die_manipulation import (
    WIZARD_ABILITIES,
    WIZARD_SKILLS,
    _build_sheet,
    cast_result,
    damage_to,
    enemy,
    grant,
    grant_cantrip,
    new_combat,
)
from test_dnd2024_monster_legendary_actions import (
    _enemy as _legendary_enemy,
    _instance as _legendary_instance,
    _la_intent,
    _open_window,
    _spell_option,
    _start as _legendary_start,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from test_dnd2024_monster_spellcasting import (
    _action,
    _cast,
    _enemy,
    _instance as _monster_instance,
    _start,
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _wizard_combat(runtime, *, enemies: list[dict] | None = None):
    sheet = _build_sheet(
        runtime, "class:wizard", WIZARD_SKILLS, "equipment_package:wizard_a",
        WIZARD_ABILITIES, 14,
    )
    engine, instance = new_combat(
        runtime, sheet,
        enemies=enemies or [enemy("goblin-1", position=30, hp=100)],
    )
    grant(instance, "spell:chromatic_orb")
    grant_cantrip(instance, "spell:sorcerous_burst")
    return engine, instance


def _spell_rows(engine, instance, uid: str = "gm") -> dict[str, dict]:
    action = next(
        row for row in engine.available_intents(instance, uid)
        if row["type"] == "cast_spell"
    )
    return {row["spell_ref"]: row for row in action["spells"]}


def test_available_spell_rows_project_damage_type_choice(runtime) -> None:
    engine, instance = _wizard_combat(runtime)
    rows = _spell_rows(engine, instance)
    assert rows["spell:chromatic_orb"]["damage_type_choice"] == [
        "acid", "cold", "fire", "lightning", "poison", "thunder",
    ]
    assert rows["spell:sorcerous_burst"]["damage_type_choice"] == [
        "acid", "cold", "fire", "lightning", "poison", "psychic", "thunder",
    ]
    # Spells without a choice do not grow the field.
    assert "damage_type_choice" not in rows["spell:fire_bolt"]


def test_cast_requires_and_applies_the_chosen_damage_type(runtime) -> None:
    engine, instance = _wizard_combat(runtime)
    missing, _ = cast_result(
        engine, instance, "spell:chromatic_orb", 1, ["enemy:goblin-1"],
        rolls=[15],
    )
    assert missing["ok"] is False
    assert missing["error"] == "spell damage_type choice is required"

    wrong, _ = cast_result(
        engine, instance, "spell:chromatic_orb", 1, ["enemy:goblin-1"],
        rolls=[15], damage_type="force",
    )
    assert wrong["ok"] is False
    assert wrong["error"] == "spell damage_type choice is required"

    fire_hit, _ = cast_result(
        engine, instance, "spell:chromatic_orb", 1, ["enemy:goblin-1"],
        rolls=[15], damage_type="fire",
    )
    assert fire_hit["ok"] is True, fire_hit
    assert damage_to(fire_hit, "enemy:goblin-1")["damage_type"] == "fire"

    burst_missing, _ = cast_result(
        engine, instance, "spell:sorcerous_burst", 0, ["enemy:goblin-1"],
        rolls=[15],
    )
    assert burst_missing["ok"] is False
    assert burst_missing["error"] == "spell damage_type choice is required"

    burst_hit, _ = cast_result(
        engine, instance, "spell:sorcerous_burst", 0, ["enemy:goblin-1"],
        rolls=[15], damage_type="thunder",
    )
    assert burst_hit["ok"] is True, burst_hit
    assert damage_to(burst_hit, "enemy:goblin-1")["damage_type"] == "thunder"


def test_chosen_damage_type_drives_resistance(runtime) -> None:
    resistant = enemy("goblin-1", position=30, hp=100)
    resistant["resist_damage_types"] = ["fire"]

    engine, instance = _wizard_combat(runtime, enemies=[resistant])
    fire_hit, _ = cast_result(
        engine, instance, "spell:chromatic_orb", 1, ["enemy:goblin-1"],
        rolls=[15, 5, 5, 5], damage_type="fire",
    )
    assert fire_hit["ok"] is True, fire_hit
    fire_damage = damage_to(fire_hit, "enemy:goblin-1")
    assert fire_damage["damage_type"] == "fire"
    assert fire_damage.get("resisted") is True

    engine2, instance2 = _wizard_combat(runtime, enemies=[resistant])
    cold_hit, _ = cast_result(
        engine2, instance2, "spell:chromatic_orb", 1, ["enemy:goblin-1"],
        rolls=[15, 5, 5, 5], damage_type="cold",
    )
    assert cold_hit["ok"] is True, cold_hit
    cold_damage = damage_to(cold_hit, "enemy:goblin-1")
    assert cold_damage["damage_type"] == "cold"
    assert not cold_damage.get("resisted")


def test_enemy_spellcasting_row_projects_and_requires_damage_type() -> None:
    engine, instance = _monster_instance()
    _start(engine, instance, _enemy(_action(
        [{"spell": "chromatic_orb"}], save_dc=None, attack_bonus=5,
    )))
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "spellcasting"
    ]
    assert len(rows) == 1
    spell = next(row for row in rows[0]["spells"] if row["spell_id"] == "chromatic_orb")
    assert spell["damage_type_choice"] == [
        "acid", "cold", "fire", "lightning", "poison", "thunder",
    ]

    rejected = engine.validate_intent(instance, {
        "intent_id": "enemy-orb-missing-type",
        "type": "spellcasting",
        "expected_version": int(rows[0]["expected_version"]),
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "action_id": "spellcasting", "spell_ref": "spell:chromatic_orb",
        "target_ids": ["player:gm"],
    })
    assert rejected["ok"] is False
    assert rejected["error"] == "spell damage_type choice is required"

    events = _cast(
        engine, instance, SequenceRng([20, 20]), spell_ref="spell:chromatic_orb",
        target_ids=["player:gm"], extra={"damage_type": "cold"},
    )
    damage = next(
        event for event in events
        if event["type"] == "resource.changed" and event.get("target_id") == "player:gm"
    )
    assert damage["damage_type"] == "cold"


def test_legendary_spellcasting_row_projects_damage_type_choice() -> None:
    engine, instance, _ = _legendary_instance()
    _legendary_start(engine, instance, [_legendary_enemy(options=[
        _spell_option(
            option_id="orb", spell="chromatic_orb", save_dc=None, attack_bonus=5,
        ),
    ])])
    _open_window(engine, instance)
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    orb = next(row for row in rows if row["option_id"] == "orb")
    assert orb["effect_kind"] == "spellcasting"
    assert orb["damage_type_choice"] == [
        "acid", "cold", "fire", "lightning", "poison", "thunder",
    ]

    token = _la_intent(
        instance, option_id="orb", target_id=None,
        extra={"target_ids": ["player:gm"]},
        intent_id="la-orb-missing-type",
    )
    rejected = engine.validate_intent(instance, token)
    assert rejected["ok"] is False
    assert rejected["error"] == "spell damage_type choice is required"

    token["intent_id"] = "la-orb-cold"
    token["damage_type"] = "cold"
    accepted = engine.validate_intent(instance, token)
    assert accepted["ok"] is True, accepted
