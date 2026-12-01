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
        if row.get("type") == "move" and row.get("action_id") == "move-0"
    )

    assert entry["distance_ft"] == 30
    assert entry["cost_feet"] == 10
    assert entry["provokes"] is True
    assert entry["cost"] == "bonus_action"

    # 投影发出的 type/action_id 必须可直接提交给引擎。
    resolved = engine.resolve_intent(
        instance,
        {
            "intent_id": "projected-leap",
            "type": entry["type"],
            "expected_version": entry["expected_version"],
            "submitted_by": "gm",
            "actor_id": entry["actor_id"],
            "action_id": entry["action_id"],
            "distance": -30,
        },
        SequenceRng([1]),
    )
    assert resolved["ok"] is True, resolved


def test_a_form_limited_move_is_hidden_in_true_form_and_shown_after_shifting() -> None:
    """真身下 Prowl 不应出现在投影里，变身为 Hybrid 后才出现。"""

    engine, instance = _instance()
    enemy = _enemy(_prowl())
    enemy["actions"].append(_form())
    _start(engine, instance, enemy)

    before = engine.available_intents(instance, "gm")
    assert not any(row.get("action_id") == "move-0" for row in before)

    shift = engine.resolve_intent(
        instance,
        {
            "intent_id": "shift-hybrid",
            "type": "form.change",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "actor_id": "enemy:probe-1",
            "action_id": "form-0",
            "form_id": "tiger-humanoid-hybrid",
        },
        SequenceRng([1]),
    )
    assert shift["ok"] is True, shift
    assert engine.apply_batch(instance, shift["event_batch"])["applied"] is True
    # 模拟下回合刷新附赠动作池。
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 1

    after = engine.available_intents(instance, "gm")
    entry = next(
        row for row in after
        if row.get("type") == "move" and row.get("action_id") == "move-0"
    )
    assert entry["distance_ft"] == 40
    assert entry["provokes"] is False


