"""A04: characterization of the named ``RulesAutoPolicy`` (rules_auto ladder).

These tests lock the existing deterministic automatic ladder behaviour for an
unconfigured encounter with default settings: the same intents, the same
events, the same initiative advance.  They are the baseline protection for
``features/...`` decision-control work, which must not change the default
``rules_auto`` path.  No control-mode field is invented here.

The ladder is only *named*: ``RulesAutoPolicy`` is a thin facade over
``Dnd2024CombatEngine.next_automatic_intent`` -- no routing, no defaults
change.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime

from test_ai_player_combat import (  # tests/ is on sys.path via conftest
    SequenceRng,
    _setup,
    _start,
    _set_turn,
)

# Baseline recorded by A00 on origin/main 6cb0c9ea1 (evidence/A00.md §6).
EXPECTED_SEQUENCE = [
    {
        "intent": {
            "intent_id": "auto:enemy:2:enemy:goblin-1:attack",
            "expected_version": 2,
            "submitted_by": "gm",
            "actor_id": "enemy:goblin-1",
            "type": "attack",
            "target_id": "player:gm",
            "attack_id": "scimitar",
        },
        "events": ["intent.submitted", "dnd2024.attack.spent", "check.resolved"],
    },
    {
        "intent": {
            "intent_id": "auto:enemy:3:enemy:goblin-1:end",
            "expected_version": 3,
            "submitted_by": "gm",
            "actor_id": "enemy:goblin-1",
            "type": "end_turn",
        },
        "events": ["intent.submitted", "dnd2024.turn.advanced"],
    },
    {
        "intent": {
            "intent_id": "auto:player:4:player:ai1:attack",
            "expected_version": 4,
            "submitted_by": "gm",
            "actor_id": "player:ai1",
            "type": "attack",
            "target_id": "enemy:goblin-1",
            "weapon_ref": "item:greatsword",
        },
        "events": [
            "intent.submitted", "dnd2024.attack.spent", "check.resolved",
            "resource.changed",
        ],
    },
    {
        "intent": {
            "intent_id": "auto:player:5:player:ai1:end",
            "expected_version": 5,
            "submitted_by": "gm",
            "actor_id": "player:ai1",
            "type": "end_turn",
        },
        "events": ["intent.submitted", "dnd2024.turn.advanced"],
    },
]


def _run_ladder(engine, instance) -> list[dict]:
    rows = []
    for _ in range(16):
        intent = engine.next_automatic_intent(instance)
        if intent is None:
            return rows
        resolved = engine.resolve_intent(instance, intent, SequenceRng([]))
        assert resolved["ok"] is True, resolved
        batch = resolved["event_batch"]
        applied = engine.apply_batch(instance, batch)
        assert applied["applied"] is True, applied
        rows.append({
            "intent": deepcopy(intent),
            "events": [str(e.get("type") or "") for e in batch.get("events", [])],
        })
    raise AssertionError("automatic ladder did not terminate")


def _default_table():
    _runtime, engine, instance = _setup()
    _start(engine, instance, rolls=[20, 1, 3])
    return engine, instance


# ---- 1. unconfigured encounter keeps the exact rules_auto baseline ----------


def test_unconfigured_encounter_keeps_the_rules_auto_action_and_event_baseline() -> None:
    engine, instance = _default_table()
    _set_turn(engine, instance, "enemy:goblin-1")

    rows = _run_ladder(engine, instance)

    assert rows == EXPECTED_SEQUENCE
    state = ruleset_runtime.state(instance)
    combat = state["combat"]
    assert combat["status"] == "active"
    assert combat["round"] == 2
    assert combat["turn_index"] == 1
    assert instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"] == 10
    assert instance.get_character_sheet("ai1")["ruleset_character"]["resources"]["hp"] == 12
    # The ladder stops at the next human seat; it does not invent an intent.
    assert engine.next_automatic_intent(instance) is None


def test_default_combat_state_carries_no_control_mode_field() -> None:
    """V23: default behaviour must not depend on a mode that does not exist."""

    _engine, instance = _default_table()
    state = ruleset_runtime.state(instance)
    combat = state["combat"]
    for forbidden in (
        "control_mode", "controller_epoch", "decision_session", "decision_sessions",
        "gm_control_session", "fallback_policy",
    ):
        assert forbidden not in combat
        assert forbidden not in state


# ---- 2. old save keeps the same automatic path ------------------------------


def test_restored_save_keeps_the_same_automatic_intent() -> None:
    engine, instance = _default_table()
    _set_turn(engine, instance, "enemy:goblin-1")
    expected = engine.next_automatic_intent(instance)

    restored = GameInstance.from_dict(instance.to_dict())
    assert engine.next_automatic_intent(restored) == expected


# ---- 3. the named thin facade: RulesAutoPolicy -------------------------------


def test_rules_auto_policy_is_a_thin_facade_over_the_ladder() -> None:
    from src.rulesets.dnd2024.combat.rules_auto_policy import RulesAutoPolicy

    engine, instance = _default_table()
    _set_turn(engine, instance, "enemy:goblin-1")
    policy = RulesAutoPolicy(engine)

    expected = engine.next_automatic_intent(instance)
    assert policy.next_intent(instance) == expected
    assert expected is not None and expected["type"] == "attack"


def test_rules_auto_policy_is_read_only_and_repeatable() -> None:
    from src.rulesets.dnd2024.combat.rules_auto_policy import RulesAutoPolicy

    engine, instance = _default_table()
    _set_turn(engine, instance, "enemy:goblin-1")
    policy = RulesAutoPolicy(engine)
    before_state = deepcopy(ruleset_runtime.state(instance))
    before_players = deepcopy(instance.players)

    first = policy.next_intent(instance)
    second = policy.next_intent(instance)

    assert first == second
    assert ruleset_runtime.state(instance) == before_state
    assert instance.players == before_players


def test_rules_auto_policy_never_plays_a_human_seat() -> None:
    from src.rulesets.dnd2024.combat.rules_auto_policy import RulesAutoPolicy

    engine, instance = _default_table()
    _set_turn(engine, instance, "player:gm")  # human-controlled (default) seat
    assert engine.next_automatic_intent(instance) is None
    assert RulesAutoPolicy(engine).next_intent(instance) is None


def test_rules_auto_policy_rejects_wrong_owner_type() -> None:
    from src.rulesets.dnd2024.combat.rules_auto_policy import RulesAutoPolicy

    with pytest.raises(TypeError):
        RulesAutoPolicy(object())  # type: ignore[arg-type]
