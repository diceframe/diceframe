"""WebUI mechanics hook integration tests (L3c): overlay + staged action runner."""

from __future__ import annotations

import asyncio
import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.plugin_host.mechanics import (
    EffectMatrix,
    MechanicsActionAdmission,
    MechanicsCatalog,
    MechanicsCatalogEntry,
    MechanicsHookService,
    check_effect_fields,
)
from src.webui.services.ruleset_gameplay import mechanics_response_overlay
from src.webui.services.ruleset_transactions import execute_mechanics_action_transaction

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
PLUGIN = "example-pack"
CONTRIB = "core-mechanics"
PACK_NS = f"module:{PLUGIN}:{CONTRIB}"


def _entry(name: str, hooks: tuple[str, ...]) -> MechanicsCatalogEntry:
    guest = (FIXTURES / f"{name}.wasm").read_bytes()
    return MechanicsCatalogEntry(
        plugin_id=PLUGIN,
        contribution_id=CONTRIB,
        version="1.0.0",
        digest="sha256:" + hashlib.sha256(guest).hexdigest(),
        hooks=hooks,
        capabilities=("rng", "state"),
        state_schema_version=1,
        limits={},
        directory=FIXTURES,
        entry_path=FIXTURES / f"{name}.wasm",
        guest=guest,
    )


def _service(*entries: MechanicsCatalogEntry) -> MechanicsHookService:
    return MechanicsHookService(MechanicsCatalog(entries=tuple(entries)))


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_webui")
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


class _TestBinding:
    runtime_id = "core:test"

    def matrix(self) -> EffectMatrix:
        return EffectMatrix(
            runtime_id="core:test",
            validators={"deal_damage": _validate_amount, "heal": _validate_amount},
        )

    def effect_applier(self):
        def apply(staged, effect):
            if effect["op"] == "deal_damage":
                staged.npcs["goblin"]["hp"] -= effect["amount"]
            elif effect["op"] == "heal":
                staged.npcs["ally"]["hp"] += effect["amount"]

        return apply

    def target_resolver(self, instance, *, actor_ref="", viewer_is_gm=False):
        def resolve(ref) -> bool:
            return ref.kind == "npc" and ref.id in {"goblin", "ally"}

        return resolve

    def admit_action(self, instance, *, requester_id, requester_is_gm):
        return MechanicsActionAdmission(actor_ref=f"player:{requester_id}")

    def combat_indices(self, instance):
        return 1, 0


RUNTIME = SimpleNamespace(runtime_id="core:test")


def _intent(action_id: str = "act-web-1", params: dict | None = None) -> dict:
    return {
        "type": "mechanics.action",
        "action": f"{PACK_NS}.strike",
        "action_id": action_id,
        "params": {"bonus": 2} if params is None else params,
    }


async def _run(
    instance: GameInstance,
    service: MechanicsHookService,
    intent: dict,
    *,
    preflight=None,
    save=None,
) -> tuple[object, list]:
    saved: list = []

    async def default_preflight():
        return None

    async def default_save(target):
        saved.append(copy.deepcopy(target.to_dict()))

    outcome = await execute_mechanics_action_transaction(
        instance,
        RUNTIME,
        intent,
        effective_requester="hero-1",
        requester_is_gm=False,
        preflight=preflight or default_preflight,
        save_instance=save or default_save,
        mechanics=service,
        binding=_TestBinding(),
    )
    return outcome, saved


# ------------------------------------------------------------------ overlay


def test_mechanics_response_overlay_adds_derived_and_actions() -> None:
    instance = _instance()
    service = _service(
        _entry("guest_hook_derive", ("derive",)),
        _entry("guest_hook_actions", ("available_actions",)),
    )
    dependencies = SimpleNamespace(mechanics=service, mechanics_binding=None)
    overlay = mechanics_response_overlay(dependencies, instance, "hero-1", False)

    assert overlay["mechanics_derived"] == {f"{PACK_NS}.bonus": 2}
    assert [item["id"] for item in overlay["mechanics_actions"]] == [
        f"{PACK_NS}.strike",
    ]
    assert overlay["mechanics_actions"][0]["source"] == PACK_NS
    assert "mechanics" not in instance.modules