def test_bonus_action_move_remains_projected_after_spending_main_action() -> None:
    """主动作耗尽后，附赠动作位移仍必须出现在可用意图里。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_leap()))
    ruleset_runtime.state(instance)["combat"]["economy"]["action"] = 0

    options = engine.available_intents(instance, "gm")
    assert any(
        row.get("type") == "move" and row.get("action_id") == "move-0"
        for row in options
    )


def test_non_provoking_granted_move_skips_oa_without_clearing_move_allowance() -> None:
    """provokes=False 跳过借机攻击，但不能误清 economy 里已有的 move_allowance。"""

    engine, instance = _instance()
    enemy = _enemy(_prowl())
    enemy["position"] = 5
    _start(engine, instance, enemy)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"]["player:gm"] = 0
    combat["enemies"]["probe-1"]["form"] = {"form_id": "tiger-humanoid-hybrid", "size": "large"}
    combat["economy"]["move_allowance"] = {"amount": 15, "target_id": None}

    resolved = engine.resolve_intent(
        instance,
        {
            "intent_id": "prowl-away",
            "type": "move",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "actor_id": "enemy:probe-1",
            "action_id": "move-0",
            "distance": 20,
        },
        SequenceRng([1]),
    )
    assert resolved["ok"] is True, resolved
    assert resolved.get("pending_decision") is None
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert ruleset_runtime.state(instance)["combat"]["economy"].get("move_allowance") == {
        "amount": 15,
        "target_id": None,
    }


def test_provoking_leap_keeps_discounted_cost_across_opportunity_attack() -> None:
    """贴脸触发借机攻击时，Leap 先扣附赠动作，且恢复移动后仍只扣 10 尺而非 30 尺。"""

    engine, instance = _instance()
    enemy = _enemy(_leap())
    enemy["position"] = 5
    _start(engine, instance, enemy)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"]["player:gm"] = 0
    combat["economy"]["movement"] = 10

    first = engine.resolve_intent(
        instance,
        {
            "intent_id": "leap-oa",
            "type": "move",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "actor_id": "enemy:probe-1",
            "action_id": "move-0",
            "distance": 30,
        },
        SequenceRng([1]),
    )
    assert first["ok"] is True, first
    decision = first.get("pending_decision")
    assert decision is not None and decision["kind"] == "opportunity_attack"
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True
    assert ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] == 0

    decline = engine.resolve_intent(
        instance,
        {
            "intent_id": "decline-oa",
            "type": "decision.resolve",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "decision_id": decision["decision_id"],
            "option": "decline",
        },
        SequenceRng([1]),
    )
    assert decline["ok"] is True, decline
    applied = engine.apply_batch(instance, decline["event_batch"])
    assert applied["applied"] is True, applied
    combat_after = ruleset_runtime.state(instance)["combat"]
    assert combat_after["positions"]["enemy:probe-1"] == 35
    assert combat_after["economy"]["movement"] == 0


def _charge() -> dict:
    return {
        "id": "move-0", "name": "Charge", "kind": "grant_move",
        "cost": "bonus_action",
        "distance": {"kind": "speed", "multiplier": 0.5},
        "provokes": True,
        "toward": "target",
    }


def test_toward_target_move_refuses_retreat_and_allows_approach_in_1d() -> None:
    """toward=target 必须朝敌对目标缩短距离，背离敌人被拒绝且投影带 toward。"""

    engine, instance = _instance()
    enemy = _enemy(_charge())
    enemy["position"] = 60
    _start(engine, instance, enemy)
    ruleset_runtime.state(instance)["combat"]["positions"]["player:gm"] = 0

    options = engine.available_intents(instance, "gm")
    entry = next(
        row for row in options
        if row.get("type") == "move" and row.get("action_id") == "move-0"
    )
    assert entry["toward"] == "target"
    assert entry["distance_ft"] == 20

    away = engine.resolve_intent(
        instance,
        {
            "intent_id": "charge-away",
            "type": "move",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "actor_id": "enemy:probe-1",
            "action_id": "move-0",
            "distance": 15,
        },
        SequenceRng([1]),
    )
    assert away["ok"] is False
    assert "closer to a hostile target" in away["error"]

    toward = _move(engine, instance, distance=15)
    assert any(event.get("type") == "dnd2024.position.changed" for event in toward["events"])
    assert ruleset_runtime.state(instance)["combat"]["positions"]["enemy:probe-1"] == 45


def test_toward_target_move_enforces_direction_on_grid() -> None:
    """网格模式下 toward=target 拒绝背离与等距横向移动，允许向敌对目标靠近。"""

    engine, instance = _instance()
    enemy = _enemy(_charge())
    start_intent = {
        "intent_id": "start-grid-charge",
        "type": "combat.start",
        "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [enemy],
        "board": {"id": "charge-board", "width": 12, "height": 12, "cell_size": 5},
        "spatial_positions": {
            "player:gm": {"x": 2, "y": 2},
            "enemy:probe-1": {"x": 6, "y": 2},
        },
    }
    started = engine.resolve_intent(instance, start_intent, SequenceRng([1, 20]))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True

    retreat = engine.resolve_intent(
        instance,
        {
            "intent_id": "grid-charge-retreat",
            "type": "move",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "actor_id": "enemy:probe-1",
            "action_id": "move-0",
            "target_cell": {"x": 8, "y": 2},
        },
        SequenceRng([1]),
    )
    assert retreat["ok"] is False
    assert "closer to a hostile target" in retreat["error"]

    sideways = engine.resolve_intent(
        instance,
        {
            "intent_id": "grid-charge-sideways",
            "type": "move",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "actor_id": "enemy:probe-1",
            "action_id": "move-0",
            "target_cell": {"x": 6, "y": 4},
        },
        SequenceRng([1]),
    )
    assert sideways["ok"] is False
    assert "closer to a hostile target" in sideways["error"]

    approach = engine.resolve_intent(
        instance,
        {
            "intent_id": "grid-charge-approach",
            "type": "move",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "actor_id": "enemy:probe-1",
            "action_id": "move-0",
            "target_cell": {"x": 4, "y": 2},
        },
        SequenceRng([1]),
    )
    assert approach["ok"] is True, approach
    assert engine.apply_batch(instance, approach["event_batch"])["applied"] is True
    assert ruleset_runtime.state(instance)["combat"]["spatial_position"]["enemy:probe-1"]["x"] == 4
