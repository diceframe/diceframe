"""MC-S2: spellcasting projection rows and the deterministic automatic ladder."""

from __future__ import annotations

import pytest

from test_dnd2024_monster_spellcasting import (
    SequenceRng,
    _action,
    _cast,
    _enemy,
    _events,
    _instance,
    _next_turn,
    _start,
    _state,
)

BOARD = {
    "id": "scene:test", "width": 12, "height": 9, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}


def _footprint(x: int, y: int) -> dict:
    return {"x": x, "y": y, "footprint": {"w": 1, "h": 1}}


def _start_grid(
    engine, instance, enemies: list[dict], positions: dict[str, dict],
    *, rolls: list[int],
) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": "start-grid", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm", "enemies": enemies,
        "board": dict(BOARD), "spatial_positions": positions,
    }, SequenceRng(rolls))


def _rows(engine, instance, actor_id: str = "gm") -> list[dict]:
    return [
        row for row in engine.available_intents(instance, actor_id)
        if row.get("type") == "spellcasting"
    ]


def _resolve_apply(engine, instance, intent: dict, rng) -> dict:
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]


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


def test_bonus_action_row_stays_visible_with_blocked_reason_when_spent() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(
        [{"spell": "sacred_flame"}], cost="bonus_action",
        action_id="spellcasting-bonus", name="Quick Spellcasting",
    )))
    row = _rows(engine, instance)[0]
    assert row["cost"] == "bonus_action"
    assert row["spells"][0]["available"] is True

    _cast(engine, instance, SequenceRng([1, 1]),
          spell_ref="spell:sacred_flame", target_ids=["player:gm"],
          action_id="spellcasting-bonus")

    row = _rows(engine, instance)[0]
    assert row["action_id"] == "spellcasting-bonus"
    spell = row["spells"][0]
    assert spell["available"] is False
    assert spell["blocked_reason"] == "bonus_action_spent"


def test_projection_target_count_uses_statblock_cr() -> None:
    engine, instance = _instance(level=5)
    _start(engine, instance, _enemy(
        _action([{"spell": "eldritch_blast"}], attack_bonus=5), cr="5",
    ))
    row = _rows(engine, instance)[0]
    assert row["spells"][0]["target_count"] == 2


def test_automatic_enemy_casts_a_single_target_spell_when_no_attack_exists() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}])))
    assert _state(instance)["position_mode"] == "theater"

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "spellcasting"
    assert intent["actor_id"] == "enemy:wyrmling-1"
    assert intent["action_id"] == "spellcasting"
    assert intent["spell_ref"] == "spell:hold_monster"
    assert intent["target_ids"] == ["player:gm"]
    assert "area_origin" not in intent
    _resolve_apply(engine, instance, intent, SequenceRng([20]))


def test_automatic_enemy_prefers_a_safe_area_placement() -> None:
    engine, instance = _instance()
    _start_grid(
        engine, instance,
        [_enemy(_action([{"spell": "fireball"}]))],
        {"player:gm": _footprint(1, 1), "enemy:wyrmling-1": _footprint(9, 7)},
        rolls=[1, 20],
    )

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "spellcasting"
    assert intent["spell_ref"] == "spell:fireball"
    assert "area_origin" in intent
    # The placement must not include the caster's own cell (9, 7).
    origin = intent["area_origin"]
    assert int(origin["x"]) < 7
    assert int(origin["y"]) < 4
    _resolve_apply(engine, instance, intent, SequenceRng([1] * 24))


def test_automatic_enemy_skips_utility_and_obscuring_spells() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "darkness"}, {"spell": "fog_cloud"}, {"spell": "dispel_magic"},
    ])))
    intent = engine.next_automatic_intent(instance)
    assert intent is not None
    assert intent["type"] != "spellcasting"

    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "darkness"}, {"spell": "fog_cloud"},
        {"spell": "dispel_magic"}, {"spell": "sacred_flame"},
    ])))
    intent = engine.next_automatic_intent(instance)
    assert intent is not None
    assert intent["type"] == "spellcasting"
    assert intent["spell_ref"] == "spell:sacred_flame"


def test_automatic_enemy_does_not_recast_its_active_concentration_spell() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "mind_spike"}, {"spell": "sacred_flame"},
    ])))
    first = engine.next_automatic_intent(instance)
    assert first is not None and first["spell_ref"] == "spell:mind_spike"
    _resolve_apply(engine, instance, first, SequenceRng([1, 1, 1, 1]))
    assert _state(instance)["enemies"]["wyrmling-1"]["concentration"]["spell_ref"] == (
        "spell:mind_spike"
    )
    _next_turn(engine, instance, "enemy:wyrmling-1")

    second = engine.next_automatic_intent(instance)

    assert second is not None
    assert second["type"] == "spellcasting"
    assert second["spell_ref"] == "spell:sacred_flame"


