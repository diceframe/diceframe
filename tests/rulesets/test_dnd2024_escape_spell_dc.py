"""S0-SP zone_cells S4: spell-DC escape — Entangle, Web and Black Tentacles.

Three SRD spells restrain a creature inside an area and let it use its action
for a Strength (Athletics) check against the caster's spell save DC.  The area
model could already apply ``Restrained`` with a static rider DC; this slice adds
the two things the spells need:

* ``escape_dc: "spell"`` on a condition field -- resolved at render time from the
  settlement's source save DC (the caster's spell save DC), never invented here;
* ``escape_checks: ["str"]`` -- narrows the generic Restrained escape (which
  also offers Dexterity/Acrobatics) to the single check the spell text names.

The slice also lands the three declarations themselves: Entangle (on-create
Strength save, others only), Web (enter / turn start Dexterity save, lightly
obscured) and Black Tentacles (3d6 bludgeoning + Restrained, once per turn).
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import terrain
from src.rulesets.dnd2024.combat.effect_items import (
    ORDER_SPELL,
    EffectSource,
    normalize_spell_effect,
    render_effect,
    validate_effect_item,
)
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.environment import query_obscurement_row
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng

from test_dnd2024_combat import (
    _companion,
    _goblin,
    _instance,
    _seed_companion,
    _set_turn,
)

RUNTIME = Dnd2024Runtime()
MIRA = "companion:mira"
GM = "player:gm"
GOBLIN = "enemy:goblin-1"
SECOND = "enemy:goblin-2"
SAVE_DC = 17
CASTER_CELL = (6, 10)
TARGET_CELL = (12, 10)
INSIDE_CELL = (13, 10)
OUTSIDE_CELL = (17, 10)
ORIGIN = {"x": 12.5, "y": 10.5}


def _catalog() -> Dnd2024CombatCatalog:
    return Dnd2024CombatCatalog.from_bundle(RUNTIME.load_bundle("en"))


def _combat(
    spell: str, *, level: int,
    goblin_cells: tuple[tuple[int, int], ...] = (TARGET_CELL,),
    caster_cell: tuple[int, int] = CASTER_CELL,
    rolls: list[int] | None = None,
):
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots={1: 2, 2: 2, 4: 2}, prepared=[spell],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-escape", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**_goblin(), "id": f"goblin-{index + 1}"}
            for index in range(len(goblin_cells))
        ],
    }, SequenceRng([20] + [1] * 80))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:escape", "width": 24, "height": 20, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    positions = {MIRA: caster_cell, GM: (0, 0), **{
        f"enemy:goblin-{index + 1}": cell
        for index, cell in enumerate(goblin_cells)
    }}
    combat["spatial_position"] = {
        actor_id: {"x": cell[0], "y": cell[1], "footprint": {"w": 1, "h": 1}}
        for actor_id, cell in positions.items()
    }
    _set_turn(engine, instance, MIRA)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"cast:{spell}", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": spell, "slot_level": level,
        "area_origin": dict(ORIGIN),
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng(list(rolls or [1] * 400)))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return engine, instance, resolved["event_batch"]["events"]


def _zone(instance) -> tuple[str, dict]:
    zones = ruleset_runtime.state(instance)["combat"]["zones"]
    assert len(zones) == 1, zones
    zone_id, zone = next(iter(zones.items()))
    return zone_id, zone


def _of(events: list[dict], event_type: str, **match) -> list[dict]:
    return [
        event for event in events
        if event["type"] == event_type
        and all(event.get(key) == value for key, value in match.items())
    ]


def _saved(events: list[dict]) -> dict[str, bool]:
    return {
        str(event["actor_id"]): bool(event.get("success"))
        for event in events
        if event["type"] == "check.resolved" and str(event.get("kind")) == "saving_throw"
    }


def _restrained(events: list[dict]) -> dict[str, dict]:
    return {
        str(event["target_id"]): event
        for event in events
        if event["type"] == "condition.applied"
        and str(event.get("condition")) == "restrained"
    }


def _hit(events: list[dict]) -> list[tuple[str, int, str, int]]:
    return [
        (event["target_id"], int(event["amount"]),
         str(event.get("damage_type") or ""), len(event.get("rolls") or []))
        for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    ]


def _end_turn(engine, instance, *, rolls: list[int] | None = None):
    state = ruleset_runtime.state(instance)
    combat = state["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    result = engine.resolve_intent(instance, {
        "intent_id": f"end:{actor}:{state['version']}", "type": "end_turn",
        "submitted_by": "gm", "actor_id": actor,
        "expected_version": state["version"],
    }, SequenceRng(list(rolls or [])))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return actor, result["event_batch"]["events"]


def _reach_turn_start(
    engine, instance, target: str, *, rolls: list[int] | None = None,
) -> list[dict]:
    for _ in range(12):
        actor, events = _end_turn(engine, instance, rolls=rolls)
        state = ruleset_runtime.state(instance)
        combat = state["combat"]
        next_actor = str(combat["initiative"][int(combat["turn_index"])])
        if next_actor == target and actor != target:
            return events
    raise AssertionError(f"turn start of {target} never happened")


def _escape(engine, instance, *, actor_id: str, condition: str, check: str,
            rolls: list[int]):
    state = ruleset_runtime.state(instance)
    return engine.resolve_intent(instance, {
        "intent_id": f"escape:{actor_id}:{state['version']}", "type": "escape",
        "submitted_by": "gm", "actor_id": actor_id,
        "condition": condition, "check": check,
        "expected_version": state["version"],
    }, SequenceRng(list(rolls)))


# --- declarations -------------------------------------------------------------


def test_entangle_declaration_matches_the_spell_text() -> None:
    effect = _catalog().spell_effects["entangle"]
    assert effect["mode"] == "area"
    assert effect["shape"] == "cube" and effect["size_ft"] == 20
    assert effect["range_kind"] == "feet" and effect["range"] == 90
    assert effect["concentration"] is True and effect["duration_rounds"] == 10
    assert effect["difficult_terrain"] is True
    assert "level" not in effect
    assert effect["settlements"] == [{
        "at": "on_create", "subject": "others", "save": "str",
        "effect_items": [{
            "condition": {
                "code": "restrained", "escape_dc": "spell",
                "escape_checks": ["str"],
            },
            "lifetime": {"duration": "concentration"},
        }],
    }]


def test_web_declaration_matches_the_spell_text() -> None:
    effect = _catalog().spell_effects["web"]
    assert effect["shape"] == "cube" and effect["size_ft"] == 20
    assert effect["range_kind"] == "feet" and effect["range"] == 60
    assert effect["level"] == "lightly"
    assert effect["difficult_terrain"] is True
    assert effect["concentration"] is True and effect["duration_rounds"] == 600
    rules = {rule["at"]: rule for rule in effect["settlements"]}
    assert set(rules) == {"enter", "holder_turn_start"}
    for rule in rules.values():
        assert rule["subject"] == "all" and rule["save"] == "dex"
        assert rule["effect_items"] == [{
            "condition": {
                "code": "restrained", "escape_dc": "spell",
                "escape_checks": ["str"], "while_in_zone": True,
            },
            "lifetime": {"duration": "concentration"},
        }]


def test_black_tentacles_declaration_matches_the_spell_text() -> None:
    effect = _catalog().spell_effects["black_tentacles"]
    assert effect["shape"] == "cube" and effect["size_ft"] == 20
    assert effect["range_kind"] == "feet" and effect["range"] == 90
    assert effect["difficult_terrain"] is True
    assert effect["concentration"] is True and effect["duration_rounds"] == 10
    assert effect["once_per_turn"] is True
    assert "level" not in effect
    rules = {rule["at"]: rule for rule in effect["settlements"]}
    assert set(rules) == {"on_create", "enter", "holder_turn_end"}
    for rule in rules.values():
        assert rule["subject"] == "all" and rule["save"] == "str"
        assert rule["effect_items"] == [
            {"damage": {"dice": "3d6", "type": "bludgeoning",
                        "shared_roll": True}},
            {"condition": {
                "code": "restrained", "escape_dc": "spell",
                "escape_checks": ["str"],
            }, "lifetime": {"duration": "concentration"}},
        ]
    _, items = normalize_spell_effect(effect)
    area = next(item["area"] for item in items if "area" in item)
    assert area["once_per_turn"] is True


# --- Entangle: on-create, others only, spell-DC escape -----------------------


def test_entangle_restrains_others_in_the_area_but_not_the_caster() -> None:
    engine, instance, events = _combat(
        "spell:entangle", level=1,
        goblin_cells=(INSIDE_CELL,), caster_cell=TARGET_CELL,
    )
    combat = ruleset_runtime.state(instance)["combat"]
    assert _saved(events) == {GOBLIN: False}
    applied = _restrained(events)
    assert set(applied) == {GOBLIN}, "subject others keeps the caster out"
    assert applied[GOBLIN]["escape_dc"] == SAVE_DC
    assert applied[GOBLIN]["escape_checks"] == ["str"]
    assert applied[GOBLIN]["concentration_owner"] == MIRA
    assert applied[GOBLIN]["source_spell_ref"] == "spell:entangle"
    assert terrain.cell_is_difficult(combat, INSIDE_CELL) is True
    assert terrain.cell_is_difficult(combat, CASTER_CELL) is False


def test_entangle_escape_offers_only_strength_athletics_and_uses_spell_dc() -> None:
    engine, instance, _ = _combat("spell:entangle", level=1)
    _reach_turn_start(engine, instance, GOBLIN)

    listed = [
        item for item in engine.available_intents(instance, "gm")
        if item["type"] == "escape" and item["condition"] == "restrained"
    ]
    assert len(listed) == 1, listed
    assert listed[0]["escape_dc"] == SAVE_DC
    assert [row["ability"] for row in listed[0]["checks"]] == ["str"]
    assert listed[0]["cost"] == "action"

    refused = _escape(
        engine, instance, actor_id=GOBLIN, condition="restrained", check="dex",
        rolls=[20],
    )
    assert refused["ok"] is False
    assert "declared abilities" in refused["error"]

    allowed = _escape(
        engine, instance, actor_id=GOBLIN, condition="restrained", check="str",
        rolls=[20],
    )
    assert allowed["ok"] is True, allowed
    applied = engine.apply_batch(instance, allowed["event_batch"])
    assert applied["applied"] is True, applied
    check = next(
        row for row in allowed["event_batch"]["events"]
        if row.get("kind") == "escape"
    )
    assert check["target"] == SAVE_DC
    assert check["skill"] == "athletics"
    assert check["success"] is True
    assert any(
        row["type"] == "condition.removed" and row.get("condition") == "restrained"
        for row in allowed["event_batch"]["events"]
    )
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 0


# --- Web: turn start / enter, lightly obscured, difficult terrain ------------


def test_web_restrains_at_turn_start_and_sets_the_ground() -> None:
    engine, instance, cast_events = _combat("spell:web", level=2)
    assert not _restrained(cast_events)
    combat = ruleset_runtime.state(instance)["combat"]
    zone_id, zone = _zone(instance)
    assert zone["level"] == "lightly" and zone["difficult_terrain"] is True
    assert query_obscurement_row(combat, GOBLIN)["level"] == "lightly"
    assert query_obscurement_row(combat, MIRA)["level"] == "none"
    assert terrain.cell_is_difficult(combat, TARGET_CELL) is True

    events = _reach_turn_start(engine, instance, GOBLIN, rolls=[1] * 50)
    assert _of(events, "dnd2024.zone.settled", boundary="holder_turn_start")
    assert _saved(events) == {GOBLIN: False}
    applied = _restrained(events)
    assert set(applied) == {GOBLIN}
    assert applied[GOBLIN]["escape_dc"] == SAVE_DC
    assert applied[GOBLIN]["escape_checks"] == ["str"]
    assert applied[GOBLIN]["concentration_owner"] == MIRA
    # "as long as it remains in the webs"：实例记住是哪片网锁住它。
    assert applied[GOBLIN]["zone_id"] == zone_id


def test_web_restrains_a_creature_walking_in() -> None:
    engine, instance, cast_events = _combat(
        "spell:web", level=2, goblin_cells=(TARGET_CELL, OUTSIDE_CELL),
    )
    assert not _restrained(cast_events)
    _set_turn(engine, instance, SECOND)
    state = ruleset_runtime.state(instance)
    moved = engine.resolve_intent(instance, {
        "intent_id": "walk-web", "type": "move", "submitted_by": "gm",
        "actor_id": SECOND,
        "target_cell": {"x": INSIDE_CELL[0], "y": INSIDE_CELL[1]},
        "expected_version": state["version"],
    }, SequenceRng([1] * 100))
    assert moved["ok"] is True, moved
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True
    events = moved["event_batch"]["events"]
    assert _of(events, "dnd2024.zone.settled", boundary="enter")
    assert _saved(events) == {SECOND: False}
    applied = _restrained(events)
    assert set(applied) == {SECOND}
    assert applied[SECOND]["escape_dc"] == SAVE_DC
    assert applied[SECOND]["escape_checks"] == ["str"]


def _shove(engine, instance, *, actor_id: str, target_id: str, rolls: list[int]):
    state = ruleset_runtime.state(instance)
    return engine.resolve_intent(instance, {
        "intent_id": f"shove:{actor_id}:{state['version']}", "type": "attack",
        "submitted_by": "gm", "actor_id": actor_id, "target_id": target_id,
        "weapon_ref": "unarmed_strike", "unarmed_option": "shove",
        "shove_effect": "push", "expected_version": state["version"],
    }, SequenceRng(list(rolls)))


def test_leaving_the_web_ends_the_restraint() -> None:
    """SRD: Restrained "as long as it remains in the webs" -- a shove out ends it."""

    # Mira stands at (11,10), inside the cube on the far side of the goblin at
    # (10,10), so the shove pushes it west out of the webs.
    engine, instance, _ = _combat(
        "spell:web", level=2, goblin_cells=((10, 10),),
        caster_cell=(11, 10),
    )
    _reach_turn_start(engine, instance, GOBLIN, rolls=[1] * 50)
    combat = ruleset_runtime.state(instance)["combat"]
    assert "restrained" in engine._actor_view(instance, combat, GOBLIN)["conditions"]

    # Round 2: Mira saves against the webs she stands in and shoves the goblin.
    mira_turn = _reach_turn_start(engine, instance, MIRA, rolls=[20] * 50)
    assert not _restrained(mira_turn), "Mira saved on her turn start"

    shoved = _shove(
        engine, instance, actor_id=MIRA, target_id=GOBLIN, rolls=[15, 1],
    )
    assert shoved["ok"] is True, shoved
    assert engine.apply_batch(instance, shoved["event_batch"])["applied"] is True
    events = shoved["event_batch"]["events"]
    moved = _of(events, "dnd2024.position.changed", actor_id=GOBLIN)
    assert moved and moved[0]["forced"] is True
    after_state = ruleset_runtime.state(instance)
    assert after_state["combat"]["spatial_position"][GOBLIN]["x"] == 9
    removed = _of(events, "condition.removed", target_id=GOBLIN)
    assert [row["condition"] for row in removed] == ["restrained"]
    assert removed[0]["reason"] == "left_zone"
    after = engine._actor_view(
        instance, after_state["combat"], GOBLIN,
    )
    assert "restrained" not in after["conditions"]


def test_leaving_an_entangle_area_keeps_the_restraint() -> None:
    """Entangle is not "while in the area": the condition outlives the creature
    being shoved out, so the exit cleanup must not touch it."""

    engine, instance, events = _combat(
        "spell:entangle", level=1, goblin_cells=((10, 10),),
        caster_cell=(11, 10),
    )
    assert set(_restrained(events)) == {GOBLIN}
    _reach_turn_start(engine, instance, GOBLIN, rolls=[20] * 50)
    _reach_turn_start(engine, instance, MIRA, rolls=[20] * 50)

    shoved = _shove(
        engine, instance, actor_id=MIRA, target_id=GOBLIN, rolls=[15, 1],
    )
    assert shoved["ok"] is True, shoved
    assert engine.apply_batch(instance, shoved["event_batch"])["applied"] is True
    events = shoved["event_batch"]["events"]
    moved = _of(events, "dnd2024.position.changed", actor_id=GOBLIN)
    assert moved and moved[0]["forced"] is True
    after_state = ruleset_runtime.state(instance)
    assert after_state["combat"]["spatial_position"][GOBLIN]["x"] == 9
    assert not _of(events, "condition.removed", target_id=GOBLIN)
    after = engine._actor_view(
        instance, ruleset_runtime.state(instance)["combat"], GOBLIN,
    )
    assert "restrained" in after["conditions"]


def test_expiring_the_web_ends_concentration_and_frees_the_restrained() -> None:
    engine, instance, _ = _combat("spell:web", level=2)
    _reach_turn_start(engine, instance, GOBLIN, rolls=[1] * 50)
    _, zone = _zone(instance)
    combat = ruleset_runtime.state(instance)["combat"]
    assert "restrained" in engine._actor_view(instance, combat, GOBLIN)["conditions"]

    # Pull the deadline to now: the next intent boundary ends the zone.
    zone["expires_at_round"] = int(combat.get("round", 1) or 1)
    _, ended = _end_turn(engine, instance)
    assert _of(ended, "dnd2024.zone.removed", reason="expired")
    concentration = _of(ended, "dnd2024.concentration.ended", actor_id=MIRA)
    assert len(concentration) == 1
    assert concentration[0]["reason"] == "zone_expired"

    state = ruleset_runtime.state(instance)
    assert state["combat"]["zones"] == {}
    assert "restrained" not in engine._actor_view(
        instance, state["combat"], GOBLIN,
    )["conditions"]
    mira = state["party"]["companions"]["mira"]["ruleset_character"]
    assert mira["spellcasting"]["class"]["concentration"] is None


# --- Black Tentacles: damage + restrained, no half on a success --------------


def test_black_tentacles_deals_3d6_and_restrains_on_a_failed_save() -> None:
    _, instance, events = _combat("spell:black_tentacles", level=4)
    assert _saved(events) == {GOBLIN: False}
    assert _hit(events) == [(GOBLIN, 3, "bludgeoning", 3)]
    applied = _restrained(events)
    assert set(applied) == {GOBLIN}
    assert applied[GOBLIN]["escape_dc"] == SAVE_DC
    assert applied[GOBLIN]["escape_checks"] == ["str"]
    assert applied[GOBLIN]["concentration_owner"] == MIRA


def test_black_tentacles_successful_save_takes_no_damage_and_stays_free() -> None:
    _, _, events = _combat(
        "spell:black_tentacles", level=4, rolls=[1, 1, 1, 20],
    )
    assert _saved(events) == {GOBLIN: True}
    assert _hit(events) == []
    assert _restrained(events) == {}


# --- load-time refusal of the new condition fields ---------------------------


def _condition_item(condition: dict) -> dict:
    return {"condition": condition}


def test_escape_dc_accepts_spell_and_a_legal_integer() -> None:
    validate_effect_item(
        _condition_item({"code": "restrained", "escape_dc": "spell"}),
        "spell:test",
    )
    validate_effect_item(
        _condition_item({"code": "restrained", "escape_dc": 15}),
        "spell:test",
    )


@pytest.mark.parametrize("value", [0, 31, True, "caster", 12.5])
def test_escape_dc_rejects_anything_else(value) -> None:
    with pytest.raises(CombatIntentError, match="escape_dc must be 1..30 or 'spell'"):
        validate_effect_item(
            _condition_item({"code": "restrained", "escape_dc": value}),
            "spell:test",
        )


@pytest.mark.parametrize("checks", [[], ["strength"], "str", ["str", "con"]])
def test_escape_checks_requires_a_non_empty_list_of_abilities(checks) -> None:
    if checks == ["str", "con"]:
        validate_effect_item(
            _condition_item({"code": "restrained", "escape_checks": checks}),
            "spell:test",
        )
        return
    with pytest.raises(CombatIntentError, match="escape_checks is invalid"):
        validate_effect_item(
            _condition_item({"code": "restrained", "escape_checks": checks}),
            "spell:test",
        )


def test_escape_dc_spell_without_a_source_dc_is_refused_at_render() -> None:
    source = EffectSource(ref="spell:test", order=ORDER_SPELL, save_dc=None)
    with pytest.raises(CombatIntentError, match="needs a source save DC"):
        render_effect(
            _condition_item({"code": "restrained", "escape_dc": "spell"}),
            target_id=GOBLIN, source_actor_id=MIRA, source=source,
        )


@pytest.mark.parametrize("value", [1, "yes", None])
def test_while_in_zone_must_be_a_boolean(value) -> None:
    with pytest.raises(CombatIntentError, match="while_in_zone must be a boolean"):
        validate_effect_item(
            _condition_item({"code": "restrained", "while_in_zone": value}),
            "spell:test",
        )


@pytest.mark.parametrize("value", [True, False])
def test_while_in_zone_accepts_a_boolean(value: bool) -> None:
    validate_effect_item(
        _condition_item({"code": "restrained", "while_in_zone": value}),
        "spell:test",
    )


def test_a_zone_bound_condition_carries_the_zone_id_of_its_source() -> None:
    source = EffectSource(
        ref="spell:web", order=ORDER_SPELL, save_dc=SAVE_DC,
        extra=(("zone_id", "zone:web"),),
    )
    events = render_effect(
        _condition_item({
            "code": "restrained", "escape_dc": "spell", "while_in_zone": True,
        }),
        target_id=GOBLIN, source_actor_id=MIRA, source=source,
    )
    applied = next(
        event for event in events if event["type"] == "condition.applied"
    )
    assert applied["zone_id"] == "zone:web"
