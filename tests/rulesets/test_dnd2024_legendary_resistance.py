"""GAP-31: Legendary Resistance is a GM decision, not an automatic rewrite."""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.legendary_resistance import (
    LEGENDARY_RESISTANCE_DECISION,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from tests.rulesets.dnd2024_monk_common import SequenceRng
from tests.rulesets.test_dnd2024_channel_control import (
    _apply,
    _build,
    _capability,
    _conditions,
    _enemy,
    _inject,
    _of_type,
    _setup,
    _start,
)

BARBARIAN_ABILITIES = {"str": 14, "dex": 12, "con": 15, "int": 8, "wis": 10, "cha": 13}
BARBARIAN_SKILLS = ["skill:athletics", "skill:survival"]


@pytest.fixture(scope="module")
def berserker() -> dict:
    bundle = Dnd2024Runtime().load_bundle("en")
    return _build(
        Dnd2024Runtime(), bundle, "class:barbarian", 14,
        BARBARIAN_ABILITIES, BARBARIAN_SKILLS,
        "equipment_package:barbarian_a", "subclass:path_of_the_berserker",
    )


def _boss(per_day: int = 2) -> list[dict]:
    enemy = _enemy(position=5, enemy_id="goblin-1")
    enemy["traits"] = [{
        "id": "legendary_resistance", "params": {"per_day": per_day},
    }]
    return [enemy]


def _open_scare(engine, instance, dice: list[int]):
    return _capability(
        engine, instance, "intimidating_presence", dice,
        target_ids=["enemy:goblin-1"],
    )


def _resolve_decision(
    engine, instance, decision_id: str, option: str, *, rolls: list[int] | None = None,
    submitted_by: str = "gm",
):
    state = ruleset_runtime.state(instance)
    return engine.resolve_intent(instance, {
        "intent_id": f"resolve-{decision_id}-{option}",
        "type": "decision.resolve",
        "expected_version": int(state["version"]),
        "submitted_by": submitted_by,
        "decision_id": decision_id,
        "option": option,
    }, SequenceRng(list(rolls or [])))


def _usage(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"].get(
        "usage", {},
    )


def test_the_failed_save_stops_before_any_effect_and_asks_the_gm(berserker) -> None:
    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss())

    resolved = _open_scare(engine, instance, [1])
    assert resolved["ok"] is True
    events = _apply(engine, instance, resolved)

    assert [row["type"] for row in events] == [
        "intent.submitted", "dnd2024.decision.pending",
    ]
    decision = resolved["pending_decision"]
    assert decision["kind"] == LEGENDARY_RESISTANCE_DECISION
    assert decision["actor_id"] == "enemy:goblin-1"
    assert decision["assigned_to"] == "gm"
    assert decision["options"] == ["use", "decline"]
    assert decision["remaining"] == 2 and decision["per_day"] == 2
    assert decision["check"]["success"] is False
    assert decision["check"]["natural"] == 1
    assert decision["rng_log"] == [1]
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == [decision]
    # 没有落任何效果：动作未花、特性未计次、敌人未受惊惧、LR 次数未用。
    assert not _of_type(events, "check.resolved")
    assert not _of_type(events, "dnd2024.action.spent")
    assert not _of_type(events, "dnd2024.feature_usage.changed")
    assert not _of_type(events, "condition.applied")
    assert _usage(instance) == {}
    assert _conditions(instance, "enemy:goblin-1") == {}


def test_use_keeps_the_recorded_roll_and_spends_one_use(berserker) -> None:
    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss())
    pending = _open_scare(engine, instance, [2])
    _apply(engine, instance, pending)
    preview = pending["pending_decision"]["check"]

    chosen = _resolve_decision(
        engine, instance, pending["pending_decision"]["decision_id"], "use",
    )
    assert chosen["ok"] is True, chosen
    events = _apply(engine, instance, chosen)

    assert _of_type(events, "dnd2024.decision.cleared") == [{
        "type": "dnd2024.decision.cleared",
        "decision_id": pending["pending_decision"]["decision_id"],
        "option": "use",
    }]
    checks = _of_type(events, "check.resolved")
    assert len(checks) == 1
    assert checks[0]["success"] is True
    assert checks[0]["rolls"] == [2]
    assert checks[0]["natural"] == 2 == preview["natural"]
    assert checks[0]["total"] == preview["total"]
    assert checks[0]["legendary_resistance"] == 1
    assert _of_type(events, "dnd2024.legendary_resistance.spent") == [{
        "type": "dnd2024.legendary_resistance.spent",
        "actor_id": "enemy:goblin-1", "per_day": 2,
    }]
    assert _usage(instance)["trait:legendary_resistance"]["used"] == 1
    assert _usage(instance)["trait:legendary_resistance"]["available"] is True
    # 成功就是成功：惊惧不落地，动作/特性计数在重放里各花一次。
    assert not _of_type(events, "condition.applied")
    assert len(_of_type(events, "dnd2024.action.spent")) == 1
    assert len(_of_type(events, "dnd2024.feature_usage.changed")) == 1
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []


