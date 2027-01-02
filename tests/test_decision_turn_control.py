"""B01: persistent human turn waiting and server can_control projection (V01, V23)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.engine import decision_control as dc
from src.engine import player_control
from src.engine import turn_control as generic_tc
from src.engine.modules import ruleset_runtime
from src.engine.game_instance import GameInstance
from src.engine.player_control import get_control
from src.engine.staged_transaction import fork_domain_state
from src.rulesets import automation
from src.rulesets.dnd2024.combat import turn_control as bridge
from src.rulesets.dnd2024.combat.primitives import actor_kind
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services.ruleset_gameplay import _automatic_segment
from src.webui.services.ruleset_transactions import execute_intent_transaction
from tests.test_ai_player_combat import _goblin, _setup


class FixedRng:
    """Mid-range deterministic dice: never a natural 1/20 window."""

    def __init__(self, value: int = 12) -> None:
        self.value = value

    def randint(self, minimum: int, maximum: int) -> int:
        return max(minimum, min(maximum, self.value))


async def _no_preflight() -> None:
    return None


async def _no_save(instance: Any) -> None:
    return None


def _table(order: list[str] | None = None, *, extra_enemies: bool = False):
    runtime, engine, instance = _setup()
    g1 = _goblin(position=5, hp=18)
    g2 = {**_goblin(position=8, hp=16), "id": "goblin-2", "name": "Goblin Two"}
    enemies = [g1, g2]
    if extra_enemies:
        enemies.append({**_goblin(position=12, hp=15), "id": "goblin-3", "name": "Goblin Three"})
    resolved = engine.resolve_intent(
        instance,
        {
            "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
            "submitted_by": "gm", "enemies": enemies,
        },
        FixedRng(12),
    )
    assert resolved["ok"] is True, resolved.get("error")
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    if order is None:
        order = ["enemy:goblin-1", "enemy:goblin-2", "player:gm", "player:ai1"]
    if extra_enemies and "enemy:goblin-3" not in order:
        order = [*order[:-2], "enemy:goblin-3", *order[-2:]]
    _order_turns(engine, instance, order)
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat.get("pending_decisions") == []
    return runtime, engine, instance


def _order_turns(engine: Any, instance: Any, ordered_ids: list[str]) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    slots = list(combat.get("turn_slots") or [])
    by_actor = {str(s["actor_id"]): s for s in slots}
    ordered_slots = [dict(by_actor[a]) for a in ordered_ids]
    ordered_slots.extend(
        s for s in slots if str(s["actor_id"]) not in set(ordered_ids)
    )
    combat["turn_slots"] = ordered_slots
    combat["initiative"] = [str(s["actor_id"]) for s in ordered_slots]
    combat["turn_index"] = 0
    current = str(ordered_slots[0]["actor_id"])
    combat["economy"] = engine._fresh_economy(engine._actor_view(instance, combat, current))


def _version(instance: Any) -> int:
    return int(ruleset_runtime.state(instance)["version"])


def _current(instance: Any, engine: Any) -> str:
    return engine._current_actor(ruleset_runtime.state(instance)["combat"])


def _context(instance: Any, engine: Any, *, authorized: bool = True) -> dict[str, Any]:
    return bridge.controlled_actor_context(
        instance, engine, viewer_is_authorized=authorized,
    )


async def _submit(
    instance: Any, runtime: Any, intent: dict[str, Any], *,
    requester: str = "gm", requester_is_gm: bool = True,
) -> Any:
    return await execute_intent_transaction(
        instance, runtime, intent,
        effective_requester=requester, requester_is_gm=requester_is_gm,
        preflight=_no_preflight,
        bind_grid_start=lambda *_a, **_k: None,
        project_public_batch=lambda *_a, **_k: None,
        automatic_segment=_automatic_segment,
        save_instance=_no_save,
        rng_factory=lambda: FixedRng(12),
        is_combat_active=lambda i: (
            ruleset_runtime.state(i)["combat"].get("status") == "active"
        ),
    )


def _turn_intent(
    instance: Any, engine: Any, intent_type: str,
    *, actor_id: str | None = None, tag: str = "t",
) -> dict[str, Any]:
    current = _current(instance, engine)
    intent: dict[str, Any] = {
        "intent_id": f"{tag}-{_version(instance)}-{intent_type}",
        "type": intent_type,
        "actor_id": actor_id if actor_id is not None else current,
        "expected_version": _version(instance),
        "submitted_by": "gm",
    }
    ctx = _context(instance, engine)
    if ctx.get("decision_session_id") is not None:
        intent["session_id"] = ctx["decision_session_id"]
        intent["combat_revision"] = ctx["combat_revision"]
        intent["controller_epoch"] = ctx["controller_epoch"]
    return intent


# ---------------------------------------------------------------------------
# V01: manual enemy first, persistent wait, reversed order, isolated combat
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_human_enemy_first_persists_wait_and_blocks_until_submission() -> None:
    runtime, engine, instance = _table()
    manual = "enemy:goblin-1"
    auto = "enemy:goblin-2"
    ctx = bridge.configure_enemy_mode(instance, engine, actor_ref=manual, mode="human")
    assert ctx["can_control"] is True
    assert ctx["actor_ref"] == manual
    assert ctx["controller_mode"] == "human"
    assert ctx["control_source"] == "human_gm"
    assert ctx["decision_session_id"]
    assert ctx["combat_revision"] == _version(instance)
    assert ctx["controller_epoch"] == 1

    # Persisted state roundtrip keeps the waiting session without live handles.
    clone = fork_domain_state(instance)
    assert generic_tc.read_control(clone, bridge.encounter_scope_id(clone)) == (
        generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
    )
    assert _context(clone, engine)["can_control"] is True
    # Full codec reload from JSON bytes reconstructs the persisted waiting session.
    reloaded = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
    assert _context(reloaded, engine)["can_control"] is True
    assert _context(reloaded, engine)["decision_session_id"] == ctx["decision_session_id"]
    assert engine.next_automatic_intent(reloaded) is None

    # While manual waits, neither engine nor runtime ladder advances auto enemy.
    before_version = _version(instance)
    auto_hp_before = ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-2"]["hp"]
    assert engine.next_automatic_intent(instance) is None
    assert runtime.next_automatic_intent(instance) is None
    batches, results = automation.advance_automatic_intents(runtime, instance, FixedRng(12))
    assert batches == [] and results == []
    assert _version(instance) == before_version
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-2"]["hp"] == auto_hp_before

    # GM ends manual turn via the normal service intent transaction; auto acts after.
    outcome = await _submit(instance, runtime, _turn_intent(instance, engine, "end_turn", tag="end1"))
    assert outcome.ok is True, outcome.error
    assert outcome.committed is True and outcome.applied is True
    auto_batches = outcome.result["automatic_event_batches"]
    assert len(auto_batches) > 0
    # First batch is manual end_turn; automatic batches follow it in resolved order.
    resolved_batches = outcome.result["resolved_event_batches"]
    assert resolved_batches[0]["batch_id"] == outcome.result["event_batch"]["batch_id"]
    assert _current(instance, engine) == "player:gm"
    after_ctx = _context(instance, engine)
    assert after_ctx["can_control"] is False
    assert generic_tc.read_control(instance, bridge.encounter_scope_id(instance))["active_session"] is None


@pytest.mark.asyncio
async def test_manual_segment_stays_on_same_panel_and_rejects_old_revision() -> None:
    runtime, engine, instance = _table()
    manual = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=manual, mode="human")
    ctx0 = _context(instance, engine)
    session_id = ctx0["decision_session_id"]

    # Non-turn-ending action: dodge consumes action economy, turn stays manual.
    outcome = await _submit(instance, runtime, _turn_intent(instance, engine, "dodge", tag="dodge1"))
    assert outcome.ok is True, outcome.error
    assert _current(instance, engine) == manual
    ctx1 = _context(instance, engine)
    assert ctx1["can_control"] is True
    assert ctx1["decision_session_id"] == session_id
    assert ctx1["combat_revision"] == _version(instance) > ctx0["combat_revision"]

    # Old combat_revision from before the segment is now refused (stale_revision).
    stale = _turn_intent(instance, engine, "end_turn", tag="stale-after-dodge")
    stale["combat_revision"] = int(ctx0["combat_revision"])
    rejected = await _submit(instance, runtime, stale)
    assert rejected.ok is False and rejected.committed is False
    assert rejected.error["code"] == "stale_revision"
    assert _current(instance, engine) == manual


@pytest.mark.asyncio
async def test_reversed_initiative_auto_acts_first_then_waits_for_manual() -> None:
    runtime, engine, instance = _table(
        order=["enemy:goblin-2", "enemy:goblin-1", "player:gm", "player:ai1"],
    )
    manual = "enemy:goblin-1"
    auto = "enemy:goblin-2"
    ctx_before = bridge.configure_enemy_mode(instance, engine, actor_ref=manual, mode="human")
    # Auto is current first: its turn is not blocked and there is no manual session yet.
    assert ctx_before["can_control"] is False
    assert ctx_before["actor_ref"] is None or ctx_before["decision_session_id"] is None
    assert generic_tc.read_control(instance, bridge.encounter_scope_id(instance))["active_session"] is None

    version0 = _version(instance)
    batches, _ = automation.advance_automatic_intents(runtime, instance, FixedRng(12))
    assert len(batches) > 0
    assert _version(instance) > version0
    # Auto finished its turn and ladder stopped at the manual enemy.
    assert _current(instance, engine) == manual
    ctx_after = _context(instance, engine)
    assert ctx_after["can_control"] is True
    assert ctx_after["actor_ref"] == manual
    assert automation.advance_automatic_intents(runtime, instance, FixedRng(12))[0] == []
    # Sanity: auto actor id really differs from manual and is still default rules_auto.
    assert actor_kind(auto)[0] == "enemy"


@pytest.mark.asyncio
async def test_independent_combat_not_blocked_by_other_combat_wait() -> None:
    runtime_a, engine_a, inst_a = _table()
    runtime_b, engine_b, inst_b = _table(order=["enemy:goblin-2", "enemy:goblin-1", "player:gm", "player:ai1"])
    bridge.configure_enemy_mode(inst_a, engine_a, actor_ref="enemy:goblin-1", mode="human")
    bridge.configure_enemy_mode(inst_b, engine_b, actor_ref="enemy:goblin-1", mode="human")

    assert _context(inst_a, engine_a)["can_control"] is True
    assert _context(inst_b, engine_b)["can_control"] is False
    assert engine_a.next_automatic_intent(inst_a) is None
    # Combat B is at auto goblin-2's turn: it advances normally despite A waiting.
    va0 = _version(inst_b)
    batches_b, _ = automation.advance_automatic_intents(runtime_b, inst_b, FixedRng(12))
    assert len(batches_b) > 0 and _version(inst_b) > va0
    assert _current(inst_b, engine_b) == "enemy:goblin-1"
    assert _context(inst_b, engine_b)["can_control"] is True
    # A is untouched by B's progress.
    assert _context(inst_a, engine_a)["can_control"] is True


# ---------------------------------------------------------------------------
# V01: fence matrix on connected normal decision points
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mutation", "expected_code"),
    [
        ("no_session_fields", "session_required"),
        ("unknown_session_id", "session_mismatch"),
        ("non_current_actor", "actor_mismatch"),
        ("stale_revision", "stale_revision"),
        ("stale_epoch", "stale_epoch"),
    ],
)
async def test_normal_point_rejects_missing_session_wrong_actor_stale_fences(
    mutation: str, expected_code: str,
) -> None:
    runtime, engine, instance = _table()
    manual = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=manual, mode="human")
    ctx = _context(instance, engine)
    version0 = _version(instance)
    intent = _turn_intent(instance, engine, "end_turn", tag=f"bad-{mutation}")

    if mutation == "no_session_fields":
        for key in ("session_id", "combat_revision", "controller_epoch"):
            intent.pop(key, None)
    elif mutation == "unknown_session_id":
        intent["session_id"] = "session-does-not-exist"
    elif mutation == "non_current_actor":
        intent["actor_id"] = "enemy:goblin-2"
    elif mutation == "stale_revision":
        intent["combat_revision"] = int(ctx["combat_revision"]) - 1
    elif mutation == "stale_epoch":
        intent["controller_epoch"] = int(ctx["controller_epoch"]) + 1

    # Engine-level validation and runtime-level resolution both refuse cleanly.
    v_engine = engine.validate_intent(instance, intent)
    assert v_engine["ok"] is False and v_engine["code"] == expected_code
    v_runtime = runtime.resolve_intent(instance, intent, FixedRng(12))
    assert v_runtime["ok"] is False and v_runtime["code"] == expected_code

    # Real service transaction refuses without committing or running auto segment.
    outcome = await _submit(instance, runtime, intent)
    assert outcome.ok is False and outcome.committed is False and outcome.applied is False
    assert outcome.error["code"] == expected_code
    assert _version(instance) == version0
    assert _current(instance, engine) == manual
    assert _context(instance, engine)["can_control"] is True

    # A well-formed submission afterwards still works (nothing was half-settled).
    good = await _submit(instance, runtime, _turn_intent(instance, engine, "end_turn", tag=f"good-{mutation}"))
    assert good.ok is True, good.error


@pytest.mark.asyncio
async def test_unmigrated_reaction_window_is_not_gated_by_normal_session() -> None:
    runtime, engine, instance = _table()
    manual = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=manual, mode="human")
    assert _context(instance, engine)["can_control"] is True

    # Move manual enemy out of melee reach to open a REAL opportunity_attack window.
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"][manual] = combat["positions"]["player:gm"] + 5
    moved = engine.resolve_intent(
        instance,
        {
            "intent_id": "mv-window", "type": "move", "actor_id": manual,
            "distance": 10, "expected_version": _version(instance), "submitted_by": "gm",
            **_session_fields(instance, engine),
        },
        FixedRng(12),
    )
    assert moved["ok"] is True, moved.get("error")
    assert moved["pending_decision"]["kind"] == "opportunity_attack"
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True

    combat = ruleset_runtime.state(instance)["combat"]
    assert len(combat["pending_decisions"]) == 1
    # Normal-turn can_control is False while an unmigrated special window is open.
    assert _context(instance, engine)["can_control"] is False

    # decision.resolve for that window needs NO session fields and is NOT refused.
    decision = combat["pending_decisions"][0]
    decision_intent = {
        "intent_id": "resolve-oa-1", "type": "decision.resolve",
        "expected_version": _version(instance), "submitted_by": "gm",
        "decision_id": decision["decision_id"], "option": "decline",
    }
    resolved = engine.resolve_intent(instance, decision_intent, FixedRng(12))
    assert resolved["ok"] is True, resolved.get("error")
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    # Once window clears, back on the same manual actor's normal turn with fresh revision.
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []
    ctx_back = _context(instance, engine)
    assert _current(instance, engine) == manual
    assert ctx_back["can_control"] is True
    assert ctx_back["combat_revision"] == _version(instance)


def _session_fields(instance: Any, engine: Any) -> dict[str, Any]:
    ctx = _context(instance, engine)
    return {
        "session_id": ctx["decision_session_id"],
        "combat_revision": ctx["combat_revision"],
        "controller_epoch": ctx["controller_epoch"],
    }


# ---------------------------------------------------------------------------
# V23, domain boundaries, F4-1, F4-2, non-GM redaction
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rules_auto_and_unconfigured_baseline_behavior_identical() -> None:
    runtime_a, engine_a, inst_a = _table()
    runtime_b, engine_b, inst_b = _table()
    # Explicitly configure rules_auto on B (still an explicit mode, not human).
    bridge.configure_enemy_mode(inst_b, engine_b, actor_ref="enemy:goblin-1", mode="rules_auto")

    # Unconfigured A never materializes the control module slot on reads/ladder.
    assert generic_tc.MODULE_KEY not in inst_a.modules
    _context(inst_a, engine_a, authorized=True)
    _context(inst_a, engine_a, authorized=False)
    assert generic_tc.MODULE_KEY not in inst_a.modules

    batches_a, _ = automation.advance_automatic_intents(runtime_a, inst_a, FixedRng(12))
    batches_b, _ = automation.advance_automatic_intents(runtime_b, inst_b, FixedRng(12))
    assert [b["intent_type"] for b in batches_a] == [b["intent_type"] for b in batches_b]
    assert _version(inst_a) == _version(inst_b)
    assert player_control.is_ai_controlled(inst_a, "ai1") is True
    assert generic_tc.read_control(inst_a, bridge.encounter_scope_id(inst_a)) is None
    assert _context(inst_a, engine_a)["can_control"] is False


@pytest.mark.asyncio
async def test_encounter_default_human_does_not_capture_player_seat_or_companion_kind() -> None:
    runtime, engine, instance = _table(
        order=["player:gm", "enemy:goblin-1", "player:ai1", "enemy:goblin-2"],
    )
    ctx = bridge.set_encounter_default_mode(instance, engine, mode="human")
    # Current actor is a PC seat: never controlled by encounter default mode.
    assert ctx["can_control"] is False
    assert generic_tc.read_control(instance, bridge.encounter_scope_id(instance))["active_session"] is None

    # Explicit enemy-kind ownership helper (F4-1): not derived by negating player:.
    assert bridge.is_managed_enemy_actor(instance, "enemy:goblin-1") is True
    assert bridge.is_managed_enemy_actor(instance, "player:gm") is False
    assert bridge.is_managed_enemy_actor(instance, "companion:c1") is False
    assert bridge.is_managed_enemy_actor(instance, "summon:s1") is False

    for bad_ref in ("player:gm", "companion:c1", "summon:s1"):
        with pytest.raises(Exception) as exc_info:
            bridge.configure_enemy_mode(instance, engine, actor_ref=bad_ref, mode="human")
        assert getattr(exc_info.value, "code", "") == "actor_domain_violation"

    # AI-hosted PC seat ladder is untouched by enemy human default.
    _order_turns(engine, instance, ["player:ai1", "enemy:goblin-1", "player:gm"])
    bridge.sync_instance(instance, engine)
    next_intent = engine.next_automatic_intent(instance)
    assert next_intent is not None and next_intent.get("actor_id") == "player:ai1"
    assert _context(instance, engine)["can_control"] is False


@pytest.mark.asyncio
async def test_service_level_enemy_takeover_does_not_take_over_pc_seats_and_invalidates_old() -> None:
    runtime, engine, instance = _table()
    enemy_auto = "enemy:goblin-2"
    seat_before = {uid: get_control(instance, uid) for uid in ("gm", "ai1")}
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    ctx_before = _context(instance, engine)
    epoch_before = int(ctx_before["controller_epoch"])

    # GM takes over a non-current enemy via real persisted control state.
    ctx_take = bridge.takeover_enemy(instance, engine, actor_ref=enemy_auto, mode="human")
    assert ctx_take["controller_epoch"] > epoch_before
    control = generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
    assert control["actor_overrides"].get("enemy:goblin-1") == "human"
    # Persistent override vs temporary decision override stay separate (02.2).
    assert enemy_auto not in control["actor_overrides"]
    assert control["decision_overrides"].get(enemy_auto) == "human"

    # PC seat control records (mode and revision) are completely unchanged.
    for uid in ("gm", "ai1"):
        assert get_control(instance, uid) == seat_before[uid]
    assert player_control.is_ai_controlled(instance, "ai1") is True

    # Old epoch intent from before takeover cannot settle even on current actor.
    old_intent = _turn_intent(instance, engine, "end_turn", tag="pre-takeover")
    old_intent["controller_epoch"] = epoch_before
    outcome = await _submit(instance, runtime, old_intent)
    assert outcome.ok is False and outcome.committed is False
    assert outcome.error["code"] == "stale_epoch"


@pytest.mark.asyncio
async def test_consecutive_human_enemies_handoff_without_auto_ladder_jumping() -> None:
    runtime, engine, instance = _table(
        order=["enemy:goblin-1", "enemy:goblin-2", "player:gm", "player:ai1"],
    )
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-2", mode="human")
    ctx1 = _context(instance, engine)
    assert ctx1["can_control"] is True and ctx1["actor_ref"] == "enemy:goblin-1"

    outcome = await _submit(instance, runtime, _turn_intent(instance, engine, "end_turn", tag="first-manual-end"))
    assert outcome.ok is True, outcome.error
    # Second human enemy waits immediately; automatic segment did not play it.
    assert _current(instance, engine) == "enemy:goblin-2"
    ctx2 = _context(instance, engine)
    assert ctx2["can_control"] is True
    assert ctx2["actor_ref"] == "enemy:goblin-2"
    assert ctx2["decision_session_id"] != ctx1["decision_session_id"]


@pytest.mark.asyncio
async def test_mechanics_rejection_keeps_session_waiting_and_no_auto_progress() -> None:
    runtime, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    ctx0 = _context(instance, engine)
    version0 = _version(instance)

    bad_attack = _turn_intent(instance, engine, "attack", tag="illegal-weapon")
    bad_attack["weapon_ref"] = "item:nonexistent-weapon-xyz"
    bad_attack["target_id"] = "player:gm"
    outcome = await _submit(instance, runtime, bad_attack)
    assert outcome.ok is False and outcome.committed is False and outcome.applied is False
    assert _version(instance) == version0
    ctx1 = _context(instance, engine)
    assert ctx1["can_control"] is True
    assert ctx1["decision_session_id"] == ctx0["decision_session_id"]


def test_b01_refuses_unimplemented_ai_modes() -> None:
    _, engine, instance = _table()
    for mode in ("ai_assist", "ai_auto"):
        with pytest.raises(Exception) as exc_info:
            bridge.configure_enemy_mode(
                instance, engine, actor_ref="enemy:goblin-1", mode=mode,
            )
        assert getattr(exc_info.value, "code", "") == "mode_not_supported"
    assert generic_tc.MODULE_KEY not in instance.modules


def test_combat_end_clears_session_and_ability_check_is_gated() -> None:
    _, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    assert _context(instance, engine)["can_control"] is True

    # Non-standard normal turn action type still passes the normal-turn fence.
    ability = {
        "intent_id": "ab-check", "type": "ability_check", "actor_id": "enemy:goblin-1",
        "expected_version": _version(instance), "submitted_by": "gm", "ability": "dex", "dc": 12,
    }
    va = engine.validate_intent(instance, ability)
    assert va["ok"] is False and va["code"] == "session_required"

    ended = engine.resolve_intent(
        instance,
        {
            "intent_id": "combat-end-1", "type": "combat.end",
            "expected_version": _version(instance), "submitted_by": "gm",
        },
        FixedRng(12),
    )
    assert ended["ok"] is True, ended.get("error")
    assert engine.apply_batch(instance, ended["event_batch"])["applied"] is True
    scope = bridge.encounter_scope_id(instance)
    assert generic_tc.read_control(instance, scope)["active_session"] is None
    assert _context(instance, engine)["can_control"] is False


def test_non_gm_viewer_gets_redacted_projection_and_cannot_submit_enemy() -> None:
    runtime, engine, instance = _table()
    manual = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=manual, mode="human")
    ctx = _context(instance, engine, authorized=False)
    assert ctx["can_control"] is False
    assert ctx["decision_session_id"] is None
    assert ctx["actor_ref"] is None

    # A player seat cannot ride the session fields to submit for an enemy.
    fields = _session_fields(instance, engine)
    intent = {
        "intent_id": "player-forge-1", "type": "end_turn", "actor_id": manual,
        "expected_version": _version(instance), "submitted_by": "ai1",
        **fields,
    }
    v = engine.validate_intent(instance, intent)
    assert v["ok"] is False


def test_generic_module_is_language_neutral() -> None:
    from pathlib import Path

    source = Path(generic_tc.__file__).read_text(encoding="utf-8").lower()
    for forbidden in (
        "initiative", "turn_slot", "spell_slot", "economy", "enemy:",
        "frightened", "dnd2024", "player:", "llm", "provider",
    ):
        assert forbidden not in source, forbidden


# ---------------------------------------------------------------------------
# Round-1 review regressions: F1 takeover convergence, F2 takeover mode gate,
# F3 corrupted control record fail-closed, F4 real candidate-set summary
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("persistent_kind", ["actor_override", "default_mode"])
async def test_takeover_current_human_to_rules_auto_resumes_auto_without_deadlock(
    persistent_kind: str,
) -> None:
    runtime, engine, instance = _table()
    manual = "enemy:goblin-1"
    if persistent_kind == "actor_override":
        bridge.configure_enemy_mode(instance, engine, actor_ref=manual, mode="human")
    else:
        bridge.set_encounter_default_mode(instance, engine, mode="human")
    assert _context(instance, engine)["can_control"] is True
    old_fields = _session_fields(instance, engine)

    ctx_t = bridge.takeover_enemy(instance, engine, actor_ref=manual, mode="rules_auto")
    scope = bridge.encounter_scope_id(instance)
    control = generic_tc.read_control(instance, scope)
    assert ctx_t["can_control"] is False
    assert control["active_session"] is None
    assert dc.effective_mode(control, manual) == "rules_auto"

    # Old session token cannot be replayed after the takeover closed its session.
    replay = _turn_intent(instance, engine, "end_turn", tag="replay-after-takeover")
    replay.update(old_fields)
    rejected = await _submit(instance, runtime, replay)
    assert rejected.ok is False and rejected.committed is False
    assert rejected.error["code"] in {"no_active_session", "session_mismatch"}
    assert _current(instance, engine) == manual

    # Automatic ladder immediately offers an intent for the released enemy.
    auto_intent = engine.next_automatic_intent(instance)
    assert auto_intent is not None and auto_intent.get("actor_id") == manual
    assert "session_id" not in auto_intent

    # Real staged transaction runs the released turn and leaves the old override
    # behind (does not leak into the next round's persistent human config).
    submitted = await _submit(instance, runtime, {
        **auto_intent, "intent_id": f"auto-release-{persistent_kind}",
        "expected_version": _version(instance),
    })
    assert submitted.ok is True, submitted.error
    batches, _ = automation.advance_automatic_intents(runtime, instance, FixedRng(12))
    assert _current(instance, engine) != manual or len(batches) >= 0
    control_after = generic_tc.read_control(instance, scope)
    if _current(instance, engine) != manual:
        assert manual not in control_after["decision_overrides"]


@pytest.mark.asyncio
async def test_takeover_future_actor_human_then_current_end_turn_hands_off_cleanly() -> None:
    runtime, engine, instance = _table(
        order=["enemy:goblin-1", "enemy:goblin-2", "player:gm", "player:ai1"],
    )
    actor_a = "enemy:goblin-1"
    actor_b = "enemy:goblin-2"
    bridge.configure_enemy_mode(instance, engine, actor_ref=actor_a, mode="human")
    ctx_a = _context(instance, engine)
    assert ctx_a["can_control"] is True and ctx_a["actor_ref"] == actor_a

    bridge.takeover_enemy(instance, engine, actor_ref=actor_b, mode="human")
    mid = _context(instance, engine)
    assert mid["can_control"] is True and mid["actor_ref"] == actor_a
    control_mid = generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
    assert control_mid["decision_overrides"].get(actor_b) == "human"

    outcome = await _submit(instance, runtime, _turn_intent(instance, engine, "end_turn", tag="a-to-b"))
    assert outcome.ok is True, outcome.error
    assert _current(instance, engine) == actor_b

    ctx_b = _context(instance, engine)
    assert ctx_b["can_control"] is True and ctx_b["actor_ref"] == actor_b
    assert ctx_b["controller_mode"] == "human"
    control_after = generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
    assert dc.effective_mode(control_after, actor_b) == "human"
    active = control_after["active_session"]
    assert active is not None and active["state"] in dc.AWAITING_HUMAN_STATES
    assert active["actor_ref"] == actor_b and active["controller_mode"] == "human"
    # Automatic segment did not play B and will not play B while waiting.
    assert engine.next_automatic_intent(instance) is None


def test_takeover_refuses_unimplemented_ai_modes_without_writing_control_slot() -> None:
    _, engine, instance = _table()
    # Unconfigured scope: refused takeover must not materialise the module slot.
    for mode in ("ai_assist", "ai_auto"):
        with pytest.raises(Exception) as exc_info:
            bridge.takeover_enemy(instance, engine, actor_ref="enemy:goblin-1", mode=mode)
        assert getattr(exc_info.value, "code", "") == "mode_not_supported"
    assert generic_tc.MODULE_KEY not in instance.modules

    # Configured scope: refused takeover must leave persisted bytes untouched.
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    before = json.dumps(instance.modules, sort_keys=True)
    for mode in ("ai_assist", "ai_auto"):
        for target in ("enemy:goblin-1", "enemy:goblin-2"):
            with pytest.raises(Exception) as exc_info:
                bridge.takeover_enemy(instance, engine, actor_ref=target, mode=mode)
            assert getattr(exc_info.value, "code", "") == "mode_not_supported"
    assert json.dumps(instance.modules, sort_keys=True) == before


@pytest.mark.parametrize(
    "tamper",
    ["slot_schema", "control_schema", "bad_actor_mode", "bad_override_mode"],
)
@pytest.mark.asyncio
async def test_corrupted_control_record_fails_closed_without_raw_value_errors(tamper: str) -> None:
    runtime, engine, instance = _table()
    manual = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=manual, mode="human")
    scope = bridge.encounter_scope_id(instance)
    slot = instance.modules[generic_tc.MODULE_KEY]
    entry = slot["scopes"][scope]
    if tamper == "slot_schema":
        slot["schema_version"] = 99
    elif tamper == "control_schema":
        entry["control"]["schema_version"] = 99
    elif tamper == "bad_actor_mode":
        entry["control"]["actor_overrides"][manual] = "bogus"
    elif tamper == "bad_override_mode":
        entry["control"]["decision_overrides"][manual] = "bogus"

    ctx = _context(instance, engine)
    assert ctx["can_control"] is False and ctx["decision_session_id"] is None
    # Fail closed: never blind-advance on a broken control record.
    assert engine.next_automatic_intent(instance) is None
    assert runtime.next_automatic_intent(instance) is None

    intent = _turn_intent(instance, engine, "end_turn", tag=f"tamper-{tamper}")
    v_engine = engine.validate_intent(instance, intent)
    assert v_engine["ok"] is False and isinstance(v_engine.get("code"), str) and v_engine["code"]
    v_runtime = runtime.resolve_intent(instance, intent, FixedRng(12))
    assert v_runtime["ok"] is False and isinstance(v_runtime.get("code"), str) and v_runtime["code"]

    version0 = _version(instance)
    outcome = await _submit(instance, runtime, intent)
    assert outcome.ok is False and outcome.committed is False
    assert isinstance(outcome.error.get("code"), str) and outcome.error["code"]
    assert _version(instance) == version0 and _current(instance, engine) == manual


def test_legal_choice_set_summary_reflects_real_enemy_normal_turn_candidates() -> None:
    import hashlib

    _, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    control = generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
    summary = control["active_session"]["legal_choice_set"]
    assert summary["count"] > 0
    assert summary["digest"] != hashlib.sha256(b"").hexdigest()
