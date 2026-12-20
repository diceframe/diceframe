"""Dimension Door (S0-MV S3): a declared teleport with companions and a failed arrival.

The teleport plan is declaration-driven: ``misty_step`` only carries the caster
and refuses an occupied cell, while ``dimension_door`` may carry one willing
creature that lands within 5 feet of the destination and, when any traveller
would arrive on an occupied space, deals 4d6 Force damage to every traveller
and leaves all of them where they stood.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import teleport
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
    _check_mode_shape,
)
from src.rulesets.dnd2024.combat.effect_items import normalize_spell_effect
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
    monk_instance,
)

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
ALLY = "player:ally"
ENEMY = "enemy:goblin-1"
BOARD = {
    "id": "scene:chapel",
    "width": 12,
    "height": 9,
    "cell_size": 5,
    "distance_metric": "dnd2024",
    "walls": [],
}
CANTRIPS = ["spell:light", "spell:mage_hand", "spell:ray_of_frost", "spell:fire_bolt"]
# Ordered by spell level: every level's spellbook minimum prefix stays inside
# that level's maximum spell level. dimension_door is the 17th entry so it
# only enters the spellbook from level 7 (the first level with 4th-level
# spells and an 18-entry minimum).
BASE_SPELLBOOK = [
    "spell:detect_magic",
    "spell:mage_armor",
    "spell:magic_missile",
    "spell:shield",
    "spell:thunderwave",
    "spell:false_life",
    "spell:charm_person",
    "spell:sleep",
    "spell:burning_hands",
    "spell:misty_step",
    "spell:hold_person",
    "spell:invisibility",
    "spell:blur",
    "spell:fireball",
    "spell:fly",
    "spell:slow",
    "spell:dimension_door",
    "spell:polymorph",
]


def _wizard_choices(runtime: Dnd2024Runtime, level: int) -> dict:
    requirements = Dnd2024SpellSelection(runtime.load_bundle("en")).requirements(
        "class:wizard", level
    )
    spellbook = BASE_SPELLBOOK[: requirements["spellbook_minimum"]]
    count = requirements["prepared_spell_count"]
    if level >= 7:
        prepared = [
            *BASE_SPELLBOOK[: count - 2],
            "spell:misty_step",
            "spell:dimension_door",
        ]
    elif level >= 3:
        prepared = [*BASE_SPELLBOOK[: count - 1], "spell:misty_step"]
    else:
        prepared = BASE_SPELLBOOK[:count]
    assert set(prepared).issubset(spellbook)
    return {
        "cantrip_refs": CANTRIPS[: requirements["cantrip_count"]],
        "prepared_spell_refs": prepared,
        "spellbook_refs": spellbook,
    }


def _wizard_sheet(runtime: Dnd2024Runtime, *, level: int = 7) -> dict:
    draft = monk_draft(runtime)
    draft.update(
        class_ref="class:wizard",
        class_skill_refs=["skill:arcana", "skill:history"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:wizard_a",
        base_abilities={
            "str": 8, "dex": 12, "con": 13, "int": 15, "wis": 14, "cha": 10,
        },
        class_spell_choices=_wizard_choices(runtime, 1),
    )
    sheet = runtime.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < level:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = runtime.preview_advancement(None, sheet, {})
        choices = advancement_choices(preview)
        choices["class_spell_choices"] = _wizard_choices(runtime, next_level)
        preview = runtime.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, choices)
    return sheet


# --- shared helpers ---------------------------------------------------------


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _canonical(instance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _intent(instance, kind: str, **extra) -> dict:
    version = int(ruleset_runtime.state(instance)["version"])
    return {
        "intent_id": f"{kind}:{version}",
        "type": kind,
        "expected_version": version,
        "submitted_by": "gm",
        "actor_id": PLAYER,
        **extra,
    }


def _events(resolved: dict) -> list[dict]:
    return resolved["event_batch"]["events"]


def _of_type(resolved: dict, kind: str) -> list[dict]:
    return [event for event in _events(resolved) if event["type"] == kind]


def _resolve(
    engine, instance, *, slot=4, spell="spell:dimension_door", rolls=(),
    targets=None, **extra,
):
    return engine.resolve_intent(
        instance,
        _intent(
            instance, "cast_spell", spell_ref=spell, slot_level=slot,
            target_ids=list(targets or [PLAYER]), **extra,
        ),
        SequenceRng(list(rolls)),
    )


def _error(
    engine, instance, *, slot=4, spell="spell:dimension_door", targets=None, **extra,
) -> str:
    resolved = _resolve(
        engine, instance, slot=slot, spell=spell, targets=targets, **extra,
    )
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _cast(
    engine, instance, *, slot=4, spell="spell:dimension_door", rolls=(),
    targets=None, **extra,
) -> dict:
    resolved = _resolve(
        engine, instance, slot=slot, spell=spell, rolls=rolls, targets=targets, **extra,
    )
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _theater_start(*, positions: dict | None = None, enemies: list | None = None):
    engine, instance = monk_instance(RUNTIME, _wizard_sheet(RUNTIME, level=7))
    instance.players["ally"] = {
        "character_name": "Ally",
        "character_sheet": _wizard_sheet(RUNTIME, level=7),
    }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": enemies or [goblin(position=30, hp=100)],
        "player_positions": positions or {"gm": 5, "ally": 5},
    }, SequenceRng([3, 20, 2]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    # Players roll in sorted actor-id order: ally, gm, then the enemy.
    assert _combat(instance)["initiative"][0] == PLAYER
    return engine, instance


def _grid_start(*, positions: dict | None = None, enemies: list | None = None):
    engine, instance = monk_instance(RUNTIME, _wizard_sheet(RUNTIME, level=7))
    instance.players["ally"] = {
        "character_name": "Ally",
        "character_sheet": _wizard_sheet(RUNTIME, level=7),
    }
    default_positions = {
        PLAYER: {"x": 1, "y": 1},
        ALLY: {"x": 2, "y": 1},
        ENEMY: {"x": 10, "y": 8},
    }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": enemies if enemies is not None else [goblin(position=30, hp=100)],
        "player_positions": {"gm": 0, "ally": 0},
        "board": deepcopy(BOARD),
        "spatial_positions": deepcopy(positions or default_positions),
    }, SequenceRng([3, 20, 2]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert _combat(instance)["initiative"][0] == PLAYER
    return engine, instance


def _cell(instance, actor_id: str) -> tuple[int, int]:
    position = _combat(instance)["spatial_position"][actor_id]
    return (int(position["x"]), int(position["y"]))


# --- #1 declaration ---------------------------------------------------------


def _shipped_effect() -> dict:
    bundle = RUNTIME.load_bundle("en")
    return bundle.get("combat_catalog", "srd_combat_core")["spell_effects"]["dimension_door"]


def test_dimension_door_ships_its_teleport_declaration() -> None:
    assert _shipped_effect() == {
        "mode": "teleport",
        "range_kind": "feet",
        "range": 500,
        "target_count": 1,
        "target_scope": "self",
        "companions": {"max": 1, "within_ft": 5, "arrival_ft": 5},
        "failed_arrival": {"damage": "4d6", "damage_type": "force"},
    }
    _, items = normalize_spell_effect(_shipped_effect())
    assert items == [{"teleport": {"feet": 500}, "scope": "self"}]


def _bundle_with_effect(effect: dict):
    base = RUNTIME.load_bundle("en")

    class _Bundle:
        def get(self, kind, ident=None):
            if kind == "combat_catalog":
                raw = deepcopy(base.get(kind, ident))
                raw["spell_effects"]["dimension_door"] = deepcopy(effect)
                return raw
            return base.get(kind, ident)

        def list(self, kind):
            return base.list(kind)

    return _Bundle()


def _load_error(mutator) -> str:
    effect = deepcopy(_shipped_effect())
    mutator(effect)
    with pytest.raises(CombatCatalogError) as excinfo:
        Dnd2024CombatCatalog.from_bundle(_bundle_with_effect(effect))
    return str(excinfo.value)


def _set(key, value):
    def mutate(effect: dict) -> None:
        effect[key] = value
    return mutate


def _companions(**changes):
    def mutate(effect: dict) -> None:
        effect["companions"] = {**effect["companions"], **changes}
    return mutate


def _failed(**changes):
    def mutate(effect: dict) -> None:
        effect["failed_arrival"] = {**effect["failed_arrival"], **changes}
    return mutate


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        (_set("companions", []), "teleport companions are invalid"),
        (_set("companions", {"max": 1, "within_ft": 5}), "teleport companions are invalid"),
        (_companions(extra=1), "teleport companions are invalid"),
        (_companions(max=0), "teleport companions max is invalid"),
        (_companions(max=9), "teleport companions max is invalid"),
        (_companions(max=True), "teleport companions max is invalid"),
        (_companions(within_ft=1), "teleport companions within_ft is invalid"),
        (_companions(within_ft=601), "teleport companions within_ft is invalid"),
        (_companions(arrival_ft=0), "teleport companions arrival_ft is invalid"),
        (_companions(arrival_ft=True), "teleport companions arrival_ft is invalid"),
        (_set("target_scope", None), "teleport companions need a single self target"),
        (_set("target_count", 2), "teleport companions need a single self target"),
        (_set("failed_arrival", []), "teleport failed arrival is invalid"),
        (_set("failed_arrival", {"damage": "4d6"}), "teleport failed arrival is invalid"),
        (_failed(extra=1), "teleport failed arrival is invalid"),
        (_failed(damage="4d8x"), "teleport failed arrival damage is invalid"),
        (_failed(damage="0d6"), "teleport failed arrival damage is invalid"),
        (_failed(damage_type="sonic"), "teleport failed arrival damage type is invalid"),
    ],
)
def test_catalog_rejects_malformed_teleport_declarations(mutator, message: str) -> None:
    assert message in _load_error(mutator)


def test_companions_and_failed_arrival_are_teleport_only_shape_keys() -> None:
    with pytest.raises(
        CombatCatalogError, match="companions is not part of the healing shape"
    ):
        _check_mode_shape(
            {
                "mode": "healing", "range": 5, "healing": "1d8",
                "companions": {"max": 1, "within_ft": 5, "arrival_ft": 5},
            },
            "probe",
        )
    with pytest.raises(
        CombatCatalogError, match="failed_arrival is not part of the buff shape"
    ):
        _check_mode_shape(
            {
                "mode": "buff", "range": 5, "condition": "hasted",
                "failed_arrival": {"damage": "4d6", "damage_type": "force"},
            },
            "probe",
        )


# --- #2 intent reading is declaration-driven --------------------------------


def test_teleport_passengers_are_rejected_outside_a_companion_teleport() -> None:
    engine, instance = _theater_start()
    error = _error(
        engine, instance, spell="spell:magic_missile", slot=1,
        targets=[ENEMY], teleport_passengers=[{"actor_id": ALLY}],
    )
    assert "teleport passengers is not valid for this spell" in error
    # Presence alone is rejected: an empty list is still a teleport-only field.
    error = _error(
        engine, instance, spell="spell:magic_missile", slot=1,
        targets=[ENEMY], teleport_passengers=[],
    )
    assert "teleport passengers is not valid for this spell" in error
    # Misty Step is a teleport, but its declaration carries no companions.
    error = _error(
        engine, instance, spell="spell:misty_step", slot=2, teleport_distance=25,
        teleport_passengers=[],
    )
    assert "this teleport does not carry passengers" in error
    # The same declaration still teleports the caster alone.
    _cast(engine, instance, spell="spell:misty_step", slot=2, teleport_distance=25)
    assert _combat(instance)["positions"][PLAYER] == 30


def test_a_casting_without_passenger_field_carries_nobody() -> None:
    plan = teleport.teleport_plan(
        {"position_mode": "theater", "positions": {PLAYER: 0, ALLY: 0}},
        {"actor_id": PLAYER, "kind": "player"},
        {
            "mode": "teleport", "range": 500, "range_kind": "feet",
            "target_count": 1, "target_scope": "self",
            "companions": {"max": 1, "within_ft": 5, "arrival_ft": 5},
        },
        {"teleport_distance": 10},
        range_ft=500, origin_space_id=PLAYER,
        view_of=lambda _target: {"kind": "player", "conditions": {}, "side": "party"},
    )
    assert plan["passengers"] == []


def test_a_duplicate_passenger_is_refused_even_when_the_max_allows_two() -> None:
    effect = {
        "mode": "teleport", "range": 500, "range_kind": "feet",
        "target_count": 1, "target_scope": "self",
        "companions": {"max": 2, "within_ft": 5, "arrival_ft": 5},
    }
    payload = {
        "teleport_distance": 10,
        "teleport_passengers": [{"actor_id": ALLY}, {"actor_id": ALLY}],
    }
    with pytest.raises(CombatIntentError, match="listed twice"):
        teleport.teleport_plan(
            {"position_mode": "theater", "positions": {PLAYER: 0, ALLY: 0}},
            {"actor_id": PLAYER, "kind": "player"},
            effect, payload, range_ft=500, origin_space_id=PLAYER,
            view_of=lambda _target: {"kind": "player", "conditions": {}, "side": "party"},
        )


# --- #3 theater settlement --------------------------------------------------


def test_theater_teleports_caster_and_one_companion_without_movement_or_opportunity() -> None:
    engine, instance = _theater_start(positions={"gm": 5, "ally": 5})
    before = deepcopy(_combat(instance)["economy"])
    sentinel = SequenceRng([999])
    resolved = engine.resolve_intent(
        instance,
        _intent(
            instance, "cast_spell", spell_ref="spell:dimension_door", slot_level=4,
            target_ids=[PLAYER], teleport_distance=100,
            teleport_passengers=[{"actor_id": ALLY}],
        ),
        sentinel,
    )
    assert resolved["ok"] is True, resolved
    # No save, no attack, no failure roll: a clean teleport draws no dice.
    assert sentinel.values == [999]
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    events = [event for event in _events(resolved) if event["type"] != "intent.submitted"]
    assert [event["type"] for event in events] == [
        "dnd2024.action.spent",
        "dnd2024.spell.slot_spent",
        "dnd2024.spell.cast",
        "dnd2024.position.changed",
        "dnd2024.position.changed",
    ]
    assert events[0]["resource"] == "action"
    assert events[1]["slot_level"] == 4
    assert events[2]["target_ids"] == [PLAYER]
    caster_move, ally_move = events[3], events[4]
    assert caster_move["actor_id"] == PLAYER
    assert caster_move["distance"] == 100
    assert caster_move["forced"] is True
    assert "movement_cost" not in caster_move
    assert ally_move["actor_id"] == ALLY
    assert ally_move["distance"] == 100
    assert ally_move["forced"] is True
    assert "movement_cost" not in ally_move

    combat = _combat(instance)
    assert combat["positions"][PLAYER] == 105
    assert combat["positions"][ALLY] == 105
    assert combat["positions"][ENEMY] == 30
    assert combat["economy"]["movement"] == before["movement"]
    assert combat["economy"]["action"] == 0
    assert combat["reactions"][ENEMY] == 1
    assert not any(event["type"] == "dnd2024.decision.pending" for event in events)
    assert not any(event["type"] == "check.resolved" for event in events)
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["4"] == 0


def test_theater_teleport_with_an_empty_passenger_list_leaves_the_ally_in_place() -> None:
    engine, instance = _theater_start(positions={"gm": 5, "ally": 12})
    resolved = _cast(
        engine, instance, teleport_distance=100, teleport_passengers=[],
    )
    moves = _of_type(resolved, "dnd2024.position.changed")
    assert [(event["actor_id"], event["distance"]) for event in moves] == [(PLAYER, 100)]
    assert _combat(instance)["positions"][PLAYER] == 105
    assert _combat(instance)["positions"][ALLY] == 12


def test_theater_passenger_must_be_within_five_feet() -> None:
    engine, instance = _theater_start(positions={"gm": 5, "ally": 15})
    error = _error(
        engine, instance, teleport_distance=100,
        teleport_passengers=[{"actor_id": ALLY}],
    )
    assert "teleport passenger must be within 5 feet of the caster" in error

    # Exactly 5 feet is allowed.
    engine, instance = _theater_start(positions={"gm": 5, "ally": 10})
    resolved = _cast(
        engine, instance, teleport_distance=100,
        teleport_passengers=[{"actor_id": ALLY}],
    )
    assert _combat(instance)["positions"][ALLY] == 105
    assert len(_of_type(resolved, "dnd2024.position.changed")) == 2


def test_theater_passenger_must_be_willing_alive_and_someone_else() -> None:
    engine, instance = _theater_start()
    error = _error(
        engine, instance, teleport_distance=100,
        teleport_passengers=[{"actor_id": PLAYER}],
    )
    assert "the caster cannot travel as a passenger" in error

    error = _error(
        engine, instance, teleport_distance=100,
        teleport_passengers=[{"actor_id": ENEMY}],
    )
    assert "only a willing allied creature can travel with a teleport" in error

    error = _error(
        engine, instance, teleport_distance=100,
        teleport_passengers=[{"actor_id": "player:nobody"}],
    )
    assert "player actor does not exist" in error

    _canonical(instance, "ally").setdefault("conditions", {})["dead"] = {"source": "test"}
    error = _error(
        engine, instance, teleport_distance=100,
        teleport_passengers=[{"actor_id": ALLY}],
    )
    assert "a dead creature cannot travel as a passenger" in error


@pytest.mark.parametrize(
    ("passengers", "message"),
    [
        ("not-a-list", "teleport passengers must be a list"),
        ({ALLY: {}}, "teleport passengers must be a list"),
        (["oops"], "teleport passenger must be an object"),
        ([{"actor_id": ALLY, "bogus": 1}], "teleport passenger has unknown field: bogus"),
        ([{}], "teleport passenger needs an actor_id"),
        (
            [{"actor_id": ALLY}, {"actor_id": ALLY}],
            "this teleport carries at most 1 creature(s)",
        ),
        (
            [{"actor_id": ALLY, "target_cell": {"x": 1, "y": 1}}],
            "a teleport passenger target_cell is grid only",
        ),
    ],
)
def test_theater_passenger_payload_is_validated(passengers, message: str) -> None:
    engine, instance = _theater_start()
    error = _error(engine, instance, teleport_distance=100, teleport_passengers=passengers)
    assert message in error


# --- #4 grid settlement -----------------------------------------------------


def test_grid_teleports_caster_and_companion_to_cells_within_arrival_range() -> None:
    engine, instance = _grid_start()
    before = deepcopy(_combat(instance)["economy"])
    resolved = _cast(
        engine, instance,
        target_cell={"x": 6, "y": 5},
        teleport_passengers=[{
            "actor_id": ALLY, "target_cell": {"x": 7, "y": 5},
        }],
    )
    events = [event for event in _events(resolved) if event["type"] != "intent.submitted"]
    assert [event["type"] for event in events] == [
        "dnd2024.action.spent",
        "dnd2024.spell.slot_spent",
        "dnd2024.spell.cast",
        "dnd2024.position.changed",
        "dnd2024.position.changed",
    ]
    caster_move, ally_move = events[3], events[4]
    assert caster_move == {
        "type": "dnd2024.position.changed", "actor_id": PLAYER,
        "target_cell": {"x": 6, "y": 5}, "forced": True,
    }
    assert ally_move == {
        "type": "dnd2024.position.changed", "actor_id": ALLY,
        "target_cell": {"x": 7, "y": 5}, "forced": True,
    }
    assert _cell(instance, PLAYER) == (6, 5)
    assert _cell(instance, ALLY) == (7, 5)
    assert _cell(instance, ENEMY) == (10, 8)
    combat = _combat(instance)
    assert combat["economy"]["movement"] == before["movement"]
    assert combat["economy"]["action"] == 0
    assert combat["reactions"][ENEMY] == 1
    assert not any(event["type"] == "dnd2024.decision.pending" for event in events)
    assert combat["positions"] == {PLAYER: 0, ALLY: 0, ENEMY: 30}


def test_grid_teleport_allows_the_caster_to_land_on_a_leaving_companions_cell() -> None:
    engine, instance = _grid_start()
    resolved = _cast(
        engine, instance,
        target_cell={"x": 2, "y": 1},
        teleport_passengers=[{
            "actor_id": ALLY, "target_cell": {"x": 3, "y": 1},
        }],
    )
    assert len(_of_type(resolved, "dnd2024.position.changed")) == 2
    assert _cell(instance, PLAYER) == (2, 1)
    assert _cell(instance, ALLY) == (3, 1)


def test_grid_teleport_requires_a_passenger_cell_within_five_feet() -> None:
    engine, instance = _grid_start()
    error = _error(
        engine, instance,
        target_cell={"x": 6, "y": 5},
        teleport_passengers=[{"actor_id": ALLY}],
    )
    assert "a grid teleport passenger needs a target_cell" in error

    error = _error(
        engine, instance,
        target_cell={"x": 6, "y": 5},
        teleport_passengers=[{
            "actor_id": ALLY, "target_cell": {"x": 8, "y": 5},
        }],
    )
    assert "teleport passenger must arrive within range of the destination" in error

    # A diagonal neighbour is 5 feet away and therefore a legal arrival space.
    resolved = _cast(
        engine, instance,
        target_cell={"x": 6, "y": 5},
        teleport_passengers=[{
            "actor_id": ALLY, "target_cell": {"x": 7, "y": 6},
        }],
    )
    assert len(_of_type(resolved, "dnd2024.position.changed")) == 2
    assert _cell(instance, ALLY) == (7, 6)


def test_grid_teleport_cannot_target_its_own_cell() -> None:
    engine, instance = _grid_start()
    error = _error(engine, instance, target_cell={"x": 1, "y": 1})
    assert "GRID_TELEPORT_NO_DISTANCE" in error


def test_grid_misty_step_still_refuses_an_occupied_cell_without_failed_arrival() -> None:
    engine, instance = _grid_start()
    error = _error(
        engine, instance, spell="spell:misty_step", slot=2,
        target_cell={"x": 2, "y": 1},
    )
    assert "GRID_TELEPORT_CELL_OCCUPIED" in error


FAILED_ARRIVAL_EVENTS = [
    "dnd2024.action.spent",
    "dnd2024.spell.slot_spent",
    "dnd2024.spell.cast",
    "resource.changed",
    "resource.changed",
]


@pytest.mark.parametrize(
    ("positions", "caster_cell", "passenger_cell"),
    [
        # The destination itself is occupied by a bystander.
        (
            {
                PLAYER: {"x": 1, "y": 1},
                ALLY: {"x": 2, "y": 1},
                ENEMY: {"x": 6, "y": 5},
            },
            {"x": 6, "y": 5},
            {"x": 7, "y": 5},
        ),
        # Both travellers land on the same space.
        (
            {
                PLAYER: {"x": 1, "y": 1},
                ALLY: {"x": 2, "y": 1},
                ENEMY: {"x": 10, "y": 8},
            },
            {"x": 6, "y": 5},
            {"x": 6, "y": 5},
        ),
        # The companion lands on a bystander's space.
        (
            {
                PLAYER: {"x": 1, "y": 1},
                ALLY: {"x": 2, "y": 1},
                ENEMY: {"x": 7, "y": 5},
            },
            {"x": 6, "y": 5},
            {"x": 7, "y": 5},
        ),
    ],
)
def test_grid_blocked_landing_deals_shared_force_damage_and_moves_nobody(
    positions, caster_cell, passenger_cell,
) -> None:
    engine, instance = _grid_start(positions=positions)
    before = (_cell(instance, PLAYER), _cell(instance, ALLY), _cell(instance, ENEMY))
    caster_hp = int(_canonical(instance)["resources"]["hp"])
    ally_hp = int(_canonical(instance, "ally")["resources"]["hp"])
    enemy_hp = int(_combat(instance)["enemies"]["goblin-1"]["hp"])
    economy_before = deepcopy(_combat(instance)["economy"])

    resolved = _cast(
        engine, instance, rolls=[2, 2, 2, 2],
        target_cell=caster_cell,
        teleport_passengers=[{
            "actor_id": ALLY, "target_cell": passenger_cell,
        }],
    )
    events = [event for event in _events(resolved) if event["type"] != "intent.submitted"]
    assert [event["type"] for event in events] == FAILED_ARRIVAL_EVENTS
    assert events[0]["resource"] == "action"
    assert events[1]["slot_level"] == 4
    assert events[2]["target_ids"] == [PLAYER]

    for event, target_id in zip(events[3:], (PLAYER, ALLY)):
        assert event["resource"] == "hp"
        assert event["target_id"] == target_id
        assert event["amount"] == 8
        assert event["delta"] == -8
        assert event["damage_type"] == "force"
        assert event["critical"] is False
        assert event["rolls"] == [2, 2, 2, 2]
        assert event["source_actor_id"] == PLAYER

    # Nobody moved: the failed arrival is the whole result.
    assert (_cell(instance, PLAYER), _cell(instance, ALLY), _cell(instance, ENEMY)) == before
    assert int(_canonical(instance)["resources"]["hp"]) == caster_hp - 8
    assert int(_canonical(instance, "ally")["resources"]["hp"]) == ally_hp - 8
    assert int(_combat(instance)["enemies"]["goblin-1"]["hp"]) == enemy_hp
    combat = _combat(instance)
    assert combat["economy"]["movement"] == economy_before["movement"]
    assert combat["economy"]["action"] == 0
    assert combat["reactions"][ENEMY] == 1
    assert not any(event["type"] == "dnd2024.decision.pending" for event in events)


def test_failed_arrival_damage_applies_resistance_per_traveller() -> None:
    engine, instance = _grid_start(positions={
        PLAYER: {"x": 1, "y": 1},
        ALLY: {"x": 2, "y": 1},
        ENEMY: {"x": 6, "y": 5},
    })
    _canonical(instance, "ally").setdefault("conditions", {})["force_ward"] = {
        "source": "test", "resist_damage_types": ["force"],
    }
    resolved = _cast(
        engine, instance, rolls=[2, 2, 2, 2],
        target_cell={"x": 6, "y": 5},
        teleport_passengers=[{"actor_id": ALLY, "target_cell": {"x": 7, "y": 5}}],
    )
    damages = _of_type(resolved, "resource.changed")
    assert [event["target_id"] for event in damages] == [PLAYER, ALLY]
    assert damages[0]["amount"] == 8
    assert "resisted" not in damages[0]
    assert damages[1]["amount"] == 4
    assert damages[1]["resisted"] is True
    assert damages[1]["resistance"] == "force_ward"
    # One roll for the whole group: the resisted traveller halves the same dice.
    assert damages[0]["rolls"] == damages[1]["rolls"] == [2, 2, 2, 2]
    assert _cell(instance, PLAYER) == (1, 1)
    assert _cell(instance, ALLY) == (2, 1)


def test_dimension_door_spends_the_action_and_slot_once() -> None:
    engine, instance = _theater_start(positions={"gm": 5, "ally": 5})
    _cast(engine, instance, teleport_distance=100)
    error = _error(engine, instance, teleport_distance=100)
    assert "action has already been spent" in error
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["4"] == 0
