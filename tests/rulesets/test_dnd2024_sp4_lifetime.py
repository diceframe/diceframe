"""S0-SP4: a duration that spells the same length two ways must expire.

`blindness_deafness` is the carrier: no concentration, listed as `1_minute`.
Before this slice the catalogue spelled the length `1_minute` while the turn
ledger only knew `one_minute`, so `turns_remaining` was never written and the
condition never aged -- the only way out was a successful repeat save.

What this slice changed, and what each test pins:

- `primitives.duration_turns` is the one table mapping a duration code to turns,
  and `spells.duration` delegates to it instead of parsing codes itself;
- an `expiring` effect (length in turns, no maintainer) writes `turns_remaining`
  next to `duration`, because the expiry sweep removes a condition with no
  counter on the very turn it is applied;
- the condition object form (`{choices, picked}`) is resolved to a code name
  instead of being rendered as a dict.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.primitives import duration_turns

from dnd2024_monk_common import SequenceRng, start_combat

from test_dnd2024_sp2_condition_depth import _cast, _sheet, _turn_to
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

import dnd2024_monk_common as _common


def _combat(*, focus: str, level: int = 3):
    runtime = Dnd2024Runtime()
    engine, instance = _common.monk_instance(
        runtime, _sheet(runtime, focus=focus, level=level), uid="gm",
    )
    start_combat(engine, instance, hp=100)
    _turn_to(engine, instance, "player:gm")
    return runtime, engine, instance


def _enemy_conditions(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"].get(
        "conditions",
    ) or {}


def _current_actor(instance) -> str:
    combat = ruleset_runtime.state(instance)["combat"]
    return str(combat["initiative"][int(combat["turn_index"])])


def _end_turn(engine, instance, actor_id: str) -> list[dict]:
    intent = {
        "intent_id": f"end:{actor_id}:{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn", "submitted_by": "gm", "actor_id": actor_id,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


# --- the table itself -----------------------------------------------------

@pytest.mark.parametrize(
    ("code", "turns"),
    [
        ("one_minute", 10),
        ("1_minute", 10),
        ("10_minute", 100),
        ("1_hour", 600),
        ("one_hour", 600),
        ("1_round", 1),
        ("one_round", 1),
        ("25_round", 25),
        ("3_round", 3),
    ],
)
def test_one_table_reads_both_spellings(code: str, turns: int) -> None:
    assert duration_turns(code) == turns


@pytest.mark.parametrize(
    "code",
    ["concentration", "caster_next_turn_end", "target_turn_start", "", "instantaneous"],
)
def test_a_termination_rule_is_not_a_length(code: str) -> None:
    """`None`, not `0`: a counter of zero reads as "already expired"."""

    assert duration_turns(code) is None


# --- blindness_deafness: the carrier --------------------------------------

def test_blindness_lands_with_a_turn_counter() -> None:
    _, engine, instance = _combat(focus="spell:blindness_deafness")

    events = _cast(
        engine, instance, "spell:blindness_deafness", 2, ["enemy:goblin-1"],
        rolls=[1],
    )

    applied = next(e for e in events if e["type"] == "condition.applied")
    # SP2 的 {choices, picked} 对象必须解析成条件码，而不是 str(dict)。
    assert applied["condition"] == "blinded"
    assert applied["turns_remaining"] == 10
    # 记账标记是集合里的码；长度仍写在窗口与存档里可读的那个。
    assert applied["duration"] == "one_minute"
    assert "save_repeat" in applied


def test_blindness_survives_nine_failed_repeat_saves_and_ends_on_the_tenth() -> None:
    """The length ends it, not the save -- every repeat save here fails."""

    _, engine, instance = _combat(focus="spell:blindness_deafness")
    _cast(
        engine, instance, "spell:blindness_deafness", 2, ["enemy:goblin-1"],
        rolls=[1],
    )

    removed_at = None
    goblin_turns = 0
    for _ in range(30):
        if "blinded" not in _enemy_conditions(instance):
            break
        actor_id = _current_actor(instance)
        events = _end_turn(engine, instance, actor_id)
        if actor_id == "enemy:goblin-1":
            goblin_turns += 1
        for event in events:
            if (
                event["type"] == "condition.removed"
                and event.get("condition") == "blinded"
            ):
                removed_at = goblin_turns

    assert removed_at is None, (
        "时长到期不应写 condition.removed——它在 turns_remaining 归零那一轮直接"
        "从条件表里消失；这条断言就是防别人偷偷把它改成发事件"
    )
    assert goblin_turns == 10, f"条件应在哥布林第 10 个回合结束消失，实际 {goblin_turns}"
    assert "blinded" not in _enemy_conditions(instance)


def test_a_failed_repeat_save_keeps_the_condition_alive() -> None:
    _, engine, instance = _combat(focus="spell:blindness_deafness")
    _cast(
        engine, instance, "spell:blindness_deafness", 2, ["enemy:goblin-1"],
        rolls=[1],
    )

    # 换到哥布林自己：它的回合结束才 tick（之前施法者结束时不动它）。
    _end_turn(engine, instance, "player:gm")
    assert _enemy_conditions(instance)["blinded"]["turns_remaining"] == 10
    events = _end_turn(engine, instance, "enemy:goblin-1")

    # 重复豁免真的掷了，而且失败——否则下面的"仍然在"可能只是没人尝试。
    checks = [e for e in events if e["type"] == "check.resolved"]
    assert checks, "哥布林回合结束必须掷重复豁免"
    assert checks[0]["kind"] == "saving_throw"
    assert checks[0]["success"] is False

    conditions = _enemy_conditions(instance)
    assert "blinded" in conditions
    assert conditions["blinded"]["turns_remaining"] == 9


def test_the_counter_and_the_repeat_save_coexist() -> None:
    """`save_repeat` is not a maintainer: it is an extra way out, not the clock.

    Blindness/Deafness is "1 minute, and the target repeats the save at the end
    of each of its turns". Both facts have to travel: the counter ends it after
    ten failed saves, the save ends it early on a success. An earlier draft of
    this slice treated `save_repeat` as a maintainer and skipped the counter --
    the condition then outlived the spell entirely.
    """

    _, engine, instance = _combat(focus="spell:blindness_deafness")
    events = _cast(
        engine, instance, "spell:blindness_deafness", 2, ["enemy:goblin-1"],
        rolls=[1],
    )

    applied = next(e for e in events if e["type"] == "condition.applied")
    assert applied["turns_remaining"] == 10
    assert applied["save_repeat"]["ability"] == "con"


def test_a_concentrated_condition_carries_no_counter() -> None:
    """Concentration is the maintainer, so the clock is not the spell's job.

    `ray_of_enfeeblement` is `1_minute` **and** concentration. Writing a counter
    would make it expire while the caster is still holding it -- and would also
    change the event's `duration` from the catalogue's `1_minute`.
    """

    _, engine, instance = _combat(focus="spell:ray_of_enfeeblement")

    events = _cast(
        engine, instance, "spell:ray_of_enfeeblement", 2, ["enemy:goblin-1"],
        rolls=[1],
    )

    applied = next(e for e in events if e["type"] == "condition.applied")
    assert applied["condition"] == "enfeebled"
    assert "turns_remaining" not in applied
    assert applied["duration"] == "1_minute"
    assert applied["concentration_owner"] == "player:gm"
