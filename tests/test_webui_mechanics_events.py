"""Post-commit on_event dispatch tests (L3c1b)."""

from __future__ import annotations

import asyncio
import copy
import hashlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.plugin_host.mechanics import (
    EffectMatrix,
    MechanicsCatalog,
    MechanicsCatalogEntry,
    MechanicsEvent,
    MechanicsHookService,
)
from src.webui.mechanics_events import dispatch_committed_mechanics_events

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
RUNTIME = SimpleNamespace(runtime_id="core:test")


def _entry(
    name: str,
    *,
    plugin_id: str = "example-pack",
    contribution_id: str = "core-mechanics",
) -> MechanicsCatalogEntry:
    guest = (FIXTURES / f"{name}.wasm").read_bytes()
    return MechanicsCatalogEntry(
        plugin_id=plugin_id,
        contribution_id=contribution_id,
        version="1.0.0",
        digest="sha256:" + hashlib.sha256(guest).hexdigest(),
        hooks=("on_event",),
        capabilities=("state",),
        state_schema_version=1,
        limits={},
        directory=FIXTURES,
        entry_path=FIXTURES / f"{name}.wasm",
        guest=guest,
    )


def _service(*entries: MechanicsCatalogEntry) -> MechanicsHookService:
    return MechanicsHookService(MechanicsCatalog(entries=tuple(entries)))


def _instance(*, with_player: bool = True) -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_events")
    instance.state = GameState.ACTIVE_ACTION
    if with_player:
        instance.players["hero-1"] = {"name": "Hero", "hp": 10}
    instance.npcs["goblin"] = {"name": "Goblin", "hp": 7}
    return instance


def _naive_mapper(batch: dict) -> list[MechanicsEvent]:
    mapped: list[MechanicsEvent] = []
    batch_id = str(batch.get("batch_id") or "")
    for index, raw in enumerate(batch.get("events") or []):
        mapped.append(
            MechanicsEvent(
                event_id=f"{batch_id}:{index}",
                event_type=raw["type"],
                payload=raw.get("payload", {}),
                actor_ref=raw.get("actor_ref", ""),
            )
        )
    return mapped


class _EventBinding:
    runtime_id = "core:test"

    def __init__(self, mapper=_naive_mapper) -> None:
        self._mapper = mapper

    def matrix(self) -> EffectMatrix:
        return EffectMatrix(runtime_id="core:test", validators={})

    def event_mapper(self):
        return self._mapper

    def effect_applier(self):
        def apply(_staged, _effect):
            raise AssertionError("on_event fixture emits no effects")

        return apply

    def target_resolver(self, _instance, *, actor_ref="", viewer_is_gm=False):
        return lambda _ref: True

    def combat_indices(self, _instance):
        return 2, 3


def _dependencies(service, binding, saved: list, *, save=None) -> SimpleNamespace:
    async def default_save(target) -> None:
        saved.append(copy.deepcopy(target.to_dict()))

    return SimpleNamespace(
        mechanics=service,
        mechanics_binding=lambda runtime_id: binding if runtime_id == "core:test" else None,
        save_instance=save or default_save,
    )


def _batches() -> list[dict]:
    return [{
        "batch_id": "batch_abc",
        "events": [
            {
                "type": "damage_applied",
                "payload": {"target": "npc:goblin", "amount": 3},
                "actor_ref": "player:hero-1",
            },
            {
                "type": "condition_applied",
                "payload": {"target": "npc:goblin", "condition": "prone"},
                "actor_ref": "player:hero-1",
            },
        ],
    }]


def _run(instance, service, binding, saved, batches=None, **kwargs):
    dependencies = _dependencies(service, binding, saved, save=kwargs.pop("save", None))
    if "get_instance" in kwargs:
        dependencies.get_instance = kwargs.pop("get_instance")
    return asyncio.run(
        dispatch_committed_mechanics_events(
            dependencies,
            instance,
            RUNTIME,
            batches=_batches() if batches is None else batches,
            **kwargs,
        )
    )


