"""S0-MM10A：附赠动作换一次标准动作（Nimble Escape / Deathless Agility）。"""

from __future__ import annotations

from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

BOARD = {
    "id": "scene:court", "width": 10, "height": 8, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}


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
        game_key=("test", "dnd2024-conversion", "bot"),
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


def _nimble(grants: list[str] | None = None) -> dict:
    return {
        "id": "convert-0", "name": "Nimble Escape", "kind": "convert_action",
        "cost": "bonus_action",
        "grants": list(grants if grants is not None else ["disengage", "hide"]),
    }


def _enemy(action: dict) -> dict:
    return {
        "id": "probe-1", "name": "Probe", "hp": 30, "armor_class": 12,
        "speed": 30, "position": 30, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {}, "attacks": [], "actions": [action],
    }


def _start(engine, instance, enemy: dict, *, grid: bool = False) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    if grid:
        intent["board"] = dict(BOARD)
        intent["spatial_positions"] = {
            "player:gm": {"x": 1, "y": 1},
            "enemy:probe-1": {"x": 5, "y": 5},
        }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _act(engine, instance, intent_type: str, *, action_id: str | None = "convert-0",
         expect_ok: bool = True) -> dict:
    intent = {
        "intent_id": f"{intent_type}-1", "type": intent_type,
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:probe-1",
    }
    if action_id is not None:
        intent["action_id"] = action_id
    resolved = engine.resolve_intent(instance, intent, SequenceRng([15, 3]))
    if not expect_ok:
        return resolved
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def test_a_converted_disengage_spends_the_bonus_action_only() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_nimble()))

    batch = _act(engine, instance, "disengage")

    spent = [
        event for event in batch["events"] if event.get("type") == "dnd2024.action.spent"
    ]
    assert [event["resource"] for event in spent] == ["bonus_action"]
    applied = [
        event["condition"] for event in batch["events"]
        if event.get("type") == "condition.applied"
    ]
    assert applied == ["disengaged"], "转换出来的必须是真正的 Disengage"
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["bonus_action"] == 0
    assert economy["action"] == 1, "转换不占动作池"


def test_a_converted_dash_grants_movement() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_nimble(["dash", "disengage"])))

    batch = _act(engine, instance, "dash")

    granted = [
        event for event in batch["events"] if event.get("type") == "dnd2024.movement.granted"
    ]
    assert granted and granted[0]["amount"] == 30
    # 双扣是最容易混进来的错：附赠动作花了，动作池必须原样还在。
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 1
    assert economy["bonus_action"] == 0


def test_conversion_works_on_the_grid_too() -> None:
    """网格是另一条结算路径（spatial_position），一维过了不代表它过了。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_nimble()), grid=True)
    assert ruleset_runtime.state(instance)["combat"]["position_mode"] == "grid"

    batch = _act(engine, instance, "disengage")

    applied = [
        event["condition"] for event in batch["events"]
        if event.get("type") == "condition.applied"
    ]
    assert applied == ["disengaged"]
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["bonus_action"] == 0
    assert economy["action"] == 1
    # 网格下的位置是另一套结构：转换不该碰到它。
    assert ruleset_runtime.state(instance)["combat"]["spatial_position"][
        "enemy:probe-1"
    ]["x"] == 5


def test_a_spent_bonus_action_refuses_the_conversion() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_nimble()))
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 0

    resolved = _act(engine, instance, "disengage", expect_ok=False)

    assert resolved["ok"] is False
    assert "bonus action" in resolved["error"]


def test_a_verb_outside_the_grant_is_refused() -> None:
    """声明只给 Disengage 时，Hide 不能借这条能力省动作。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_nimble(["disengage"])))

    resolved = _act(engine, instance, "hide", expect_ok=False)

    assert resolved["ok"] is False
    assert "does not grant" in resolved["error"]