def test_mechanics_response_overlay_is_empty_without_service_or_seat() -> None:
    instance = _instance()
    no_service = SimpleNamespace(mechanics=None, mechanics_binding=None)
    assert mechanics_response_overlay(no_service, instance, "hero-1", False) == {}

    service = _service(_entry("guest_hook_derive", ("derive",)))
    dependencies = SimpleNamespace(mechanics=service, mechanics_binding=None)
    assert mechanics_response_overlay(dependencies, instance, "", False) == {}
    assert mechanics_response_overlay(dependencies, instance, "absent", False) == {}


# ------------------------------------------------------------- action runner


def test_mechanics_action_transaction_commits_and_replays() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", ("available_actions", "resolve")))
    intent = _intent()

    outcome, saved = asyncio.run(_run(instance, service, intent))
    assert outcome.ok is True
    assert outcome.committed is True
    assert outcome.applied is True
    assert outcome.result["mechanics"]["pack_ns"] == PACK_NS
    assert outcome.result["mechanics"]["effects"] == [
        {
            "amount": 3,
            "op": "deal_damage",
            "target": {"source": f"module:{PLUGIN}", "kind": "npc", "id": "goblin"},
        },
    ]
    # Raw resolve views are not echoed by the submit boundary (L4 projects
    # validated views through /views only).
    assert outcome.result["mechanics"]["view"] is None
    assert instance.npcs["goblin"]["hp"] == 4
    assert len(saved) == 1
    slot = instance.modules["mechanics"][PLUGIN][CONTRIB]
    assert slot["scopes"] == {"game": {"counter": 1}}

    replay, saved_again = asyncio.run(_run(instance, service, copy.deepcopy(intent)))
    assert replay.ok is True
    assert replay.committed is False
    assert replay.replayed is True
    assert replay.result["mechanics"]["view"] is None
    assert instance.npcs["goblin"]["hp"] == 4
    assert len(saved_again) == 0


def test_mechanics_action_transaction_rejection_leaves_state_untouched() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", ("available_actions", "resolve")))
    before = copy.deepcopy(instance.to_dict())

    outcome, saved = asyncio.run(_run(instance, service, _intent(params={"bonus": 99})))
    assert outcome.ok is False
    assert outcome.committed is False
    assert outcome.error["error_code"] == "mechanics_payload_invalid"
    assert saved == []
    assert instance.to_dict() == before


def test_mechanics_action_transaction_preflight_error_prevents_planning() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", ("available_actions", "resolve")))

    async def refusing():
        return {"ok": False, "error_code": "player_not_in_game", "code": "player_not_in_game", "error": "x"}

    outcome, saved = asyncio.run(_run(instance, service, _intent(), preflight=refusing))
    assert outcome.ok is False
    assert outcome.error["error_code"] == "player_not_in_game"
    assert saved == []
    assert "mechanics" not in instance.modules


def test_mechanics_action_replay_does_not_require_the_action_offer(monkeypatch) -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", ("available_actions", "resolve")))
    intent = _intent()

    first, _ = asyncio.run(_run(instance, service, intent))
    assert first.ok is True and first.applied is True

    def refuse_offer(*args, **kwargs):
        raise AssertionError("available_actions must not run for a recorded action_id")

    monkeypatch.setattr(service, "_available_actions_from", refuse_offer)
    replay, saved = asyncio.run(_run(instance, service, copy.deepcopy(intent)))
    assert replay.ok is True
    assert replay.replayed is True
    assert saved == []