def test_dispatch_runs_each_event_on_each_contribution_in_order() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_event", plugin_id="zeta-pack"),
        _entry("guest_hook_event", plugin_id="alpha-pack"),
    )
    saved: list = []
    summary = _run(instance, service, _EventBinding(), saved)

    assert [item.event_id for item in summary.events] == ["batch_abc:0", "batch_abc:1"]
    assert [(item.plugin_id, item.replayed) for item in summary.outcomes] == [
        ("alpha-pack", False),
        ("zeta-pack", False),
        ("alpha-pack", False),
        ("zeta-pack", False),
    ]
    assert summary.diagnostics == ()
    for plugin_id in ("alpha-pack", "zeta-pack"):
        slot = instance.modules["mechanics"][plugin_id]["core-mechanics"]
        assert slot["scopes"] == {"game": {"seen": 1}}
        assert set(slot["actions"]) == {
            f"on_event:batch_abc:0:{plugin_id}:core-mechanics",
            f"on_event:batch_abc:1:{plugin_id}:core-mechanics",
        }
    assert len(saved) == 4


def test_dispatch_isolates_a_failing_contribution() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_event_forbidden", plugin_id="alpha-pack"),
        _entry("guest_hook_event", plugin_id="zeta-pack"),
    )
    saved: list = []
    summary = _run(instance, service, _EventBinding(), saved, batches=[_batches()[0] | {
        "events": [_batches()[0]["events"][0]],
    }])

    assert [(item.plugin_id, item.replayed) for item in summary.outcomes] == [
        ("zeta-pack", False),
    ]
    assert [
        (item.code, item.plugin_id, item.hook) for item in summary.diagnostics
    ] == [("mechanics_payload_invalid", "alpha-pack", "on_event")]
    assert "alpha-pack" not in instance.modules.get("mechanics", {})
    assert instance.modules["mechanics"]["zeta-pack"]["core-mechanics"]["scopes"] == {
        "game": {"seen": 1},
    }
    assert len(saved) == 1


def test_dispatch_replay_is_deduplicated_without_saving_again() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_event", plugin_id="alpha-pack"))
    saved: list = []
    first = _run(instance, service, _EventBinding(), saved)
    state_after_first = copy.deepcopy(instance.to_dict())
    second = _run(instance, service, _EventBinding(), saved)

    assert [item.replayed for item in first.outcomes] == [False, False]
    assert [item.replayed for item in second.outcomes] == [True, True]
    assert len(saved) == 2
    assert instance.to_dict() == state_after_first


def test_dispatch_commit_failure_rolls_back_only_that_contribution() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_event", plugin_id="alpha-pack"),
        _entry("guest_hook_event", plugin_id="zeta-pack"),
    )
    attempts: list = []
    saved: list = []

    async def flaky_save(target) -> None:
        attempts.append(copy.deepcopy(target.to_dict()))
        if len(attempts) == 1:
            raise RuntimeError("disk full")
        saved.append(copy.deepcopy(target.to_dict()))

    summary = _run(
        instance, service, _EventBinding(), saved,
        batches=[{"batch_id": "batch_one", "events": [{
            "type": "damage_applied",
            "payload": {"target": "npc:goblin", "amount": 1},
            "actor_ref": "player:hero-1",
        }]}],
        save=flaky_save,
    )

    assert len(attempts) == 2
    assert len(saved) == 1
    assert [
        (item.code, item.plugin_id) for item in summary.diagnostics
    ] == [("mechanics_guest_error", "alpha-pack")]
    assert "alpha-pack" not in instance.modules.get("mechanics", {})
    assert instance.modules["mechanics"]["zeta-pack"]["core-mechanics"]["scopes"] == {
        "game": {"seen": 1},
    }


def test_dispatch_skips_mechanics_sourced_events() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_event", plugin_id="alpha-pack"))
    saved: list = []
    summary = _run(
        instance, service, _EventBinding(), saved,
        batches=[{"batch_id": "batch_cascade", "events": [{
            "type": "damage_applied",
            "payload": {"source": "mechanics", "target": "npc:goblin", "amount": 1},
            "actor_ref": "player:hero-1",
        }]}],
    )
    assert summary.outcomes == ()
    assert summary.diagnostics == ()
    assert saved == []
    assert "mechanics" not in instance.modules


def test_dispatch_does_not_map_when_no_on_event_contribution_is_enabled() -> None:
    instance = _instance()
    entry = _entry("guest_hook_event", plugin_id="alpha-pack")
    derive_only = replace(entry, hooks=("derive",))
    service = _service(derive_only)
    mapper_called = []

    def mapper(batch):
        mapper_called.append(batch)
        raise AssertionError("mapper should not run without on_event entries")

    saved: list = []
    summary = _run(instance, service, _EventBinding(mapper), saved)
    assert summary.events == () and summary.outcomes == ()
    assert mapper_called == []
    assert saved == []


