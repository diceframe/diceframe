"""S0-MM9B：敌人的形态是战斗内状态，只改尺寸与速度。"""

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
        game_key=("test", "dnd2024-enemy-form", "bot"),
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


def _form_action() -> dict:
    return {
        "id": "form-0", "name": "Shape-Shift", "kind": "form_change",
        "cost": "bonus_action",
        "forms": [
            {"id": "hybrid", "size": "large"},
            {"id": "wolf", "size": "medium", "speeds": {"walk": 40}},
        ],
    }


def _enemy(action: dict | None = None) -> dict:
    return {
        "id": "werewolf-1", "name": "Werewolf", "hp": 30, "armor_class": 12,
        "speed": 30, "position": 30, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {}, "attacks": [],
        "actions": [action if action is not None else _form_action()],
    }


def _start(engine, instance, enemy: dict) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _shift(engine, instance, *, form_id, expect_ok=True, tag="1") -> dict:
    intent = {
        "intent_id": f"form-{tag}", "type": "form.change",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:werewolf-1",
        "action_id": "form-0", "form_id": form_id,
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1]))
    if not expect_ok:
        return resolved
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]


def test_a_form_change_spends_the_bonus_action_and_records_the_form() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy())

    batch = _shift(engine, instance, form_id="hybrid")

    spent = [
        event for event in batch["events"]
        if event.get("type") == "dnd2024.action.spent"
    ]
    assert [event["resource"] for event in spent] == ["bonus_action"]
    enemy = ruleset_runtime.state(instance)["combat"]["enemies"]["werewolf-1"]
    assert enemy["form"] == {"form_id": "hybrid", "size": "large"}
    assert int(ruleset_runtime.state(instance)["combat"]["economy"]["action"]) == 1


def test_the_view_reports_the_form_size_and_speed() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy())
    _shift(engine, instance, form_id="wolf")

    state = ruleset_runtime.state(instance)
    view = engine._actor_view(instance, state["combat"], "enemy:werewolf-1")
    actors = engine.gameplay_view(instance)["combat"]["actors"]
    actor = next(row for row in actors if row["actor_id"] == "enemy:werewolf-1")

    assert view["size"] == "medium"
    assert view["speeds"]["walk"] == 40
    assert actor["speed"] == 40, "形态覆盖的速度要进移动预算读的那个字段"


def test_reverting_to_the_true_form_drops_the_override() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy())
    _shift(engine, instance, form_id="hybrid")

    # 一个 bonus action 已经花掉：这里直接把它还给这个回合，避免测试牵扯
    # 轮转顺序——要证明的是"变回真身会清掉覆盖"。
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 1
    _shift(engine, instance, form_id=None, tag="revert")

    enemy = ruleset_runtime.state(instance)["combat"]["enemies"]["werewolf-1"]
    assert "form" not in enemy
    state = ruleset_runtime.state(instance)
    view = engine._actor_view(instance, state["combat"], "enemy:werewolf-1")
    assert view["size"] == "medium"
    assert view["speed"] == 30


def test_an_undeclared_form_is_refused() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy())

    resolved = _shift(engine, instance, form_id="dragon", expect_ok=False)

    assert resolved["ok"] is False
    assert "not declared" in resolved["error"]


def test_changing_into_the_form_it_already_has_is_refused() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy())
    _shift(engine, instance, form_id="hybrid")

    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 1
    resolved = _shift(engine, instance, form_id="hybrid", expect_ok=False, tag="again")

    assert resolved["ok"] is False
    assert "already in that form" in resolved["error"]


def test_a_form_change_without_a_form_id_is_refused() -> None:
    """``form_id: null`` 是"变回真身"，缺字段不是——两者不能混。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy())

    intent = {
        "intent_id": "form-missing", "type": "form.change",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:werewolf-1",
        "action_id": "form-0",
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1]))

    assert resolved["ok"] is False
    assert "needs form_id" in resolved["error"]


def test_the_projection_offers_the_forms_and_the_current_one() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy())

    options = engine.available_intents(instance, "gm")
    entry = next(
        row for row in options
        if row.get("type") == "form.change" and row.get("action_id") == "form-0"
    )

    assert [form["id"] for form in entry["forms"]] == ["hybrid", "wolf"]
    assert entry["current_form"] == ""
    assert entry["cost"] == "bonus_action"
    # 投影出来的 type 必须可直接作为意图提交，不能出现 form_change vs form.change 失配。
    resolved = engine.resolve_intent(instance, {
        "intent_id": "form-projected",
        "type": entry["type"],
        "expected_version": entry["expected_version"],
        "submitted_by": "gm",
        "actor_id": entry["actor_id"],
        "action_id": entry["action_id"],
        "form_id": entry["forms"][0]["id"],
    }, SequenceRng([1]))
    assert resolved["ok"] is True, resolved


def test_grid_footprint_grows_on_shift_and_restores_on_revert() -> None:
    """网格中变大占 2×2，变回真身时必须恢复为原体型 1×1。"""

    engine, instance = _instance()
    intent = {
        "intent_id": "start-grid", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [_enemy()],
        "board": {"id": "scene-1", "width": 10, "height": 10, "cell_ft": 5},
        "spatial_positions": {
            "player:gm": {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
            "enemy:werewolf-1": {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}},
        },
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    _shift(engine, instance, form_id="hybrid", tag="grow")
    pos = ruleset_runtime.state(instance)["combat"]["spatial_position"]["enemy:werewolf-1"]
    assert pos["footprint"] == {"w": 2, "h": 2}

    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 1
    _shift(engine, instance, form_id=None, tag="shrink")
    pos = ruleset_runtime.state(instance)["combat"]["spatial_position"]["enemy:werewolf-1"]
    assert pos["footprint"] == {"w": 1, "h": 1}