def test_mechanics_action_transaction_rejected_by_admission() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", ("available_actions", "resolve")))
    before = copy.deepcopy(instance.to_dict())

    class _RefusingBinding(_TestBinding):
        def admit_action(self, instance, *, requester_id, requester_is_gm):
            return MechanicsActionAdmission(
                error_code="mechanics_actor_unavailable",
                error_detail="subject entity was not found",
            )

    saved: list = []

    async def default_save(target):
        saved.append(target)

    outcome = asyncio.run(execute_mechanics_action_transaction(
        instance,
        RUNTIME,
        _intent(),
        effective_requester="hero-1",
        requester_is_gm=False,
        preflight=lambda: _async_none(),
        save_instance=default_save,
        mechanics=service,
        binding=_RefusingBinding(),
    ))
    assert outcome.ok is False
    assert outcome.error["error_code"] == "mechanics_actor_unavailable"
    assert saved == []
    assert instance.to_dict() == before


async def _async_none():
    return None


def test_mechanics_action_transaction_rolls_back_when_save_fails() -> None:
    instance = _instance()
    service = _service(_entry("guest_hook_router", ("available_actions", "resolve")))
    before = copy.deepcopy(instance.to_dict())

    async def broken_save(target):
        raise RuntimeError("disk full")

    with pytest.raises(RuntimeError):
        asyncio.run(_run(instance, service, _intent(), save=broken_save))
    assert instance.to_dict() == before


def test_mechanics_overlay_receives_forked_snapshot_without_holding_lock(monkeypatch) -> None:
    from types import SimpleNamespace
    from src.webui.services import ruleset_gameplay

    instance = _instance()
    instance.modules["ruleset_runtime"]["binding"] = {"id": RUNTIME.runtime_id}
    seen: list[tuple[bool, bool]] = []

    def fake_overlay(deps, target, requester_id, requester_is_gm):
        seen.append((target is instance, instance._lock.locked()))
        return {"mechanics_derived": {"demo.ok": 1}, "mechanics_actions": []}

    monkeypatch.setattr(ruleset_gameplay, "mechanics_response_overlay", fake_overlay)
    monkeypatch.setattr(
        ruleset_gameplay,
        "_ensure_compatible_adventure_binding",
        lambda *a, **kw: _async_none(),
    )

    class _DummyRuntime:
        runtime_id = RUNTIME.runtime_id
        capabilities = SimpleNamespace(authoritative_intents=True)

        def gameplay_view(self, inst, requester_id, requester_is_gm):
            return {"ok": True}

        def available_intents(self, inst, requester_id):
            return []

    class _DummyRegistry:
        def resolve(self, template):
            return _DummyRuntime()

        def describe(self, template):
            return SimpleNamespace(to_dict=lambda: {"runtime_id": RUNTIME.runtime_id})

    rule = SimpleNamespace(rule_id="rule-1", template="dnd2024")
    deps = ruleset_gameplay.RulesetGameplayDependencies(
        get_instance=lambda key: instance,
        parse_game_key=lambda key: instance.game_key,
        load_rule_for_game=lambda inst: rule,
        ruleset_registry=_DummyRegistry(),  # type: ignore[arg-type]
        resolve_adventure_binding=lambda *a, **kw: {},
        save_instance=lambda inst: _async_none(),
        apply_memory_delta=None,
        mechanics=object(),
    )

    resp1 = asyncio.run(ruleset_gameplay._response_for_live_instance(
        deps, rule, _DummyRuntime(), instance, "hero-1", requester_is_gm=False,
    ))
    assert resp1["mechanics_derived"] == {"demo.ok": 1}

    resp2 = asyncio.run(ruleset_gameplay.available_actions(
        deps, "|".join(instance.game_key), "hero-1", requester_is_gm=False,
    ))
    assert resp2["ok"] is True, resp2
    assert resp2["mechanics_derived"] == {"demo.ok": 1}
    assert seen == [(False, False), (False, False)]