def test_decline_keeps_the_failure_spends_nothing_and_applies_the_effect(berserker) -> None:
    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss())
    pending = _open_scare(engine, instance, [2])
    _apply(engine, instance, pending)
    preview = pending["pending_decision"]["check"]

    chosen = _resolve_decision(
        engine, instance, pending["pending_decision"]["decision_id"], "decline",
    )
    assert chosen["ok"] is True, chosen
    events = _apply(engine, instance, chosen)

    checks = [
        row for row in _of_type(events, "check.resolved")
        if str(row.get("actor_id") or "").startswith("enemy:")
    ]
    assert len(checks) == 1
    assert checks[0]["success"] is False
    assert checks[0]["rolls"] == [2]
    assert checks[0]["natural"] == 2 == preview["natural"]
    assert checks[0]["total"] == preview["total"]
    assert checks[0]["legendary_resistance_declined"] is True
    assert "legendary_resistance" not in checks[0]
    assert not _of_type(events, "dnd2024.legendary_resistance.spent")
    assert _usage(instance) == {}
    assert "frightened" in _conditions(instance, "enemy:goblin-1")
    assert len(_of_type(events, "dnd2024.action.spent")) == 1
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []


def test_other_intents_are_blocked_and_only_the_gm_can_resolve(berserker) -> None:
    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss())
    pending = _open_scare(engine, instance, [1])
    _apply(engine, instance, pending)
    decision_id = pending["pending_decision"]["decision_id"]

    blocked = _open_scare(engine, instance, [1])
    assert blocked["ok"] is False
    assert "legendary resistance" in blocked["error"]

    intruder = _resolve_decision(
        engine, instance, decision_id, "use", submitted_by="intruder",
    )
    assert intruder["ok"] is False
    assert "only the assigned GM" in intruder["error"]

    invalid = _resolve_decision(engine, instance, decision_id, "maybe")
    assert invalid["ok"] is False
    assert "pending decision or option is invalid" in invalid["error"]
    assert len(
        ruleset_runtime.state(instance)["combat"]["pending_decisions"],
    ) == 1


def test_a_save_that_does_not_fail_never_opens_the_window(berserker) -> None:
    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss())
    events = _apply(engine, instance, _open_scare(engine, instance, [20]))
    assert not _of_type(events, "dnd2024.decision.pending")
    checks = _of_type(events, "check.resolved")
    assert [row["success"] for row in checks] == [True]
    assert "legendary_resistance" not in checks[0]
    assert not _of_type(events, "dnd2024.legendary_resistance.spent")
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []


def test_exhausted_uses_fail_without_opening_a_window(berserker) -> None:
    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss(per_day=2))
    _inject(engine, instance, [
        {"type": "dnd2024.legendary_resistance.spent",
         "actor_id": "enemy:goblin-1", "per_day": 2},
        {"type": "dnd2024.legendary_resistance.spent",
         "actor_id": "enemy:goblin-1", "per_day": 2},
    ])
    assert _usage(instance)["trait:legendary_resistance"]["available"] is False

    events = _apply(engine, instance, _open_scare(engine, instance, [1]))
    assert not _of_type(events, "dnd2024.decision.pending")
    checks = _of_type(events, "check.resolved")
    assert checks[0]["success"] is False
    assert "legendary_resistance_declined" not in checks[0]
    assert "frightened" in _conditions(instance, "enemy:goblin-1")
    assert len(_of_type(events, "dnd2024.legendary_resistance.spent")) == 0


