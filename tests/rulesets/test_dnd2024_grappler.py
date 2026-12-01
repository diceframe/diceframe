"""Grappler（SRD 5.2.1 p87）的三条增益。

每一条都建立在擒抱的完整语义上（#958）：账本 ``combat.grapples``、徒手打击
的三个选项、拖拽的价格。这里只验专长带来的差异——没有专长时的行为由
``test_dnd2024_unarmed_options.py`` 守着。
"""

from __future__ import annotations

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, advance, goblin, monk_instance

LOCALE = "en"


def _sheet(
    runtime: Dnd2024Runtime, *, grappler: bool,
    equipment: list[str] | None = None, level: int = 1,
) -> dict:
    choices = runtime.builder_choices(None, {"locale": LOCALE})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": LOCALE, "name": "Grip"},
    )
    if level > 1:
        sheet = advance(runtime, sheet, level)
    sheet["ruleset_character"]["equipment"]["item_refs"] = [
        f"item:{item}" for item in (equipment or [])
    ]
    if grappler:
        sheet["ruleset_character"]["features"].setdefault("feat_refs", []).append(
            "feat:grappler",
        )
    return sheet


def _start(
    runtime: Dnd2024Runtime, sheet: dict, *,
    enemies: list[dict] | None = None, rolls: list[int] | None = None,
):
    engine, instance = monk_instance(runtime, sheet, uid="gm")
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemies or [goblin(hp=100)],
    }, SequenceRng(list(rolls or [20, 1])))
    assert resolved["ok"], resolved
    engine.apply_batch(instance, resolved["event_batch"])
    return engine, instance


def _goblin(index: int, *, hp: int = 40, parry: bool = False) -> dict:
    row = goblin(hp=hp)
    row["id"] = f"goblin-{index}"
    if parry:
        row["proficiency_bonus"] = 2
        row["reactions"] = [
            {"id": "parry", "kind": "ac_bonus", "bonus": "proficiency"},
        ]
    return row


def _attack(engine, instance, *, rolls, target_id="enemy:goblin-1", **extra):
    payload = {
        "intent_id": f"attack:{id(rolls)}", "type": "attack",
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": target_id, "weapon_ref": "unarmed_strike",
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    payload.update(extra)
    return engine.resolve_intent(instance, payload, SequenceRng(list(rolls)))


def _conditions(events: list[dict]) -> list[str]:
    return [
        str(event.get("condition")) for event in events
        if event["type"] == "condition.applied"
    ]


def _hp_changes(events: list[dict]) -> list[dict]:
    return [
        event for event in events
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
    ]


def _move(engine, instance, *, distance: int, **extra):
    payload = {
        "intent_id": f"move:{distance}", "type": "move",
        "submitted_by": "gm", "actor_id": "player:gm", "distance": distance,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    payload.update(extra)
    return engine.resolve_intent(instance, payload, SequenceRng([1]))


# --------------------------------------------------------------------------
# Punch and Grab


def test_punch_and_grab_deals_damage_and_grapples_in_one_hit() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=True))

    result = _attack(engine, instance, rolls=(15, 1), unarmed_option="grapple")

    assert result["ok"] is True, result.get("error")
    kinds = [event["type"] for event in result["event_batch"]["events"]]
    assert "condition.applied" in kinds
    assert "dnd2024.grapple.started" in kinds
    # 同一次命中既掉血又被抓住。
    assert any(
        event["type"] == "resource.changed" and event.get("resource") == "hp"
        for event in result["event_batch"]["events"]
    )


def test_without_the_feat_a_grapple_still_deals_no_damage() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=False))

    result = _attack(engine, instance, rolls=(15, 1), unarmed_option="grapple")

    assert result["ok"] is True, result.get("error")
    assert not any(
        event["type"] == "resource.changed" and event.get("resource") == "hp"
        for event in result["event_batch"]["events"]
    )


def test_punch_and_grab_keeps_the_damage_when_the_save_succeeds() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=True))

    # 豁免骰 20：目标挣脱，但伤害已经落地（伤害与条件互不影响）。
    result = _attack(engine, instance, rolls=(15, 20), unarmed_option="grapple")

    assert result["ok"] is True, result.get("error")
    kinds = [event["type"] for event in result["event_batch"]["events"]]
    assert "condition.applied" not in kinds
    assert any(
        event["type"] == "resource.changed" and event.get("resource") == "hp"
        for event in result["event_batch"]["events"]
    )


