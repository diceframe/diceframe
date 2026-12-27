"""Mechanics hook service tests (L3c) over synthetic WASM fixtures."""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.plugin_host.mechanics import (
    EffectMatrix,
    MechanicsCatalog,
    MechanicsCatalogEntry,
    MechanicsContribution,
    MechanicsHookService,
    MechanicsRuntimeError,
    check_effect_fields,
)
from src.plugin_host.mechanics.catalog import MechanicsSource
from src.plugin_host.mechanics.hooks import parse_pack_action, pack_namespace
from src.plugin_host.mechanics.idempotency import action_request_digest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
PLUGIN = "example-pack"
CONTRIB = "core-mechanics"
PACK_NS = f"module:{PLUGIN}:{CONTRIB}"
STRIKE_ACTION = f"{PACK_NS}.strike"
STRIKE_SCHEMA = {
    "type": "object",
    "properties": {"bonus": {"type": "integer", "minimum": 0, "maximum": 5}},
    "required": ["bonus"],
    "additionalProperties": False,
}


def _wasm(name: str) -> bytes:
    return (FIXTURES / f"{name}.wasm").read_bytes()


def _entry(
    name: str = "guest_hook_derive",
    *,
    plugin_id: str = PLUGIN,
    contribution_id: str = CONTRIB,
    hooks: tuple[str, ...] = ("derive", "available_actions", "resolve", "on_event"),
    capabilities: tuple[str, ...] = ("rng", "state"),
    guest: bytes | None = None,
) -> MechanicsCatalogEntry:
    payload = guest if guest is not None else _wasm(name)
    return MechanicsCatalogEntry(
        plugin_id=plugin_id,
        contribution_id=contribution_id,
        version="1.0.0",
        digest="sha256:" + hashlib.sha256(payload).hexdigest(),
        hooks=hooks,
        capabilities=capabilities,
        state_schema_version=1,
        limits={},
        directory=FIXTURES,
        entry_path=FIXTURES / f"{name}.wasm",
        guest=payload,
    )


def _service(*entries: MechanicsCatalogEntry) -> MechanicsHookService:
    return MechanicsHookService(MechanicsCatalog(entries=tuple(entries)))


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_hooks")
    instance.state = GameState.ACTIVE_ACTION
    instance.players["hero-1"] = {"name": "Hero", "hp": 10}
    instance.npcs["goblin"] = {"name": "Goblin", "hp": 7}
    instance.npcs["ally"] = {"name": "Ally", "hp": 5}
    return instance


def _validate_amount(effect):
    check_effect_fields(effect, required=frozenset({"amount"}))
    amount = effect["amount"]
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
        raise ValueError("amount must be positive")
    return {"amount": amount}


MATRIX = EffectMatrix(
    runtime_id="core:test",
    validators={"deal_damage": _validate_amount, "heal": _validate_amount},
)


def _resolver(ref) -> bool:
    return ref.kind == "npc" and ref.id in {"goblin", "ally"}


def _applier(log: list[dict]):
    def apply(staged, effect):
        log.append(effect)
        if effect["op"] == "deal_damage":
            staged.npcs["goblin"]["hp"] -= effect["amount"]
        elif effect["op"] == "heal":
            staged.npcs["ally"]["hp"] += effect["amount"]

    return apply


def _intent(action_id: str = "act-1", params: dict | None = None, action: str = STRIKE_ACTION) -> dict:
    return {
        "type": "mechanics.action",
        "action": action,
        "action_id": action_id,
        "params": {"bonus": 2} if params is None else params,
    }


def _error(callable_, *args, **kwargs) -> MechanicsRuntimeError:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value


# ---------------------------------------------------------------- namespace


def test_namespace_helpers() -> None:
    assert pack_namespace(PLUGIN, CONTRIB) == PACK_NS
    assert parse_pack_action(STRIKE_ACTION) == (PLUGIN, CONTRIB, "strike")
    for bad in (
        None, 3, "strike", f"{PACK_NS}.", f"{PACK_NS}.Bad-Name", "module:Bad:core.strike",
        "module:example-pack:core-mechanics.strike.extra", "pack:example-pack:core.strike",
    ):
        assert parse_pack_action(bad) is None


# -------------------------------------------------------------------- derive