def _thunderwave_setup(positions: tuple[int, ...] = (5,)):
    """A companion casts Thunderwave at one or more LR goblins in theater mode."""

    from tests.rulesets.test_dnd2024_combat import (
        _companion,
        _goblin,
        _instance,
        _seed_companion,
        _set_turn,
    )

    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots={1: 1}, prepared=["spell:thunderwave"],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = 17
    _seed_companion(instance, companion)
    enemies = []
    for index, position in enumerate(positions):
        goblin = _goblin(position=position)
        goblin["id"] = f"goblin-{index + 1}"
        goblin["traits"] = [{
            "id": "legendary_resistance", "params": {"per_day": 2},
        }]
        enemies.append(goblin)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-thunderwave", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm", "enemies": enemies,
    }, SequenceRng([20] + [1] * 40))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    _set_turn(engine, instance, "companion:mira")
    return engine, instance


def _cast_thunderwave(engine, instance, dice: list[int]):
    return engine.resolve_intent(instance, {
        "intent_id": "cast-thunderwave", "type": "cast_spell",
        "submitted_by": "gm", "actor_id": "companion:mira",
        "spell_ref": "spell:thunderwave", "slot_level": 1,
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "direction_deg": 0.0,
    }, SequenceRng(list(dice)))


def test_two_legendary_resistance_holders_chain_the_windows() -> None:
    """Area save: each failed holder gets its own window in turn."""

    engine, instance = _thunderwave_setup(positions=(5, 10))
    # 范围法术先掷共享伤害 2d8（2、3），再逐目标掷豁免；第一只的豁免 2 失败。
    pending = _cast_thunderwave(engine, instance, [2, 3, 2])
    assert pending["ok"] is True, pending
    first_decision = pending["pending_decision"]
    assert first_decision["kind"] == LEGENDARY_RESISTANCE_DECISION
    assert first_decision["rng_log"] == [2, 3, 2]
    first_actor = first_decision["actor_id"]
    assert first_actor in {"enemy:goblin-1", "enemy:goblin-2"}
    _apply(engine, instance, pending)

    # 第一只选 use：已见的 3 颗骰面原样重放，第二只的豁免是新掷的 7。
    chosen = _resolve_decision(
        engine, instance, first_decision["decision_id"], "use", rolls=[7],
    )
    assert chosen["ok"] is True, chosen
    events = _apply(engine, instance, chosen)
    # 第一只的决定先落地为 cleared，但豁免与花费事件留到全部窗口关闭后一起
    # 从同一次重放产生；此时第二个窗口接上。
    assert _of_type(events, "dnd2024.decision.cleared") == [{
        "type": "dnd2024.decision.cleared",
        "decision_id": first_decision["decision_id"],
        "option": "use",
    }]
    second_decision = chosen["pending_decision"]
    assert second_decision["kind"] == LEGENDARY_RESISTANCE_DECISION
    second_actor = second_decision["actor_id"]
    assert {first_actor, second_actor} == {"enemy:goblin-1", "enemy:goblin-2"}
    assert second_decision["remaining"] == 2
    assert second_decision["rng_log"] == [2, 3, 2, 7]
    assert not _of_type(events, "check.resolved")
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == [
        second_decision,
    ]

    chosen2 = _resolve_decision(
        engine, instance, second_decision["decision_id"], "decline",
        rolls=[],
    )
    assert chosen2["ok"] is True, chosen2
    events2 = _apply(engine, instance, chosen2)
    checks = {
        row["actor_id"]: row for row in _of_type(events2, "check.resolved")
        if str(row.get("actor_id") or "").startswith("enemy:")
    }
    assert set(checks) == {"enemy:goblin-1", "enemy:goblin-2"}
    assert checks[first_actor]["success"] is True
    assert checks[first_actor]["legendary_resistance"] == 1
    assert checks[second_actor]["success"] is False
    assert checks[second_actor]["legendary_resistance_declined"] is True
    assert _of_type(events2, "dnd2024.legendary_resistance.spent") == [{
        "type": "dnd2024.legendary_resistance.spent",
        "actor_id": first_actor, "per_day": 2,
    }]
    usage = ruleset_runtime.state(instance)["combat"]["enemies"]
    first_key = first_actor.split(":", 1)[1]
    second_key = second_actor.split(":", 1)[1]
    assert usage[first_key]["usage"]["trait:legendary_resistance"]["used"] == 1
    assert usage[second_key].get("usage", {}).get(
        "trait:legendary_resistance",
    ) is None
    damage_rolls = [
        event.get("rolls") for event in events2
        if event.get("type") == "resource.changed"
        and event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
        and str(event.get("target_id") or "").startswith("enemy:")
    ]
    assert damage_rolls and all(rolls == [2, 3] for rolls in damage_rolls)
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []


def test_a_human_gm_is_not_auto_resolved_but_an_ai_hosted_gm_uses(berserker) -> None:
    from src.engine.player_control import set_control

    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss())
    pending = _open_scare(engine, instance, [1])
    _apply(engine, instance, pending)
    assert pending["pending_decision"]["assigned_to"] == "gm"
    # 人类 GM 自己决定，服务器不代选。
    assert engine.next_automatic_intent(instance) is None

    set_control(instance, "gm", "ai")
    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None
    assert automatic["type"] == "decision.resolve"
    assert automatic["option"] == "use"
    resolved = engine.resolve_intent(instance, automatic, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)
    checks = _of_type(events, "check.resolved")
    assert checks[0]["success"] is True
    assert checks[0]["legendary_resistance"] == 1
    assert _usage(instance)["trait:legendary_resistance"]["used"] == 1
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []


def test_decline_replays_every_recorded_die_without_rerolling() -> None:
    """The seen damage and save dice are replayed, never rerolled."""

    engine, instance = _thunderwave_setup(positions=(5,))
    pending = _cast_thunderwave(engine, instance, [2, 3, 2])
    assert pending["ok"] is True, pending
    decision = pending["pending_decision"]
    assert decision["kind"] == LEGENDARY_RESISTANCE_DECISION
    assert decision["rng_log"] == [2, 3, 2]
    _apply(engine, instance, pending)

    chosen = _resolve_decision(
        engine, instance, decision["decision_id"], "decline", rolls=[],
    )
    assert chosen["ok"] is True, chosen
    events = _apply(engine, instance, chosen)
    checks = [
        row for row in _of_type(events, "check.resolved")
        if str(row.get("actor_id") or "").startswith("enemy:")
    ]
    assert len(checks) == 1
    assert checks[0]["success"] is False
    assert checks[0]["legendary_resistance_declined"] is True
    assert checks[0]["rolls"] == [2]
    assert checks[0]["natural"] == 2
    damage = [
        event for event in events
        if event.get("type") == "resource.changed"
        and event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
        and event.get("target_id") == "enemy:goblin-1"
    ]
    assert len(damage) == 1
    assert damage[0]["target_id"] == "enemy:goblin-1"
    assert damage[0]["rolls"] == [2, 3]
    assert damage[0]["delta"] == -5


def test_replay_rng_reuses_the_recorded_prefix_and_then_draws_fresh_dice() -> None:
    from src.rulesets.dnd2024.combat.legendary_resistance import (
        RecordingRng,
        ReplayRng,
    )

    recorder = RecordingRng(SequenceRng([1, 20]))
    assert recorder.randint(1, 20) == 1
    replay = ReplayRng(SequenceRng([4, 5]), list(recorder.log))
    assert replay.randint(1, 20) == 1
    assert replay.randint(1, 8) == 4
    assert replay.randint(1, 8) == 5
    assert replay.log == [1, 4, 5]


def test_lr_resolve_runs_turn_closure_postprocessing_exactly_once(berserker) -> None:
    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss())
    combat = ruleset_runtime.state(instance)["combat"]
    combat["economy"]["turn_start_window"] = {"actor_id": "player:gm"}
    pending = _open_scare(engine, instance, [2])
    _apply(engine, instance, pending)
    chosen = _resolve_decision(
        engine, instance, pending["pending_decision"]["decision_id"], "use",
    )
    assert chosen["ok"] is True, chosen
    events = _apply(engine, instance, chosen)
    closures = [
        event for event in events
        if event.get("type") == "dnd2024.turn_window.closed"
    ]
    assert len(closures) == 1


def test_a_table_without_a_gm_still_auto_uses_legendary_resistance(berserker) -> None:
    engine, instance = _setup(deepcopy(berserker))
    _start(engine, instance, enemies=_boss())
    instance.gm_uid = ""
    pending = _open_scare(engine, instance, [1])
    _apply(engine, instance, pending)
    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None
    assert automatic["type"] == "decision.resolve"
    assert automatic["option"] == "use"