# --------------------------------------------------------------------------
# Attack Advantage


def test_attack_advantage_only_against_what_you_hold() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=True))

    # 预置"目标已被我擒抱"：一次攻击动作花在擒抱上，本回合就没有第二次
    # 攻击了，所以这里直接写账本与条件实例（等价于上一回合抓的）。
    state = ruleset_runtime.state(instance)
    state["combat"].setdefault("grapples", {})["enemy:goblin-1"] = {
        "by": "player:gm", "dc": 13, "round": 1, "turn_index": 0,
    }
    engine._conditions(state, state["combat"], "enemy:goblin-1")["grappled"] = {
        "source_actor_id": "player:gm", "escape_dc": 13,
    }

    second = _attack(engine, instance, rolls=(15, 10))
    assert second["ok"] is True, second.get("error")
    mode = next(
        event for event in second["event_batch"]["events"]
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    )
    codes = [row.get("code") for row in mode.get("advantage_sources") or []]
    assert "grappler" in codes


def test_no_advantage_without_the_feat() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=False))

    state = ruleset_runtime.state(instance)
    state["combat"].setdefault("grapples", {})["enemy:goblin-1"] = {
        "by": "player:gm", "dc": 13, "round": 1, "turn_index": 0,
    }
    engine._conditions(state, state["combat"], "enemy:goblin-1")["grappled"] = {
        "source_actor_id": "player:gm", "escape_dc": 13,
    }

    second = _attack(engine, instance, rolls=(15, 10))
    assert second["ok"] is True, second.get("error")
    mode = next(
        event for event in second["event_batch"]["events"]
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    )
    codes = [row.get("code") for row in mode.get("advantage_sources") or []]
    assert "grappler" not in codes


# --------------------------------------------------------------------------
# Fast Wrestler


def test_fast_wrestler_drops_the_extra_cost() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=True))
    # 同体型：规则自带的例外不成立，只有专长能免掉加价。
    enemies = ruleset_runtime.state(instance)["combat"]["enemies"]
    next(iter(enemies.values()))["size"] = "medium"
    grabbed = _attack(engine, instance, rolls=(15, 1), unarmed_option="grapple")
    assert grabbed["ok"] is True, grabbed.get("error")
    engine.apply_batch(instance, grabbed["event_batch"])

    result = _move(engine, instance, distance=10, drag_target_id="enemy:goblin-1")

    assert result["ok"] is True, result.get("error")
    mover = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "dnd2024.position.changed"
        and event["actor_id"] == "player:gm"
    )
    assert mover["movement_cost"] == 10


def test_fast_wrestler_does_not_cover_a_larger_creature() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=True))
    enemies = ruleset_runtime.state(instance)["combat"]["enemies"]
    next(iter(enemies.values()))["size"] = "large"
    grabbed = _attack(engine, instance, rolls=(15, 1), unarmed_option="grapple")
    assert grabbed["ok"] is True, grabbed.get("error")
    engine.apply_batch(instance, grabbed["event_batch"])

    result = _move(engine, instance, distance=10, drag_target_id="enemy:goblin-1")

    assert result["ok"] is True, result.get("error")
    mover = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "dnd2024.position.changed"
        and event["actor_id"] == "player:gm"
    )
    assert mover["movement_cost"] == 20

def test_a_defeated_target_is_not_grappled() -> None:
    """Punch and Grab 先伤害后豁免；伤害把目标打倒时不该再施条件。"""

    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=True))
    # 1 HP：这一击必定打倒它。
    enemies = ruleset_runtime.state(instance)["combat"]["enemies"]
    rows = enemies.values() if isinstance(enemies, dict) else enemies
    entry = next(row for row in rows if "goblin" in str(row.get("id") or row.get("actor_id") or ""))
    entry["hp"] = 1

    result = _attack(engine, instance, rolls=(15, 1), unarmed_option="grapple")

    assert result["ok"] is True, result.get("error")
    applied = [
        event["condition"] for event in result["event_batch"]["events"]
        if event["type"] == "condition.applied"
    ]
    # 战斗结束时会有 defeated 之类的状态条件；这里只问 grappled。
    assert "grappled" not in applied
    assert not any(
        event["type"] == "dnd2024.grapple.started"
        for event in result["event_batch"]["events"]
    )