def test_automatic_dryad_does_not_repeat_charm_monster_on_a_charmed_target() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "animal_friendship"},
        {"spell": "charm_monster"},
        {"spell": "druidcraft"},
        {"spell": "entangle", "usage_limits": {"per_day": 1}},
        {"spell": "pass_without_trace", "usage_limits": {"per_day": 1}},
    ], save_dc=14)))
    first = engine.next_automatic_intent(instance)
    assert first is not None and first["spell_ref"] == "spell:charm_monster"
    _resolve_apply(engine, instance, first, SequenceRng([1]))
    assert "charmed" in (
        engine._actor_view(instance, _state(instance), "player:gm").get("conditions") or {}
    )
    _next_turn(engine, instance, "enemy:wyrmling-1")

    second = engine.next_automatic_intent(instance)

    assert second is not None
    assert second["type"] != "spellcasting"


def test_automatic_enemy_skips_chosen_subject_area_spell() -> None:
    engine, instance = _instance()
    _start_grid(
        engine, instance,
        [_enemy(_action([{"spell": "sleep"}]))],
        {"player:gm": _footprint(2, 2), "enemy:wyrmling-1": _footprint(9, 7)},
        rolls=[1, 20],
    )

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] != "spellcasting"


def test_automatic_enemy_avoids_an_area_point_covering_an_ally() -> None:
    engine, instance = _instance(level=2)
    caster = _enemy(_action([{"spell": "fireball"}]))
    ally = {**_enemy(_action([{"spell": "fireball"}])), "id": "wyrmling-2"}
    _start_grid(
        engine, instance, [caster, ally],
        {
            "player:gm": _footprint(2, 2),
            "enemy:wyrmling-1": _footprint(9, 7),
            "enemy:wyrmling-2": _footprint(3, 2),
        },
        rolls=[1, 20, 1],
    )

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] != "spellcasting"


def test_automatic_enemy_no_cast_when_action_is_spent() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}])))
    _cast(engine, instance, SequenceRng([20]), spell_ref="spell:hold_monster",
          target_ids=["player:gm"])
    assert _state(instance)["economy"]["action"] == 0

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] != "spellcasting"


def test_automatic_enemy_uses_a_bonus_action_spell_when_action_is_spent() -> None:
    engine, instance = _instance()
    enemy = _enemy(_action([{"spell": "hold_monster"}]))
    enemy["actions"].append(_action(
        [{"spell": "sacred_flame"}], cost="bonus_action",
        action_id="spellcasting-bonus", name="Quick Spellcasting",
    ))
    _start(engine, instance, enemy)
    _cast(engine, instance, SequenceRng([1]), spell_ref="spell:hold_monster",
          target_ids=["player:gm"])
    assert _state(instance)["economy"]["action"] == 0

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "spellcasting"
    assert intent["action_id"] == "spellcasting-bonus"
    assert intent["spell_ref"] == "spell:sacred_flame"


def test_automatic_enemy_skips_bonus_action_spell_when_bonus_action_spent() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(
        [{"spell": "sacred_flame"}], cost="bonus_action",
        action_id="spellcasting-bonus", name="Quick Spellcasting",
    )))
    first = engine.next_automatic_intent(instance)
    assert first is not None
    assert first["type"] == "spellcasting"
    _resolve_apply(engine, instance, first, SequenceRng([1, 1]))
    assert _state(instance)["economy"]["bonus_action"] == 0

    second = engine.next_automatic_intent(instance)

    assert second is not None
    assert second["type"] != "spellcasting"


def test_automatic_enemy_grid_placement_hits_the_most_hostiles() -> None:
    engine, instance = _instance(ally=True)
    _start_grid(
        engine, instance,
        [_enemy(_action([{"spell": "shatter"}]))],
        {
            "player:gm": _footprint(2, 2),
            "player:ally": _footprint(5, 2),
            "enemy:wyrmling-1": _footprint(9, 7),
        },
        rolls=[1, 1, 20],
    )

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "spellcasting"
    assert intent["spell_ref"] == "spell:shatter"
    batch = _resolve_apply(engine, instance, intent, SequenceRng([1] * 30))
    saves = {
        str(event["actor_id"]) for event in batch["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
    }
    assert saves == {"player:gm", "player:ally"}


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
