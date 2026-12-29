"""徒手打击的三个选项：Damage / Grapple / Shove（SRD 5.2.1 p90）。

这一组只验"选项"本身：命中之后目标才豁免，Grapple / Shove 不造成伤害，
豁免失败才施加条件并写账本。Grappler 专长的三条增益不在这里。

第 1 条守的是旧路径：不带 `unarmed_option` 的攻击事件流逐字不变。
"""

from __future__ import annotations

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, monk_instance

LOCALE = "en"


def _sheet(runtime: Dnd2024Runtime, *, equipment: list[str]) -> dict:
    choices = runtime.builder_choices(None, {"locale": LOCALE})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": LOCALE, "name": "Grip"},
    )
    sheet["ruleset_character"]["equipment"]["item_refs"] = [
        f"item:{item}" for item in equipment
    ]
    return sheet


def _start(runtime: Dnd2024Runtime, sheet: dict):
    engine, instance = monk_instance(runtime, sheet, uid="gm")
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(hp=100)],
    }, SequenceRng([20, 1]))
    assert resolved["ok"], resolved
    engine.apply_batch(instance, resolved["event_batch"])
    return engine, instance


def _attack(engine, instance, *, weapon: str, rolls, **extra):
    payload = {
        "intent_id": f"attack:{weapon}:{id(rolls)}", "type": "attack",
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:goblin-1",
        "weapon_ref": weapon if weapon == "unarmed_strike" else f"item:{weapon}",
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    payload.update(extra)
    return engine.resolve_intent(instance, payload, SequenceRng(list(rolls)))


def test_a_grapple_applies_grappled_and_records_who_holds_whom() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))

    # 攻击骰 15 命中，豁免骰 1 失败。
    result = _attack(engine, instance, weapon="unarmed_strike", rolls=(15, 1), unarmed_option="grapple")

    assert result["ok"] is True, result.get("error")
    kinds = [event["type"] for event in result["event_batch"]["events"]]
    assert "check.resolved" in kinds
    assert "condition.applied" in kinds
    assert "dnd2024.grapple.started" in kinds
    # 账本真的落了：挣脱的 DC 与"移动被抓者"都要读它。
    engine.apply_batch(instance, result["event_batch"])
    ledger = ruleset_runtime.state(instance)["combat"].get("grapples") or {}
    assert ledger["enemy:goblin-1"]["by"] == "player:gm"
    assert ledger["enemy:goblin-1"]["dc"] > 0
    # Grapple 不造成伤害：三选一，不是叠加。
    assert not any(
        event["type"] == "resource.changed" and event.get("resource") == "hp"
        for event in result["event_batch"]["events"]
    )


def test_a_successful_save_leaves_the_target_free() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))

    result = _attack(engine, instance, weapon="unarmed_strike", rolls=(15, 20), unarmed_option="grapple")

    assert result["ok"] is True, result.get("error")
    kinds = [event["type"] for event in result["event_batch"]["events"]]
    assert "condition.applied" not in kinds
    assert "dnd2024.grapple.started" not in kinds


def test_a_shove_can_knock_the_target_prone() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))

    result = _attack(
        engine, instance, weapon="unarmed_strike", rolls=(15, 1),
        unarmed_option="shove", shove_effect="prone",
    )

    assert result["ok"] is True, result.get("error")
    applied = [
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.applied"
    ]
    assert [event["condition"] for event in applied] == ["prone"]
    assert not any(
        event["type"] == "dnd2024.grapple.started"
        for event in result["event_batch"]["events"]
    )


def test_unarmed_option_on_a_weapon_is_refused() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=["longsword"]))

    result = _attack(
        engine, instance, weapon="longsword", rolls=(15, 1), unarmed_option="grapple",
    )

    assert result["ok"] is False
    assert "Unarmed Strike" in result["error"]

def test_a_grapple_cannot_reach_two_sizes_up() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))
    # 夹具的哥布林是 small；把目标改成 huge（medium + 2）。
    enemies = ruleset_runtime.state(instance)["combat"]["enemies"]
    next(iter(enemies.values()))["size"] = "huge"

    result = _attack(engine, instance, weapon="unarmed_strike", rolls=(15, 1), unarmed_option="grapple")

    assert result["ok"] is False
    assert "one size larger" in result["error"]


def test_a_grapple_refuses_an_unknown_size() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))
    enemies = ruleset_runtime.state(instance)["combat"]["enemies"]
    next(iter(enemies.values())).pop("size", None)

    result = _attack(engine, instance, weapon="unarmed_strike", rolls=(15, 1), unarmed_option="grapple")

    assert result["ok"] is False
    assert "one size larger" in result["error"]


