"""S0-MM22: stat-block teleport actions (GAP-119).

The importer turns the printed Teleport sentences into a `teleport` action; the
engine spends the declared pool and lands through the shared teleport plan:
no movement cost, no opportunity attacks, grid landing free and in range,
and Balor's optional willing ally within 10 feet.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.validation_teleport import validate_teleport_action
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_srd_importer import IMP


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


BLINK_TELEPORT = (
    "The dog teleports up to 40 feet to an unoccupied space it can see."
)
MARILITH_TELEPORT = (
    "The marilith teleports up to 120 feet to an unoccupied space it can see."
)
BALOR_TELEPORT = (
    "The balor teleports itself or a willing demon within 10 feet of itself "
    "up to 60 feet to an unoccupied space the balor can see."
)
NALFESHNEE_TELEPORT = (
    "The nalfeshnee teleports up to 120 feet to an unoccupied space it can see."
)
TREE_STRIDE = (
    "If within 5 feet of a Large or bigger tree, the dryad teleports to an "
    "unoccupied space within 5 feet of a second Large or bigger tree that is "
    "within 60 feet of the previous tree."
)

BOARD = {
    "id": "scene:crypt", "width": 10, "height": 8, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}


def _action(
    name: str, desc: str, action_type: str = "BONUS_ACTION", **extra,
) -> dict:
    rows = IMP.map_actions(
        [{"name": name, "action_type": action_type, "desc": desc, **extra}], [],
    )
    assert len(rows) == 1, rows
    return rows[0]


def _character(runtime: Dnd2024Runtime, preset_id: str = "stalwart_guardian") -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-teleport-actions", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime)
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _enemy(
    action: dict | None = None, *, enemy_id: str = "monster-1",
    position: int = 30, extra: dict | None = None,
) -> dict:
    row = {
        "id": enemy_id, "name": "Monster", "hp": 60, "armor_class": 16,
        "speed": 30, "position": position, "initiative_modifier": 30, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {}, "attacks": [], "actions": [action] if action else [],
    }
    row.update(extra or {})
    return row


def _start(
    engine, instance, enemies: list[dict], *, grid: bool = False,
    positions: dict | None = None, walls: list[dict] | None = None,
) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemies,
    }
    if grid:
        intent["board"] = {**BOARD, "walls": list(walls or [])}
        intent["spatial_positions"] = positions or {
            "player:gm": {"x": 1, "y": 1},
            "enemy:monster-1": {"x": 5, "y": 5},
        }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]


def _teleport(
    engine, instance, *, actor: str = "enemy:monster-1", action_id: str = "teleport-0",
    distance: int | None = None, cell: dict | None = None, target_id: str | None = None,
) -> dict:
    intent = {
        "intent_id": f"teleport-{ruleset_runtime.state(instance)['version']}",
        "type": "teleport",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": actor, "action_id": action_id,
    }
    if distance is not None:
        intent["teleport_distance"] = distance
    if cell is not None:
        intent["target_cell"] = cell
    if target_id is not None:
        intent["target_id"] = target_id
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 1, 1]))
    if resolved.get("ok"):
        applied = engine.apply_batch(instance, resolved["event_batch"])
        assert applied["applied"] is True, applied
    return resolved


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _enemy_state(instance, enemy_id: str = "monster-1") -> dict:
    return ruleset_runtime.state(instance)["combat"]["enemies"][enemy_id]


# ---------------------------------------------------------------------------
# Importer shapes
# ---------------------------------------------------------------------------


def test_blink_dog_teleport_is_a_bonus_action_with_recharge() -> None:
    row = _action(
        "Teleport (Recharge 4-6)", BLINK_TELEPORT,
        usage_limits={"type": "RECHARGE", "param": 4},
    )

    assert row["kind"] == "teleport"
    assert row["cost"] == "bonus_action"
    assert row["distance"] == {"kind": "fixed", "feet": 40}
    assert row["requires_sight"] is True
    assert row["usage_limits"] == {"recharge": {"from": 4, "to": 6}}
    assert "willing_ally_within_ft" not in row


def test_marilith_teleport_carries_its_recharge_window() -> None:
    row = _action(
        "Teleport", MARILITH_TELEPORT, usage_limits={"type": "RECHARGE", "param": 5},
    )

    assert row["distance"] == {"kind": "fixed", "feet": 120}
    assert row["usage_limits"] == {"recharge": {"from": 5, "to": 6}}


def test_balor_teleport_allows_a_willing_ally_within_ten_feet() -> None:
    row = _action("Teleport", BALOR_TELEPORT)

    assert row["cost"] == "bonus_action"
    assert row["distance"] == {"kind": "fixed", "feet": 60}
    assert row["willing_ally_within_ft"] == 10
    assert "usage_limits" not in row


def test_an_action_teleport_omits_the_bonus_action_cost() -> None:
    row = _action("Teleport", NALFESHNEE_TELEPORT, action_type="ACTION")

    assert row["kind"] == "teleport"
    assert "cost" not in row
    assert row["distance"] == {"kind": "fixed", "feet": 120}


def test_tree_stride_is_not_a_plain_teleport() -> None:
    assert IMP.parse_teleport_action({
        "name": "Tree Stride", "action_type": "BONUS_ACTION", "desc": TREE_STRIDE,
    }) is None


def test_a_teleport_declaration_rejects_unknown_fields_and_bad_distance() -> None:
    with pytest.raises(CombatIntentError):
        validate_teleport_action({
            "id": "teleport-0", "name": "Teleport", "kind": "teleport",
            "distance": {"kind": "fixed", "feet": 40}, "targets": [],
        }, "teleport")
    with pytest.raises(CombatIntentError):
        validate_teleport_action({
            "id": "teleport-0", "name": "Teleport", "kind": "teleport",
            "distance": {"kind": "speed", "multiplier": 1},
        }, "teleport")
    with pytest.raises(CombatIntentError):
        validate_teleport_action({
            "id": "teleport-0", "name": "Teleport", "kind": "teleport",
            "distance": {"kind": "fixed", "feet": 40},
            "requires_sight": "yes",
        }, "teleport")


# ---------------------------------------------------------------------------
# Engine: theater and grid landing
# ---------------------------------------------------------------------------


def test_blink_dog_teleports_without_spending_movement_or_provoking() -> None:
    engine, instance = _instance()
    teleport = _action(
        "Teleport (Recharge 4-6)", BLINK_TELEPORT,
        usage_limits={"type": "RECHARGE", "param": 4},
    )
    _start(engine, instance, [_enemy(teleport, position=5)])

    visible = [
        entry for entry in engine.available_intents(instance, "gm")
        if entry.get("type") == "teleport"
    ]
    assert visible and visible[0]["action_id"] == "teleport-0"
    assert visible[0]["distance_ft"] == 40
    assert visible[0]["cost"] == "bonus_action"

    resolved = _teleport(engine, instance, distance=40)
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert _of_type(events, "dnd2024.decision.pending") == []
    spent = _of_type(events, "dnd2024.action.spent")
    assert [event["resource"] for event in spent] == ["bonus_action"]
    used = _of_type(events, "dnd2024.action.used")
    assert used and used[0]["action_id"] == "teleport-0"
    moved = _of_type(events, "dnd2024.position.changed")
    assert len(moved) == 1
    assert moved[0]["actor_id"] == "enemy:monster-1"
    assert moved[0]["distance"] == 40 and moved[0]["forced"] is True
    assert moved[0]["movement_cost"] == 0
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["positions"]["enemy:monster-1"] == 45
    assert combat["economy"]["bonus_action"] == 0
    assert combat["economy"]["movement"] == 30
    assert _enemy_state(instance)["usage"]["teleport-0"]["available"] is False


def test_teleport_beyond_the_printed_distance_is_rejected() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(_action("Teleport", MARILITH_TELEPORT))])

    rejected = _teleport(engine, instance, distance=125)
    assert rejected["ok"] is False
    assert "exceeds" in str(rejected.get("error") or "")


def test_grid_teleport_checks_range_and_occupancy() -> None:
    engine, instance = _instance()
    action = {
        "id": "teleport-0", "name": "Teleport", "kind": "teleport",
        "cost": "bonus_action", "distance": {"kind": "fixed", "feet": 20},
    }
    _start(engine, instance, [_enemy(action)], grid=True)

    occupied = _teleport(engine, instance, cell={"x": 1, "y": 1})
    assert occupied["ok"] is False
    assert "occupies that cell" in str(occupied.get("error") or "")
    too_far = _teleport(engine, instance, cell={"x": 0, "y": 5})
    assert too_far["ok"] is False
    assert "range" in str(too_far.get("error") or "")

    resolved = _teleport(engine, instance, cell={"x": 7, "y": 5})
    assert resolved["ok"] is True, resolved
    moved = _of_type(resolved["event_batch"]["events"], "dnd2024.position.changed")
    assert moved[0]["target_cell"] == {"x": 7, "y": 5}
    positions = ruleset_runtime.state(instance)["combat"]["spatial_position"]
    assert positions["enemy:monster-1"]["x"] == 7
    assert positions["enemy:monster-1"]["y"] == 5


def test_balor_can_teleport_a_willing_ally_within_ten_feet() -> None:
    engine, instance = _instance()
    balor = _enemy(_action("Teleport", BALOR_TELEPORT), enemy_id="balor")
    demon = _enemy(enemy_id="demon", position=35)
    _start(engine, instance, [balor, demon])
    # Balor at 30 ft, demon at 35 ft (within 10 ft of the balor).

    resolved = _teleport(
        engine, instance, actor="enemy:balor", target_id="enemy:demon",
        distance=20,
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    moved = _of_type(events, "dnd2024.position.changed")
    assert [event["actor_id"] for event in moved] == ["enemy:demon"]
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["positions"]["enemy:demon"] == 55
    assert combat["positions"]["enemy:balor"] == 30
    assert combat["economy"]["bonus_action"] == 0
    assert combat["enemies"]["balor"]["usage"]["teleport-0"]["available"] is True


def test_balor_cannot_teleport_a_hostile_or_distant_target() -> None:
    engine, instance = _instance()
    balor = _enemy(_action("Teleport", BALOR_TELEPORT), enemy_id="balor")
    far_demon = _enemy(enemy_id="demon", position=50)
    _start(engine, instance, [balor, far_demon])

    hostile = _teleport(
        engine, instance, actor="enemy:balor", target_id="player:gm", distance=20,
    )
    assert hostile["ok"] is False
    assert "willing" in str(hostile.get("error") or "")
    distant = _teleport(
        engine, instance, actor="enemy:balor", target_id="enemy:demon", distance=20,
    )
    assert distant["ok"] is False
    assert "within" in str(distant.get("error") or "")


def test_an_ally_only_teleport_rejects_a_second_creature() -> None:
    engine, instance = _instance()
    blink = _enemy(_action("Teleport", BLINK_TELEPORT), enemy_id="dog")
    ally = _enemy(enemy_id="ally", position=32)
    _start(engine, instance, [blink, ally])

    rejected = _teleport(
        engine, instance, actor="enemy:dog", target_id="enemy:ally", distance=20,
    )
    assert rejected["ok"] is False
    assert "cannot move another creature" in str(rejected.get("error") or "")

def test_a_blinded_teleporter_cannot_see_its_destination() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(
        _action("Teleport", BLINK_TELEPORT), position=5,
    )])
    _enemy_state(instance)["conditions"] = {"blinded": {"source": "test"}}

    rejected = _teleport(engine, instance, distance=10)
    assert rejected["ok"] is False
    assert "not visible" in str(rejected.get("error") or "")


def test_grid_teleport_needs_a_visible_landing_cell() -> None:
    engine, instance = _instance()
    action = {
        "id": "teleport-0", "name": "Teleport", "kind": "teleport",
        "cost": "bonus_action", "distance": {"kind": "fixed", "feet": 20},
        "requires_sight": True,
    }
    _start(
        engine, instance, [_enemy(action)], grid=True,
        walls=[{"id": "w", "x0": 6, "y0": 0, "x1": 6, "y1": 8}],
    )

    behind_wall = _teleport(engine, instance, cell={"x": 8, "y": 5})
    assert behind_wall["ok"] is False
    assert "not visible" in str(behind_wall.get("error") or "")
    visible = _teleport(engine, instance, cell={"x": 3, "y": 5})
    assert visible["ok"] is True, visible


def test_a_closed_door_blocks_the_landing_sight_and_an_open_one_does_not() -> None:
    action = {
        "id": "teleport-0", "name": "Teleport", "kind": "teleport",
        "cost": "bonus_action", "distance": {"kind": "fixed", "feet": 20},
        "requires_sight": True,
    }
    door = {
        "id": "door", "x0": 6, "y0": 0, "x1": 6, "y1": 8,
        "door": True, "door_state": "closed",
    }
    closed_engine, closed_instance = _instance()
    _start(closed_engine, closed_instance, [_enemy(action)], grid=True, walls=[door])
    closed = _teleport(closed_engine, closed_instance, cell={"x": 8, "y": 5})
    assert closed["ok"] is False
    assert "not visible" in str(closed.get("error") or "")

    open_engine, open_instance = _instance()
    _start(
        open_engine, open_instance, [_enemy(action)], grid=True,
        walls=[{**door, "door_state": "open"}],
    )
    opened = _teleport(open_engine, open_instance, cell={"x": 8, "y": 5})
    assert opened["ok"] is True, opened


def test_balor_ally_teleport_is_sighted_by_the_balor_and_measured_from_the_ally() -> None:
    engine, instance = _instance()
    balor = _enemy(_action("Teleport", BALOR_TELEPORT), enemy_id="balor")
    demon = _enemy(enemy_id="demon", position=35)
    _start(engine, instance, [balor, demon])
    moved = _teleport(
        engine, instance, actor="enemy:balor", target_id="enemy:demon", distance=60,
    )
    assert moved["ok"] is True, moved
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["positions"]["enemy:demon"] == 95
    assert combat["positions"]["enemy:balor"] == 30

    blind_engine, blind_instance = _instance()
    _start(blind_engine, blind_instance, [
        _enemy(_action("Teleport", BALOR_TELEPORT), enemy_id="balor"),
        _enemy(enemy_id="demon", position=35),
    ])
    enemies = ruleset_runtime.state(blind_instance)["combat"]["enemies"]
    enemies["balor"]["conditions"] = {"blinded": {"source": "test"}}
    rejected = _teleport(
        blind_engine, blind_instance, actor="enemy:balor",
        target_id="enemy:demon", distance=20,
    )
    assert rejected["ok"] is False
    assert "not visible" in str(rejected.get("error") or "")


def test_availability_projects_willing_ally_targets_within_distance() -> None:
    engine, instance = _instance()
    balor = _enemy(_action("Teleport", BALOR_TELEPORT), enemy_id="balor", position=30)
    near = _enemy(enemy_id="near-demon", position=35)
    far = _enemy(enemy_id="far-demon", position=55)
    _start(engine, instance, [balor, near, far])

    visible = [
        entry for entry in engine.available_intents(instance, "gm")
        if entry.get("type") == "teleport"
    ]
    assert len(visible) == 1
    assert visible[0]["willing_ally_within_ft"] == 10
    assert visible[0]["targets"] == ["enemy:near-demon"]


