"""C03: pausable D4 multiattack step sequence (V08, B03 L2-2/L-5, crash replay).

Covers the hybrid D4 representation: the managed ``multiattack`` intent runs one
attack step per batch and persists ``sequence_progress`` on the active turn
session; continuation steps are ordinary ``attack`` intents with
``sequence_id`` / ``step_id`` / ``action_id`` that may re-target after the
first target drops.  Every step is validated, settled and committed through the
same atomic transaction and can be reloaded / replayed without a second attack.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine import turn_continuation as cont
from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import outcome_receipt, turn_control as bridge
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_monster_spellcasting import _instance
from test_dnd2024_turn_control_http import (
    _B04Api,
    _app_for,
    _fences,
    _state_version,
    _takeover,
    _turn_ctx,
    _url,
)
from tests.test_decision_turn_control import FixedRng, _order_turns

_BRUTE = "enemy:brute-1"
_GM = "player:gm"
_ALLY = "player:ally"
_ACTION = "multiattack-0"


def _brute_enemy(
    *, count: int = 2, attack_id: str = "spear", attack_name: str = "Spear",
    bonus: int = 30, damage: str = "1d6+50", range_ft: int = 5,
    extra_actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    actions: list[dict[str, Any]] = [{
        "id": _ACTION, "name": "Multiattack", "kind": "multiattack",
        "repeat": {"attack_id": attack_id, "count": count},
    }]
    if extra_actions:
        actions.extend(deepcopy(extra_actions))
    return {
        "id": "brute-1", "name": "Brute", "hp": 80, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 18, "dex": 12, "con": 14, "int": 8, "wis": 10, "cha": 8},
        "saving_throws": {},
        "attacks": [{
            "id": attack_id, "name": attack_name, "attack_bonus": bonus,
            "damage": damage, "damage_type": "piercing", "range": range_ft,
        }],
        "actions": actions,
    }


def _set_hp(instance: GameInstance, uid: str, hp: int) -> None:
    resources = instance.players[uid]["character_sheet"]["ruleset_character"]["resources"]
    resources["hp"] = hp


def _hp(instance: GameInstance, uid: str) -> int:
    return int(
        instance.players[uid]["character_sheet"]["ruleset_character"]["resources"]["hp"]
    )


def _c03_fixture(tmp_path: Path, *, gm_hp: int = 4, enemy: dict[str, Any] | None = None):
    engine, instance = _instance(ally=True)
    instance.game_key = ("web", f"c03-{uuid4().hex[:10]}", "web_bot")
    _set_hp(instance, "gm", gm_hp)
    start = {
        "intent_id": "start-c03", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy or _brute_enemy()],
    }
    resolved = engine.resolve_intent(instance, start, FixedRng(3))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    _order_turns(engine, instance, [_BRUTE, _GM, _ALLY])
    registry = GameRegistry(tmp_path / f"saves-{uuid4().hex[:6]}")
    registry.register(instance)
    runtime = Dnd2024Runtime()
    api = _B04Api(registry, runtime, seat_runtime=object())
    return runtime, engine, instance, registry, api


def _choice_payload(choice: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value for key, value in choice.items()
        if key not in {"choice_id", "intent_digest", "group"}
    }


def _ledger_events(instance: GameInstance, batch_id: str) -> list[dict[str, Any]]:
    row = next(
        row for row in ruleset_runtime.event_ledger(instance)
        if str(row.get("batch_id") or "") == str(batch_id)
    )
    return [event for event in row.get("events") or [] if isinstance(event, dict)]


# ---------------------------------------------------------------------------
# Catalog: step-mode initiator only, continuation replaces plain attacks
# ---------------------------------------------------------------------------


def test_c03_catalog_exposes_step_mode_multiattack_not_whole_sequence(tmp_path: Path) -> None:
    runtime, engine, instance, _, _ = _c03_fixture(tmp_path)
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_BRUTE, mode="human")

    choices = bridge.legal_turn_choices(instance, engine)
    types = {str(choice.get("type") or "") for choice in choices}
    assert {"multiattack", "attack", "end_turn", "move"} <= types
    multi = [c for c in choices if c.get("type") == "multiattack"]
    assert multi, "managed human brute should see its Multiattack initiator"
    assert {c.get("target_id") for c in multi} == {_GM, _ALLY}
    for choice in multi:
        assert choice.get("actor_id") == _BRUTE
        assert choice.get("action_id") == _ACTION
        assert choice.get("target_id") in {_GM, _ALLY}
        assert choice.get("sequence_mode") == "step"
        assert choice.get("choice_id") and choice.get("intent_digest")
        # D4 hybrid: the initiator is one step, never a fixed whole combo.
        assert "sequence" not in choice and "step_id" not in choice
    assert len(multi) == 2

    # Every candidate remains valid under the live session fences.
    view = runtime.turn_control_context(instance, "gm", True)
    version = _state_version(instance)
    fences = _fences(view)
    for choice in choices:
        probe = {
            "intent_id": f"probe-{choice.get('choice_id')}",
            "expected_version": version,
            "submitted_by": "gm",
            **_choice_payload(choice),
            **fences,
        }
        verdict = engine.validate_intent(instance, probe)
        assert verdict.get("ok") is True, (choice, verdict)
    assert view.get("sequence_progress") is None


def test_c03_engine_step_mode_is_opt_in_and_keeps_legacy_whole_batch(tmp_path: Path) -> None:
    """Without ``sequence_mode`` the legacy single-batch Multiattack is untouched."""

    _, engine, instance, _, _ = _c03_fixture(tmp_path, gm_hp=200)
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    version = _state_version(instance)
    legacy = {
        "intent_id": "legacy-ma", "type": "multiattack",
        "expected_version": version, "submitted_by": "gm", "actor_id": _BRUTE,
        "target_id": _GM, "action_id": _ACTION,
    }
    resolved = engine.resolve_intent(instance, legacy, FixedRng(12))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    types = [str(event.get("type") or "") for event in events]
    assert types.count("check.resolved") == 2
    assert "dnd2024.multiattack.sequence.started" not in types


# ---------------------------------------------------------------------------
# V08 HTTP vertical: first step kills, re-target, sequence completes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c03_http_first_step_kill_retarget_and_complete(tmp_path: Path) -> None:
    _, engine, instance, registry, api = _c03_fixture(tmp_path, gm_hp=4)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        assert tc["can_control"] is True
        assert "multiattack" in tc["legal_choice_types"]
        assert tc.get("sequence_progress") is None

        choices = bridge.legal_turn_choices(instance, engine)
        multi = next(
            c for c in choices
            if c.get("type") == "multiattack" and c.get("target_id") == _GM
        )
        version = _state_version(instance)
        ally_hp_before = _hp(instance, "ally")

        # Step 1: managed multiattack opens the sequence and resolves one step.
        r1 = await client.post(
            _url(instance, "/intents"),
            json={
                **_choice_payload(multi),
                "intent_id": "c03-ma-step-1", "expected_version": version,
                **_fences(tc), "idempotency_key": "c03-key-1",
            },
            headers={"X-Test-User": "gm"},
        )
        first = await r1.json()
        assert r1.status == 200 and first.get("ok") is True, first
        tc1 = _turn_ctx(first)
        receipt1 = tc1["latest_receipt"]
        assert receipt1 is not None
        assert receipt1["intent_type"] == "multiattack"
        assert receipt1["receipt_ref"] and receipt1["ledger_confirmed"] is True

        progress = tc1.get("sequence_progress")
        assert progress is not None, tc1
        assert progress["actor_id"] == _BRUTE
        assert progress["action_id"] == _ACTION
        assert progress["sequence_id"].startswith("seq_")
        assert progress["total_steps"] == 2
        assert len(progress["completed_step_ids"]) == 1
        assert progress["current_step"]["attack_id"] == "spear"
        assert progress["current_step"]["step_index"] == 1
        assert len(progress["remaining_steps"]) == 1
        assert progress["receipt_refs"] == [receipt1["receipt_ref"]]
        assert progress["last_receipt_ref"] == receipt1["receipt_ref"]
        assert progress["controller_epoch"] == tc1["controller_epoch"]

        # First attack killed the GM target; the action was spent once and one
        # attack remains in the opened budget.
        assert _hp(instance, "gm") <= 0
        economy = ruleset_runtime.state(instance)["combat"]["economy"]
        assert int(economy.get("action", 0) or 0) == 0
        assert int(economy.get("attacks_remaining", 0) or 0) == 1
        version1 = _state_version(instance)
        assert version1 > version
        events1 = _ledger_events(instance, receipt1["receipt_ref"])
        truncated = [
            ev for ev in events1 if ev.get("type") == "dnd2024.multiattack.truncated"
        ]
        assert truncated and truncated[0]["reason"] == "target_defeated"
        assert truncated[0]["attacks_left"] == 1

        # Projection: completed segment carries explicit step identity (L2-2),
        # and no legacy multiattack / plain attack bypass is offered while the
        # sequence is active.
        view = outcome_receipt.turn_context_projection(
            instance, engine, completed_receipt_refs=[receipt1["receipt_ref"]],
        )
        seg = view["completed_segments"][-1]
        assert seg["step_id"] == progress["completed_step_ids"][0]
        assert seg["attack_id"] == "spear"
        assert seg["sequence_id"] == progress["sequence_id"]

        choices1 = bridge.legal_turn_choices(instance, engine)
        types1 = {str(c.get("type") or "") for c in choices1}
        assert "multiattack" not in types1
        assert "end_turn" in types1 and "move" in types1
        attack_choices = [c for c in choices1 if c.get("type") == "attack"]
        assert attack_choices
        for choice in attack_choices:
            assert choice.get("sequence_id") == progress["sequence_id"]
            assert choice.get("step_id") == progress["current_step"]["step_id"]
            assert choice.get("action_id") == _ACTION
            assert choice.get("attack_id") == "spear"
            assert choice.get("target_id") != _GM  # dead target is not offered
        assert any(c.get("target_id") == _ALLY for c in attack_choices)

        # Illegal continuation: wrong step_id and stale re-submitted initiator
        # are refused without any state change or extra budget spend.
        bad_step = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "attack", "actor_id": _BRUTE, "attack_id": "spear",
                "target_id": _ALLY, "action_id": _ACTION,
                "sequence_id": progress["sequence_id"],
                "step_id": progress["sequence_id"] + ":99",
                "intent_id": "c03-ma-bad-step", "expected_version": version1,
                **_fences(tc1),
            },
            headers={"X-Test-User": "gm"},
        )
        bad = await bad_step.json()
        assert bad_step.status == 422 and bad.get("ok") is False, bad
        assert bad.get("code") == "choice_not_in_set", bad
        assert _state_version(instance) == version1
        assert int(
            ruleset_runtime.state(instance)["combat"]["economy"].get(
                "attacks_remaining", 0,
            ) or 0
        ) == 1

        stale_multi = await client.post(
            _url(instance, "/intents"),
            json={
                **_choice_payload(multi),
                "intent_id": "c03-ma-again", "expected_version": version1,
                **_fences(tc1),
            },
            headers={"X-Test-User": "gm"},
        )
        stale_body = await stale_multi.json()
        assert stale_multi.status == 422 and stale_body.get("ok") is False, stale_body
        assert stale_body.get("code") == "choice_not_in_set", stale_body
        assert _state_version(instance) == version1

        # Step 2: re-target the ally through an ordinary attack continuation.
        cont_choice = next(
            c for c in attack_choices if c.get("target_id") == _ALLY
        )
        r2 = await client.post(
            _url(instance, "/intents"),
            json={
                **_choice_payload(cont_choice),
                "intent_id": "c03-ma-step-2", "expected_version": version1,
                **_fences(tc1), "idempotency_key": "c03-key-2",
            },
            headers={"X-Test-User": "gm"},
        )
        second = await r2.json()
        assert r2.status == 200 and second.get("ok") is True, second
        tc2 = _turn_ctx(second)
        receipt2 = tc2["latest_receipt"]
        assert receipt2 is not None
        assert receipt2["intent_type"] == "attack"
        assert receipt2["receipt_ref"] and receipt2["ledger_confirmed"] is True
        assert tc2.get("sequence_progress") is None
        assert _hp(instance, "ally") < ally_hp_before
        economy2 = ruleset_runtime.state(instance)["combat"]["economy"]
        assert int(economy2.get("attacks_remaining", 0) or 0) == 0
        assert _state_version(instance) > version1

        # After the sequence completes the ordinary turn catalog returns and
        # carries no leftover continuation attack candidates.
        choices2 = bridge.legal_turn_choices(instance, engine)
        assert all(
            not (c.get("type") == "attack" and c.get("sequence_id"))
            for c in choices2
        )
        assert "end_turn" in {str(c.get("type") or "") for c in choices2}


@pytest.mark.asyncio
async def test_c03_crash_reload_preserves_progress_and_replay_does_not_reattack(
    tmp_path: Path,
) -> None:
    runtime, engine, instance, registry, api = _c03_fixture(tmp_path, gm_hp=4)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        choices = bridge.legal_turn_choices(instance, engine)
        multi = next(
            c for c in choices
            if c.get("type") == "multiattack" and c.get("target_id") == _GM
        )
        version = _state_version(instance)
        first_request = {
            **_choice_payload(multi),
            "intent_id": "c03-reload-1", "expected_version": version,
            **_fences(tc), "idempotency_key": "c03-reload-key-1",
        }
        r1 = await client.post(
            _url(instance, "/intents"), json=first_request,
            headers={"X-Test-User": "gm"},
        )
        first = await r1.json()
        assert r1.status == 200 and first.get("ok") is True, first
        tc1 = _turn_ctx(first)
        progress = tc1["sequence_progress"]
        receipt1 = tc1["latest_receipt"]
        version1 = _state_version(instance)
        ally_hp_before = _hp(instance, "ally")

    # Simulated crash/reload: persisted instance round-trips through from_dict.
    snapshot = deepcopy(instance.to_dict())
    reloaded = GameInstance.from_dict(snapshot)
    scope = bridge.encounter_scope_id(reloaded)
    stored = generic_control(reloaded, scope)["active_session"]["sequence_progress"]
    assert stored["sequence_id"] == progress["sequence_id"]
    assert stored["remaining_steps"] == progress["remaining_steps"]

    runtime2 = Dnd2024Runtime()
    registry2 = GameRegistry(tmp_path / f"reload-{uuid4().hex[:6]}")
    registry2.register(reloaded)
    api2 = _B04Api(registry2, runtime2, seat_runtime=object())
    ctx2 = runtime2.turn_control_context(reloaded, "gm", True)
    assert ctx2["can_control"] is True
    assert ctx2["sequence_progress"] == progress
    assert ctx2["decision_session_id"] == tc1["decision_session_id"]
    assert ctx2["controller_epoch"] == tc1["controller_epoch"]

    async with TestClient(TestServer(_app_for(registry2, api2))) as client2:
        # Replaying the settled request with the same idempotency key never
        # rolls dice or applies events again.
        replay_response = await client2.post(
            _url(reloaded, "/intents"), json=deepcopy(first_request),
            headers={"X-Test-User": "gm"},
        )
        replay = await replay_response.json()
        assert replay_response.status == 200, replay
        replay_result = replay.get("result") or {}
        assert replay_result.get("replayed") is True, replay
        assert replay_result.get("applied") is False, replay
        assert replay_result.get("receipt_ref") == receipt1["receipt_ref"], replay
        rebuilt = replay_result.get("outcome_receipt") or {}
        assert rebuilt.get("receipt_ref") == receipt1["receipt_ref"], replay
        assert rebuilt.get("ledger_confirmed") is True, replay
        assert _state_version(reloaded) == version1
        assert _hp(reloaded, "ally") == ally_hp_before
        ledger_len = len(ruleset_runtime.event_ledger(reloaded))

        cont_choices = [
            c for c in bridge.legal_turn_choices(reloaded, engine)
            if c.get("type") == "attack" and c.get("sequence_id") == progress["sequence_id"]
        ]
        cont_choice = next(c for c in cont_choices if c.get("target_id") == _ALLY)
        r2 = await client2.post(
            _url(reloaded, "/intents"),
            json={
                **_choice_payload(cont_choice),
                "intent_id": "c03-reload-2", "expected_version": version1,
                **_fences(ctx2), "idempotency_key": "c03-reload-key-2",
            },
            headers={"X-Test-User": "gm"},
        )
        second = await r2.json()
        assert r2.status == 200 and second.get("ok") is True, second
        tc2 = _turn_ctx(second)
        assert tc2.get("sequence_progress") is None
        assert tc2["latest_receipt"]["intent_type"] == "attack"
        assert _hp(reloaded, "ally") < ally_hp_before
        assert len(ruleset_runtime.event_ledger(reloaded)) == ledger_len + 1



@pytest.mark.asyncio
async def test_c03_open_sequence_requires_explicit_continuation_fields(tmp_path: Path) -> None:
    """Fail-closed: while progress is open only explicit continuation steps pass."""

    _, engine, instance, registry, api = _c03_fixture(tmp_path, gm_hp=4)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        tc = _turn_ctx(await _takeover(client, instance))
        choices = bridge.legal_turn_choices(instance, engine)
        multi = next(
            c for c in choices
            if c.get("type") == "multiattack" and c.get("target_id") == _GM
        )
        r1 = await client.post(
            _url(instance, "/intents"),
            json={
                **_choice_payload(multi), "intent_id": "c03-strict-1",
                "expected_version": _state_version(instance), **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        first = await r1.json()
        assert r1.status == 200 and first.get("ok") is True, first
        tc1 = _turn_ctx(first)
        progress = tc1["sequence_progress"]
        assert progress is not None
        version = _state_version(instance)
        seq_id = progress["sequence_id"]
        step_id = progress["current_step"]["step_id"]
        fences = _fences(tc1)
        probe_seq = 0

        def _probe(payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal probe_seq
            probe_seq += 1
            return engine.validate_intent(instance, {
                "intent_id": f"c03-probe-{probe_seq}",
                "expected_version": version, "submitted_by": "gm",
                **fences, **payload,
            })

        plain = _probe({
            "type": "attack", "actor_id": _BRUTE, "attack_id": "spear",
            "target_id": _ALLY,
        })
        assert plain.get("ok") is False and plain.get("code") == "sequence_required", plain
        fresh = _probe({
            "type": "multiattack", "actor_id": _BRUTE, "action_id": _ACTION,
            "target_id": _ALLY, "sequence_mode": "step",
        })
        assert fresh.get("ok") is False and fresh.get("code") == "sequence_already_active", fresh
        wrong_weapon = _probe({
            "type": "attack", "actor_id": _BRUTE, "attack_id": "shortbow",
            "target_id": _ALLY, "action_id": _ACTION,
            "sequence_id": seq_id, "step_id": step_id,
        })
        assert (
            wrong_weapon.get("ok") is False
            and wrong_weapon.get("code") == "sequence_attack_mismatch"
        ), wrong_weapon
        wrong_step = _probe({
            "type": "attack", "actor_id": _BRUTE, "attack_id": "spear",
            "target_id": _ALLY, "action_id": _ACTION,
            "sequence_id": seq_id, "step_id": seq_id + ":9",
        })
        assert (
            wrong_step.get("ok") is False
            and wrong_step.get("code") == "sequence_step_mismatch"
        ), wrong_step
        wrong_action = _probe({
            "type": "attack", "actor_id": _BRUTE, "attack_id": "spear",
            "target_id": _ALLY, "action_id": "other-action",
            "sequence_id": seq_id, "step_id": step_id,
        })
        assert (
            wrong_action.get("ok") is False
            and wrong_action.get("code") == "sequence_action_mismatch"
        ), wrong_action
        wrong_seq = _probe({
            "type": "attack", "actor_id": _BRUTE, "attack_id": "spear",
            "target_id": _ALLY, "action_id": _ACTION,
            "sequence_id": "seq_other", "step_id": step_id,
        })
        assert (
            wrong_seq.get("ok") is False
            and wrong_seq.get("code") == "sequence_mismatch"
        ), wrong_seq
        # Failures never changed state or spent more budget.
        assert _state_version(instance) == version
        economy = ruleset_runtime.state(instance)["combat"]["economy"]
        assert int(economy.get("attacks_remaining", 0) or 0) == 1


def generic_control(instance: GameInstance, scope: str) -> dict[str, Any]:
    from src.engine import turn_control as generic_tc

    control = generic_tc.read_control(instance, scope)
    assert isinstance(control, dict)
    return control


# ---------------------------------------------------------------------------
# L2-2 / L-5: explicit step identity vs coarse mechanism signature
# ---------------------------------------------------------------------------


def test_c03_l2_2_step_identity_prevents_signature_false_completion() -> None:
    completed = [{
        "receipt_ref": "b1", "intent_type": "attack",
        "target_ids": ["t1"], "attack_id": "spear",
        "step_id": "seq_x:0", "sequence_id": "seq_x",
    }]
    follow_up = {
        "type": "attack", "target_id": "t1", "attack_id": "spear",
        "step_id": "seq_x:1", "sequence_id": "seq_x",
    }
    other_attack = {
        "type": "attack", "target_id": "t1", "attack_id": "shortbow",
        "step_id": "seq_x:1", "sequence_id": "seq_x",
    }
    legacy_same_target = {"type": "attack", "target_id": "t1"}

    assert cont._step_is_completed(follow_up, completed) is False
    assert cont._step_is_completed(other_attack, completed) is False
    # Legacy steps without explicit identity still match by mechanism signature.
    assert cont._step_is_completed(legacy_same_target, completed) is True

    # Replan filtering keeps the follow-up attack step even on the same target.
    illegal = {"type": "dodge"}
    replanned = cont.evaluate_plan_continuation(
        actor_ref="a1", current_actor_ref="a1",
        stable_normal_point=True, open_window=False,
        remaining_steps=[illegal],
        completed_segments=completed,
        receipt={"receipt_ref": "b1"},
        step_issue=lambda step: None if step.get("type") == "attack" else "choice_not_legal",
        legal_choices=[
            {"type": "attack", "actor_id": "a1", "attack_id": "spear",
             "target_id": "t1", "step_id": "seq_x:1", "sequence_id": "seq_x"},
        ],
        combat_revision=9,
        replan_callback=lambda _payload: [
            deepcopy(completed[0]),
            deepcopy(follow_up),
            deepcopy(other_attack),
        ],
        plan_turn_id="turn-1", current_turn_id="turn-1",
        plan_epoch=2, current_epoch=2,
        controller_mode="human", can_control=True,
    )
    assert replanned["plan_status"] == "replan_remaining"
    assert replanned["remaining_steps"] == [follow_up, other_attack]


def test_c03_sequence_step_requires_active_progress_in_engine(tmp_path: Path) -> None:
    """A sequence continuation outside a live progress envelope fails closed."""

    _, engine, instance, _, _ = _c03_fixture(tmp_path)
    verdict = engine.validate_intent(instance, {
        "intent_id": "c03-orphan-step", "type": "attack",
        "expected_version": _state_version(instance),
        "submitted_by": "gm", "actor_id": _BRUTE, "target_id": _GM,
        "attack_id": "spear", "action_id": _ACTION,
        "sequence_id": "seq_missing", "step_id": "seq_missing:0",
    })
    assert verdict.get("ok") is False
    assert verdict.get("code") == "no_active_sequence", verdict