def test_dispatch_falls_back_to_first_player_when_event_actor_is_not_a_subject() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_event", plugin_id="alpha-pack"))
    saved: list = []
    summary = _run(
        instance, service, _EventBinding(), saved,
        batches=[{"batch_id": "batch_fallback", "events": [{
            "type": "damage_applied",
            "payload": {"target": "npc:goblin", "amount": 2},
            "actor_ref": "actor:stranger",
        }]}],
    )
    assert [item.replayed for item in summary.outcomes] == [False]
    assert instance.modules["mechanics"]["alpha-pack"]["core-mechanics"]["scopes"] == {
        "game": {"seen": 1},
    }


def test_dispatch_without_subject_entity_is_a_noop() -> None:
    instance = _instance(with_player=False)
    service = _service(_entry("guest_hook_event", plugin_id="alpha-pack"))
    saved: list = []
    summary = _run(instance, service, _EventBinding(), saved)
    assert summary.events
    assert summary.outcomes == ()
    assert summary.diagnostics == ()
    assert saved == []
    assert "mechanics" not in instance.modules


def test_dispatch_skips_when_the_room_instance_was_replaced() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_event", plugin_id="alpha-pack"))
    saved: list = []
    stale = _instance()
    summary = _run(
        instance, service, _EventBinding(), saved,
        get_instance=lambda _key: stale,
    )
    assert summary.events
    assert summary.outcomes == ()
    assert summary.diagnostics == ()
    assert saved == []
    assert "mechanics" not in instance.modules

# ---- review round 2: lock scope, entity port, failed-call budget ---------


class _EntityEventBinding(_EventBinding):
    def entity_resolver(self, _instance, *, actor_ref="", viewer_is_gm=False):
        def resolve(ref: str):
            if ref == "enemy:goblin":
                return {"name": "Goblin", "health": {"hp": 7}}
            return None

        return resolve


def test_dispatch_resolves_ruleset_enemy_subject_through_entity_resolver() -> None:
    batches = [{
        "batch_id": "batch_enemy",
        "events": [{
            "type": "damage_applied",
            "payload": {"target": "enemy:goblin", "amount": 1},
            "actor_ref": "enemy:goblin",
        }],
    }]
    instance = _instance(with_player=False)
    service = _service(_entry("guest_hook_event", plugin_id="alpha-pack"))
    saved: list = []
    # Without the entity resolver the ruleset-only subject is skipped.
    skipped = _run(instance, service, _EventBinding(), saved, batches=batches)
    assert skipped.outcomes == () and saved == []
    # With the resolver the enemy is a real event subject.
    resolved = _run(instance, service, _EntityEventBinding(), saved, batches=batches)
    assert [item.plugin_id for item in resolved.outcomes] == ["alpha-pack"]
    assert instance.modules["mechanics"]["alpha-pack"]["core-mechanics"]["scopes"] == {
        "game": {"seen": 1},
    }


def test_dispatch_guest_execution_does_not_hold_instance_lock(monkeypatch) -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_event", plugin_id="alpha-pack"))
    lock_states: list[bool] = []
    original = service.dispatch_event_entry

    def wrapper(*args, **kwargs):
        lock_states.append(instance._lock.locked())
        return original(*args, **kwargs)

    monkeypatch.setattr(service, "dispatch_event_entry", wrapper)
    saved: list = []
    summary = _run(instance, service, _EventBinding(), saved)
    assert len(summary.outcomes) == 2
    assert lock_states == [False, False]


def test_failed_on_event_call_charges_round_budget_without_saving() -> None:
    from src.plugin_host.mechanics.budget import read_instance_round_usage

    instance = _instance()
    service = _service(_entry("guest_hook_event_forbidden", plugin_id="alpha-pack"))
    saved: list = []
    summary = _run(instance, service, _EventBinding(), saved, batches=[_batches()[0] | {
        "events": [_batches()[0]["events"][0]],
    }])
    assert [item.code for item in summary.diagnostics] == ["mechanics_payload_invalid"]
    assert saved == []
    assert "alpha-pack" not in instance.modules.get("mechanics", {})
    used = read_instance_round_usage(instance, 2)
    assert used.calls == 1
    assert used.fuel > 0
