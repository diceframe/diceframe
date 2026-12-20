"""S0-MV S3-FE: teleport card projection and landing-cell scope.

Server facts pinned here:

* ``available_intents`` projects ``companions`` / ``failed_arrival`` and the
  companion candidate ids onto teleport spell rows; a teleport without those
  declarations (``misty_step``) gets none of the keys;
* the candidate list and the validation gate share the same predicates, so an
  id offered by the projection is accepted by ``validate_teleport_cast`` and
  an id left out is rejected;
* ``action_range_scope`` lists the grid cells a teleport may land on by asking
  ``spatial.teleport_target_cell`` per cell (occupied cells allowed), uses the
  catalogue ``range_base`` when a feature rewrote the range, and follows the
  Gaze of Two Minds origin;
* nothing here writes state: ``available_intents`` leaves combat and version
  untouched.
"""

from __future__ import annotations

import json
from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import range_scope, teleport
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.spatial_walls import SpatialError
from src.rulesets.dnd2024.combat.teleport_projection import companion_candidates

from test_dnd2024_dimension_door import (
    ALLY,
    ENEMY,
    PLAYER,
    _canonical,
    _combat,
    _grid_start,
    _shipped_effect,
    _theater_start,
)


def _cast_row(engine, instance, spell_ref: str) -> dict:
    for action in engine.available_intents(instance, "gm"):
        if action.get("type") != "cast_spell":
            continue
        for row in action.get("spells") or []:
            if row.get("spell_ref") == spell_ref:
                return row
    raise AssertionError(f"no cast_spell row for {spell_ref}")


def _teleport_action(**fields) -> dict:
    base = {
        "type": "cast_spell",
        "actor_id": PLAYER,
        "mode": "teleport",
        "range": 30,
        "range_kind": "feet",
        "target_scope": "self",
    }
    base.update(fields)
    return base


def _validate_grid(engine, instance, passenger_id: str | None) -> None:
    combat = _combat(instance)
    actor = engine._actor_view(instance, combat, PLAYER)
    payload: dict = {"target_cell": {"x": 6, "y": 5}}
    if passenger_id is not None:
        payload["teleport_passengers"] = [{
            "actor_id": passenger_id,
            "target_cell": {"x": 7, "y": 5},
        }]
    teleport.validate_teleport_cast(
        combat, actor, _shipped_effect(), payload,
        range_ft=500, origin_space_id=PLAYER,
        view_of=lambda target: engine._actor_view(instance, combat, target),
    )


def _validate_theater(engine, instance, passenger_id: str | None) -> None:
    combat = _combat(instance)
    actor = engine._actor_view(instance, combat, PLAYER)
    payload: dict = {"teleport_distance": 100}
    if passenger_id is not None:
        payload["teleport_passengers"] = [{"actor_id": passenger_id}]
    teleport.validate_teleport_cast(
        combat, actor, _shipped_effect(), payload,
        range_ft=500, origin_space_id=PLAYER,
        view_of=lambda target: engine._actor_view(instance, combat, target),
    )


def _candidates(engine, instance) -> list[str]:
    combat = _combat(instance)
    actor = engine._actor_view(instance, combat, PLAYER)
    return companion_candidates(
        combat, actor, _shipped_effect(),
        roster=[PLAYER, ALLY, ENEMY],
        view_of=lambda target: engine._actor_view(instance, combat, target),
    )


# --- #1 projection ----------------------------------------------------------


def test_available_intents_projects_teleport_declarations_and_candidates() -> None:
    engine, instance = _grid_start()

    door = _cast_row(engine, instance, "spell:dimension_door")
    step = _cast_row(engine, instance, "spell:misty_step")

    assert door["companions"] == {"max": 1, "within_ft": 5, "arrival_ft": 5}
    assert door["failed_arrival"] == {"damage": "4d6", "damage_type": "force"}
    assert door["teleport_companions"] == [ALLY]
    for key in ("companions", "failed_arrival", "teleport_companions"):
        assert key not in step
    assert door["range_scope"]["kind"] == "cells"
    assert door["range_scope"]["reach_ft"] == 500
    assert step["range_scope"]["kind"] == "cells"
    assert step["range_scope"]["reach_ft"] == 30


# --- #2 candidates and validation share the predicates -----------------------


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("within", [ALLY]),
        ("far", []),
        ("dead", []),
        ("enemy", [ALLY]),
    ],
)
def test_grid_companion_candidates_match_validation(scenario: str, expected: list[str]) -> None:
    engine, instance = _grid_start()
    combat = _combat(instance)
    if scenario == "far":
        combat["spatial_position"][ALLY] = {"x": 3, "y": 1, "footprint": {"w": 1, "h": 1}}
    elif scenario == "enemy":
        # Adjacent is not enough: an enemy is never a willing passenger.
        combat["spatial_position"][ENEMY] = {"x": 1, "y": 2, "footprint": {"w": 1, "h": 1}}
    elif scenario == "dead":
        _canonical(instance, "ally").setdefault("conditions", {})["dead"] = {"source": "test"}

    assert _candidates(engine, instance) == expected

    for candidate_id in (PLAYER, ALLY, ENEMY):
        if candidate_id in expected:
            _validate_grid(engine, instance, candidate_id)
        else:
            with pytest.raises(CombatIntentError):
                _validate_grid(engine, instance, candidate_id)


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("within", [ALLY]),
        ("far", []),
        ("dead", []),
    ],
)
def test_theater_companion_candidates_match_validation(
    scenario: str, expected: list[str],
) -> None:
    engine, instance = _theater_start(positions={"gm": 5, "ally": 5})
    combat = _combat(instance)
    if scenario == "far":
        combat["positions"][ALLY] = 15
    elif scenario == "dead":
        _canonical(instance, "ally").setdefault("conditions", {})["dead"] = {"source": "test"}

    assert _candidates(engine, instance) == expected

    for candidate_id in (PLAYER, ALLY, ENEMY):
        if candidate_id in expected:
            _validate_theater(engine, instance, candidate_id)
        else:
            with pytest.raises(CombatIntentError):
                _validate_theater(engine, instance, candidate_id)