def test_derive_overlay_is_namespaced_readonly_and_repeatable() -> None:
    instance = _instance()
    before = copy.deepcopy(instance.modules)
    service = _service(_entry("guest_hook_derive", hooks=("derive",)))

    first = service.derive_overlay(instance, subject_ref="player:hero-1", locale="en")
    second = service.derive_overlay(instance, subject_ref="player:hero-1", locale="en")

    assert first.derived == {f"{PACK_NS}.bonus": 2}
    assert second.derived == first.derived
    assert first.diagnostics == ()
    assert instance.modules == before
    assert "mechanics" not in instance.modules


def test_derive_overlay_orders_packs_deterministically() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_derive", plugin_id="zeta-pack", hooks=("derive",)),
        _entry("guest_hook_derive", plugin_id="alpha-pack", hooks=("derive",)),
    )
    result = service.derive_overlay(instance, subject_ref="player:hero-1")
    assert list(result.derived) == [
        "module:alpha-pack:core-mechanics.bonus",
        "module:zeta-pack:core-mechanics.bonus",
    ]


def test_derive_bad_key_and_forbidden_field_are_isolated() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_derive_badkey", plugin_id="bad-key-pack", hooks=("derive",)),
        _entry("guest_hook_derive_forbidden", plugin_id="bad-field-pack", hooks=("derive",)),
        _entry("guest_hook_derive", plugin_id="good-pack", hooks=("derive",)),
    )
    result = service.derive_overlay(instance, subject_ref="player:hero-1")

    assert result.derived == {"module:good-pack:core-mechanics.bonus": 2}
    assert [(d.code, d.plugin_id, d.hook) for d in result.diagnostics] == [
        ("mechanics_payload_invalid", "bad-field-pack", "derive"),
        ("mechanics_payload_invalid", "bad-key-pack", "derive"),
    ]
    assert all("detail" in d.to_dict() for d in result.diagnostics)


def test_derive_view_is_collected_but_not_merged_into_derived() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", hooks=("derive",)))
    result = service.derive_overlay(instance, subject_ref="player:hero-1")
    assert result.derived == {f"{PACK_NS}.bonus": 2}
    assert result.views == {}


# ----------------------------------------------------------- available_actions


def test_available_actions_returns_namespaced_schema() -> None:
    instance = _instance()
    before = copy.deepcopy(instance.modules)
    service = _service(_entry("guest_hook_router", hooks=("available_actions",)))
    result = service.available_actions(instance, subject_ref="player:hero-1")

    assert result.diagnostics == ()
    assert len(result.actions) == 1
    action = result.actions[0]
    assert action["id"] == STRIKE_ACTION
    assert action["source"] == PACK_NS
    assert action["intent_schema"] == STRIKE_SCHEMA
    assert instance.modules == before


def test_available_actions_rejects_duplicate_and_invalid_schema() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_actions_dup", plugin_id="dup-pack", hooks=("available_actions",)),
        _entry("guest_hook_actions_badschema", plugin_id="schema-pack", hooks=("available_actions",)),
        _entry("guest_hook_actions", plugin_id="good-pack", hooks=("available_actions",)),
    )
    result = service.available_actions(instance, subject_ref="player:hero-1")

    assert [action["id"] for action in result.actions] == [
        "module:good-pack:core-mechanics.strike",
    ]
    assert [(d.code, d.plugin_id) for d in result.diagnostics] == [
        ("mechanics_payload_invalid", "dup-pack"),
        ("mechanics_payload_invalid", "schema-pack"),
    ]


def test_available_actions_rejects_invalid_scope() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", hooks=("available_actions",)))
    error = _error(service.available_actions, instance, subject_ref="player:hero-1", scope="world")
    assert error.code == "mechanics_payload_invalid"


# ------------------------------------------------------------------- resolve


def test_resolve_action_applies_effects_state_and_idempotent_replay() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", hooks=("available_actions", "resolve")))
    log: list[dict] = []

    first = service.resolve_action(
        instance,
        intent=_intent(),
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier(log),
    )
    assert first.replayed is False
    assert first.pack_ns == PACK_NS
    assert first.view == {"note": "struck"}
    assert [effect["op"] for effect in first.effects] == ["deal_damage"]
    assert instance.npcs["goblin"]["hp"] == 4
    slot = instance.modules["mechanics"][PLUGIN][CONTRIB]
    assert slot["scopes"] == {"game": {"counter": 1}}
    assert "act-1" in slot["actions"]
    assert len(log) == 1

    replay = service.resolve_action(
        instance,
        intent=_intent(),
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier(log),
    )
    assert replay.replayed is True
    assert replay.response == first.response
    assert replay.view == first.view
    assert replay.state_digest == first.state_digest
    assert instance.npcs["goblin"]["hp"] == 4
    assert len(log) == 1

    conflict = _error(
        service.resolve_action,
        instance,
        intent=_intent(params={"bonus": 4}),
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier(log),
    )
    assert conflict.code == "mechanics_payload_invalid"
    assert instance.npcs["goblin"]["hp"] == 4


