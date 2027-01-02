"""C06: B04 hardening (L-1..L-4), stable idempotency replay (V27), D18 timeline (V28, V18)."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest

from aiohttp.test_utils import TestClient, TestServer

from src.engine import turn_control as generic_tc
from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control
from src.migrations.instance import rebind_imported_game_state_payload
from src.engine.persistence import import_save_zip
from src.webui import turn_control_api
from src.webui.services import ruleset_gameplay
from tests.test_decision_turn_control import _order_turns
from test_dnd2024_turn_control_http import (
    _AI1,
    _G1,
    _G2,
    _GM,
    _build_fixture,
    _fences,
    _state_version,
    _takeover,
    _turn_ctx,
    _url,
)


def _timeline_id_of(instance: GameInstance) -> str | None:
    slot = (instance.modules or {}).get("decision_turn_control") or {}
    tl = slot.get("timeline") if isinstance(slot, dict) else None
    return str(tl["timeline_id"]) if isinstance(tl, dict) and tl.get("timeline_id") else None


def _turn_intent(tc: dict[str, Any], itype: str, ikey: str, **extra: Any) -> dict[str, Any]:
    return {
        "type": itype,
        "actor_id": tc.get("actor_ref") or _G1,
        "intent_id": f"intent-{ikey}",
        "idempotency_key": ikey,
        "expected_version": int(tc["combat_revision"]),
        **({"timeline_id": tc["timeline_id"]} if tc.get("timeline_id") else {}),
        **_fences(tc),
        **extra,
    }


# ---------------------------------------------------------------------------
# L-1: non-GM forged session_id cannot switch routing branch
# ---------------------------------------------------------------------------


def test_c06_l1_should_bypass_hosted_requires_gm_for_session_or_key(tmp_path: Path) -> None:
    runtime, engine, instance, _, _ = _build_fixture(tmp_path)
    intent = {"type": "end_turn", "actor_id": _AI1, "session_id": "spoofed-token"}
    assert turn_control_api.should_bypass_hosted(runtime, instance, intent, False) is False
    assert turn_control_api.should_bypass_hosted(runtime, instance, intent, True) is False  # unconfigured scope


@pytest.mark.asyncio
async def test_c06_l1_non_gm_forged_session_http_routes_like_no_session(tmp_path: Path, monkeypatch: Any) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path, seat_runtime=object())
    set_control(instance, "ai1", "human")
    _order_turns(engine, instance, [_AI1, _G1, _G2, _GM])

    hosted_calls: list[dict[str, Any]] = []

    async def _fake_hosted(*args: Any, **kwargs: Any) -> dict[str, Any]:
        hosted_calls.append(dict(kwargs.get("initial_intent") or {}))
        return {
            "ok": True, "committed": False, "applied": False,
            "result": {"applied": False, "replayed": False},
        }

    monkeypatch.setattr(ruleset_gameplay.hosted_combat, "plan_and_commit", _fake_hosted)
    ver = _state_version(instance)
    async with TestClient(TestServer(_app_for_c06(registry, api))) as client:
        for suffix, extra in (("plain", {}), ("spoof", {"session_id": "any-spoofed-token"})):
            r = await client.post(
                _url(instance, "/intents"),
                json={
                    "type": "end_turn", "actor_id": _AI1,
                    "intent_id": f"l1-{suffix}", "expected_version": ver, **extra,
                },
                headers={"X-Test-User": "ai1"},
            )
            body = await r.json()
            assert body.get("ok") is True, body
    assert len(hosted_calls) == 2, "forged session_id must not bypass hosted planner for non-GM"
    assert _state_version(instance) == ver


def _app_for_c06(registry: GameRegistry, api: Any):
    from test_dnd2024_turn_control_http import _app_for

    return _app_for(registry, api)


# ---------------------------------------------------------------------------
# L-2 / L-3: JSON error normalization + shared preflight
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c06_l2_restore_errors_are_json_and_do_not_leak_exception_text(tmp_path: Path, monkeypatch: Any) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    async with TestClient(TestServer(_app_for_c06(registry, api))) as client:
        await _takeover(client, instance)

        def _broken_ladder(*args: Any, **kwargs: Any) -> Any:
            raise ValueError("simulated ladder failure SECRET_TOKEN_123")

        monkeypatch.setattr(turn_control_api, "advance_automatic_intents", _broken_ladder)
        ver = _state_version(instance)
        modules_before = json.dumps(instance.modules, sort_keys=True, default=str)
        r = await client.post(
            _url(instance, "/turn-control"),
            json={"action": "restore_for_turn", "actor_ref": _G1},
            headers={"X-Test-User": "gm"},
        )
        assert r.content_type == "application/json", await r.text()
        body = await r.json()
        assert r.status in (400, 409, 422) and body.get("ok") is False, (r.status, body)
        assert isinstance(body.get("error_code"), str) and body["error_code"].islower()
        assert "SECRET_TOKEN_123" not in json.dumps(body)
        assert _state_version(instance) == ver
        assert json.dumps(instance.modules, sort_keys=True, default=str) == modules_before

        monkeypatch.undo()

        async def _failing_save(inst: Any) -> None:
            raise RuntimeError("disk full SECRET_DISK_PATH_456")

        api._gameplay_dependencies = replace(api._gameplay_dependencies, save_instance=_failing_save)
        r2 = await client.post(
            _url(instance, "/turn-control"),
            json={"action": "restore_persistent", "actor_ref": _G1},
            headers={"X-Test-User": "gm"},
        )
        assert r2.content_type == "application/json", await r2.text()
        body2 = await r2.json()
        assert r2.status in (400, 409, 422) and body2.get("ok") is False, (r2.status, body2)
        assert "SECRET_DISK_PATH_456" not in json.dumps(body2)
        assert _state_version(instance) == ver
        assert json.dumps(instance.modules, sort_keys=True, default=str) == modules_before


@pytest.mark.asyncio
async def test_c06_l3_turn_control_runs_shared_preflight_seat_hook(tmp_path: Path, monkeypatch: Any) -> None:
    from src.engine import module_hooks

    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    seen: list[str] = []
    original_run = module_hooks.run

    def _spy_run(hook: str, *args: Any, **kwargs: Any) -> Any:
        if hook == module_hooks.SEAT_PREFLIGHT:
            seen.append(hook)
        return original_run(hook, *args, **kwargs)

    monkeypatch.setattr(module_hooks, "run", _spy_run)
    async with TestClient(TestServer(_app_for_c06(registry, api))) as client:
        body = await _takeover(client, instance)
        assert _turn_ctx(body)["can_control"] is True
    assert seen, "turn-control preflight must run SEAT_PREFLIGHT like submit_intent"


# ---------------------------------------------------------------------------
# L-4 / V27: stable idempotency_key + receipt refetch under current authority
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c06_v27_same_key_refetch_after_handoff_and_viewer_permission(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    async with TestClient(TestServer(_app_for_c06(registry, api))) as client:
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        tl = tc.get("timeline_id")
        assert isinstance(tl, str) and tl

        # Segment 1: end_turn hands off to rules_auto G2 which advances to PC (can_control False).
        end_payload = _turn_intent(tc, "end_turn", "ikey-end-turn-1")
        r1 = await client.post(_url(instance, "/intents"), json=end_payload, headers={"X-Test-User": "gm"})
        b1 = await r1.json()
        assert r1.status == 200 and b1.get("ok") is True, b1
        from src.rulesets.dnd2024.combat.turn_control import encounter_scope_id

        ctrl = generic_tc.read_control(instance, encounter_scope_id(instance)) or {}
        receipt_ref = next(
            str(s["receipt_ref"])
            for s in reversed(ctrl.get("recent_sessions") or [])
            if s.get("receipt_ref") and s.get("actor_ref") == _G1
        )
        assert receipt_ref
        ver_after = _state_version(instance)
        ledger_len = len(ruleset_runtime.event_ledger(instance))

        # Simulate lost response: retry the exact original operation with the same key and fences.
        r2 = await client.post(_url(instance, "/intents"), json=end_payload, headers={"X-Test-User": "gm"})
        b2 = await r2.json()
        assert r2.status == 200 and b2.get("ok") is True, b2
        res2 = b2.get("result") or {}
        assert res2.get("replayed") is True, res2
        assert res2.get("receipt_ref") == receipt_ref
        rebuilt = res2.get("outcome_receipt")
        assert isinstance(rebuilt, dict) and rebuilt.get("receipt_ref") == receipt_ref
        assert rebuilt.get("ledger_confirmed") is True
        assert rebuilt.get("actor_id") == _G1 and rebuilt.get("intent_type") == "end_turn"
        assert _state_version(instance) == ver_after
        assert len(ruleset_runtime.event_ledger(instance)) == ledger_len

        # Same key with different operation content must NOT replay or commit.
        conflict_payload = {**end_payload, "type": "dodge"}
        rc = await client.post(_url(instance, "/intents"), json=conflict_payload, headers={"X-Test-User": "gm"})
        bc = await rc.json()
        assert bc.get("ok") is False and rc.status != 200
        assert _state_version(instance) == ver_after

        # Non-GM retry presenting GM's idempotency key must never get managed receipt details.
        rn = await client.post(_url(instance, "/intents"), json=end_payload, headers={"X-Test-User": "ai1"})
        bn = await rn.json()
        assert rn.status != 200 and bn.get("ok") is False
        assert "outcome_receipt" not in json.dumps(bn) or (bn.get("result") or {}).get("outcome_receipt") is None


@pytest.mark.asyncio
async def test_c06_v27_late_proposal_after_takeover_never_replays(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    async with TestClient(TestServer(_app_for_c06(registry, api))) as client:
        tc = _turn_ctx(await _takeover(client, instance))
        epoch_before = tc["controller_epoch"]
        dodge = _turn_intent(tc, "dodge", "ikey-dodge-before-takeover")
        r1 = await client.post(_url(instance, "/intents"), json=dodge, headers={"X-Test-User": "gm"})
        assert r1.status == 200 and (await r1.json()).get("ok") is True

        # New takeover bumps controller_epoch.
        tc2 = _turn_ctx(await _takeover(client, instance, _G1))
        assert int(tc2["controller_epoch"]) > int(epoch_before)
        ver_after = _state_version(instance)
        ledger_len = len(ruleset_runtime.event_ledger(instance))

        r2 = await client.post(_url(instance, "/intents"), json=dodge, headers={"X-Test-User": "gm"})
        b2 = await r2.json()
        assert r2.status != 200 and b2.get("ok") is False, b2
        assert (b2.get("result") or {}).get("replayed") is not True
        assert _state_version(instance) == ver_after
        assert len(ruleset_runtime.event_ledger(instance)) == ledger_len


# ---------------------------------------------------------------------------
# D18 / V28: timeline identity survives restart, rotates on rollback/import
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c06_v28_restart_preserves_timeline_and_non_gm_redaction(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    async with TestClient(TestServer(_app_for_c06(registry, api))) as client:
        tc = _turn_ctx(await _takeover(client, instance))
        tl = tc.get("timeline_id")
        assert isinstance(tl, str) and tl

        # Non-GM read of available-actions redacts timeline_id.
        ra = await client.get(_url(instance, "/available-actions"), headers={"X-Test-User": "ai1"})
        assert ra.status == 200
        ga = (await ra.json()).get("gameplay") or {}
        tca = ga.get("turn_control") or {}
        assert tca.get("timeline_id") is None
        assert tca.get("can_control") is False
        assert tca.get("outcome_receipt") is None and tca.get("latest_receipt") is None

    # Direct serialization round-trip (from_dict) preserves timeline and active session.
    reloaded = GameInstance.from_dict(instance.to_dict())
    assert _timeline_id_of(reloaded) == tl
    assert bridge_ctx_can_control(runtime, reloaded) is True

    # Real disk save + fresh registry load preserves timeline.
    await registry.save(instance)
    reg2 = GameRegistry(registry.save_dir)
    loaded = await reg2.load(instance.game_key)
    assert loaded is not None
    assert _timeline_id_of(loaded) == tl


def bridge_ctx_can_control(runtime: Any, instance: GameInstance) -> bool:
    return runtime.turn_control_context(instance, "gm", True).get("can_control") is True


@pytest.mark.asyncio
async def test_c06_v28_rollback_rotates_timeline_and_rejects_old_writes(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    async with TestClient(TestServer(_app_for_c06(registry, api))) as client:
        tc = _turn_ctx(await _takeover(client, instance))
        old_tl = tc.get("timeline_id")
        old_session = tc["decision_session_id"]
        assert isinstance(old_tl, str) and old_tl

        # Give the instance a rollback-able round log entry, then run real rollback.
        instance.log.append({"round": 1, "content": "round before combat"})
        await instance.rollback_last_round()

        new_tl = _timeline_id_of(instance)
        assert isinstance(new_tl, str) and new_tl and new_tl != old_tl
        new_tc = _turn_ctx(await _takeover(client, instance, _G1))
        assert new_tc.get("timeline_id") == new_tl
        assert new_tc["decision_session_id"] != old_session

        # Old timeline_id in a submission must fail closed with timeline_mismatch.
        ver = _state_version(instance)
        bad = _turn_intent(new_tc, "dodge", "ikey-old-timeline-1")
        bad["timeline_id"] = old_tl
        r = await client.post(_url(instance, "/intents"), json=bad, headers={"X-Test-User": "gm"})
        body = await r.json()
        assert r.status != 200 and body.get("ok") is False, body
        assert body.get("code") == "timeline_mismatch", body
        assert _state_version(instance) == ver

        # Non-managed type with stale timeline_id is also refused.
        bad2 = {"type": "end_turn", "actor_id": _G1, "timeline_id": old_tl, "intent_id": "old-tl-2", "expected_version": ver}
        r2 = await client.post(_url(instance, "/intents"), json=bad2, headers={"X-Test-User": "gm"})
        b2 = await r2.json()
        assert b2.get("ok") is False and b2.get("code") == "timeline_mismatch", b2
        assert _state_version(instance) == ver


@pytest.mark.asyncio
async def test_c06_v28_import_and_copy_rotate_timeline(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    await registry.save(instance)
    # Configure control first so there is a timeline before import/copy.
    from src.rulesets.dnd2024.combat import turn_control as bridge
    bridge.configure_enemy_mode(instance, engine, actor_ref=_G1, mode="human")
    old_tl = _timeline_id_of(instance)
    assert isinstance(old_tl, str) and old_tl
    await registry.save(instance)

    payload = rebind_imported_game_state_payload(
        instance.to_dict(), game_key=("web", "copied-c06", "web_bot"), run_id="run_imported_c06",
    )
    slot = payload["modules"]["decision_turn_control"]
    assert slot["timeline"]["timeline_id"] != old_tl

    # Full import_save_zip path produces a new live instance with a distinct timeline_id.
    raw = io.BytesIO()
    with ZipFile(raw, "w") as zf:
        zf.writestr("state.json", json.dumps(instance.to_dict(), ensure_ascii=False))
    result = await import_save_zip(registry, raw.getvalue())
    assert result.get("ok") is True, result
    new_key = tuple(result["game_key"])
    imported = registry.get(new_key)
    assert imported is not None
    assert _timeline_id_of(imported) not in (None, old_tl)


@pytest.mark.asyncio
async def test_c06_l3_turn_control_preflight_refusal_blocks_write(tmp_path: Path, monkeypatch: Any) -> None:
    from src.webui import gameplay_preflight

    runtime, engine, instance, registry, api = _build_fixture(tmp_path)

    async def _deny_binding(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"ok": False, "code": "adventure_binding_denied", "error_code": "adventure_binding_denied", "error": "denied"}

    monkeypatch.setattr(gameplay_preflight, "ensure_compatible_adventure_binding", _deny_binding)
    async with TestClient(TestServer(_app_for_c06(registry, api))) as client:
        ver = _state_version(instance)
        r = await client.post(
            _url(instance, "/turn-control"),
            json={"action": "takeover", "actor_ref": _G1},
            headers={"X-Test-User": "gm"},
        )
        body = await r.json()
        assert r.status == 422 and body.get("ok") is False, (r.status, body)
        assert _state_version(instance) == ver
        assert generic_tc.read_entry(instance, bridge_scope_of(instance)) is None


def bridge_scope_of(instance: GameInstance) -> str:
    from src.rulesets.dnd2024.combat.turn_control import encounter_scope_id

    return encounter_scope_id(instance)
