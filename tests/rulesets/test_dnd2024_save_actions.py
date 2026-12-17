"""S0-MM3c: a save-based action, its two outcomes, and its usage budget."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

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


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-save-action", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _action(*, dc: int = 11, on_success: list[dict] | None = None,
            usage: dict | None = None, ability: str = "dex") -> dict:
    action = {
        "id": "save-0", "name": "Fire Breath", "kind": "save_action",
        "ability": ability, "dc": dc,
        "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}]}],
    }
    if on_success is not None:
        action["on_success"] = on_success
    if usage is not None:
        action["usage_limits"] = usage
    return action


def _enemy(action: dict) -> dict:
    return {
        "id": "wyrmling-1", "name": "Wyrmling", "hp": 30, "armor_class": 16,
        "speed": 30, "position": 30, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {},
        "attacks": [],
        "actions": [action],
    }


def _events(engine, instance, intent: dict, rng) -> list[dict]:
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _start(engine, instance, enemy: dict) -> list[dict]:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    return _events(engine, instance, intent, SequenceRng([1, 20]))


def _breathe(engine, instance, *, rolls: list[int], intent_id: str = "breath-1",
             expect_ok: bool = True) -> dict:
    intent = {
        "intent_id": intent_id, "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "target_id": "player:gm", "action_id": "save-0",
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng(rolls))
    if not expect_ok:
        return resolved
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _hits(events: list[dict]) -> list[dict]:
    return [
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp" and event.get("target_id") == "player:gm"
    ]


def _player_hp(instance) -> int:
    sheet = instance.players["gm"]["character_sheet"]["ruleset_character"]
    return int(sheet["resources"]["hp"])


# 1. 失败：全额 --------------------------------------------------------------


def test_a_failed_save_takes_the_whole_damage() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action()))

    batch = _breathe(engine, instance, rolls=[1, 3, 3, 3, 3])

    check = next(row for row in _of_type(batch["events"], "check.resolved")
                 if row["kind"] == "saving_throw")
    assert check["success"] is False
    hits = _hits(batch["events"])
    assert len(hits) == 1
    assert hits[0]["amount"] == 12
    assert len(hits[0]["rolls"]) == 4
    # 谁打出的这条伤害：魅惑的 `ends_on_damage` 阵营判据要读它。
    assert hits[0]["source_actor_id"] == "enemy:wyrmling-1"


# 2. 成功：独立骰池，不是把失败值除以 2 --------------------------------------


def test_a_successful_save_rolls_the_declared_half_pool() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(
        on_success=[{"damage": [{"dice": "2d6", "type": "fire"}]}],
    )))

    batch = _breathe(engine, instance, rolls=[20, 3, 3])

    check = next(row for row in _of_type(batch["events"], "check.resolved")
                 if row["kind"] == "saving_throw")
    assert check["success"] is True
    hits = _hits(batch["events"])
    # 2 颗骰而不是 4 颗：成功分支掷的是自己的骰池。
    assert (len(hits[0]["rolls"]), hits[0]["amount"]) == (2, 6)


def test_an_odd_pool_can_declare_a_halved_roll() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(
        on_success=[{"damage": [{"dice": "3d4", "type": "cold", "half": True}]}],
    )))

    batch = _breathe(engine, instance, rolls=[20, 3, 3, 4])

    hits = _hits(batch["events"])
    # 3+3+4 = 10，折半向下取整 5：独立掷、独立折半，不复用失败分支的骰值。
    assert (hits[0]["damage_type"], hits[0]["amount"]) == ("cold", 5)


def test_a_halved_flag_inside_the_failed_branch_does_not_halve_a_failed_save() -> None:
    """``half`` means "half on a success"; a failed save is always the whole roll."""
    engine, instance = _instance()
    _start(engine, instance, _enemy({
        **_action(),
        "on_fail": [{"damage": [{"dice": "4d6", "type": "fire", "half": True}]}],
    }))

    batch = _breathe(engine, instance, rolls=[1, 3, 3, 3, 3])

    check = next(row for row in _of_type(batch["events"], "check.resolved")
                 if row["kind"] == "saving_throw")
    assert check["success"] is False
    hits = _hits(batch["events"])
    assert (len(hits[0]["rolls"]), hits[0]["amount"]) == (4, 12)


# 3. 契约 --------------------------------------------------------------------


@pytest.mark.parametrize(
    "action",
    [
        {"id": "save-0", "name": "X", "kind": "save_action", "dc": 11,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}]}]},
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "luck", "dc": 11,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}]}]},
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "dex", "dc": 31,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}]}]},
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "dex", "dc": 0,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}]}]},
        # 失败分支只允许伤害：多一个条件就是本片表达不了的形状。
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "dex", "dc": 11,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}],
                      "condition": "prone"}]},
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "dex", "dc": 11,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "screaming"}]}]},
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "dex", "dc": 11,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}]}],
         "usage_limits": {"recharge": {"from": 1, "to": 2}}},
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "dex", "dc": 11,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}]}],
         "usage_limits": {"per_day": 0}},
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "dex", "dc": 11,
         "on_fail": [{"damage": [{"dice": "4d6", "type": "fire"}]}],
         "usage_limits": {"recharge": {"from": 5, "to": 6}, "per_day": 2}},
        {"id": "save-0", "name": "X", "kind": "save_action", "ability": "dex", "dc": 11},
    ],
)
def test_a_malformed_save_action_is_refused(action: dict) -> None:
    engine, instance = _instance()
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_enemy(action)],
    }

    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))

    assert resolved["ok"] is False


# 4. recharge ----------------------------------------------------------------


def test_a_recharge_action_is_unavailable_until_it_comes_back() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(usage={"recharge": {"from": 5, "to": 6}})))

    _breathe(engine, instance, rolls=[20])
    usage = ruleset_runtime.state(instance)["combat"]["enemies"]["wyrmling-1"]["usage"]
    assert usage["save-0"] == {"used": 1, "available": False}
    before = _player_hp(instance)
    _give_action_back(instance)

    refused = _breathe(engine, instance, rolls=[1], intent_id="breath-2", expect_ok=False)

    assert refused["ok"] is False
    assert "not available" in refused["error"]
    # 不可用时不消耗动作，也不掷任何骰子。
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1
    assert _player_hp(instance) == before


def test_the_recharge_roll_happens_at_the_owners_turn_start() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(usage={"recharge": {"from": 5, "to": 6}})))
    _breathe(engine, instance, rolls=[20])

    # 龙的回合结束 → 玩家 → 玩家结束 → 又轮到龙，此时掷回骰（6 点 ≥ 5）。
    _end_turn(engine, instance, "enemy:wyrmling-1", rolls=[])
    _end_turn(engine, instance, "player:gm", rolls=[6])

    events = ruleset_runtime.event_ledger(instance)
    rolls = [
        event for batch in events for event in batch.get("events") or []
        if event.get("type") == "dnd2024.action.recharge_rolled"
    ]
    assert [(row["roll"], row["from"]) for row in rolls] == [(6, 5)]
    usage = ruleset_runtime.state(instance)["combat"]["enemies"]["wyrmling-1"]["usage"]
    assert usage["save-0"]["available"] is True


def _end_turn(engine, instance, actor_id: str, *, rolls: list[int]) -> list[dict]:
    intent = {
        "intent_id": f"end-{actor_id}-{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": actor_id,
    }
    return _events(engine, instance, intent, SequenceRng(list(rolls)))


# 5. per_day -----------------------------------------------------------------


def test_a_per_day_action_runs_out() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(usage={"per_day": 2})))

    _breathe(engine, instance, rolls=[20], intent_id="breath-1")
    # 恢复动作位：这里只测使用次数，不测经济，直接把回合还给龙。
    _give_action_back(instance)
    _breathe(engine, instance, rolls=[20], intent_id="breath-2")
    _give_action_back(instance)

    refused = _breathe(engine, instance, rolls=[1], intent_id="breath-3", expect_ok=False)

    assert refused["ok"] is False
    assert "not available" in refused["error"]
    usage = ruleset_runtime.state(instance)["combat"]["enemies"]["wyrmling-1"]["usage"]
    assert usage["save-0"] == {"used": 2, "available": False}


def _give_action_back(instance) -> None:
    ruleset_runtime.state(instance)["combat"]["economy"]["action"] = 1


# 存档往返：新的 usage / actions / traits 都要能读回来 ----------------------


def _reloaded(instance):
    return GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))


def test_usage_survives_a_save_and_load_round_trip() -> None:
    engine, instance = _instance()
    enemy = _enemy(_action(usage={"recharge": {"from": 5, "to": 6}}))
    enemy["traits"] = [{"id": "flyby"}]
    _start(engine, instance, enemy)
    _breathe(engine, instance, rolls=[20])

    loaded = _reloaded(instance)

    alive = ruleset_runtime.state(loaded)["combat"]["enemies"]["wyrmling-1"]
    assert alive["usage"]["save-0"] == {"used": 1, "available": False}
    assert alive["actions"][0]["kind"] == "save_action"
    assert alive["traits"] == [{"id": "flyby"}]
    # 读档后仍然不可用：可用性不是现算的，它来自 reducer 记下的账。
    refused = _breathe(engine, loaded, rolls=[1], intent_id="after-load", expect_ok=False)
    assert refused["ok"] is False


def test_a_save_outcome_may_apply_a_condition_not_just_damage() -> None:
    """S0-EFFECT1 P3：结果行走同一套效果项——条件也是结果。

    Constrictor Snake 的 "Failure: 7 (3d4) Bludgeoning damage, and the target has
    the Grappled condition (escape DC 12)" 就是这种形状；它不需要新原语，
    只需要结果行能装下条件。
    """

    engine, instance = _instance()
    action = {
        "id": "save-0", "name": "Constrict", "kind": "save_action",
        "ability": "str", "dc": 12,
        "on_fail": [
            {"damage": [{"dice": "3d4", "type": "bludgeoning"}]},
            {"condition": "grappled", "escape_dc": 12},
        ],
    }
    _start(engine, instance, _enemy(action))

    batch = _breathe(engine, instance, rolls=[1, 3, 1, 1, 1])

    conditions = [row for row in _of_type(batch["events"], "condition.applied")]
    assert [row["condition"] for row in conditions] == ["grappled"]
    assert conditions[0]["escape_dc"] == 12
    assert len(_hits(batch["events"])) == 1


# ---------------------------------------------------------------------------
# S0-MM8e：区域动作打多个目标
# ---------------------------------------------------------------------------

def _area_enemy(action: dict) -> dict:
    enemy = _enemy(action)
    # 十拿九稳的先行：多一个玩家会改变先攻顺序，而这条测的不是先攻。
    enemy["initiative_modifier"] = 30
    return enemy


def _two_players() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-save-actions-area", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "curious_arcanist", "Mira")
    second = _character(runtime, "curious_arcanist", "Pia")
    instance.players["gm"] = {"character_name": "Mira", "character_sheet": first}
    instance.players["p2"] = {"character_name": "Pia", "character_sheet": second}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _breath_with_area(area: dict, dc: int = 1) -> dict:
    return {
        "id": "save-0", "name": "Breath", "kind": "save_action",
        "ability": "dex", "dc": dc,
        "on_fail": [{"damage": [{"dice": "2d6", "type": "fire"}]}],
        "on_success": [{"damage": [{"dice": "2d6", "type": "fire", "half": True}]}],
        "area": area,
    }


def _breathe_at(engine, instance, targets: list[str], *, rolls: list[int]) -> dict:
    intent = {
        "intent_id": "breath-area", "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "action_id": "save-0", "target_ids": targets,
    }
    return engine.resolve_intent(instance, intent, SequenceRng(rolls))


def test_an_area_save_action_resolves_every_named_target() -> None:
    """一次吐息，两个目标：各掷一次豁免、各吃**自己那份**结果。

    一成功一失败是关键：两个都掷同一个数的话，把分支读成"最后一个 check"也
    照样全绿。这里第一个成功（吃半伤）、第二个失败（吃满），再按各自扣血核对。
    """

    engine, instance = _two_players()
    # DC 15：掷 1 必败、掷 20 必成，两个人拿到的分支不同。
    _start(engine, instance, _area_enemy(
        _breath_with_area({"shape": "cone", "size_ft": 15}, dc=15),
    ))
    resolved = _breathe_at(engine, instance, ["player:gm", "player:p2"], rolls=[20, 1])
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]

    checks = [row for row in _of_type(events, "check.resolved") if row["kind"] == "saving_throw"]
    assert [row["actor_id"] for row in checks] == ["player:gm", "player:p2"]
    assert [row["success"] for row in checks] == [True, False]
    assert len(_of_type(events, "dnd2024.action.spent")) == 1
    lost = {
        actor: sum(
            int(row["amount"]) for row in _of_type(events, "resource.changed")
            if row.get("resource") == "hp" and row.get("target_id") == actor
        )
        for actor in ("player:gm", "player:p2")
    }
    # 各自独立掷 2d6：两个人都在掉血，且失败那侧吃的比成功那侧多——同一个数
    # 被抄两遍的话这两条不会同时成立。
    assert lost["player:gm"] > 0 and lost["player:p2"] > 0, lost
    assert lost["player:p2"] > lost["player:gm"], lost


def test_a_single_target_action_refuses_a_second_target() -> None:
    """没有区域声明就只能打一个：多给一个必须被拒，不能默默多打。"""

    engine, instance = _two_players()
    _start(engine, instance, _area_enemy({
        "id": "save-0", "name": "Bite", "kind": "save_action",
        "ability": "dex", "dc": 1,
        "on_fail": [{"damage": [{"dice": "2d6", "type": "fire"}]}],
    }))

    resolved = _breathe_at(engine, instance, ["player:gm", "player:p2"], rolls=[1, 1])

    assert resolved["ok"] is False
    assert "declares no area" in resolved["error"]


def test_naming_the_same_target_twice_is_refused() -> None:
    engine, instance = _two_players()
    _start(engine, instance, _area_enemy(
        _breath_with_area({"shape": "line", "size_ft": 30, "width_ft": 5}),
    ))

    resolved = _breathe_at(engine, instance, ["player:gm", "player:gm"], rolls=[1, 1])

    assert resolved["ok"] is False
    assert "duplicated" in resolved["error"]


def test_both_target_spellings_at_once_are_refused() -> None:
    """``target_id`` 与 ``target_ids`` 同时出现时，"打谁"有两个答案。"""

    engine, instance = _two_players()
    _start(engine, instance, _area_enemy(_breath_with_area({"shape": "cone", "size_ft": 15})))
    intent = {
        "intent_id": "breath-both", "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "action_id": "save-0", "target_id": "player:gm", "target_ids": ["player:p2"],
    }

    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 1]))

    assert resolved["ok"] is False
    assert "not both" in resolved["error"]


def test_the_area_is_projected_as_an_action_the_client_can_offer() -> None:
    """敌人动作的可用性投影只有 GM 视角能看到；界面靠它才知道能一次点名多个。"""

    engine, instance = _two_players()
    _start(engine, instance, _area_enemy(_breath_with_area({"shape": "cone", "size_ft": 15})))

    options = engine.available_intents(instance, "gm")
    breath = next(
        row for row in options
        if row.get("type") == "save_action" and row.get("action_id") == "save-0"
    )

    assert breath["area"] == {"shape": "cone", "size_ft": 15}
    assert breath["max_targets"] == 20


# ---------------------------------------------------------------------------
# S0-MM9A：动作可以声明自己花附赠动作
# ---------------------------------------------------------------------------

def _bonus_action(**overrides) -> dict:
    action = _action(**overrides)
    action["cost"] = "bonus_action"
    return action


def test_a_bonus_action_save_spends_the_bonus_action_pool() -> None:
    """成本是声明的事实：它扣附赠动作，不动动作池。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_bonus_action()))

    batch = _breathe(engine, instance, rolls=[20, 3])

    spent = _of_type(batch["events"], "dnd2024.action.spent")
    assert [event["resource"] for event in spent] == ["bonus_action"]
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["bonus_action"] == 0
    assert economy["action"] == 1, "动作池不该被动过"