def test_resolve_action_rejects_bad_requests() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", hooks=("available_actions", "resolve")))

    def resolve(intent, **kwargs):
        return service.resolve_action(
            instance,
            intent=intent,
            actor_ref="player:hero-1",
            matrix=MATRIX,
            target_resolver=_resolver,
            effect_applier=_applier([]),
            **kwargs,
        )

    cases = [
        (_intent(action=f"{PACK_NS}.missing"), "not offered"),
        (_intent(params={"bonus": 99}), "above maximum"),
        (_intent(params={"bonus": 2, "extra": 1}), "unknown fields"),
        (_intent(action_id="bad id!"), "action_id"),
        ({"type": "mechanics.action", "action": STRIKE_ACTION, "params": {}}, "action_id"),
        ({**_intent(), "params": [1]}, "params"),
        (_intent(action="not-namespaced"), "module:<plugin>"),
        (_intent(action="module:other-pack:core-mechanics.strike"), "serves this action"),
    ]
    for intent, fragment in cases:
        error = _error(resolve, intent)
        assert error.code == "mechanics_payload_invalid"
        assert fragment in error.detail

    no_resolve_hook = _service(_entry("guest_hook_router", hooks=("available_actions",)))
    error = _error(
        no_resolve_hook.resolve_action,
        instance,
        intent=_intent(),
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier([]),
    )
    assert error.code == "mechanics_payload_invalid"
    assert instance.npcs["goblin"]["hp"] == 7
    assert "mechanics" not in instance.modules


def test_resolve_action_rolls_back_when_applier_rejects() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", hooks=("available_actions", "resolve")))

    def failing_applier(staged, effect):
        raise ValueError("applier refused the effect")

    error = _error(
        service.resolve_action,
        instance,
        intent=_intent(),
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=failing_applier,
    )
    assert error.code == "mechanics_effect_rejected"
    assert instance.npcs["goblin"]["hp"] == 7
    assert "mechanics" not in instance.modules


def test_resolve_action_rng_is_deterministic_for_the_same_saved_seed() -> None:
    from src.engine.modules import ruleset_runtime

    seed_hex = "ab" * 32

    def with_seed() -> GameInstance:
        inst = _instance()
        slot = ruleset_runtime.fresh()
        slot["state"]["dice"] = {"seed": seed_hex}
        inst.modules["ruleset_runtime"] = slot
        return inst

    service = _service(
        _entry(
            "guest_hook_router_rng",
            hooks=("available_actions", "resolve"),
            capabilities=("rng", "state"),
        ),
    )
    first_instance = with_seed()
    second_instance = with_seed()

    outcome_a = service.resolve_action(
        first_instance, intent=_intent(), actor_ref="player:hero-1",
        matrix=MATRIX, target_resolver=_resolver, effect_applier=_applier([]),
    )
    outcome_b = service.resolve_action(
        second_instance, intent=_intent(), actor_ref="player:hero-1",
        matrix=MATRIX, target_resolver=_resolver, effect_applier=_applier([]),
    )

    assert outcome_a.replayed is False
    assert outcome_b.replayed is False
    assert len(outcome_a.rng_receipts) == 1
    assert outcome_a.rng_receipts == outcome_b.rng_receipts
    assert outcome_a.response == outcome_b.response
    assert first_instance.modules["mechanics"][PLUGIN][CONTRIB]["scopes"] == (
        second_instance.modules["mechanics"][PLUGIN][CONTRIB]["scopes"]
    )
    assert first_instance.modules["ruleset_runtime"]["state"]["dice"]["seed"] == seed_hex


# ------------------------------------------------------------------ on_event