def test_a_watch_window_that_turns_the_miss_into_a_hit_still_grapples() -> None:
    """窗口把未命中改判成命中时，Grapple 选项跟着走——不能只剩伤害。

    直接调收尾函数，因为造一条真实的"激励骰救回"链路（bard + fighter +
    三个回合）会把这条用例的重点埋掉：这里要验的是选项在收尾路径上还在。
    """

    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=False))
    combat = ruleset_runtime.state(instance)["combat"]
    decision = {
        "attacker_id": "player:gm",
        "target_id": "enemy:goblin-1",
        "window_code": "bardic_inspiration",
        "settlement": {
            "weapon": {
                "unarmed": True, "weapon_ref": "unarmed_strike",
                "damage": "1", "damage_type": "bludgeoning",
            },
            "intent": {"weapon_ref": "unarmed_strike", "unarmed_option": "grapple"},
            "ability": "str", "modifier": 0,
            "damage_formula": "1", "damage_type": "bludgeoning",
        },
    }
    check = {
        "type": "check.resolved", "kind": "attack", "actor_id": "player:gm",
        "success": True, "total": 15, "target": 12, "natural": 15,
    }

    events = engine._finish_attack_check_window(
        instance, combat, decision, check, False, [], SequenceRng([1, 1]),
    )

    applied = [
        event["condition"] for event in events
        if event["type"] == "condition.applied"
    ]
    assert "grappled" in applied
    assert any(event["type"] == "dnd2024.grapple.started" for event in events)


# --------------------------------------------------------------------------
# Punch and Grab is limited to the Attack action, once per turn


def test_an_opportunity_attack_does_not_trigger_punch_and_grab() -> None:
    """SRD 5.2.1 p87: the benefit belongs to an Unarmed Strike made as part
    of the Attack action.  An Opportunity Attack is a reaction, so it still
    resolves the Grapple option but never deals the extra damage."""

    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=True))
    combat = ruleset_runtime.state(instance)["combat"]
    intent = {
        "intent_id": "opportunity", "actor_id": "player:gm",
        "target_id": "enemy:goblin-1", "weapon_ref": "unarmed_strike",
        "unarmed_option": "grapple",
    }

    events = engine._attack_events(
        instance, combat, intent, SequenceRng([15, 1]), opportunity=True,
    )

    assert _hp_changes(events) == []
    assert "grappled" in _conditions(events)
    assert not any(
        event["type"] == "dnd2024.feature.used"
        and event.get("feature_id") == "punch_and_grab"
        for event in events
    )


def test_a_martial_arts_bonus_strike_does_not_trigger_punch_and_grab() -> None:
    """Martial Arts / Flurry of Blows spend a Bonus Action, not the Attack
    action, so the granted Unarmed Strike never gets the damage+grapple."""

    runtime = Dnd2024Runtime()
    engine, instance = _start(runtime, _sheet(runtime, grappler=True))
    combat = ruleset_runtime.state(instance)["combat"]
    intent = {
        "intent_id": "flurry", "actor_id": "player:gm",
        "target_id": "enemy:goblin-1", "weapon_ref": "unarmed_strike",
        "unarmed_option": "grapple",
    }

    events = engine._attack_events(
        instance, combat, intent, SequenceRng([15, 1]),
        spend_attack_action=False, granted_by="flurry_of_blows",
    )

    assert _hp_changes(events) == []
    assert "grappled" in _conditions(events)
    assert not any(
        event["type"] == "dnd2024.feature.used"
        and event.get("feature_id") == "punch_and_grab"
        for event in events
    )


