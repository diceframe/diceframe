"""Targeted unit & equivalence tests for DND-01 / DND-02 / DND-03 refactors.

Verifies:
1. Pure spatial cover / obscurement / aura queries and removal of ``_cover_depth``
   recursion guard and ``super(CombatAvailabilityMixin, self)`` MRO penetration.
2. State-owner combat reducer dispatch coverage, direct pure handler behavior,
   and atomic EventBatch rollback on mid-batch failure.
3. Fixed-seed multi-turn combat determinism across independent runs.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from random import Random
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.environment import (
    query_cover_record,
    query_cover_save_bonus,
    query_effective_obscurement,
    query_obscurement_row,
    query_saving_throw_aura_bonus,
    zone_cover_level,
)
from src.rulesets.dnd2024.combat.primitives import SMITE_OF_PROTECTION_CONDITION
from src.rulesets.dnd2024.combat.reducer import EVENT_HANDLERS
from src.rulesets.dnd2024.combat.reducer_common import ReduceContext
from src.rulesets.dnd2024.combat.reducer_conditions import CONDITION_HANDLERS
from src.rulesets.dnd2024.combat.reducer_economy import ECONOMY_HANDLERS
from src.rulesets.dnd2024.combat.reducer_health import HEALTH_HANDLERS
from src.rulesets.dnd2024.combat.reducer_resources import RESOURCE_HANDLERS
from src.rulesets.dnd2024.combat.reducer_spatial import SPATIAL_HANDLERS
from src.rulesets.dnd2024.combat.reducer_turn import TURN_HANDLERS
from src.rulesets.events import EventBatchError, stable_batch_id

from test_dnd2024_combat import _goblin, _instance, _start


@dataclass(frozen=True)
class _StubAuraDef:
    id: str
    owner: str
    parameters: dict[str, Any]


def _distance_1d(combat: dict[str, Any], first: str, second: str) -> int:
    positions = combat.get("positions") or {}
    return abs(int(positions.get(first, 0) or 0) - int(positions.get(second, 0) or 0))


def _rank_by_order(combat: dict[str, Any], actor_id: str) -> tuple[int, str]:
    order = combat.get("initiative") or []
    try:
        return (order.index(actor_id), actor_id)
    except ValueError:
        return (len(order), actor_id)


def _dummy_context() -> ReduceContext:
    def _conditions_of(
        snapshot: dict[str, Any], combat: dict[str, Any], target_id: str,
    ) -> dict[str, Any]:
        if target_id.startswith("player:"):
            raw = target_id.removeprefix("player:")
            return snapshot["characters"][raw].setdefault("conditions", {})
        if target_id.startswith("enemy:"):
            raw = target_id.removeprefix("enemy:")
            return combat["enemies"][raw].setdefault("conditions", {})
        raise EventBatchError(f"unsupported target: {target_id}")

    return ReduceContext(
        bundle=None,
        conditions_of=_conditions_of,
        expire_conditions=lambda *_args: None,
        remove_concentration_conditions=lambda *_args: None,
    )


def _minimal_snapshot() -> dict[str, Any]:
    return {
        "ruleset_state": {
            "state_schema_version": 1,
            "version": 1,
            "combat_history": [],
            "party": {"companions": {}},
            "combat": {
                "status": "active",
                "round": 1,
                "turn_index": 0,
                "initiative": ["player:gm", "enemy:goblin-1"],
                "enemies": {
                    "goblin-1": {
                        "id": "goblin-1",
                        "name": "Goblin",
                        "hp": 12,
                        "max_hp": 12,
                        "conditions": {},
                    },
                },
                "positions": {"player:gm": 0, "enemy:goblin-1": 5},
                "economy": {
                    "actor_id": "player:gm",
                    "action": 1,
                    "bonus_action": 1,
                    "movement": 30,
                    "speed": 30,
                },
                "pending_decisions": [],
                "position_mode": "theater",
                "reactions": {"player:gm": 1, "enemy:goblin-1": 1},
                "cover": {},
                "obscurement": {},
                "zones": {},
                "hands": {},
                "mounted": {},
                "attack_history": [],
                "mark_damage_history": [],
            },
        },
        "characters": {
            "gm": {
                "resources": {"hp": 20, "max_hp": 20, "temp_hp": 0, "class": {}},
                "conditions": {},
                "spellcasting": {"class": {"slots_current": {"1": 2}}},
                "features": {},
            },
        },
    }


# ---------------------------------------------------------------------------
# DND-03: Pure spatial queries, zero _cover_depth recursion guard, zero super()
# ---------------------------------------------------------------------------

def test_engine_has_no_cover_depth_recursion_guard() -> None:
    engine, _instance_obj = _instance()
    assert not hasattr(engine, "_cover_depth")
    assert "_cover_depth" not in getattr(type(engine), "__slots__", ())


def test_pure_cover_precedence_and_aura_tie_breaking() -> None:
    aura_def = _StubAuraDef(
        id="aura_of_protection",
        owner="class:paladin",
        parameters={"aura_range_ft": 10, "aura_save_bonus_ability": "cha"},
    )
    combat = {
        "initiative": ["player:paladin_b", "player:paladin_a", "player:ally"],
        "positions": {"player:paladin_a": 0, "player:paladin_b": 5, "player:ally": 5},
        "cover": {},
        "zones": {},
    }
    projected = [
        {
            "holder_id": "player:paladin_a",
            "definition": aura_def,
            "range_ft": 10,
            "character": {"abilities": {"cha": 16}},
            "owned": (aura_def,),
            "conditions": {
                SMITE_OF_PROTECTION_CONDITION: {
                    "cover_source_feature_id": "aura_of_protection",
                    "cover_armor_class_bonus": 2,
                    "cover_dex_save_bonus": 2,
                },
            },
        },
        {
            "holder_id": "player:paladin_b",
            "definition": aura_def,
            "range_ft": 10,
            "character": {"abilities": {"cha": 16}},
            "owned": (aura_def,),
            "conditions": {
                SMITE_OF_PROTECTION_CONDITION: {
                    "cover_source_feature_id": "aura_of_protection",
                    "cover_armor_class_bonus": 2,
                    "cover_dex_save_bonus": 2,
                },
            },
        },
    ]
    ally = {"actor_id": "player:ally", "side": "party"}

    # Equal aura bonuses break on initiative order (paladin_b acts before paladin_a).
    aura_cover = query_cover_record(
        combat, ally, projected,
        distance_fn=_distance_1d, initiative_rank_fn=_rank_by_order,
    )
    assert aura_cover["level"] == "half"
    assert aura_cover["armor_class_bonus"] == 2
    assert aura_cover["sources"][0]["source_actor_id"] == "player:paladin_b"

    # Saving throw bonus only applies to Dex saves and respects ignored axis.
    assert query_cover_save_bonus(aura_cover, "dex")["bonus"] == 2
    assert query_cover_save_bonus(aura_cover, "wis")["bonus"] == 0
    assert query_cover_save_bonus(
        aura_cover, "dex", axis=("ignored", "above"),
    )["bonus"] == 0

    # Aura saving throw bonus query uses the same explicit inputs cleanly.
    save_aura = query_saving_throw_aura_bonus(
        combat, ally, projected,
        distance_fn=_distance_1d, initiative_rank_fn=_rank_by_order,
    )
    assert save_aura["bonus"] == 3
    assert save_aura["sources"][0]["source_actor_id"] == "player:paladin_b"

    # Zone half cover applies to allies inside the cube, not enemies.
    combat["zones"] = {
        "sanctuary:player:druid": {
            "kind": "sanctuary",
            "shape": "cube",
            "size_ft": 15,
            "origin": 5,
            "half_cover": True,
            "beneficiaries": "allies",
            "projection": "theater_1d",
        },
    }
    assert zone_cover_level(combat, "player:ally", "party") == "half"
    assert zone_cover_level(combat, "enemy:goblin-1", "enemy") == "none"
    zone_row = query_cover_record(
        combat, ally, projected,
        distance_fn=_distance_1d, initiative_rank_fn=_rank_by_order,
    )
    assert zone_row["sources"] == ["zone:sanctuary"]

    # GM declared cover takes highest precedence over both zones and auras.
    combat["cover"] = {"player:ally": {"level": "three_quarters", "source": "gm"}}
    declared_row = query_cover_record(
        combat, ally, projected,
        distance_fn=_distance_1d, initiative_rank_fn=_rank_by_order,
    )
    assert declared_row["level"] == "three_quarters"
    assert declared_row["armor_class_bonus"] == 5
    assert declared_row["sources"] == ["gm:gm"]


def test_pure_obscurement_and_visibility_without_engine_state() -> None:
    combat = {
        "positions": {"player:scout": 0, "enemy:goblin-1": 20},
        "obscurement": {},
        "zones": {
            "dark-1": {
                "shape": "sphere",
                "size_ft": 20,
                "origin": 20,
                "level": "heavily",
                "magical": False,
                "projection": "theater_1d",
            },
        },
    }
    raw = query_obscurement_row(combat, "enemy:goblin-1")
    assert raw["level"] == "heavily"
    assert raw["blocks_sight"] is True

    plain = query_effective_obscurement(
        combat, "enemy:goblin-1", observer_senses={}, distance_ft=20,
    )
    assert plain["level"] == "heavily"
    assert plain["bypass"] == ""

    darkvision = query_effective_obscurement(
        combat, "enemy:goblin-1", observer_senses={"darkvision": 60}, distance_ft=20,
    )
    assert darkvision["level"] == "lightly"
    assert darkvision["bypass"] == "darkvision"

    blindsight = query_effective_obscurement(
        combat, "enemy:goblin-1", observer_senses={"blindsight": 30}, distance_ft=20,
    )
    assert blindsight["level"] == "none"
    assert blindsight["bypass"] == "blindsight"


def test_actor_view_computes_cover_without_recursive_actor_view_calls(monkeypatch) -> None:
    engine, instance = _instance()
    _start(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]

    calls = 0
    original = type(engine)._actor_view

    def _counting_actor_view(self, inst, cbt, actor_id):
        nonlocal calls
        calls += 1
        return original(self, inst, cbt, actor_id)

    monkeypatch.setattr(type(engine), "_actor_view", _counting_actor_view)
    view = engine._actor_view(instance, combat, "player:gm")
    assert view["cover"] == "none"
    # No cover -> _actor_view -> cover cycle: _actor_view is entered once.
    assert calls == 1


# ---------------------------------------------------------------------------
# DND-02: State-owner reducer dispatch equivalence & EventBatch atomicity
# ---------------------------------------------------------------------------

def test_reducer_dispatch_table_merges_all_state_owner_modules() -> None:
    for table in (
        TURN_HANDLERS,
        ECONOMY_HANDLERS,
        RESOURCE_HANDLERS,
        CONDITION_HANDLERS,
        SPATIAL_HANDLERS,
        HEALTH_HANDLERS,
    ):
        for event_type, handler in table.items():
            assert EVENT_HANDLERS[event_type] is handler
    assert "check.resolved" in EVENT_HANDLERS


def test_reducer_domain_handlers_preserve_cross_field_invariants() -> None:
    ctx = _dummy_context()
    snap = _minimal_snapshot()

    # Grapple start -> condition.applied(incapacitated) releases grapple ledger & condition.
    EVENT_HANDLERS["condition.applied"](
        snap,
        {"type": "condition.applied", "target_id": "enemy:goblin-1", "condition": "grappled", "source_actor_id": "player:gm"},
        ctx,
    )
    EVENT_HANDLERS["dnd2024.grapple.started"](
        snap,
        {"type": "dnd2024.grapple.started", "target_id": "enemy:goblin-1", "by": "player:gm", "dc": 13},
        ctx,
    )
    assert "enemy:goblin-1" in snap["ruleset_state"]["combat"]["grapples"]
    assert "grappled" in snap["ruleset_state"]["combat"]["enemies"]["goblin-1"]["conditions"]

    EVENT_HANDLERS["condition.applied"](
        snap,
        {"type": "condition.applied", "target_id": "player:gm", "condition": "incapacitated"},
        ctx,
    )
    assert snap["ruleset_state"]["combat"]["grapples"] == {}
    assert "grappled" not in snap["ruleset_state"]["combat"]["enemies"]["goblin-1"]["conditions"]

    # Hunter's mark resource.changed logs mark_damage_history without mutating HP.
    before_hp = snap["ruleset_state"]["combat"]["enemies"]["goblin-1"]["hp"]
    EVENT_HANDLERS["resource.changed"](
        snap,
        {
            "type": "resource.changed",
            "resource": "hp",
            "target_id": "enemy:goblin-1",
            "delta": -4,
            "feature_id": "hunter_s_mark",
            "source_actor_id": "player:gm",
        },
        ctx,
    )
    assert snap["ruleset_state"]["combat"]["enemies"]["goblin-1"]["hp"] == before_hp
    assert len(snap["ruleset_state"]["combat"]["mark_damage_history"]) == 1

    # Standard temp_hp keep-max and HP damage absorption.
    EVENT_HANDLERS["resource.changed"](
        snap,
        {"type": "resource.changed", "resource": "temp_hp", "target_id": "player:gm", "amount": 5},
        ctx,
    )
    EVENT_HANDLERS["resource.changed"](
        snap,
        {"type": "resource.changed", "resource": "hp", "target_id": "player:gm", "delta": -7},
        ctx,
    )
    assert snap["characters"]["gm"]["resources"]["temp_hp"] == 0
    assert snap["characters"]["gm"]["resources"]["hp"] == 18


def test_event_batch_commit_is_atomic_when_mid_batch_handler_fails() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    state_before = deepcopy(ruleset_runtime.state(instance))
    sheet_before = deepcopy(instance.get_character_sheet("gm"))
    version = int(state_before["version"])

    bad_intent = {
        "intent_id": "atomic-rollback-intent",
        "type": "attack",
        "expected_version": version,
    }
    bad_batch = {
        "batch_id": stable_batch_id(bad_intent, version),
        "intent_id": "atomic-rollback-intent",
        "intent_type": "attack",
        "expected_version": version,
        "result_version": version + 1,
        "source_ref": "srd-5.2.1:p24-p27:playing-the-game",
        "events": [
            {
                "type": "dnd2024.position.changed",
                "actor_id": "player:gm",
                "distance": 10,
                "movement_cost": 10,
            },
            {
                "type": "resource.changed",
                "resource": "hp",
                "target_id": "player:gm",
                "delta": -5,
            },
            {
                "type": "dnd2024.unknown.event_for_rollback",
            },
        ],
    }

    with pytest.raises(EventBatchError, match="unsupported event type"):
        engine.apply_batch(instance, bad_batch)

    assert ruleset_runtime.state(instance) == state_before
    assert instance.get_character_sheet("gm") == sheet_before


# ---------------------------------------------------------------------------
# Fixed-seed combat determinism equivalence
# ---------------------------------------------------------------------------

def _run_fixed_seed_skirmish(seed: int) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    engine, instance = _instance()
    rng = Random(seed)
    batches: list[dict[str, Any]] = []

    def _submit(intent: dict[str, Any]) -> None:
        state = ruleset_runtime.state(instance)
        payload = {
            **intent,
            "expected_version": int(state.get("version", 0) or 0),
        }
        resolved = engine.resolve_intent(instance, payload, rng)
        assert resolved["ok"] is True, resolved
        batch = resolved["event_batch"]
        applied = engine.apply_batch(instance, batch)
        assert applied["applied"] is True
        batches.append(deepcopy(batch))

    _submit({
        "intent_id": "start-1",
        "type": "combat.start",
        "submitted_by": "gm",
        "enemies": [{**_goblin(position=10), "hp": 30}],
    })

    moved_in = False
    for step in range(6):
        combat = ruleset_runtime.state(instance)["combat"]
        if combat.get("status") != "active":
            break
        current = combat["initiative"][int(combat.get("turn_index", 0) or 0)]
        if current == "player:gm":
            if not moved_in:
                _submit({
                    "intent_id": f"move-{step}",
                    "type": "move",
                    "submitted_by": "gm",
                    "actor_id": "player:gm",
                    "distance": 5,
                })
                moved_in = True
            _submit({
                "intent_id": f"atk-player-{step}",
                "type": "attack",
                "submitted_by": "gm",
                "actor_id": "player:gm",
                "target_id": "enemy:goblin-1",
                "weapon_ref": "item:greatsword",
            })
            if ruleset_runtime.state(instance)["combat"].get("status") == "active":
                _submit({
                    "intent_id": f"end-player-{step}",
                    "type": "end_turn",
                    "submitted_by": "gm",
                    "actor_id": "player:gm",
                })
        else:
            if not moved_in:
                _submit({
                    "intent_id": f"move-enemy-{step}",
                    "type": "move",
                    "submitted_by": "gm",
                    "actor_id": "enemy:goblin-1",
                    "distance": -5,
                })
                moved_in = True
            _submit({
                "intent_id": f"atk-enemy-{step}",
                "type": "attack",
                "submitted_by": "gm",
                "actor_id": "enemy:goblin-1",
                "target_id": "player:gm",
                "attack_id": "scimitar",
            })
            if ruleset_runtime.state(instance)["combat"].get("status") == "active":
                _submit({
                    "intent_id": f"end-enemy-{step}",
                    "type": "end_turn",
                    "submitted_by": "gm",
                    "actor_id": "enemy:goblin-1",
                })

    return (
        batches,
        deepcopy(ruleset_runtime.state(instance)),
        deepcopy(instance.get_character_sheet("gm")),
    )


def test_fixed_seed_combat_produces_identical_batches_and_state() -> None:
    batches_a, state_a, sheet_a = _run_fixed_seed_skirmish(20240501)
    batches_b, state_b, sheet_b = _run_fixed_seed_skirmish(20240501)

    assert len(batches_a) >= 4
    assert batches_a == batches_b
    assert state_a == state_b
    assert sheet_a == sheet_b


def test_capability_availability_works_without_mro_super() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, "player:gm")
    economy = combat["economy"]
    raw_views = engine._feature_combat_capabilities(actor, economy)
    filtered_views = engine._available_class_capabilities(actor, economy)
    assert isinstance(raw_views, tuple)
    assert isinstance(filtered_views, tuple)
    # Filtered set is always a subset of raw catalog views.
    assert {v.id for v in filtered_views} <= {v.id for v in raw_views}
