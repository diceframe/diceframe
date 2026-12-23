"""MC-S2: spellcasting projection rows and the deterministic automatic ladder."""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime

from test_dnd2024_monster_spellcasting import (
    SequenceRng,
    _action,
    _cast,
    _enemy,
    _instance,
    _next_turn,
    _start,
    _state,
)


def _rows(engine, instance, actor_id: str = "gm") -> list[dict]:
    return [
        row for row in engine.available_intents(instance, actor_id)
        if row.get("type") == "spellcasting"
    ]


def test_spellcasting_row_lists_every_spell_with_blockers_and_geometry() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "fireball"},
        {"spell": "hold_monster", "usage_limits": {"per_day": 1}},
        {"spell": "light"},
    ])))

    rows = _rows(engine, instance)

    assert len(rows) == 1
    row = rows[0]
    assert row["action_id"] == "spellcasting"
    assert row["cost"] == "action"
    assert row["save_dc"] == 13
    assert any(target["actor_id"] == "player:gm" for target in row["targets"])
    assert any(target["actor_id"] == "enemy:wyrmling-1" for target in row["targets"])
    spells = {entry["spell_id"]: entry for entry in row["spells"]}
    assert spells["fireball"]["available"] is True
    assert spells["fireball"]["mode"] == "area"
    assert spells["fireball"]["shape"] == "sphere"
    assert spells["fireball"]["area_aim"] == "point"
    assert spells["fireball"]["target_side"] == "enemy"
    assert spells["fireball"]["usage"] is None and spells["fireball"]["remaining"] is None
    assert spells["hold_monster"]["available"] is True
    assert spells["hold_monster"]["usage"] == {"per_day": 1}
    assert spells["hold_monster"]["remaining"] == 1
    assert spells["light"]["available"] is False
    assert spells["light"]["blocked_reason"] == "not_automated"


def test_spent_spell_usage_and_missing_numbers_show_in_the_row() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "hold_monster", "usage_limits": {"per_day": 1}},
    ])))
    _cast(engine, instance, SequenceRng([20]), spell_ref="spell:hold_monster",
          target_ids=["player:gm"])
    _next_turn(engine, instance, "enemy:wyrmling-1")

    row = _rows(engine, instance)[0]
    spell = row["spells"][0]
    assert spell["available"] is False
    assert spell["blocked_reason"] == "usage_spent"
    assert spell["remaining"] == 0

    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(
        [{"spell": "hold_monster"}], save_dc=None,
    )))
    row = _rows(engine, instance)[0]
    assert row["spells"][0]["blocked_reason"] == "missing_save_dc"
    assert "save_dc" not in row or row["save_dc"] is None


def test_automatic_enemy_casts_a_single_target_spell_when_no_attack_exists() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}])))

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "spellcasting"
    assert intent["actor_id"] == "enemy:wyrmling-1"
    assert intent["action_id"] == "spellcasting"
    assert intent["spell_ref"] == "spell:hold_monster"
    assert intent["target_ids"] == ["player:gm"]
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20]))
    assert resolved["ok"] is True, resolved


def _to_grid(instance) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:test", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    combat["spatial_position"] = {
        "player:gm": {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
        "enemy:wyrmling-1": {"x": 9, "y": 7, "footprint": {"w": 1, "h": 1}},
    }


def test_automatic_enemy_prefers_a_safe_area_placement() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "fireball"}])))
    _to_grid(instance)

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "spellcasting"
    assert intent["spell_ref"] == "spell:fireball"
    assert "area_origin" in intent
    # The placement must not include the caster's own cell (9, 7).
    origin = intent["area_origin"]
    assert int(origin["x"]) < 7
    assert int(origin["y"]) < 4
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1] * 24))
    assert resolved["ok"] is True, resolved


def test_automatic_enemy_falls_back_when_no_spell_is_valid() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "light"}])))

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] != "spellcasting"


@pytest.mark.parametrize("spell_ref", ["spell:fireball", "spell:hold_monster"])
def test_projection_metadata_matches_the_player_spell_row_contract(spell_ref: str) -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "fireball"}, {"spell": "hold_monster"},
    ])))
    row = _rows(engine, instance)[0]
    spell = next(entry for entry in row["spells"] if entry["spell_ref"] == spell_ref)
    for key in ("name", "level", "mode", "range", "target_count", "target_side"):
        assert key in spell, (spell_ref, key)