def test_extra_attack_does_not_reuse_punch_and_grab_in_the_same_turn() -> None:
    """Extra Attack gives a second Unarmed Strike, not a second Punch and
    Grab: the first use spends the once-per-turn budget, so the second hit
    falls back to the plain Grapple option (no damage)."""

    runtime = Dnd2024Runtime()
    engine, instance = _start(
        runtime, _sheet(runtime, grappler=True, level=5),
    )

    first = _attack(
        engine, instance, rolls=(15, 1),
        unarmed_option="grapple", intent_id="first-strike",
    )
    assert first["ok"] is True, first.get("error")
    first_events = first["event_batch"]["events"]
    assert _hp_changes(first_events)
    assert any(
        event["type"] == "dnd2024.feature.used"
        and event.get("feature_id") == "punch_and_grab"
        for event in first_events
    )
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True

    second = _attack(
        engine, instance, rolls=(15, 1),
        unarmed_option="grapple", intent_id="second-strike",
    )
    assert second["ok"] is True, second.get("error")
    second_events = second["event_batch"]["events"]
    assert _hp_changes(second_events) == []
    assert not any(
        event["type"] == "dnd2024.feature.used"
        and event.get("feature_id") == "punch_and_grab"
        for event in second_events
    )
    assert "grappled" in _conditions(second_events)


# --------------------------------------------------------------------------
# A defeated target is not grappled, even with other enemies alive


def test_a_defeated_enemy_is_not_grappled_when_others_remain() -> None:
    """The target is still at pre-damage HP in the resolution snapshot, so the
    check must use the damage events.  With a second enemy alive the fight
    continues; the corpse must not roll a save or gain ``grappled``."""

    runtime = Dnd2024Runtime()
    engine, instance = _start(
        runtime, _sheet(runtime, grappler=True),
        enemies=[_goblin(1, hp=1), _goblin(2, hp=40)],
        rolls=[20, 1, 1],
    )

    result = _attack(
        engine, instance, rolls=(15, 1),
        unarmed_option="grapple", target_id="enemy:goblin-1",
    )

    assert result["ok"] is True, result.get("error")
    events = result["event_batch"]["events"]
    assert _hp_changes(events)
    assert not any(
        event["type"] == "check.resolved"
        and event.get("kind") == "unarmed_save"
        for event in events
    )
    assert "grappled" not in _conditions(events)
    assert not any(
        event["type"] == "dnd2024.grapple.started" for event in events
    )
    assert not any(
        event["type"] == "dnd2024.combat.ended" for event in events
    )


# --------------------------------------------------------------------------
# Decision windows defer Punch and Grab until the hit actually commits


def test_a_reaction_window_defers_punch_and_grab_until_the_hit_commits() -> None:
    """A Parry window leaves the hit undecided.  The grapple must not land in
    the opening batch; once the reaction is declined the damage commits and
    Punch and Grab resumes -- including its save roll."""

    runtime = Dnd2024Runtime()
    engine, instance = _start(
        runtime, _sheet(runtime, grappler=True),
        enemies=[_goblin(1, hp=100, parry=True)],
        rolls=[20, 1],
    )

    opening = _attack(engine, instance, rolls=(15,), unarmed_option="grapple")
    assert opening["ok"] is True, opening.get("error")
    opening_events = opening["event_batch"]["events"]
    assert any(
        event["type"] == "dnd2024.decision.pending" for event in opening_events
    )
    assert "grappled" not in _conditions(opening_events)
    assert not any(
        event["type"] == "check.resolved"
        and event.get("kind") == "unarmed_save"
        for event in opening_events
    )
    assert engine.apply_batch(instance, opening["event_batch"])["applied"] is True

    combat = ruleset_runtime.state(instance)["combat"]
    decision = next(
        row for row in combat["pending_decisions"]
        if row.get("kind") == "hit_reaction_spell"
    )
    resolved = engine.resolve_intent(instance, {
        "intent_id": "decline-parry", "type": "decision.resolve",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": decision["assigned_to"],
        "decision_id": decision["decision_id"], "option": "decline",
    }, SequenceRng([1]))

    assert resolved["ok"] is True, resolved.get("error")
    events = resolved["event_batch"]["events"]
    assert "grappled" in _conditions(events)
    assert any(
        event["type"] == "check.resolved"
        and event.get("kind") == "unarmed_save"
        for event in events
    )
    assert any(
        event["type"] == "dnd2024.feature.used"
        and event.get("feature_id") == "punch_and_grab"
        for event in events
    )