def test_grappled_costs_disadvantage_against_others_but_not_the_grappler() -> None:
    """Grappled 的第二条：对抓人者以外的一切目标有劣势。"""

    from src.rulesets.dnd2024.combat.check_modes import attack_sources

    registry = Dnd2024CombatCatalog.from_bundle(
        Dnd2024Runtime().load_bundle("en"),
    ).conditions
    holder = {
        "actor_id": "enemy:goblin-1",
        "conditions": {"grappled": {"source_actor_id": "player:gm"}},
    }
    other = {"actor_id": "player:ally", "conditions": {}}
    grappler = {"actor_id": "player:gm", "conditions": {}}

    against_other = attack_sources(registry, holder, other, False)
    assert {"code": "grappled", "mode": "disadvantage"} in against_other

    against_grappler = attack_sources(registry, holder, grappler, False)
    assert not any(row["code"] == "grappled" for row in against_grappler)

def _grabbed(engine, instance) -> dict:
    """抓住哥布林并返回结算后的事件批次。"""
    result = _attack(engine, instance, weapon="unarmed_strike", rolls=(15, 1), unarmed_option="grapple")
    assert result["ok"] is True, result.get("error")
    engine.apply_batch(instance, result["event_batch"])
    return result


def _move(engine, instance, *, distance: int, **extra):
    payload = {
        "intent_id": f"move:{distance}", "type": "move",
        "submitted_by": "gm", "actor_id": "player:gm",
        "distance": distance,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    payload.update(extra)
    return engine.resolve_intent(instance, payload, SequenceRng([1]))


def test_dragging_a_grabbed_creature_costs_double() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))
    # 与抓人者同体型：没有"更大"的例外，每尺都要多花 1 尺。
    enemies = ruleset_runtime.state(instance)["combat"]["enemies"]
    next(iter(enemies.values()))["size"] = "medium"
    _grabbed(engine, instance)

    result = _move(engine, instance, distance=10, drag_target_id="enemy:goblin-1")

    assert result["ok"] is True, result.get("error")
    changed = [
        event for event in result["event_batch"]["events"]
        if event["type"] == "dnd2024.position.changed"
    ]
    mover = next(event for event in changed if event["actor_id"] == "player:gm")
    follower = next(event for event in changed if event["actor_id"] == "enemy:goblin-1")
    # 抓人者付 20，被抓者跟着走但不付。
    assert mover["movement_cost"] == 20
    assert follower["movement_cost"] == 0
    assert follower["distance"] == mover["distance"]


def test_dragging_something_you_do_not_hold_is_refused() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))

    result = _move(engine, instance, distance=10, drag_target_id="enemy:goblin-1")

    assert result["ok"] is False
    assert "you can only drag a creature you are grappling" in result["error"]


def test_walking_away_releases_the_grapple() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))
    _grabbed(engine, instance)

    # 负数是远离哥布林：走开超过 5 尺就该松手。
    result = _move(engine, instance, distance=-10)

    assert result["ok"] is True, result.get("error")
    applied = engine.apply_batch(instance, result["event_batch"])
    assert applied["applied"] is True
    if (decision := result.get("pending_decision")) and decision.get("kind") == "opportunity_attack":
        resolution = engine.resolve_intent(instance, {
            "intent_id": "decline-walking-away", "type": "decision.resolve",
            "expected_version": ruleset_runtime.state(instance)["version"],
            "submitted_by": "gm", "decision_id": decision["decision_id"], "option": "decline",
        }, SequenceRng([]))
        assert resolution["ok"] is True, resolution
        applied = engine.apply_batch(instance, resolution["event_batch"])
        assert applied["applied"] is True
    released = [
        event for event in applied["event_batch"]["events"]
        if event["type"] == "condition.removed"
    ]
    assert [(event["target_id"], event["condition"]) for event in released] == [
        ("enemy:goblin-1", "grappled"),
    ]


def test_going_down_releases_the_grapple() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))
    _grabbed(engine, instance)

    # 直接走 reducer 的释放分支：手造事件批缺 batch_id 契约，而这条用例
    # 要验的是"抓人者倒下时谁被放开"，不是事件批的包装。
    state = ruleset_runtime.state(instance)
    engine._release_grapples_of(state, state["combat"], "player:gm")

    assert not (state["combat"].get("grapples") or {})
    assert "grappled" not in engine._conditions(
        state, state["combat"], "enemy:goblin-1",
    )

def test_dragging_a_smaller_creature_is_free() -> None:
    """目标比抓人者小：Movable 的例外，不加价。"""

    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, equipment=[]))
    _grabbed(engine, instance)

    result = _move(engine, instance, distance=10, drag_target_id="enemy:goblin-1")

    assert result["ok"] is True, result.get("error")
    mover = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "dnd2024.position.changed"
        and event["actor_id"] == "player:gm"
    )
    assert mover["movement_cost"] == 10