def test_dispatch_event_runs_once_per_contribution_and_records_state() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_event", plugin_id="zeta-pack", hooks=("on_event",)),
        _entry("guest_hook_event", plugin_id="alpha-pack", hooks=("on_event",)),
    )
    result = service.dispatch_event(
        instance,
        event_id="ev-1",
        event_type="damage_applied",
        payload={"amount": 3, "source": "engine"},
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier([]),
    )
    assert [item.plugin_id for item in result.outcomes] == ["alpha-pack", "zeta-pack"]
    assert result.diagnostics == ()
    for plugin_id in ("alpha-pack", "zeta-pack"):
        slot = instance.modules["mechanics"][plugin_id][CONTRIB]
        assert slot["scopes"] == {"game": {"seen": 1}}
        assert f"on_event:ev-1:{plugin_id}:{CONTRIB}" in slot["actions"]

    replay = service.dispatch_event(
        instance,
        event_id="ev-1",
        event_type="damage_applied",
        payload={"amount": 3, "source": "engine"},
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier([]),
    )
    assert [item.replayed for item in replay.outcomes] == [True, True]
    assert len(instance.modules["mechanics"]["alpha-pack"][CONTRIB]["actions"]) == 1


def test_dispatch_event_isolates_failures_and_does_not_cascade() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_event_forbidden", plugin_id="alpha-pack", hooks=("on_event",)),
        _entry("guest_hook_event", plugin_id="zeta-pack", hooks=("on_event",)),
    )
    result = service.dispatch_event(
        instance,
        event_id="ev-2",
        event_type="condition_applied",
        payload={"condition": "prone", "source": "engine"},
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier([]),
    )
    assert [item.plugin_id for item in result.outcomes] == ["zeta-pack"]
    assert [(d.code, d.plugin_id, d.hook) for d in result.diagnostics] == [
        ("mechanics_payload_invalid", "alpha-pack", "on_event"),
    ]
    assert "alpha-pack" not in instance.modules.get("mechanics", {})
    actions_before = copy.deepcopy(instance.modules["mechanics"]["zeta-pack"][CONTRIB])

    cascade = service.dispatch_event(
        instance,
        event_id="ev-3",
        event_type="damage_applied",
        payload={"amount": 1, "source": "mechanics"},
        actor_ref="player:hero-1",
        matrix=MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier([]),
    )
    assert cascade.outcomes == ()
    assert cascade.diagnostics == ()
    assert instance.modules["mechanics"]["zeta-pack"][CONTRIB] == actions_before


def test_dispatch_event_validates_event_identity() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_event", hooks=("on_event",)))
    for bad_id in ("", None, "x" * 129):
        error = _error(
            service.dispatch_event,
            instance,
            event_id=bad_id,
            event_type="damage_applied",
            payload={},
            actor_ref="player:hero-1",
            matrix=MATRIX,
            target_resolver=_resolver,
        )
        assert error.code == "mechanics_payload_invalid"
    error = _error(
        service.dispatch_event,
        instance,
        event_id="ev-x",
        event_type="damage_applied",
        payload={},
        actor_ref="nobody",
        matrix=MATRIX,
        target_resolver=_resolver,
    )
    assert error.code == "mechanics_payload_invalid"


# ------------------------------------------------------------- catalog source


def test_service_can_be_built_from_a_catalog_provider(tmp_path) -> None:
    source = MechanicsSource(
        plugin_id="example-pack",
        directory=FIXTURES,
        manifest={},
        enabled=False,
    )
    calls = {"count": 0}

    def provider() -> MechanicsCatalog:
        calls["count"] += 1
        return MechanicsCatalog.from_sources([source])

    service = MechanicsHookService(provider)
    result = service.derive_overlay(_instance(), subject_ref="player:hero-1")
    assert result.derived == {}
    assert calls["count"] == 1


def test_action_request_digest_is_hook_and_action_scoped() -> None:
    base = dict(
        hook="resolve",
        plugin_id=PLUGIN,
        contribution_id=CONTRIB,
        actor_ref="player:hero-1",
        action_id="act-1",
        round_number=1,
        turn_index=0,
        input_payload={"intent": {"type": "mechanics.action"}},
    )
    digest = action_request_digest(**base)
    assert digest.startswith("sha256:")
    assert digest != action_request_digest(**{**base, "input_payload": {"intent": {"type": "other"}}})
    assert digest == action_request_digest(**base)
    assert MechanicsContribution(
        plugin_id=PLUGIN, contribution_id=CONTRIB,
    ).plugin_id == PLUGIN