def test_available_intents_skips_a_companion_without_a_grid_position() -> None:
    """A broken position cannot prove proximity: omit the candidate, keep the dock."""

    engine, instance = _grid_start()
    combat = _combat(instance)
    combat["spatial_position"].pop(ALLY, None)

    door = _cast_row(engine, instance, "spell:dimension_door")

    assert door["teleport_companions"] == []


# --- #3 landing cells ---------------------------------------------------------


def test_misty_step_lists_reachable_free_board_cells_except_own() -> None:
    _, instance = _grid_start()
    combat = _combat(instance)

    scope = range_scope.action_range_scope(combat, {"actor_id": PLAYER}, _teleport_action(range=30))

    assert scope["kind"] == "cells"
    assert scope["reach_ft"] == 30
    cells = set(scope["cells"])
    assert "7,1" in cells
    assert "8,1" not in cells
    assert "1,1" not in cells
    # Chebyshev 6 cells around (1,1) on a 12x9 board, minus the caster's cell.
    assert len(cells) == 63


def test_dimension_door_lists_the_whole_board_except_own_cell() -> None:
    _, instance = _grid_start()
    combat = _combat(instance)

    scope = range_scope.action_range_scope(combat, {"actor_id": PLAYER}, _teleport_action(range=500))

    assert scope["kind"] == "cells"
    assert scope["reach_ft"] == 500
    cells = set(scope["cells"])
    assert "11,8" in cells
    assert "1,1" not in cells
    assert len(cells) == 12 * 9 - 1


# --- #4 range_base wins over the rewritten effective range -------------------


def test_teleport_scope_prefers_the_catalogue_range_base() -> None:
    _, instance = _grid_start()
    combat = _combat(instance)
    base = range_scope.action_range_scope(
        combat, {"actor_id": PLAYER}, _teleport_action(range=30),
    )
    widened = range_scope.action_range_scope(
        combat, {"actor_id": PLAYER}, _teleport_action(range=60),
    )
    rewritten = range_scope.action_range_scope(
        combat, {"actor_id": PLAYER}, _teleport_action(range=60, range_base=30),
    )

    assert set(rewritten["cells"]) == set(base["cells"])
    assert rewritten["reach_ft"] == 30
    assert "8,1" not in rewritten["cells"]
    assert "8,1" in widened["cells"]


# --- #5 Gaze of Two Minds / origins -----------------------------------------


def test_origin_range_scope_centres_on_the_origin_and_matches_validation() -> None:
    engine, instance = _grid_start()
    combat = _combat(instance)
    actor = engine._actor_view(instance, combat, PLAYER)
    action = {
        "type": "cast_spell",
        "actor_id": PLAYER,
        "origins": [{"actor_id": ALLY}],
        "spells": [{"spell_ref": "spell:misty_step", "mode": "teleport", "range": 30}],
    }

    actions = [action]
    returned = range_scope.attach_range_scopes(
        combat, actor, actions, {"misty_step": _teleport_effect(engine)},
    )

    assert returned is actions
    row = action["spells"][0]
    origin_scope = row["origin_range_scopes"][ALLY]
    assert origin_scope["kind"] == "cells"
    assert origin_scope["reach_ft"] == 30
    assert set(origin_scope["cells"]) != set(row["range_scope"]["cells"])

    # Same cell set validation accepts when the cast originates from ALLY.
    effect = _teleport_effect(engine)
    accepted: set[str] = set()
    for x in range(12):
        for y in range(9):
            try:
                teleport.validate_teleport_cast(
                    combat, actor, effect, {"target_cell": {"x": x, "y": y}},
                    range_ft=30, origin_space_id=ALLY,
                    view_of=lambda target: engine._actor_view(instance, combat, target),
                )
            except (CombatIntentError, SpatialError):
                continue
            accepted.add(f"{x},{y}")
    assert set(origin_scope["cells"]) == accepted


def _teleport_effect(engine) -> dict:
    return engine.catalog.spell_effects["misty_step"]


# --- #6 projection is pure ---------------------------------------------------


def test_available_intents_leaves_combat_and_version_untouched() -> None:
    engine, instance = _grid_start()
    before_state = ruleset_runtime.state(instance)
    before = json.dumps(deepcopy(before_state["combat"]), sort_keys=True)
    before_version = int(before_state["version"])

    engine.available_intents(instance, "gm")

    after_state = ruleset_runtime.state(instance)
    assert json.dumps(after_state["combat"], sort_keys=True) == before
    assert int(after_state["version"]) == before_version