def test_a_plain_standard_action_still_spends_the_action() -> None:
    """不写 action_id 就是普通动作，别把两条路混成一条。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_nimble()))

    _act(engine, instance, "disengage", action_id=None)

    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 0
    assert economy["bonus_action"] == 1


def test_the_projection_lists_the_verb_the_client_actually_sends() -> None:
    """type 必须是动词，不是 convert_action——否则客户端照着发会被拒。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_nimble()))

    options = engine.available_intents(instance, "gm")
    converted = [
        row for row in options
        if row.get("action_id") == "convert-0" and row.get("type") != "move"
    ]

    assert {row["type"] for row in converted} == {"disengage", "hide"}
    for row in converted:
        assert row["cost"] == "bonus_action"

    # 拿投影里的字段原样发一条，必须能走通。
    entry = next(row for row in converted if row["type"] == "disengage")
    _act(engine, instance, entry["type"], action_id=entry["action_id"])


def test_the_conversion_counts_as_the_bonus_action_choice() -> None:
    """Abjure Foes 的 Frightened 限制按"花了哪个槽"判断，转换必须是 bonus_action。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_nimble()))
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, "enemy:probe-1")

    choice = engine._intent_choice(
        {"type": "disengage", "action_id": "convert-0"}, "disengage", actor,
    )
    plain = engine._intent_choice({"type": "disengage"}, "disengage", actor)

    assert choice == "bonus_action"
    assert plain == "action"
    # 安全回归：attack 等非转换动作即使携带 convert-0 的 action_id，也必须仍计为 action，
    # 不得绕过 Abjure Foes 的回合三选一限制。
    assert engine._intent_choice(
        {"type": "attack", "action_id": "convert-0"}, "attack", actor,
    ) == "action"
    assert engine._intent_choice(
        {"type": "dash", "action_id": "convert-0"}, "dash", actor,
    ) == "action"


def test_enemy_hide_via_conversion_uses_party_wisdom_dc() -> None:
    """怪物使用附赠动作 Hide 时，DC 应对抗对立阵营（玩家队伍）而非己方怪物感知。"""

    engine, instance = _instance()
    enemy = _enemy(_nimble())
    enemy["saving_throws"] = {"wis": 9}
    _start(engine, instance, enemy)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["obscurement"] = {"enemy:probe-1": {"level": "heavily", "source": "gm"}}

    party_wis = int(
        (engine._actor_view(instance, combat, "player:gm")["saving_throws"] or {}).get("wis", 0) or 0
    )
    events = engine._hide_events(
        instance, combat, "enemy:probe-1", rng=SequenceRng([15]), spend_action=False,
    )
    check = next(ev for ev in events if ev.get("type") == "check.resolved" and ev.get("kind") == "hide")
    assert check["target"] == 10 + party_wis
    assert check["target"] != 10 + 9


def test_the_shipped_catalog_carries_the_conversion_and_not_the_refused_one() -> None:
    """数据侧的回归：目录生成结果与引擎契约必须同时对得上。

    没有这条，导入器把某个能力退回缺口时，引擎用例全绿、目录悄悄少一条，
    谁也不会发现。
    """

    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "templates/rulesets/dnd2024_srd/content/monster_catalogs/srd_monsters.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in catalog["entries"]}

    def kinds(creature_id: str) -> list[dict]:
        return [
            action for action in by_id[creature_id].get("actions") or []
            if action.get("kind") == "convert_action"
        ]

    nimble = kinds("goblin-minion")
    assert nimble and nimble[0]["grants"] == ["disengage", "hide"]
    assert kinds("spy")[0]["grants"] == ["dash", "disengage", "hide"]
    # S0-MM24：影魔的 Shadow Stealth 已落地——光照前提是声明字段，不是缺口。
    shadow = kinds("shadow")
    assert shadow and shadow[0]["grants"] == ["hide"]
    assert shadow[0]["requires_light"] == "dim_or_dark"
    gap_rows = catalog["skipped"].get("shadow") or catalog["incomplete"].get("shadow") or []
    assert not any("Shadow Stealth" in row for row in gap_rows)
