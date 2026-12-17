"""S0-GEO14: declared reach and the board preview derived from it.

Server facts this file pins:

* ``CombatCapabilityView`` projects ``range_ft`` / ``range_kind`` from the one
  shared capability-range table (and ``origin_limit_ft`` for a position
  target); ``spell_repeat`` projects the repeated spell's own ``range`` and
  ``range_kind``;
* ``action_range_scope`` is a pure projection: area placement uses the same
  Chebyshev distance and catalogue range the validation gate uses (so a
  Distant-rewritten effective range never widens a placed area), turned areas
  list the cells under their legal apexes (``apex.turn_is_clear``), target and
  attack scopes filter by distance and sight walls;
* nothing here writes state: ``available_intents`` leaves the combat state and
  version untouched.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import range_scope, spatial, spell_repeat
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.divine_actions import CombatDivineActionsMixin
from src.rulesets.dnd2024.combat.engine import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.ongoing_effects import CombatOngoingEffectsMixin
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.features.capability_range import CAPABILITY_RANGE_PARAMETERS
from src.rulesets.dnd2024.play.contracts import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import (
    monk_draft, monk_instance, start_combat,
)
from test_dnd2024_channel_healing import (
    _add_ally, _capability, _cleric_sheet, _paladin_sheet, _start,
)
from test_dnd2024_combat import _set_turn
from test_dnd2024_land_active import _land_druid, _state
from test_dnd2024_metamagic import _sorcerer

PLAYER = "player:gm"
NEAR = "enemy:near"
WALLED = "enemy:walled"
FAR = "enemy:far"


def _wall(x0: float, y0: float, x1: float, y1: float) -> dict:
    return {
        "id": "w-scope", "x0": x0, "y0": y0, "x1": x1, "y1": y1,
        "blocks_movement": True, "blocks_sight": True,
        "door": False, "door_state": "closed",
    }


def _grid(
    positions: dict[str, tuple[int, int]], *,
    width: int = 20, height: int = 20, cell_size: int = 5,
    walls: list[dict] | None = None,
) -> dict:
    return {
        "position_mode": "grid",
        "board": spatial.normalize_board({
            "id": "scene:scope",
            "width": width,
            "height": height,
            "cell_size": cell_size,
            "walls": [dict(wall) for wall in (walls or [])],
        }),
        "spatial_position": {
            actor_id: {"x": x, "y": y, "footprint": {"w": 1, "h": 1}}
            for actor_id, (x, y) in positions.items()
        },
        "doors": {},
    }


def _spell_action(**fields) -> dict:
    base = {
        "type": "cast_spell",
        "actor_id": PLAYER,
        "spell_ref": "spell:test",
        "mode": "area",
        "area_aim": "point",
        "range": 60,
    }
    base.update(fields)
    return base


# ---------------------------------------------------------------------------
# action_range_scope: geometry, pure and shared with the validation gate
# ---------------------------------------------------------------------------


def test_area_scope_counts_cells_within_the_catalogue_distance() -> None:
    combat = _grid({PLAYER: (0, 0)})
    action = _spell_action(
        mode="area", area_aim="point", range=60,
        shape="sphere", origin_mode="center", size_ft=20,
    )

    scope = range_scope.action_range_scope(combat, {}, action)

    assert scope["kind"] == "cells"
    assert scope["reach_ft"] == 60
    assert scope["long_reach_ft"] == 0
    cells = set(scope["cells"])
    assert "12,0" in cells          # 60 ft east
    assert "12,12" in cells         # 60 ft diagonal is still 60 ft
    assert "13,0" not in cells      # 65 ft east
    assert "16,0" not in cells      # 80 ft east


def test_area_scope_prefers_the_catalogue_range_base() -> None:
    combat = _grid({PLAYER: (0, 0)})
    base = range_scope.action_range_scope(
        combat, {}, _spell_action(range=60),
    )
    # Distant Spell rewrites the effective `range` to 120; the placed area is
    # still validated against the catalogue number, so the preview must be too.
    action = _spell_action(range=120, range_base=60)

    scope = range_scope.action_range_scope(combat, {}, action)

    assert scope["kind"] == "cells"
    assert scope["reach_ft"] == 60
    assert scope["cells"] == base["cells"]
    assert "13,0" not in scope["cells"]
    assert "16,0" not in scope["cells"]


def test_turned_area_scope_lists_only_legal_apex_cells() -> None:
    combat = _grid({PLAYER: (4, 4)}, width=10, height=10)
    line = _spell_action(
        mode="area", area_aim="angle", shape="line", origin_mode="center",
        length_ft=100, width_ft=5, range=100,
    )

    diagonal = range_scope.action_range_scope(
        combat, {}, {**line, "direction_deg": 45.0},
    )
    assert diagonal["kind"] == "cells"
    assert diagonal["reach_ft"] == 100
    assert diagonal["cells"] == ["5,5"]

    east = range_scope.action_range_scope(
        combat, {}, {**line, "direction_deg": 0.0},
    )
    assert set(east["cells"]) == {"5,4", "5,5"}

    cone = _spell_action(
        mode="area", area_aim="angle", shape="cone", origin_mode="center",
        size_ft=15, range=15,
    )
    assert set(range_scope.action_range_scope(
        combat, {}, {**cone, "direction_deg": 0.0},
    )["cells"]) == {"5,4", "5,5"}
    assert set(range_scope.action_range_scope(
        combat, {}, {**cone, "direction_deg": 45.0},
    )["cells"]) == {"4,5", "5,4", "5,5"}
    # Without a direction all eight apexes are legal apexes: four distinct cells.
    assert len(range_scope.action_range_scope(combat, {}, cone)["cells"]) == 4


def test_target_spell_scope_filters_distance_and_sight_walls() -> None:
    combat = _grid(
        {PLAYER: (2, 0), NEAR: (2, 6), WALLED: (8, 0), FAR: (2, 14)},
        walls=[_wall(6.0, 0.0, 6.0, 20.0)],
    )
    action = _spell_action(mode="spell_attack", range=60)

    scope = range_scope.action_range_scope(combat, {}, action)

    assert scope["kind"] == "targets"
    assert scope["reach_ft"] == 60
    assert scope["long_reach_ft"] == 0
    assert NEAR in scope["targets"]       # 30 ft, clear line
    assert FAR not in scope["targets"]    # 70 ft, out of range
    assert WALLED not in scope["targets"]  # 30 ft, but behind the wall

    self_scope = range_scope.action_range_scope(
        combat, {}, {**action, "target_scope": "self", "range": 5},
    )
    assert self_scope["targets"] == [PLAYER]

    # An on-hit window targets the creature the hit landed on; the reach game
    # is not asked again at the window stage.
    trigger = range_scope.action_range_scope(
        combat, {}, {**action, "trigger_target_id": WALLED, "mode": "triggered_damage"},
    )
    assert trigger["targets"] == [WALLED]


def test_attack_scope_reports_both_range_tiers() -> None:
    combat = _grid(
        {PLAYER: (0, 0), NEAR: (2, 0), WALLED: (20, 0), FAR: (26, 0)},
        width=30, height=2,
    )
    action = {
        "type": "attack", "actor_id": PLAYER,
        "range": 5, "thrown_range": 30, "long_range": 120,
    }

    scope = range_scope.action_range_scope(combat, {}, action)

    assert scope["kind"] == "targets"
    assert scope["reach_ft"] == 30
    assert scope["long_reach_ft"] == 120
    assert NEAR in scope["targets"]       # 10 ft
    assert WALLED in scope["targets"]     # 100 ft, still long range
    assert FAR not in scope["targets"]    # 130 ft


def test_position_scope_is_a_signed_one_dimensional_slice() -> None:
    combat = _grid({PLAYER: (0, 0)})
    actor = {"actor_id": PLAYER, "position": 10}
    action = {
        "type": "class_capability", "actor_id": PLAYER,
        "target_kind": "position", "origin_limit_ft": 5,
        "origin_move_limit_ft": 2,
    }

    scope = range_scope.action_range_scope(combat, actor, action)

    assert scope["kind"] == "cells"
    assert scope["cells"] == list(range(5, 16))
    assert scope["reach_ft"] == 5
    assert scope["long_reach_ft"] == 2


def test_scope_is_pure_and_unknown_actions_raise() -> None:
    combat = _grid(
        {PLAYER: (2, 0), NEAR: (2, 6), WALLED: (8, 0)},
        walls=[_wall(6.0, 0.0, 6.0, 20.0)],
    )
    before = deepcopy(combat)
    action = _spell_action(mode="spell_attack", range=60)
    action_before = deepcopy(action)

    range_scope.action_range_scope(combat, {"actor_id": PLAYER}, action)
    range_scope.action_range_scope(
        combat, {}, _spell_action(shape="sphere", size_ft=20, range=60),
    )

    assert combat == before
    assert action == action_before
    with pytest.raises(ValueError):
        range_scope.action_range_scope(combat, {}, {"type": "move"})
    with pytest.raises(ValueError):
        range_scope.action_range_scope(combat, {}, {"type": "cast_spell"})
    with pytest.raises(ValueError):
        range_scope.action_range_scope(combat, {}, {
            "type": "class_capability", "target_kind": "none",
            "range_ft": 0, "requires_target": False,
        })


# ---------------------------------------------------------------------------
# availability assembly: range_kind/range_scope attached, state untouched
# ---------------------------------------------------------------------------


def test_available_intents_attaches_spell_scope_without_touching_state() -> None:
    engine, instance = _sorcerer(5, extra_spells=("spell:shatter",))
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = spatial.normalize_board({
        "id": "scene:scope", "width": 20, "height": 20, "cell_size": 5,
        "walls": [],
    })
    combat["spatial_position"] = {
        PLAYER: {"x": 0, "y": 0, "footprint": {"w": 1, "h": 1}},
        "enemy:goblin-1": {"x": 5, "y": 0, "footprint": {"w": 1, "h": 1}},
    }
    _set_turn(engine, instance, PLAYER)
    before = deepcopy(_state(instance))
    version = int(before["version"])

    actions = engine.available_intents(instance, "gm")

    after = _state(instance)
    assert after == before
    assert int(after["version"]) == version
    cast = next(action for action in actions if action["type"] == "cast_spell")
    shatter = next(
        row for row in cast["spells"] if row["spell_ref"] == "spell:shatter"
    )
    assert shatter["range_kind"] == "feet"
    scope = shatter["range_scope"]
    assert scope["kind"] == "cells"
    assert scope["reach_ft"] == 60
    assert scope["long_reach_ft"] == 0
    assert "12,0" in scope["cells"]
    assert "13,0" not in scope["cells"]


def test_attach_skips_capabilities_without_a_declared_reach() -> None:
    combat = _grid({PLAYER: (0, 0), NEAR: (1, 0)})
    row = {
        "type": "class_capability", "actor_id": PLAYER,
        "capability_id": "bonus_unarmed_strike",
        "target_kind": "none", "requires_target": True,
        "range_ft": 0, "range_kind": "", "targets": [{"actor_id": NEAR}],
    }
    actions = [row]

    returned = range_scope.attach_range_scopes(
        combat, {"actor_id": PLAYER}, actions, {},
    )

    assert returned is actions
    assert "range_scope" not in row


# ---------------------------------------------------------------------------
# capability projection: one range table, capability view rows
# ---------------------------------------------------------------------------


def _engine_for(bundle, sheet: dict) -> tuple[Dnd2024CombatEngine, GameInstance]:
    instance = GameInstance(
        game_key=("test", "dnd2024-range-preview", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    return Dnd2024CombatEngine(bundle, EncounterAccess.sandbox()), instance


def _offered_capabilities(engine, instance) -> dict[str, dict]:
    state = ruleset_runtime.state(instance)
    state["combat"]["economy"].update({"action": 1, "bonus_action": 1})
    return {
        str(action["capability_id"]): action
        for action in engine.available_intents(instance, "gm")
        if action.get("type") == "class_capability"
    }


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def cleric_rows(bundle) -> dict[str, dict]:
    engine, instance = _engine_for(bundle, deepcopy(_cleric_sheet(bundle, 5)))
    _start(engine, instance)
    return _offered_capabilities(engine, instance)


@pytest.fixture(scope="module")
def paladin_rows(bundle) -> dict[str, dict]:
    engine, instance = _engine_for(bundle, deepcopy(_paladin_sheet(bundle, 9)))
    _start(engine, instance)
    return _offered_capabilities(engine, instance)


def test_capability_rows_declare_their_reach_from_the_shared_table(
    cleric_rows: dict[str, dict], paladin_rows: dict[str, dict],
) -> None:
    expected = {
        **{f"cleric:{key}": value for key, value in {
            "divine_spark": 30, "turn_undead": 30, "preserve_life": 30,
        }.items()},
        **{f"paladin:{key}": value for key, value in {
            "lay_on_hands": 5, "abjure_foes": 60,
        }.items()},
    }
    rows = {
        **{f"cleric:{key}": row for key, row in cleric_rows.items()},
        **{f"paladin:{key}": row for key, row in paladin_rows.items()},
    }
    for name, range_ft in expected.items():
        row = rows[name]
        assert row["range_ft"] == range_ft, name
        assert row["range_kind"] == "feet", name
        assert row["range_scope"]["kind"] == "targets", name
        assert row["range_scope"]["reach_ft"] == range_ft, name
        assert row["range_scope"]["long_reach_ft"] == 0, name

    assert paladin_rows["lay_on_hands"]["range_scope"]["targets"]
    assert paladin_rows["abjure_foes"]["range_scope"]["reach_ft"] == 60


def test_position_and_land_aid_rows_project_one_dimensional_slices() -> None:
    engine, instance = _land_druid(14)
    rows = _offered_capabilities(engine, instance)

    sanctuary = rows["natures_sanctuary"]
    assert sanctuary["range_ft"] == 120
    assert sanctuary["range_kind"] == "feet"
    assert sanctuary["origin_limit_ft"] == 120
    assert sanctuary["range_scope"] == {
        "kind": "cells",
        "cells": list(range(-120, 121)),
        "reach_ft": 120,
        "long_reach_ft": 0,
    }

    state = _state(instance)
    state["combat"]["economy"].update({"action": 1, "bonus_action": 1})
    land_aid = next(
        action for action in engine.available_intents(instance, "gm")
        if action.get("type") == "land_aid"
    )
    assert land_aid["range_scope"]["kind"] == "cells"
    assert land_aid["range_scope"]["reach_ft"] == 60
    assert land_aid["range_scope"]["cells"] == list(range(-60, 61))


def test_bonus_unarmed_strike_has_no_declared_reach_and_no_scope() -> None:
    runtime = Dnd2024Runtime()
    sheet = runtime.finalize_character(None, monk_draft(runtime))
    engine, instance = monk_instance(runtime, deepcopy(sheet), uid="gm")
    start_combat(engine, instance)
    rows = _offered_capabilities(engine, instance)

    row = rows["bonus_unarmed_strike"]
    assert row["range_ft"] == 0
    assert row["range_kind"] == ""
    assert "range_scope" not in row


def test_spell_repeat_view_declares_the_spells_own_range() -> None:
    bundle = Dnd2024Runtime().load_bundle("en")
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    actor = {"concentration": {"spell_ref": "spell:vampiric_touch"}}

    views = spell_repeat.views(
        catalog.spell_effects,
        {"spell:vampiric_touch": {"name": "Vampiric Touch"}},
        actor,
        {"action": 1},
    )

    assert len(views) == 1
    view = views[0]
    assert view.range_ft == 5
    assert view.range_kind == "self"
    payload = view.to_dict()
    assert payload["range_ft"] == 5
    assert payload["range_kind"] == "self"

    combat = _grid({PLAYER: (0, 0), NEAR: (1, 0), FAR: (2, 0)})
    row = {**payload, "type": "class_capability", "actor_id": PLAYER}
    range_scope.attach_range_scopes(
        combat, {"actor_id": PLAYER}, [row], catalog.spell_effects,
    )
    assert row["range_scope"]["kind"] == "targets"
    assert row["range_scope"]["reach_ft"] == 5
    assert NEAR in row["range_scope"]["targets"]
    assert FAR not in row["range_scope"]["targets"]


def _bundle_with_lay_on_hands_range(range_ft: int | None) -> object:
    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    entities = deepcopy(bundle.entities)
    catalog = entities["class_feature_catalog"]["srd_class_features"]
    for feature in catalog["classes"]["paladin"]["features"]:
        if isinstance(feature, dict) and feature.get("id") == "lay_on_hands":
            if range_ft is None:
                feature["parameters"].pop("target_range_ft", None)
            else:
                feature["parameters"]["target_range_ft"] = range_ft
    return replace(bundle, entities=entities)


def test_declared_range_drives_both_validation_and_projection(bundle) -> None:
    sheet = _paladin_sheet(bundle, 5)
    mutated = _bundle_with_lay_on_hands_range(45)
    resolver = Dnd2024ClassFeatureResolver(mutated)
    views = resolver.combat_capabilities(
        deepcopy(sheet["ruleset_character"]),
        {"action": 1, "bonus_action": 1}, actor_id="player:gm",
    )
    view = next(item for item in views if item.id == "lay_on_hands")
    assert view.range_ft == 45
    assert view.range_kind == "feet"

    def _attempt(active_bundle) -> dict:
        engine, instance = _engine_for(active_bundle, deepcopy(sheet))
        _add_ally(instance, deepcopy(sheet), uid="ally")
        _start(engine, instance)
        state = ruleset_runtime.state(instance)
        _set_turn(engine, instance, "player:gm")
        state["combat"]["positions"]["player:ally"] = 40
        return _capability(
            engine, instance, "lay_on_hands", dice=[],
            target_id="player:ally", healing_amount=1,
        )

    refused = _attempt(bundle)
    assert refused["ok"] is False
    assert "out of range (40 > 5 feet)" in refused["error"]

    accepted = _attempt(mutated)
    assert accepted["ok"] is True, accepted


def test_the_range_table_is_the_only_copy_of_each_default(monkeypatch) -> None:
    monkeypatch.setitem(
        CAPABILITY_RANGE_PARAMETERS, "lay_on_hands", ("target_range_ft", 45),
    )
    monkeypatch.setitem(
        CAPABILITY_RANGE_PARAMETERS, "intimidating_presence",
        ("target_range_ft", 12),
    )

    class _Features:
        @staticmethod
        def feature_value(character, feature_id, key, default, **_kwargs):
            return default

    def _feature_character(_actor):
        return {}

    divine = SimpleNamespace(
        features=_Features(), _feature_character=_feature_character,
    )
    capability = SimpleNamespace(id="lay_on_hands", feature_id="lay_on_hands")
    assert CombatDivineActionsMixin._capability_range(
        divine, {"actor_id": PLAYER}, capability,
    ) == 45

    distances = {"enemy:near": 10, "enemy:far": 20}
    ongoing = SimpleNamespace(
        features=_Features(),
        _feature_character=_feature_character,
        _actor_view=lambda instance, combat, target_id: {"hp": 50},
        _distance=lambda combat, first, second: distances[second],
    )
    presence = SimpleNamespace(
        id="intimidating_presence", feature_id="intimidating_presence",
    )
    refused = CombatOngoingEffectsMixin._validate_intimidating_presence(
        ongoing, None, {}, PLAYER, {"actor_id": PLAYER}, presence,
        {"target_ids": ["enemy:far"]},
    )
    allowed = CombatOngoingEffectsMixin._validate_intimidating_presence(
        ongoing, None, {}, PLAYER, {"actor_id": PLAYER}, presence,
        {"target_ids": ["enemy:near"]},
    )
    assert refused == "Intimidating Presence requires at least one living target within range"
    assert allowed == ""

    mutated = _bundle_with_lay_on_hands_range(None)
    sheet = _paladin_sheet(Dnd2024Runtime().load_bundle("en"), 5)
    resolver = Dnd2024ClassFeatureResolver(mutated)
    views = resolver.combat_capabilities(
        deepcopy(sheet["ruleset_character"]),
        {"action": 1, "bonus_action": 1}, actor_id="player:gm",
    )
    view = next(item for item in views if item.id == "lay_on_hands")
    assert view.range_ft == 45