def test_a_bonus_action_save_leaves_the_action_for_a_second_action() -> None:
    """附赠动作花掉之后，这只怪同一回合仍然可以做一次普通动作。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_bonus_action()))

    _breathe(engine, instance, rolls=[20, 3], intent_id="breath-1")

    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 1
    assert economy["bonus_action"] == 0


def test_a_spent_bonus_action_refuses_the_save_action() -> None:
    """附赠动作已经花掉时，这条动作不可用——文案说的是 bonus action。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_bonus_action()))
    state = ruleset_runtime.state(instance)["combat"]
    state["economy"]["bonus_action"] = 0

    resolved = _breathe(engine, instance, rolls=[20, 3], expect_ok=False)

    assert resolved["ok"] is False
    assert "bonus action" in resolved["error"]


def test_the_projection_drops_a_bonus_action_once_it_is_spent() -> None:
    """投影里不该出现一条选中之后必然被拒的动作。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(_bonus_action()))
    options = engine.available_intents(instance, "gm")
    breath = [
        row for row in options
        if row.get("type") == "save_action" and row.get("action_id") == "save-0"
    ]
    assert breath and breath[0]["cost"] == "bonus_action"

    state = ruleset_runtime.state(instance)["combat"]
    state["economy"]["bonus_action"] = 0
    options = engine.available_intents(instance, "gm")

    assert not [
        row for row in options
        if row.get("type") == "save_action" and row.get("action_id") == "save-0"
    ]


# S0-MM10B 空间前提：目标句明确写了距离 / 可见性才校验 -------------------------

def _set_enemy_position(instance, position: int) -> None:
    ruleset_runtime.state(instance)["combat"]["positions"]["enemy:wyrmling-1"] = position


def test_a_declared_range_is_enforced_for_a_standalone_save_action() -> None:
    engine, instance = _instance()
    action = _action(ability="str")
    action["range_ft"] = 5
    _start(engine, instance, _enemy(action))
    before = _player_hp(instance)

    refused = _breathe(engine, instance, rolls=[10], expect_ok=False)

    assert refused["ok"] is False
    assert "out of range" in refused["error"]
    # 非法动作不扣资源、不掷骰、不写事件。
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1
    assert _player_hp(instance) == before


def test_a_target_within_the_declared_range_still_resolves() -> None:
    engine, instance = _instance()
    action = _action(ability="str")
    action["range_ft"] = 5
    _start(engine, instance, _enemy(action))
    _set_enemy_position(instance, 5)
    before = _player_hp(instance)

    _breathe(engine, instance, rolls=[1, 3, 3, 3, 3])

    assert _player_hp(instance) < before


def test_requires_sight_uses_the_authoritative_visibility_resolution() -> None:
    engine, instance = _instance()
    action = _action(ability="str")
    action["requires_sight"] = True
    _start(engine, instance, _enemy(action))
    instance.get_character_sheet("gm")["ruleset_character"]["conditions"] = {"invisible": {"source": "test"}}

    refused = _breathe(engine, instance, rolls=[10], expect_ok=False)

    assert refused["ok"] is False
    assert "not visible" in refused["error"]


def test_legacy_save_actions_without_space_declarations_keep_working() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(ability="str")))
    before = _player_hp(instance)

    _breathe(engine, instance, rolls=[1, 3, 3, 3, 3])

    assert _player_hp(instance) < before
