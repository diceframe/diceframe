"""TX-01 + TX-02 fault-injection & contract tests for unified staged ruleset transactions.

Covers:
1. Remote worker blocked in resolve_intent / apply_event_batch / sequential /
   next_automatic_intent -> asyncio task cancelled -> worker released -> live
   GameInstance is 100% unchanged and live locks were never held during RPC.
2. Concurrent writer modifies live state / version / run_id / cross-owner scene /
   registry replacement / historical_rewrite / judgment phase / seat removal
   while remote planning is in flight -> late plan fails publish safely without
   clobbering the concurrent writer.
3. save_instance fails (OSError, CancelledError, ValueError) across regular,
   sequential, hosted, and automatic resume paths -> full domain state rollback
   (including cross-owner narrative_notes scene AND seat_activity) and zero
   memory projection or broadcast side effects.
4. Consistent result semantics across regular, sequential, hosted, automatic,
   and RemoteRulesetRuntimeAdapter paths: rejected / ok:false / invalid batch /
   no-op never consume resources, mark seat acted, or persist mutated state.
5. Non-deepcopyable runtime handles never enter staged snapshots; remote read
   paths (available_actions) never hold live locks or pass live instances.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
import random
from threading import Event, Lock as ThreadLock
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import narrative_notes, private_channels, room_access, ruleset_runtime, seat_activity
from src.engine.staged_transaction import StagedGameTransaction
from src.rules.rule_system import RuleSystem
from src.rulesets.contracts import RulesetCapabilities
from src.rulesets.apply_result import classify_apply_result
from src.rulesets.registry import RulesetRuntimeRegistry
from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter
from src.rulesets.runtime_probe import RuntimeProbeError
from src.rulesets.sequential_actions import execute_sequential_plan
from src.webui.services import hosted_combat, ruleset_gameplay
from src.webui.services._common import _parse_game_key


async def _wait_event(event: Event, timeout: float = 5.0) -> None:
    assert await asyncio.wait_for(asyncio.to_thread(event.wait, timeout), timeout + 1.0)


def _domain_snapshot(instance: GameInstance) -> tuple[dict, dict, dict, list]:
    return (
        deepcopy(instance.to_dict()),
        deepcopy(instance.modules),
        deepcopy(instance.players),
        deepcopy(instance.log),
    )


def _make_remote_instance(runtime_id: str = "external:tx") -> GameInstance:
    instance = GameInstance(
        game_key=("web", "tx-test", "bot"),
        run_id="run-initial",
        gm_uid="gm",
        state=GameState.ACTIVE_ACTION,
    )
    instance.put_player("alice", {
        "user_id": "alice",
        "character_name": "Alice",
        "character_sheet": {"hp": 20, "mp": 10},
    })
    ruleset_runtime.bind(instance, {
        "id": runtime_id,
        "version": 1,
        "rule_id": "tx-rule",
        "content_version": "1",
        "state_schema_version": 1,
    })
    ruleset_runtime.replace_state(instance, {"version": 0, "resources": {"mana": 5}})
    narrative_notes.replace_scene(instance, "original tavern")
    return instance


def _make_deps(
    instance: GameInstance,
    runtime: Any,
    *,
    current_ref: dict[str, Any] | None = None,
    save_instance: Any = None,
    apply_memory_delta: Any = None,
    resolve_broadcast: Any = None,
    seat_runtime: Any = None,
) -> ruleset_gameplay.RulesetGameplayDependencies:
    holder = current_ref if current_ref is not None else {"instance": instance}
    rule = RuleSystem({
        "rule_id": "tx-rule",
        "runtime": {"id": runtime.runtime_id, "minimum_version": 1},
    })
    saves: list[dict] = []

    async def _default_save(target: Any) -> None:
        saves.append(deepcopy(target.to_dict()))

    return ruleset_gameplay.RulesetGameplayDependencies(
        get_instance=lambda key: holder["instance"] if key == instance.game_key else None,
        parse_game_key=_parse_game_key,
        load_rule_for_game=lambda _inst: rule,
        ruleset_registry=RulesetRuntimeRegistry([runtime]),
        resolve_adventure_binding=lambda *args, **kwargs: {},
        save_instance=save_instance or _default_save,
        apply_memory_delta=apply_memory_delta,
        resolve_broadcast=resolve_broadcast,
        seat_runtime=seat_runtime,
        rng_factory=lambda: random.Random(42),
    )


def _blocking_remote_transport(
    block_op: str,
    started: Event,
    release: Event,
    finished: Event,
    seen_ops: list[str],
):
    def transport(request: dict[str, Any]) -> dict[str, Any]:
        op = request["operation"]
        seen_ops.append(op)
        payload = request["payload"]
        if op == block_op:
            started.set()
            try:
                assert release.wait(5.0), f"test failed to release {block_op}"
            finally:
                finished.set()
        if op == "prepare_intent_submission":
            result: Any = payload["intent"]
        elif op == "validate_sequential_plan":
            result = {"ok": True}
        elif op == "resolve_sequential_step":
            state = payload["instance"]["modules"]["ruleset_runtime"]["state"]
            ver = int(state.get("version", 0) or 0)
            step = payload["step"]
            result = {
                "ok": True,
                "success": True,
                "event_batch": {
                    "batch_id": f"seq-batch-{ver + 1}",
                    "intent_id": f"{payload.get('plan_id', 'p')}:{step['step_id']}",
                    "expected_version": ver,
                    "result_version": ver + 1,
                    "events": [{"type": "tx.step", "step_id": step["step_id"]}],
                },
            }
        elif op == "resolve_intent":
            state = payload["instance"]["modules"]["ruleset_runtime"]["state"]
            ver = int(state.get("version", 0) or 0)
            intent = payload["intent"]
            result = {
                "ok": True,
                "event_batch": {
                    "batch_id": f"batch-{ver + 1}",
                    "intent_id": intent.get("intent_id", "i-1"),
                    "expected_version": ver,
                    "result_version": ver + 1,
                    "events": [{"type": "tx.applied", "version": ver + 1}],
                },
            }
        elif op == "apply_event_batch":
            slot = payload["instance"]["modules"]["ruleset_runtime"]
            state = dict(slot["state"])
            ledger = list(slot["event_ledger"])
            batch = payload["batch"]
            next_state = {**state, "version": batch["result_version"], "resources": {"mana": 2}}
            result = {
                "ok": True,
                "applied": True,
                "state": next_state,
                "event_ledger": [*ledger, batch],
                "character_sheets": {"alice": {"hp": 15, "mp": 6}},
            }
        elif op == "next_automatic_intent":
            state = payload["instance"]["modules"]["ruleset_runtime"]["state"]
            if state.get("auto_pending") and int(state.get("version", 0)) == 0:
                result = {
                    "intent_id": "auto-1",
                    "type": "tx.auto",
                    "actor_id": "player:alice",
                }
            else:
                result = None
        elif op in {"available_intents", "memory_deltas_from_event_batch"}:
            result = []
        elif op == "gameplay_view":
            result = {}
        else:
            raise AssertionError(f"unexpected op: {op}")
        return {"request_id": request["request_id"], "ok": True, "result": result}

    return transport


# --- 1. Blocked remote worker + CancelledError isolation --------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("block_op,is_sequential", [
    ("resolve_intent", False),
    ("apply_event_batch", False),
    ("validate_sequential_plan", True),
    ("resolve_sequential_step", True),
    ("apply_event_batch", True),
    ("next_automatic_intent", False),
])
async def test_cancelled_remote_worker_never_mutates_live_instance(block_op, is_sequential):
    instance = _make_remote_instance()
    started, release, finished = Event(), Event(), Event()
    seen_ops: list[str] = []
    passed_instances: list[Any] = []

    runtime = RemoteRulesetRuntimeAdapter(
        "external:tx", 1,
        RulesetCapabilities(
            authoritative_intents=True,
            versioned_state=True,
            sequential_checks=True,
            composite_action=True,
            automatic_intents=(block_op == "next_automatic_intent"),
        ),
        _blocking_remote_transport(block_op, started, release, finished, seen_ops),
    )
    original_dto = runtime._instance_dto

    def spy_instance_dto(target: Any) -> dict[str, Any]:
        passed_instances.append(target)
        return original_dto(target)

    runtime._instance_dto = spy_instance_dto  # type: ignore[method-assign]

    saves: list[Any] = []
    memory = AsyncMock()
    deps = _make_deps(
        instance, runtime,
        save_instance=AsyncMock(side_effect=lambda inst: saves.append(inst)),
        apply_memory_delta=memory,
    )
    before = _domain_snapshot(instance)

    if is_sequential:
        body: dict[str, Any] = {
            "type": "sequential_action",
            "intent_id": "seq-cancel-1",
            "mode": "sequential_checks",
            "steps": [
                {"step_id": "s1", "actor_id": "player:alice", "skill_id": "athletics", "order": 0},
                {"step_id": "s2", "actor_id": "player:alice", "skill_id": "stealth", "order": 1, "depends_on": ["s1"]},
            ],
        }
    else:
        body = {"type": "tx.action", "intent_id": "cancel-1"}

    task = asyncio.create_task(
        ruleset_gameplay.submit_intent(deps, "|".join(instance.game_key), "alice", False, body),
    )
    try:
        await _wait_event(started)
        # Live locks MUST be completely free during blocking remote RPC.
        assert not instance._lock.locked()
        assert not instance._authority_lock.locked()
        assert not instance._process_lock.locked()

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()
        await _wait_event(finished)

    await asyncio.sleep(0)
    # Worker thread must NEVER have received the live GameInstance.
    assert passed_instances and all(obj is not instance for obj in passed_instances)
    assert _domain_snapshot(instance) == before
    assert not seat_activity.has_acted(instance, "alice")
    assert saves == []
    memory.assert_not_awaited()


# --- 2. Concurrent writer wins while remote plan is running -----------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", [
    "version",
    "run_id",
    "player_sheet",
    "replacement",
    "historical_rewrite",
    "judgment_phase",
    "cross_owner_scene",
    "remove_seat",
])
async def test_concurrent_writer_is_never_clobbered_by_stale_remote_plan(mutation):
    instance = _make_remote_instance()
    started, release, finished = Event(), Event(), Event()
    seen_ops: list[str] = []
    runtime = RemoteRulesetRuntimeAdapter(
        "external:tx", 1,
        RulesetCapabilities(authoritative_intents=True, versioned_state=True),
        _blocking_remote_transport("resolve_intent", started, release, finished, seen_ops),
    )
    holder: dict[str, Any] = {"instance": instance}
    saves: list[Any] = []
    memory = AsyncMock()
    deps = _make_deps(
        instance, runtime,
        current_ref=holder,
        save_instance=AsyncMock(side_effect=lambda inst: saves.append(inst)),
        apply_memory_delta=memory,
    )

    task = asyncio.create_task(
        ruleset_gameplay.submit_intent(
            deps, "|".join(instance.game_key), "alice", False,
            {"type": "tx.action", "intent_id": "stale-1"},
        ),
    )
    rewrite_entered = asyncio.Event()
    rewrite_release = asyncio.Event()
    rewrite_task: asyncio.Task[Any] | None = None

    try:
        await _wait_event(started)
        assert not instance._lock.locked()
        assert not instance._authority_lock.locked()

        if mutation == "version":
            async with instance._lock:
                ruleset_runtime.state(instance)["version"] = 7
        elif mutation == "run_id":
            async with instance._lock:
                instance.rotate_run_identity()
        elif mutation == "player_sheet":
            async with instance._lock:
                instance.set_character_sheet("alice", {"hp": 99, "mp": 99})
        elif mutation == "replacement":
            replacement = _make_remote_instance()
            replacement.run_id = "run-replacement"
            holder["instance"] = replacement
        elif mutation == "historical_rewrite":
            async def _hold_rewrite():
                async with instance.historical_rewrite() as acquired:
                    assert acquired is True
                    rewrite_entered.set()
                    await rewrite_release.wait()

            rewrite_task = asyncio.create_task(_hold_rewrite())
            await asyncio.wait_for(rewrite_entered.wait(), 5.0)
        elif mutation == "judgment_phase":
            async with instance._lock:
                instance.state = GameState.ACTIVE_JUDGMENT
        elif mutation == "cross_owner_scene":
            async with instance._lock:
                narrative_notes.replace_scene(instance, "concurrently edited hall")
        elif mutation == "remove_seat":
            async with instance._lock:
                instance.players.pop("alice")

        expected_live = _domain_snapshot(instance)
        expected_holder = _domain_snapshot(holder["instance"])

        release.set()
        result = await asyncio.wait_for(task, 5.0)
    finally:
        release.set()
        rewrite_release.set()
        if rewrite_task is not None:
            await asyncio.gather(rewrite_task, return_exceptions=True)

    assert result["ok"] is False
    assert _domain_snapshot(instance) == expected_live
    assert _domain_snapshot(holder["instance"]) == expected_holder
    assert not seat_activity.has_acted(instance, "alice")
    assert saves == []
    memory.assert_not_awaited()


@pytest.mark.asyncio
async def test_concurrent_writer_invalidates_stale_remote_automatic_resume():
    instance = _make_remote_instance()
    ruleset_runtime.replace_state(instance, {"version": 0, "combat": {"status": "active"}, "auto_pending": True})
    started, release, finished = Event(), Event(), Event()
    seen_ops: list[str] = []
    runtime = RemoteRulesetRuntimeAdapter(
        "external:tx", 1,
        RulesetCapabilities(
            authoritative_intents=True, versioned_state=True, automatic_intents=True,
        ),
        _blocking_remote_transport("apply_event_batch", started, release, finished, seen_ops),
    )
    saves: list[Any] = []
    deps = _make_deps(
        instance, runtime,
        save_instance=AsyncMock(side_effect=lambda inst: saves.append(inst)),
    )

    task = asyncio.create_task(
        ruleset_gameplay.resume_authoritative_combat(deps, "|".join(instance.game_key), "alice"),
    )
    try:
        await _wait_event(started)
        assert not instance._lock.locked()
        assert not instance._authority_lock.locked()
        async with instance._lock:
            narrative_notes.replace_scene(instance, "concurrent scene change")
        expected = _domain_snapshot(instance)
    finally:
        release.set()

    result = await asyncio.wait_for(task, 5.0)
    assert result["ok"] is False
    assert result["resumed"] is False
    assert result["error_code"] == "AUTOMATIC_PLAN_STALE"
    assert _domain_snapshot(instance) == expected
    assert saves == []


# --- 3. save_instance failure (OSError / CancelledError / ValueError) -------


class _CrossOwnerInProcessRuntime:
    runtime_id = "test:cross-owner"
    runtime_version = 1
    capabilities = RulesetCapabilities(
        authoritative_intents=True,
        versioned_state=True,
        sequential_checks=True,
        automatic_intents=True,
    )

    def __init__(self, *, apply_mode: str = "applied", step2_mode: str = "applied") -> None:
        self.apply_mode = apply_mode
        self.step2_mode = step2_mode
        self.step_calls = 0

    def prepare_intent_submission(self, intent, requester_id, requester_is_gm, instance=None):
        del requester_is_gm, instance
        prepared = deepcopy(intent)
        prepared["submitted_by"] = requester_id
        return prepared

    def validate_sequential_plan(self, instance, plan, requester_id, requester_is_gm):
        del instance, plan, requester_id, requester_is_gm
        return {"ok": True}

    def resolve_sequential_step(self, instance, step, rng, plan_id=""):
        del rng, plan_id
        ver = int(ruleset_runtime.state(instance).get("version", 0) or 0)
        return {
            "ok": True,
            "success": True,
            "event_batch": {
                "batch_id": f"seq-{step['step_id']}-{ver + 1}",
                "intent_id": f"seq:{step['step_id']}",
                "expected_version": ver,
                "result_version": ver + 1,
                "events": [{"type": "test.step", "step_id": step["step_id"]}],
            },
        }

    def resolve_intent(self, instance, intent, rng):
        del rng
        ver = int(ruleset_runtime.state(instance).get("version", 0) or 0)
        if intent.get("return_bad_batch"):
            return {"ok": True, "event_batch": "not-a-dict"}
        return {
            "ok": True,
            "event_batch": {
                "batch_id": f"b-{ver + 1}",
                "intent_id": intent.get("intent_id", "i-1"),
                "expected_version": ver,
                "result_version": ver + 1,
                "events": [{"type": "test.applied"}],
            },
        }

    def apply_event_batch(self, instance, batch):
        self.step_calls += 1
        mode = self.step2_mode if self.step_calls == 2 and batch["batch_id"].startswith("seq-") else self.apply_mode
        # Even if a buggy runtime mutates staged before returning rejected/noop,
        # live instance MUST remain completely clean.
        state = ruleset_runtime.state(instance)
        state["version"] = batch["result_version"]
        state["resources"] = {"mana": 0}
        ruleset_runtime.event_ledger(instance).append(deepcopy(batch))
        instance.set_character_sheet("alice", {"hp": 1, "mp": 0})
        # Cross-owner mutation outside ruleset_runtime!
        instance.set_scene("mutated dungeon chamber")
        if mode == "rejected":
            return {"ok": False, "code": "CUSTOM_REJECT", "error": "cannot apply batch"}
        if mode == "noop":
            return {"ok": True, "applied": False}
        if mode == "contradictory":
            return {"ok": True, "applied": True, "replayed": True}
        return {"ok": True, "applied": True}

    def next_automatic_intent(self, instance):
        state = ruleset_runtime.state(instance)
        if state.get("auto_pending") and int(state.get("version", 0)) == 0:
            return {"intent_id": "auto-1", "type": "test.auto", "actor_id": "player:alice"}
        return None

    def memory_deltas_from_event_batch(self, batch, instance):
        del batch, instance
        return [{"summary": "projected memory"}]

    def gameplay_view(self, instance, viewer_id="", viewer_is_gm=False):
        del instance, viewer_id, viewer_is_gm
        return {}

    def available_intents(self, instance, actor_id):
        del instance, actor_id
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["regular", "sequential", "resume"])
@pytest.mark.parametrize("exc_factory", [
    lambda: OSError("disk full"),
    lambda: asyncio.CancelledError(),
    lambda: ValueError("codec error"),
], ids=["oserror", "cancelled", "valueerror"])
async def test_save_failure_rolls_back_all_domain_state_including_scene_and_seat(mode, exc_factory):
    runtime = _CrossOwnerInProcessRuntime()
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    if mode == "resume":
        ruleset_runtime.replace_state(instance, {
            "version": 0, "combat": {"status": "active"}, "auto_pending": True,
        })
    before = _domain_snapshot(instance)
    memory = AsyncMock()
    broadcast = AsyncMock()

    async def failing_save(_target: Any) -> None:
        raise exc_factory()

    deps = _make_deps(
        instance, runtime,
        save_instance=failing_save,
        apply_memory_delta=memory,
        resolve_broadcast=lambda: broadcast,
    )
    game_key = "|".join(instance.game_key)
    exc_type = type(exc_factory())

    if mode == "regular":
        coro = ruleset_gameplay.submit_intent(
            deps, game_key, "alice", False, {"type": "test.act", "intent_id": "i-save"},
        )
    elif mode == "sequential":
        coro = ruleset_gameplay.submit_intent(
            deps, game_key, "alice", False, {
                "type": "sequential_action",
                "intent_id": "seq-save",
                "mode": "sequential_checks",
                "steps": [
                    {"step_id": "s1", "actor_id": "player:alice", "skill_id": "a", "order": 0},
                    {"step_id": "s2", "actor_id": "player:alice", "skill_id": "b", "order": 1, "depends_on": ["s1"]},
                ],
            },
        )
    else:
        coro = ruleset_gameplay.resume_authoritative_combat(deps, game_key, "alice")

    if exc_type is ValueError:
        result = await coro
        assert result["ok"] is False
    else:
        with pytest.raises(exc_type):
            await coro

    # Complete rollback: ruleset_state, ledger, players, log, cross-owner scene, AND seat_activity!
    assert _domain_snapshot(instance) == before
    assert narrative_notes.scene(instance) == "original tavern"
    assert not seat_activity.has_acted(instance, "alice")
    memory.assert_not_awaited()
    broadcast.assert_not_awaited()


# --- 4. Result semantics: rejected / ok:false / invalid batch / no-op -------


@pytest.mark.parametrize("raw,state_changed,expected", [
    (None, False, "rejected"),
    ("bad", False, "rejected"),
    ({"ok": False, "error": "nope"}, True, "rejected"),
    ({"ok": True, "applied": True, "replayed": True}, False, "rejected"),
    ({"ok": True, "applied": True, "duplicate": True}, False, "rejected"),
    ({"ok": True, "applied": False, "replayed": True}, False, "replayed"),
    ({"ok": True, "applied": False, "duplicate": True}, False, "replayed"),
    ({"ok": True, "applied": False}, False, "noop"),
    ({"ok": True, "applied": False}, True, "noop"),
    ({}, False, "noop"),
    ({"ok": True}, False, "noop"),
    ({"ok": True}, True, "applied"),
    ({"ok": True, "applied": True}, False, "applied"),
])
def test_classify_apply_result_matrix(raw, state_changed, expected):
    assert classify_apply_result(raw, state_changed=state_changed) == expected


@pytest.mark.parametrize("child_result,expected_error,expected_return", [
    ({"ok": False, "error": "no mana"}, None, {"ok": False, "applied": False, "error": "no mana"}),
    ({"ok": True, "applied": False}, None, {"ok": True, "applied": False}),
    ({}, None, {"applied": False}),
    ({"ok": True}, None, {"ok": True, "applied": False}),
    ({"ok": True, "applied": False, "replayed": True}, "without host receipt", None),
    ({"ok": True, "applied": False, "duplicate": True}, "without host receipt", None),
    ({"ok": True, "applied": True}, "without state or sheet bridge", None),
    ({"ok": True, "duplicate": True, "state": {}, "event_ledger": [{"batch_id": "b1"}]}, "did not apply a new batch", None),
])
def test_remote_adapter_apply_event_batch_enforces_result_semantics(
    child_result, expected_error, expected_return,
):
    instance = _make_remote_instance()
    runtime = RemoteRulesetRuntimeAdapter(
        "external:tx", 1,
        RulesetCapabilities(authoritative_intents=True, versioned_state=True),
        lambda req: {"request_id": req["request_id"], "ok": True, "result": deepcopy(child_result)},
    )
    before = _domain_snapshot(instance)
    if expected_error is not None:
        with pytest.raises(RuntimeProbeError, match=expected_error):
            runtime.apply_event_batch(instance, {"batch_id": "b1"})
    else:
        assert runtime.apply_event_batch(instance, {"batch_id": "b1"}) == expected_return
    assert _domain_snapshot(instance) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("apply_mode,expect_ok", [
    ("rejected", False),
    ("noop", True),
    ("contradictory", False),
])
async def test_submit_intent_rejects_or_noops_without_side_effects(apply_mode, expect_ok):
    runtime = _CrossOwnerInProcessRuntime(apply_mode=apply_mode)
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    before = _domain_snapshot(instance)
    save = AsyncMock()
    memory = AsyncMock()
    broadcast = AsyncMock()
    deps = _make_deps(
        instance, runtime,
        save_instance=save,
        apply_memory_delta=memory,
        resolve_broadcast=lambda: broadcast,
    )

    result = await ruleset_gameplay.submit_intent(
        deps, "|".join(instance.game_key), "alice", False,
        {"type": "test.act", "intent_id": f"i-{apply_mode}"},
    )
    assert result["ok"] is expect_ok
    if expect_ok:
        assert result["result"]["applied"] is False
    # Even though the buggy runtime mutated staged before returning rejected/noop,
    # live instance, resources, scene, seat_activity, saves, memory, and broadcast are untouched!
    assert _domain_snapshot(instance) == before
    assert narrative_notes.scene(instance) == "original tavern"
    assert not seat_activity.has_acted(instance, "alice")
    save.assert_not_awaited()
    memory.assert_not_awaited()
    broadcast.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("step2_mode", ["rejected", "noop", "contradictory"])
async def test_sequential_step_rejection_or_noop_rolls_back_step1_atomically(step2_mode):
    runtime = _CrossOwnerInProcessRuntime(apply_mode="applied", step2_mode=step2_mode)
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    before = _domain_snapshot(instance)
    save = AsyncMock()
    memory = AsyncMock()
    deps = _make_deps(
        instance, runtime,
        save_instance=save,
        apply_memory_delta=memory,
    )
    plan = {
        "type": "sequential_action",
        "intent_id": f"seq-{step2_mode}",
        "mode": "sequential_checks",
        "steps": [
            {"step_id": "s1", "actor_id": "player:alice", "skill_id": "a", "order": 0},
            {"step_id": "s2", "actor_id": "player:alice", "skill_id": "b", "order": 1, "depends_on": ["s1"]},
        ],
    }

    result = await ruleset_gameplay.submit_intent(
        deps, "|".join(instance.game_key), "alice", False, plan,
    )
    assert result["ok"] is False
    assert _domain_snapshot(instance) == before
    assert narrative_notes.scene(instance) == "original tavern"
    assert not seat_activity.has_acted(instance, "alice")
    save.assert_not_awaited()
    memory.assert_not_awaited()


@pytest.mark.asyncio
async def test_remote_noop_and_rejected_through_submit_intent_leave_state_untouched():
    for child_apply, expect_ok in [
        ({"ok": False, "error": "rejected by remote"}, False),
        ({"ok": True, "applied": False}, True),
    ]:
        instance = _make_remote_instance()
        before = _domain_snapshot(instance)

        def transport(req: dict[str, Any], reply=child_apply) -> dict[str, Any]:
            op = req["operation"]
            if op == "prepare_intent_submission":
                res: Any = req["payload"]["intent"]
            elif op == "resolve_intent":
                res = {"ok": True, "event_batch": {"batch_id": "b1", "events": []}}
            elif op == "apply_event_batch":
                res = deepcopy(reply)
            elif op in {"available_intents", "memory_deltas_from_event_batch"}:
                res = []
            else:
                res = {}
            return {"request_id": req["request_id"], "ok": True, "result": res}

        runtime = RemoteRulesetRuntimeAdapter(
            "external:tx", 1,
            RulesetCapabilities(authoritative_intents=True, versioned_state=True),
            transport,
        )
        save = AsyncMock()
        memory = AsyncMock()
        deps = _make_deps(instance, runtime, save_instance=save, apply_memory_delta=memory)
        result = await ruleset_gameplay.submit_intent(
            deps, "|".join(instance.game_key), "alice", False,
            {"type": "tx.act", "intent_id": "remote-sem-1"},
        )
        assert result["ok"] is expect_ok
        assert _domain_snapshot(instance) == before
        assert not seat_activity.has_acted(instance, "alice")
        save.assert_not_awaited()
        memory.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("apply_mode,expect_ok", [("rejected", False), ("noop", True)])
async def test_hosted_combat_initial_rejected_or_noop_does_not_advance_or_save(apply_mode, expect_ok):
    runtime = _CrossOwnerInProcessRuntime(apply_mode=apply_mode)
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    ruleset_runtime.replace_state(instance, {"version": 0, "combat": {"status": "active"}, "auto_pending": True})
    before = _domain_snapshot(instance)
    save = AsyncMock()
    seat_marked: list[str] = []

    planned = await hosted_combat.plan_and_commit(
        instance,
        runtime,
        SimpleNamespace(config_snapshot=lambda: {}),  # type: ignore[arg-type]
        preflight=AsyncMock(return_value=None),
        save=save,
        project_batch=lambda *_args: None,
        initial_intent={"type": "test.act", "intent_id": f"hosted-{apply_mode}"},
        on_initial_applied=lambda _staged: seat_marked.append("alice"),
    )
    assert planned["ok"] is expect_ok
    if expect_ok:
        assert planned["committed"] is False
        assert planned["applied"] is False
        assert planned["batches"] == []
    assert seat_marked == []
    assert _domain_snapshot(instance) == before
    save.assert_not_awaited()


# --- 5. Non-deepcopyable handles & remote read isolation --------------------


@pytest.mark.asyncio
async def test_non_deepcopyable_runtime_handle_never_enters_staged_snapshot():
    class _Uncloneable:
        def __deepcopy__(self, _memo):
            raise TypeError("runtime handle must never be deep-copied")

    instance = _make_remote_instance()
    instance._runtime_handle = _Uncloneable()  # type: ignore[attr-defined]
    instance._thread_lock = ThreadLock()  # type: ignore[attr-defined]

    tx = StagedGameTransaction(instance)
    assert not hasattr(tx.staged, "_runtime_handle")
    assert not hasattr(tx.staged, "_thread_lock")
    assert tx.matches(instance)


@pytest.mark.asyncio
async def test_available_actions_releases_live_lock_and_isolates_remote_reads():
    instance = _make_remote_instance()
    started, release, finished = Event(), Event(), Event()
    seen_ops: list[str] = []
    passed_instances: list[Any] = []

    runtime = RemoteRulesetRuntimeAdapter(
        "external:tx", 1,
        RulesetCapabilities(authoritative_intents=True, versioned_state=True),
        _blocking_remote_transport("gameplay_view", started, release, finished, seen_ops),
    )
    original_dto = runtime._instance_dto

    def spy_instance_dto(target: Any) -> dict[str, Any]:
        passed_instances.append(target)
        return original_dto(target)

    runtime._instance_dto = spy_instance_dto  # type: ignore[method-assign]
    deps = _make_deps(instance, runtime)

    task = asyncio.create_task(
        ruleset_gameplay.available_actions(deps, "|".join(instance.game_key), "alice", False),
    )
    try:
        await _wait_event(started)
        assert not instance._lock.locked()
    finally:
        release.set()

    result = await asyncio.wait_for(task, 5.0)
    assert result["ok"] is True
    assert passed_instances and all(obj is not instance for obj in passed_instances)


def test_direct_execute_sequential_plan_never_exposes_live_instance_to_validator():
    seen: list[Any] = []
    runtime = _CrossOwnerInProcessRuntime(apply_mode="applied", step2_mode="rejected")
    original_validate = runtime.validate_sequential_plan

    def spy_validate(inst, plan, requester_id, requester_is_gm):
        seen.append(inst)
        return original_validate(inst, plan, requester_id, requester_is_gm)

    runtime.validate_sequential_plan = spy_validate  # type: ignore[method-assign]
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    before = _domain_snapshot(instance)
    result = execute_sequential_plan(
        instance,
        runtime,
        {
            "type": "sequential_action",
            "intent_id": "direct-seq-1",
            "mode": "sequential_checks",
            "steps": [
                {"step_id": "s1", "actor_id": "player:alice", "skill_id": "a", "order": 0},
                {"step_id": "s2", "actor_id": "player:alice", "skill_id": "b", "order": 1, "depends_on": ["s1"]},
            ],
        },
        "alice",
        False,
        random.Random(1),
    )
    assert result["ok"] is False
    assert seen and seen[0] is not instance
    assert _domain_snapshot(instance) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("exc_factory", [
    lambda: OSError("disk full"),
    lambda: asyncio.CancelledError(),
], ids=["oserror", "cancelled"])
async def test_hosted_combat_save_failure_rolls_back_cross_owner_scene_and_seat(exc_factory):
    runtime = _CrossOwnerInProcessRuntime(apply_mode="applied")
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    before = _domain_snapshot(instance)
    exc_type = type(exc_factory())

    async def failing_save(_target: Any) -> None:
        raise exc_factory()

    with pytest.raises(exc_type):
        await hosted_combat.plan_and_commit(
            instance,
            runtime,
            SimpleNamespace(config_snapshot=lambda: {}),  # type: ignore[arg-type]
            preflight=AsyncMock(return_value=None),
            save=failing_save,
            project_batch=lambda *_args: None,
            initial_intent={"type": "test.act", "intent_id": "hosted-save-fail"},
            on_initial_applied=lambda staged: seat_activity.mark_acted(staged, "alice"),
        )
    assert _domain_snapshot(instance) == before
    assert narrative_notes.scene(instance) == "original tavern"
    assert not seat_activity.has_acted(instance, "alice")


@pytest.mark.asyncio
async def test_replayed_sequential_plan_does_not_duplicate_memory_projection():
    runtime = _CrossOwnerInProcessRuntime(apply_mode="applied", step2_mode="applied")
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    save = AsyncMock()
    memory = AsyncMock()
    deps = _make_deps(instance, runtime, save_instance=save, apply_memory_delta=memory)
    plan = {
        "type": "sequential_action",
        "intent_id": "seq-replay-mem",
        "mode": "sequential_checks",
        "steps": [
            {"step_id": "s1", "actor_id": "player:alice", "skill_id": "a", "order": 0},
            {"step_id": "s2", "actor_id": "player:alice", "skill_id": "b", "order": 1, "depends_on": ["s1"]},
        ],
    }
    first = await ruleset_gameplay.submit_intent(
        deps, "|".join(instance.game_key), "alice", False, plan,
    )
    assert first["ok"] is True
    assert first["result"]["replayed"] is False
    assert save.await_count == 1
    first_mem_calls = memory.await_count
    assert first_mem_calls == 2
    before_replay = _domain_snapshot(instance)

    second = await ruleset_gameplay.submit_intent(
        deps, "|".join(instance.game_key), "alice", False, plan,
    )
    assert second["ok"] is True
    assert second["result"]["replayed"] is True
    assert second["result"]["applied"] is False
    # Replaying must be a zero-write receipt return: no save, no session_stats
    # touch, no domain mutation, and no duplicate memory projections.
    assert save.await_count == 1
    assert memory.await_count == first_mem_calls
    assert _domain_snapshot(instance) == before_replay


def test_staged_transaction_excludes_room_access_from_diff_and_preserves_concurrent_credentials():
    instance = _make_remote_instance()
    instance.put_player("bob", {
        "user_id": "bob",
        "character_name": "Bob",
        "character_sheet": {"hp": 18},
    })
    room_access.set_room_password(instance, "initial-secret")
    token_alice = room_access.issue_seat_token(instance, "alice")

    tx = StagedGameTransaction(instance)
    assert tx.has_changes() is False
    assert tx.matches(instance) is True

    # Concurrent GM credential rotation & seat-token issuance must not invalidate
    # a domain transaction and must survive publication.
    room_access.set_room_password(instance, "rotated-secret")
    token_bob = room_access.issue_seat_token(instance, "bob")
    room_token, _expires = room_access.issue_room_token(instance, token="room-tok-new")

    ruleset_runtime.state(tx.staged)["version"] = 3
    assert tx.has_changes() is True
    assert tx.matches(instance) is True

    tx.publish(instance)
    assert ruleset_runtime.state(instance)["version"] == 3
    assert room_access.verify_room_password(instance, "rotated-secret")
    assert not room_access.verify_room_password(instance, "initial-secret")
    assert room_access.verify_seat_token(instance, token_alice) == "alice"
    assert room_access.verify_seat_token(instance, token_bob) == "bob"
    assert room_access.verify_room_token(instance, room_token) is True


def test_a_line_spoken_while_the_gm_plans_neither_fences_the_plan_nor_is_lost():
    # The whole point of the speech channel is that players talk *during* a
    # round. A spoken line changes no mechanics, so it must not invalidate the
    # checks the GM is planning, and the round's own commit must still persist
    # it.
    instance = _make_remote_instance()
    tx = StagedGameTransaction(instance)
    assert tx.has_changes() is False
    assert tx.matches(instance) is True

    private_channels.append_utterance(instance, {
        "id": "u1", "actor_uid": "alice", "actor_name": "Alice",
        "text": "门后有脚步声。", "mode": "in_character", "audience": "table",
        "round": 1, "created_at": "2026-12-08T00:00:00+00:00",
    })
    # The line advanced the timeline cursor too; that must not fence the plan
    # either, or speaking during planning voids the round's checks.
    assert private_channels.speech_cursor(instance) == 1
    ruleset_runtime.state(tx.staged)["version"] = 3
    assert tx.has_changes() is True
    assert tx.matches(instance) is True

    tx.publish(instance)
    assert ruleset_runtime.state(instance)["version"] == 3
    assert [item["id"] for item in private_channels.utterances(instance)] == ["u1"]
    # And the published copy did not wind the cursor back behind that line.
    assert private_channels.speech_cursor(instance) == 1
    assert private_channels.append_utterance(instance, {
        "id": "u2", "actor_uid": "bob", "actor_name": "Bob",
        "text": "我也听见了。", "mode": "in_character", "audience": "table",
        "round": 1, "created_at": "2026-12-08T00:00:01+00:00",
    }) == 2


def test_a_rolled_back_transaction_keeps_the_line_someone_spoke_meanwhile():
    instance = _make_remote_instance()
    tx = StagedGameTransaction(instance)
    ruleset_runtime.state(tx.staged)["version"] = 3
    private_channels.append_utterance(instance, {
        "id": "u1", "actor_uid": "alice", "actor_name": "Alice",
        "text": "等等。", "mode": "out_of_character", "audience": "table",
        "round": 1, "created_at": "2026-12-08T00:00:00+00:00",
    })

    tx.rollback(instance)
    assert ruleset_runtime.state(instance)["version"] != 3
    assert [item["id"] for item in private_channels.utterances(instance)] == ["u1"]



@pytest.mark.asyncio
async def test_replayed_regular_and_hosted_intent_is_zero_write_without_save_or_touch():
    class _ReplayRuntime(_CrossOwnerInProcessRuntime):
        def apply_event_batch(self, instance, batch):
            del instance, batch
            return {"ok": True, "applied": False, "replayed": True}

    runtime = _ReplayRuntime()
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    before = _domain_snapshot(instance)
    save = AsyncMock()
    memory = AsyncMock()
    deps = _make_deps(instance, runtime, save_instance=save, apply_memory_delta=memory)

    regular = await ruleset_gameplay.submit_intent(
        deps, "|".join(instance.game_key), "alice", False,
        {"type": "test.act", "intent_id": "replay-regular"},
    )
    assert regular["ok"] is True
    assert regular["result"]["replayed"] is True
    assert regular["result"]["applied"] is False
    assert _domain_snapshot(instance) == before
    assert not seat_activity.has_acted(instance, "alice")
    save.assert_not_awaited()
    memory.assert_not_awaited()

    hosted = await hosted_combat.plan_and_commit(
        instance,
        runtime,
        SimpleNamespace(config_snapshot=lambda: {}),  # type: ignore[arg-type]
        preflight=AsyncMock(return_value=None),
        save=save,
        project_batch=lambda *_args: None,
        initial_intent={"type": "test.act", "intent_id": "replay-hosted"},
        on_initial_applied=lambda staged: seat_activity.mark_acted(staged, "alice"),
    )
    assert hosted["ok"] is True
    assert hosted["committed"] is False
    assert hosted["applied"] is False
    assert hosted["replayed"] is True
    assert hosted["batches"] == []
    assert _domain_snapshot(instance) == before
    assert not seat_activity.has_acted(instance, "alice")
    save.assert_not_awaited()


@pytest.mark.asyncio
async def test_automatic_resume_skips_commit_when_no_automatic_batches_produced():
    class _EmptyAutomaticRuntime(_CrossOwnerInProcessRuntime):
        def __init__(self) -> None:
            super().__init__()
            self.next_calls = 0

        def next_automatic_intent(self, instance):
            del instance
            self.next_calls += 1
            # First call (preflight ownership check) reports alice's seat;
            # subsequent call inside automatic_segment returns None (0 batches).
            if self.next_calls == 1:
                return {"intent_id": "auto-empty", "type": "test.auto", "actor_id": "player:alice"}
            return None

    # Non-hosted path
    runtime = _EmptyAutomaticRuntime()
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    ruleset_runtime.replace_state(instance, {"version": 0, "combat": {"status": "active"}})
    before = _domain_snapshot(instance)
    save = AsyncMock()
    memory = AsyncMock()
    deps = _make_deps(instance, runtime, save_instance=save, apply_memory_delta=memory)

    resumed = await ruleset_gameplay.resume_authoritative_combat(
        deps, "|".join(instance.game_key), "alice",
    )
    assert resumed == {
        "ok": True,
        "handled": True,
        "resumed": False,
        "reason": "no_automatic_batches",
    }
    assert _domain_snapshot(instance) == before
    save.assert_not_awaited()
    memory.assert_not_awaited()

    # Hosted path
    hosted_runtime = _EmptyAutomaticRuntime()
    hosted = await hosted_combat.plan_and_commit(
        instance,
        hosted_runtime,
        SimpleNamespace(config_snapshot=lambda: {}),  # type: ignore[arg-type]
        preflight=AsyncMock(return_value=None),
        save=save,
        project_batch=lambda *_args: None,
        resume_uid="alice",
    )
    assert hosted["ok"] is True
    assert hosted["resumed"] is False
    assert hosted["committed"] is False
    assert hosted["reason"] == "no_automatic_batches"
    assert _domain_snapshot(instance) == before
    save.assert_not_awaited()


# --- 6. ENDED/frozen runs reject gameplay writes (High #1) ------------------


@pytest.mark.asyncio
async def test_ended_run_rejects_intent_and_resume_without_any_write():
    runtime = _CrossOwnerInProcessRuntime(apply_mode="applied")
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    ruleset_runtime.replace_state(instance, {
        "version": 0, "combat": {"status": "active"}, "auto_pending": True,
    })
    instance.state = GameState.ENDED
    before = _domain_snapshot(instance)
    save = AsyncMock()
    memory = AsyncMock()
    broadcast = AsyncMock()
    deps = _make_deps(
        instance, runtime,
        save_instance=save,
        apply_memory_delta=memory,
        resolve_broadcast=lambda: broadcast,
    )
    game_key = "|".join(instance.game_key)

    submitted = await ruleset_gameplay.submit_intent(
        deps, game_key, "alice", False,
        {"type": "test.act", "intent_id": "ended-submit"},
    )
    assert submitted["ok"] is False
    assert _domain_snapshot(instance) == before
    assert not seat_activity.has_acted(instance, "alice")
    save.assert_not_awaited()
    memory.assert_not_awaited()
    broadcast.assert_not_awaited()

    resumed = await ruleset_gameplay.resume_authoritative_combat(
        deps, game_key, "alice",
    )
    assert resumed["ok"] is False
    assert resumed["resumed"] is False
    assert _domain_snapshot(instance) == before
    assert not seat_activity.has_acted(instance, "alice")
    save.assert_not_awaited()
    memory.assert_not_awaited()


@pytest.mark.asyncio
async def test_frozen_finale_rejects_resume_automatic_ladder():
    """A prepared finale job freezes gameplay writes even before GameState.ENDED."""

    runtime = _CrossOwnerInProcessRuntime(apply_mode="applied")
    instance = _make_remote_instance(runtime_id=runtime.runtime_id)
    ruleset_runtime.replace_state(instance, {
        "version": 0, "combat": {"status": "active"}, "auto_pending": True,
    })
    instance.modules["run_finale"] = {
        "schema_version": 1,
        "job": {
            "id": "finale_job_1", "run_id": instance.run_id,
            "status": "preparing", "revision": 0,
        },
        "archive": None,
        "deliveries": {},
    }
    before = _domain_snapshot(instance)
    save = AsyncMock()
    deps = _make_deps(instance, runtime, save_instance=save)

    resumed = await ruleset_gameplay.resume_authoritative_combat(
        deps, "|".join(instance.game_key), "alice",
    )
    assert resumed["ok"] is False
    assert resumed["resumed"] is False
    assert _domain_snapshot(instance) == before
    save.assert_not_awaited()


# --- 7. Hosted remote runtime isolation (High #2) ---------------------------


class _RemoteHostedRuntime(RemoteRulesetRuntimeAdapter):
    """Remote adapter that also satisfies ``HostedIntentChoiceRuntime``."""

    def hosted_intent_choices(self, instance: Any, seat_uid: str) -> list[dict[str, Any]]:
        del instance, seat_uid
        return []

    def hosted_intent_context(self, instance: Any, seat_uid: str) -> dict[str, Any]:
        del instance, seat_uid
        return {}


@pytest.mark.asyncio
async def test_hosted_remote_resume_never_holds_lock_or_passes_live_instance():
    instance = _make_remote_instance()
    ruleset_runtime.replace_state(instance, {
        "version": 0, "combat": {"status": "active"}, "auto_pending": True,
    })
    started, release, finished = Event(), Event(), Event()
    seen_ops: list[str] = []
    runtime = _RemoteHostedRuntime(
        "external:tx", 1,
        RulesetCapabilities(
            authoritative_intents=True,
            versioned_state=True,
            automatic_intents=True,
        ),
        _blocking_remote_transport(
            "next_automatic_intent", started, release, finished, seen_ops,
        ),
    )
    original_dto = runtime._instance_dto
    passed_instances: list[Any] = []

    def spy_instance_dto(target: Any) -> dict[str, Any]:
        passed_instances.append(target)
        return original_dto(target)

    runtime._instance_dto = spy_instance_dto  # type: ignore[method-assign]
    save = AsyncMock()

    async def _preflight() -> dict[str, Any] | None:
        return None

    task = asyncio.create_task(hosted_combat.plan_and_commit(
        instance, runtime, SimpleNamespace(),  # type: ignore[arg-type]
        preflight=_preflight,
        save=save,
        project_batch=lambda *_args: None,
        resume_uid="alice",
        rng_factory=lambda: random.Random(42),
    ))
    try:
        await _wait_event(started)
        # The remote RPC must run off the event loop and outside every live lock.
        assert not instance._lock.locked()
        assert not instance._authority_lock.locked()
        assert not instance._process_lock.locked()
    finally:
        release.set()
        await _wait_event(finished)

    planned = await asyncio.wait_for(task, 5.0)
    assert planned["ok"] is True
    assert planned["resumed"] is True
    assert planned["committed"] is True
    assert "next_automatic_intent" in seen_ops
    # The worker was only ever handed the isolated staged aggregate.
    assert passed_instances and all(obj is not instance for obj in passed_instances)
    save.assert_awaited_once()
