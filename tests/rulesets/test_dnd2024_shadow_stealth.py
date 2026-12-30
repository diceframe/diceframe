"""S0-MM24: Shadow Stealth — a bonus-action Hide that needs dim light or dark.

The importer keeps the printed "While in Dim Light or darkness ..." clause as
``requires_light`` on the convert_action; the engine answers it from the same
light exit One with Shadows uses (``obscurement.actor_light_tier``) and fails
closed when there is no board to ask.  The plain Hide action is untouched:
the gate belongs to the declaration, not to Hide itself.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.environment_gates import environment_precondition_error
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.validation_conversion import validate_convert_action
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


BOARD = {
    "id": "scene:cellar", "width": 10, "height": 8, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-shadow-stealth", "bot"),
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


def _shadow_stealth() -> dict:
    return {
        "id": "convert-0", "name": "Shadow Stealth", "kind": "convert_action",
        "cost": "bonus_action", "grants": ["hide"], "requires_light": "dim_or_dark",
    }


def _enemy(action: dict | None = None) -> dict:
    return {
        "id": "probe-1", "name": "Shadow", "hp": 30, "armor_class": 12,
        "speed": 40, "position": 30, "initiative_modifier": 30, "size": "medium",
        "abilities": {"str": 6, "dex": 14, "con": 13, "int": 6, "wis": 10, "cha": 8},
        "saving_throws": {}, "attacks": [], "actions": [action] if action else [],
    }


def _start(
    engine, instance, enemy: dict, *, grid: bool = True,
    ambient: str | None = None, walls: list[dict] | None = None,
    terrain: dict | None = None,
) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    if grid:
        board = {**BOARD, "walls": list(walls or [])}
        if ambient is not None:
            board["ambient"] = ambient
        if terrain:
            board["terrain"] = terrain
        intent["board"] = board
        intent["spatial_positions"] = {
            "player:gm": {"x": 1, "y": 1},
            "enemy:probe-1": {"x": 5, "y": 5},
        }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _hide(engine, instance, *, action_id: str | None = "convert-0") -> dict:
    intent = {
        "intent_id": f"hide-{ruleset_runtime.state(instance)['version']}",
        "type": "hide",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:probe-1",
    }
    if action_id is not None:
        intent["action_id"] = action_id
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 1, 1]))
    if resolved.get("ok"):
        applied = engine.apply_batch(instance, resolved["event_batch"])
        assert applied["applied"] is True, applied
    return resolved


def _hide_rows(engine, instance) -> list[dict]:
    return [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "hide" and row.get("action_id") == "convert-0"
    ]


def _blocking_wall() -> dict:
    # 墙把玩家与影子隔开：视线不是这份测试的变量，光照才是。
    return {"id": "w", "x0": 3, "y0": 0, "x1": 3, "y1": 8}


# ---------------------------------------------------------------------------
# Declaration contract
# ---------------------------------------------------------------------------


def test_a_light_requirement_must_be_a_known_value() -> None:
    action = _shadow_stealth()
    validate_convert_action(action, "shadow")
    for bad in ("bright", "dark", True, ["dim_or_dark"]):
        with pytest.raises(CombatIntentError):
            validate_convert_action({**action, "requires_light": bad}, "shadow")


def test_a_declaration_without_a_light_clause_has_no_light_gate() -> None:
    assert environment_precondition_error({}, "enemy:probe-1", None) == ""
    assert environment_precondition_error(
        {}, "enemy:probe-1", {"grants": ["hide"]},
    ) == ""
    assert environment_precondition_error(
        {}, "enemy:probe-1", {"requires_light": "dim_or_dark"},
    ) == "this action requires dim light or darkness", "没有棋盘就失败关闭"


# ---------------------------------------------------------------------------
# Engine: dark, bright, theater, plain Hide
# ---------------------------------------------------------------------------


def test_shadow_stealth_hides_as_a_bonus_action_in_darkness() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_shadow_stealth()), ambient="dark",
           walls=[_blocking_wall()])

    rows = _hide_rows(engine, instance)
    assert rows and rows[0]["cost"] == "bonus_action"
    assert rows[0]["available"] is True

    resolved = _hide(engine, instance)
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    spent = [e for e in events if e.get("type") == "dnd2024.action.spent"]
    assert [e["resource"] for e in spent] == ["bonus_action"]
    applied = [
        e["condition"] for e in events if e.get("type") == "condition.applied"
    ]
    assert "invisible" in applied, "Hide 掷骰成功应给出隐藏状态"
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["bonus_action"] == 0
    assert economy["action"] == 1


def test_shadow_stealth_refuses_bright_light_even_when_cover_would_allow_hide() -> None:
    engine, instance = _instance()
    _start(
        engine, instance, _enemy(_shadow_stealth()), ambient="bright",
        walls=[_blocking_wall()],
        terrain={"obscured": {"heavily": [[5, 5]]}},
    )

    rows = _hide_rows(engine, instance)
    assert rows and rows[0]["available"] is False
    assert "dim light or darkness" in str(rows[0]["unavailable_reason"])

    refused = _hide(engine, instance)
    assert refused["ok"] is False
    assert "dim light or darkness" in str(refused.get("error") or "")
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["bonus_action"] == 1, "被拒的意图不能花掉附赠动作"


def test_the_plain_hide_action_is_not_light_gated() -> None:
    """同一格亮光、同样的遮蔽：没有 action_id 就是普通 Hide，按它自己的前提走。"""

    engine, instance = _instance()
    _start(
        engine, instance, _enemy(_shadow_stealth()), ambient="bright",
        walls=[_blocking_wall()],
        terrain={"obscured": {"heavily": [[5, 5]]}},
    )

    resolved = _hide(engine, instance, action_id=None)
    assert resolved["ok"] is True, resolved
    spent = [
        e["resource"] for e in resolved["event_batch"]["events"]
        if e.get("type") == "dnd2024.action.spent"
    ]
    assert spent == ["action"], "普通的 Hide 花的是动作，声明上的光照门不拦它"


def test_shadow_stealth_fails_closed_without_a_board() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_shadow_stealth()), grid=False)

    refused = _hide(engine, instance)
    assert refused["ok"] is False
    assert "dim light or darkness" in str(refused.get("error") or "")
