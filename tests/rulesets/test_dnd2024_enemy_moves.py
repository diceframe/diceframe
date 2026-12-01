"""S0-MM9C：花一个池买来的位移。"""

from __future__ import annotations

from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-enemy-move", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    first = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _prowl() -> dict:
    return {
        "id": "move-0", "name": "Prowl", "kind": "grant_move",
        "cost": "bonus_action",
        "distance": {"kind": "speed", "multiplier": 1},
        "provokes": False,
        "only_in_forms": ["tiger-humanoid-hybrid"],
    }


def _leap() -> dict:
    return {
        "id": "move-0", "name": "Leap", "kind": "grant_move",
        "cost": "bonus_action",
        "distance": {"kind": "fixed", "feet": 30},
        "cost_feet": 10,
        "provokes": True,
    }


def _form() -> dict:
    return {
        "id": "form-0", "name": "Shape-Shift", "kind": "form_change",
        "cost": "bonus_action",
        "forms": [
            {"id": "tiger-humanoid-hybrid", "size": "large"},
            {"id": "tiger", "size": "large"},
        ],
    }


def _enemy(action: dict) -> dict:
    return {
        "id": "probe-1", "name": "Probe", "hp": 60, "armor_class": 12,
        "speed": 40, "position": 120, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {}, "attacks": [], "actions": [action],
    }


def _start(engine, instance, enemy: dict) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _move(engine, instance, *, distance: int, action_id: str = "move-0", expect_ok=True) -> dict:
    intent = {
        "intent_id": f"move-{distance}-{action_id}", "type": "move",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:probe-1", "distance": -distance,
        "action_id": action_id,
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1]))
    if not expect_ok:
        return resolved
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]


def test_a_granted_move_spends_the_bonus_action_and_moves() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_leap()))

    batch = _move(engine, instance, distance=30)

    spent = [
        event for event in batch["events"] if event.get("type") == "dnd2024.action.spent"
    ]
    assert [event["resource"] for event in spent] == ["bonus_action"]
    positions = ruleset_runtime.state(instance)["combat"]["positions"]
    assert positions["enemy:probe-1"] == 90


def test_a_leap_charges_ten_feet_for_thirty() -> None:
    """"jumps up to 30 feet by spending 10 feet of movement"：几何 30，扣费 10。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_leap()))

    _move(engine, instance, distance=30)

    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["movement"] == 30, "40 尺速度只该被扣 10 尺"


def test_a_granted_move_cannot_go_further_than_it_allows() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_leap()))

    resolved = _move(engine, instance, distance=40, expect_ok=False)

    assert resolved["ok"] is False
    assert "further than the action allows" in resolved["error"]


def test_a_spent_bonus_action_refuses_the_granted_move() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_leap()))
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 0

    resolved = _move(engine, instance, distance=10, expect_ok=False)

    assert resolved["ok"] is False
    assert "bonus action" in resolved["error"]


def test_a_form_limited_move_is_refused_in_the_true_form() -> None:
    """Prowl 只在 Tiger 或 Hybrid 形态下可用；真身里它不该被解析到。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_prowl()))

    resolved = _move(engine, instance, distance=10, expect_ok=False)

    assert resolved["ok"] is False
    assert "not available to the actor" in resolved["error"]


def test_the_projection_reports_the_reach_and_the_cost() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_leap()))

    options = engine.available_intents(instance, "gm")
    entry = next(
        row for row in options
        if row.get("type") == "grant_move" and row.get("action_id") == "move-0"
    )

    assert entry["distance_ft"] == 30
    assert entry["cost_feet"] == 10
    assert entry["provokes"] is True
    assert entry["cost"] == "bonus_action"
