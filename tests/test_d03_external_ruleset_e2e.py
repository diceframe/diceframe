"""D03: real stdio subprocess end-to-end tests for external ruleset extensions.

Two independent rooms share one real external ``community:tide`` stdio process:
- Room A explicitly selects the ``tide-manual`` content pack (``tide_art``);
- Room B runs the same external runtime without selecting ``tide-manual``.

No in-process transport mocks are used: the subprocess owns an in-memory
handle table keyed by ``(handle, game_scope)`` that vanishes on process kill/
restart, proving stale handles cannot survive restarts or cross rooms.
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any
import zipfile

import pytest

from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.plugin_host.host import PluginHost
from src.rulesets.external_types import DefinitionAuthorization
from src.rulesets.plugin_runtime_source import PluginRulesetRuntimeSource
from src.rulesets.registry import RulesetRuntimeRegistry
from src.rulesets.runtime_probe import RuntimeProbeError
from src.webui.services import ruleset_builder

TIDE_RT = "community:tide"
TIDE_RULE = "tide_manual"
TIDE_KIND = "tide_art"
TIDE_PACK = "tide-manual"
TIDE_OK_ID = "tide_art_riqao"
TIDE_BAD_ID = "tide_art_corrupt"

_TIDE_E2E_SERVER = '''
import json
import os
import sys
import time
import uuid

RUNTIME_ID = "community:tide"
RUNTIME_VERSION = 1
CONTRACT_VERSION = 1
BOOT_ID = "%d-%s" % (os.getpid(), uuid.uuid4().hex[:8])
CONTEXTS = {}


def _check_ctx(payload):
    ctx = payload.get("extension_context")
    if ctx is None:
        return None
    if not isinstance(ctx, dict):
        raise ValueError("invalid extension_context")
    handle = ctx.get("handle")
    game_scope = ctx.get("game_scope")
    stored = CONTEXTS.get(handle)
    if stored is None or stored["game_scope"] != game_scope:
        raise ValueError("stale or cross-game extension handle")
    return stored


def _state(payload):
    inst = payload.get("instance") or {}
    return ((inst.get("modules") or {}).get("ruleset_runtime") or {}).get("state") or {}


def handle(op, payload):
    if op == "describe_experience":
        return {"id": RUNTIME_ID, "name": "Tide", "boot_id": BOOT_ID, "locale": payload.get("locale", "")}
    if op == "game_binding":
        rule = payload.get("rule") or {}
        return {
            "rule_id": rule.get("rule_id") or "",
            "runtime_id": RUNTIME_ID,
            "runtime_version": RUNTIME_VERSION,
            "contract_version": CONTRACT_VERSION,
            "content_version": "1.0.0",
            "state_schema_version": 1,
        }
    if op == "negotiate_extension_types":
        return {
            "runtime_id": RUNTIME_ID,
            "runtime_version": RUNTIME_VERSION,
            "contract_version": CONTRACT_VERSION,
            "supported": True,
            "kinds": [{"kind": "tide_art", "schema_version": 1, "max_records": 16, "max_record_bytes": 4096}],
        }
    if op == "validate_definitions":
        accepted = []
        diags = []
        for rec in payload.get("records") or []:
            data = rec.get("data") or {}
            cost = data.get("tide_cost")
            if isinstance(cost, int) and not isinstance(cost, bool) and cost >= 1:
                accepted.append(rec["id"])
            else:
                diags.append({"code": "invalid_cost", "message": "tide_cost must be positive int", "record_id": rec["id"]})
        return {
            "runtime_id": RUNTIME_ID,
            "runtime_version": RUNTIME_VERSION,
            "ok": len(diags) == 0,
            "accepted_ids": accepted,
            "diagnostics": diags,
        }
    if op == "prepare_extension_context":
        game_scope = str(payload.get("game_scope") or "")
        digest = str(payload.get("content_digest") or "")
        records = list(payload.get("records") or [])
        if not game_scope or not digest:
            raise ValueError("missing context scope or digest")
        h = "ctx-" + uuid.uuid4().hex[:16]
        CONTEXTS[h] = {
            "game_scope": game_scope,
            "content_digest": digest,
            "records": {r["id"]: r for r in records if isinstance(r, dict) and r.get("id")},
            "boot_id": BOOT_ID,
        }
        return {
            "runtime_id": RUNTIME_ID,
            "runtime_version": RUNTIME_VERSION,
            "game_scope": game_scope,
            "content_digest": digest,
            "handle": h,
        }
    if op == "release_extension_context":
        h = str(payload.get("handle") or "")
        game_scope = str(payload.get("game_scope") or "")
        stored = CONTEXTS.get(h)
        if stored is not None and stored["game_scope"] == game_scope:
            CONTEXTS.pop(h, None)
            return {"released": True}
        return {"released": False}
    if op == "builder_choices":
        ctx = _check_ctx(payload)
        options = []
        if ctx is not None:
            for rec in sorted(ctx["records"].values(), key=lambda r: r["id"]):
                options.append({"id": rec["id"], "name": (rec.get("data") or {}).get("name") or rec["id"]})
        return {
            "boot_id": BOOT_ID,
            "fields": [
                {"id": "name", "type": "string", "label": "Name"},
                {"id": "tide_art", "type": "tide_art", "label": "Tide art", "options": options},
            ],
        }
    if op == "validate_character":
        ctx = _check_ctx(payload)
        draft = payload.get("draft") or {}
        errors = []
        if not str(draft.get("name") or "").strip():
            errors.append("name is required")
        art = draft.get("tide_art")
        if art:
            allowed = set(ctx["records"]) if ctx is not None else set()
            if art not in allowed:
                errors.append("unknown tide_art ref: %s" % art)
        return errors
    if op == "derive_character":
        ctx = _check_ctx(payload)
        draft = payload.get("draft") or {}
        art = draft.get("tide_art")
        cost = ((ctx["records"].get(art) or {}).get("data") or {}).get("tide_cost", 0) if (ctx and art) else 0
        return {"name": draft.get("name") or "", "tide_art": art, "tide_cost": cost, "tide_energy": 5}
    if op == "finalize_character":
        ctx = _check_ctx(payload)
        draft = payload.get("draft") or {}
        art = draft.get("tide_art")
        cost = ((ctx["records"].get(art) or {}).get("data") or {}).get("tide_cost", 0) if (ctx and art) else 0
        return {"name": draft.get("name") or "", "tide_art": art, "tide_cost": cost, "tide_energy": 5, "finalized": True}
    if op == "resolve_intent":
        ctx = _check_ctx(payload)
        intent = payload.get("intent") or {}
        if intent.get("type") == "tide.hang":
            time.sleep(5)
            return {"ok": True}
        art = intent.get("tide_art")
        if intent.get("type") == "tide.cast":
            allowed = set(ctx["records"]) if ctx is not None else set()
            if art not in allowed:
                return {"ok": False, "error": "tide_art not available in this room"}
            cost = ((ctx["records"].get(art) or {}).get("data") or {}).get("tide_cost", 1)
            state = _state(payload)
            version = int(state.get("version") or 0)
            energy = int(state.get("tide_energy", 5))
            if energy < cost:
                return {"ok": False, "error": "insufficient tide energy"}
            return {
                "ok": True,
                "event_batch": {
                    "batch_id": "tide-batch-%d" % (version + 1),
                    "intent_id": intent.get("intent_id"),
                    "expected_version": version,
                    "result_version": version + 1,
                    "events": [{"type": "tide.cast", "tide_art": art, "cost": cost, "boot_id": BOOT_ID}],
                },
            }
        return {"ok": False, "error": "unsupported intent"}
    if op == "apply_event_batch":
        inst = payload.get("instance") or {}
        slot = (inst.get("modules") or {}).get("ruleset_runtime") or {}
        state = dict(slot.get("state") or {})
        ledger = list(slot.get("event_ledger") or [])
        batch = payload.get("batch") or {}
        if any(row.get("batch_id") == batch.get("batch_id") for row in ledger):
            return {"ok": True, "applied": False, "replayed": True, "state": state, "event_ledger": ledger}
        cost = sum(int(e.get("cost") or 0) for e in (batch.get("events") or []))
        state["version"] = int(batch.get("result_version") or (int(state.get("version") or 0) + 1))
        state["tide_energy"] = int(state.get("tide_energy", 5)) - cost
        return {
            "ok": True,
            "applied": True,
            "gm_secret_tide_omen": "abyss-awakens",
            "boot_id": BOOT_ID,
            "state": state,
            "event_ledger": [*ledger, batch],
        }
    if op == "project_intent_result":
        res = payload.get("result") if isinstance(payload.get("result"), dict) else {}
        if payload.get("viewer_is_gm"):
            return res
        return {k: res[k] for k in ("ok", "applied", "replayed") if k in res}
    if op == "memory_deltas_from_event_batch":
        return []
    raise ValueError("unsupported operation: %s" % op)


def main():
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        req = json.loads(raw)
        try:
            res = handle(str(req.get("operation")), req.get("payload") or {})
            out = {"request_id": req.get("request_id"), "ok": True, "result": res}
        except Exception as exc:
            out = {"request_id": req.get("request_id"), "ok": False, "error": str(exc)}
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
'''


def _pack_tide_content(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    pkg = root / TIDE_PACK
    cat = pkg / "content"
    cat.mkdir(parents=True, exist_ok=True)
    (pkg / "plugin.json").write_text(json.dumps({
        "schema_version": 1,
        "id": TIDE_PACK,
        "name": "Tide Manual Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "content_profile": "content-pack",
        "requires": {"rulesets": [{"id": TIDE_RT, "minimum_version": 1}]},
        "declared_contributions": [{
            "kind": "content",
            "contribution_id": "tide-arts",
            "content_kind": TIDE_KIND,
            "schema_version": 1,
            "record_id_field": "id",
            "keys": ["id", "name", "tide_cost"],
            "required_keys": ["id", "name"],
            "directory": "content",
        }],
        "config_schema": "config.schema.json",
    }, ensure_ascii=False), encoding="utf-8")
    (pkg / "config.schema.json").write_text(json.dumps({
        "type": "object",
        "properties": {"enabled": {"type": "boolean", "default": True}},
    }), encoding="utf-8")
    (cat / f"{TIDE_OK_ID}.json").write_text(
        json.dumps({"id": TIDE_OK_ID, "name": "引潮", "tide_cost": 2}, ensure_ascii=False),
        encoding="utf-8",
    )
    zpath = root / f"{TIDE_PACK}.dfplugin"
    with zipfile.ZipFile(zpath, "w") as zf:
        for p in pkg.rglob("*"):
            if p.is_file():
                zf.write(p, p.relative_to(root))
    return zpath


def _pack_tide_runtime(
    root: Path,
    *,
    timeout_seconds: float = 2.0,
    plugin_id: str = "tide-runtime",
    capabilities_override: dict[str, Any] | None = None,
    server: str = _TIDE_E2E_SERVER,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    pkg = root / plugin_id
    (pkg / "runtime").mkdir(parents=True, exist_ok=True)
    (pkg / "rules").mkdir(parents=True, exist_ok=True)
    caps = {
        "character_builder": "professional",
        "versioned_state": True,
        "authoritative_intents": True,
        "intent_result_projection": True,
        "extension_types": True,
    }
    if capabilities_override:
        caps.update(capabilities_override)
    (pkg / "plugin.json").write_text(json.dumps({
        "schema_version": 1,
        "id": plugin_id,
        "name": "Tide Runtime",
        "version": "1.0.0",
        "plugin_type": "ruleset-runtime",
        "entrypoint": ["{python}", "runtime/server.py"],
        "permissions": ["ruleset.execute"],
        "ruleset_runtime": {
            "runtime_id": TIDE_RT,
            "runtime_version": 1,
            "contract_version": 1,
            "capabilities": caps,
            "timeout_seconds": timeout_seconds,
        },
        "contributes": {"rules": ["rules/*.json"]},
        "config_schema": "config.schema.json",
    }, ensure_ascii=False), encoding="utf-8")
    (pkg / "config.schema.json").write_text(json.dumps({
        "type": "object",
        "properties": {"enabled": {"type": "boolean", "default": False}},
    }), encoding="utf-8")
    (pkg / "runtime" / "server.py").write_text(server, encoding="utf-8")
    (pkg / "rules" / f"{TIDE_RULE}.json").write_text(json.dumps({
        "rule_id": TIDE_RULE,
        "rule_name": "Tide Manual Rule",
        "runtime": {"id": TIDE_RT, "minimum_version": 1},
        "dice_system": "none",
        "combat_model": "hp_based",
        "attributes": [{"key": "tide", "name": "TIDE"}],
        "attribute_points": 10,
    }, ensure_ascii=False), encoding="utf-8")
    zpath = root / f"{plugin_id}.dfplugin"
    with zipfile.ZipFile(zpath, "w") as zf:
        for p in pkg.rglob("*"):
            if p.is_file():
                zf.write(p, p.relative_to(root))
    return zpath


class _RuleObj:
    def __init__(self) -> None:
        self.rule_id = TIDE_RULE
        self.template = {"rule_id": TIDE_RULE, "runtime": {"id": TIDE_RT, "minimum_version": 1}}


def _make_room(room_id: str, run_id: str) -> GameInstance:
    inst = GameInstance(game_key=("web", room_id, "bot"))
    inst.run_id = run_id
    inst.world_name = f"World-{room_id}"
    inst.gm_uid = "gm-1"
    inst.modules["ruleset_runtime"]["binding"] = {
        "id": TIDE_RT, "version": 1, "content_version": "1.0.0", "state_schema_version": 1,
    }
    inst.modules["ruleset_runtime"]["state"] = {"version": 0, "tide_energy": 5}
    inst.modules["ruleset_runtime"]["event_ledger"] = []
    return inst


@pytest.mark.asyncio
async def test_d03_two_room_real_subprocess_lifecycle_restart_and_isolation(tmp_path: Path) -> None:
    """Room A gets validated tide_art across build->cast->save->restart->reload; Room B stays isolated."""
    pkg = _pack_tide_runtime(tmp_path, timeout_seconds=1.5)
    pack_zip = _pack_tide_content(tmp_path / "content-pkg")
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    registry = RulesetRuntimeRegistry([])
    source = PluginRulesetRuntimeSource(registry)
    host.set_ruleset_runtime_listener(lambda: source.sync(host))
    reg = GameRegistry(save_dir=tmp_path / "saves")
    try:
        await host.install_from_zip(pack_zip.read_bytes())
        await host.start(TIDE_PACK, require_enabled=False)
        await host.install_from_zip(pkg.read_bytes())
        await host.start("tide-runtime", require_enabled=False)
        runtime = registry.get(TIDE_RT, minimum_version=1)
        assert runtime.capabilities.extension_types is True
        assert runtime.supported_extension_kinds() == frozenset({TIDE_KIND})

        room_a = _make_room("room-a", "run-a")
        room_b = _make_room("room-b", "run-b")
        reg.register(room_a)
        reg.register(room_b)

        auth_a = DefinitionAuthorization(
            True, TIDE_RT, frozenset({TIDE_PACK}), frozenset({TIDE_KIND}), TIDE_PACK, TIDE_RT,
        )
        # Mix one valid record and one invalid record, passed as a ONE-SHOT GENERATOR (B3).
        raw_records = [
            {"id": TIDE_OK_ID, "data": {"name": "引潮", "tide_cost": 2}},
            {"id": TIDE_BAD_ID, "data": {"name": "坏术", "tide_cost": -1}},
        ]
        ctx_a = runtime.prepare_extension_context(
            room_a,
            TIDE_KIND,
            (rec for rec in raw_records),
            authorization=auth_a,
        )
        assert ctx_a.accepted_ids == frozenset({TIDE_OK_ID})
        assert TIDE_BAD_ID not in ctx_a.accepted_ids

        # Room A builder via real ruleset_builder service sees ONLY the accepted record.
        deps = ruleset_builder.RulesetBuilderDependencies(
            load_rule=lambda _rid, _lang: _RuleObj(),
            ruleset_registry=registry,
        )
        choices_a = ruleset_builder.choices(deps, TIDE_RULE, {}, "en", instance=room_a)
        assert choices_a["ok"] is True
        boot_1 = choices_a["choices"]["boot_id"]
        art_opts_a = [f for f in choices_a["choices"]["fields"] if f["id"] == "tide_art"][0]["options"]
        assert art_opts_a == [{"id": TIDE_OK_ID, "name": "引潮"}]

        # Room B has NO extension context: cannot see tide_art and cannot select it.
        choices_b = ruleset_builder.choices(deps, TIDE_RULE, {}, "en", instance=room_b)
        art_opts_b = [f for f in choices_b["choices"]["fields"] if f["id"] == "tide_art"][0]["options"]
        assert art_opts_b == []
        val_b = ruleset_builder.validate(deps, TIDE_RULE, {"name": "Bob", "tide_art": TIDE_OK_ID}, "en", instance=room_b)
        assert val_b["valid"] is False

        # Client spoofing extension_context / handle in draft or intent is rejected before RPC.
        with pytest.raises(RuntimeProbeError):
            ruleset_builder.validate(
                deps, TIDE_RULE,
                {"name": "Bob", "extension_context": {"handle": ctx_a.handle, "game_scope": ctx_a.game_scope}},
                "en", instance=room_b,
            )
        with pytest.raises(RuntimeProbeError):
            runtime.resolve_intent(
                room_b,
                {"intent_id": "forged-1", "type": "tide.cast", "tide_art": TIDE_OK_ID, "extension_context": {"handle": ctx_a.handle}},
                random.Random(1),
            )

        # Room A finalizes character and executes one real cast action.
        sheet_a = ruleset_builder.finalize(deps, TIDE_RULE, {"name": "Mira", "tide_art": TIDE_OK_ID}, "en", instance=room_a)
        assert sheet_a["ok"] is True and sheet_a["character"]["tide_art"] == TIDE_OK_ID
        res_1 = runtime.resolve_intent(
            room_a, {"intent_id": "cast-1", "type": "tide.cast", "tide_art": TIDE_OK_ID}, random.Random(7),
        )
        assert res_1["ok"] is True
        applied_1 = runtime.apply_event_batch(room_a, res_1["event_batch"])
        assert applied_1["applied"] is True
        assert room_a.modules["ruleset_runtime"]["state"]["tide_energy"] == 3
        assert len(room_a.modules["ruleset_runtime"]["event_ledger"]) == 1
        # Projection permission check: non-GM never sees gm_secret_tide_omen.
        pub_view = runtime.project_intent_result(room_a, applied_1, "player-1", False)
        gm_view = runtime.project_intent_result(room_a, applied_1, "gm-1", True)
        assert "gm_secret_tide_omen" not in pub_view
        assert gm_view["gm_secret_tide_omen"] == "abyss-awakens"

        await reg.save(room_a)
        await reg.save(room_b)

        # Kill the subprocess to simulate crash/restart (old handle vanishes!).
        old_handle = ctx_a.handle
        old_gen = runtime.process_generation
        runtime._probe.transport._terminate(force=True)

        # Without a reloader, stale handle MUST fail closed on next call (never send old handle).
        with pytest.raises(RuntimeProbeError, match="restart|invalidated"):
            runtime.resolve_intent(
                room_a, {"intent_id": "cast-after-kill", "type": "tide.cast", "tide_art": TIDE_OK_ID}, random.Random(8),
            )

        # Reload Room A from disk and re-prepare a fresh context on the NEW subprocess generation.
        reg.clear()
        reloaded_a = await reg.load(room_a.game_key)
        assert reloaded_a is not None
        assert reloaded_a.modules["ruleset_runtime"]["state"]["tide_energy"] == 3

        ctx_a_new = runtime.prepare_extension_context(
            reloaded_a, TIDE_KIND, raw_records, authorization=auth_a,
        )
        assert runtime.process_generation > old_gen
        assert ctx_a_new.handle != old_handle

        choices_a2 = ruleset_builder.choices(deps, TIDE_RULE, {}, "en", instance=reloaded_a)
        assert choices_a2["choices"]["boot_id"] != boot_1

        # Interleaved A -> B -> A -> B requests after restart stay strictly isolated.
        b_opts_after = [f for f in ruleset_builder.choices(deps, TIDE_RULE, {}, "en", instance=room_b)["choices"]["fields"] if f["id"] == "tide_art"][0]["options"]
        a_opts_after = [f for f in ruleset_builder.choices(deps, TIDE_RULE, {}, "en", instance=reloaded_a)["choices"]["fields"] if f["id"] == "tide_art"][0]["options"]
        assert b_opts_after == []
        assert a_opts_after == [{"id": TIDE_OK_ID, "name": "引潮"}]
        b_cast = runtime.resolve_intent(
            room_b, {"intent_id": "b-cast-1", "type": "tide.cast", "tide_art": TIDE_OK_ID}, random.Random(11),
        )
        assert b_cast["ok"] is False

        res_2 = runtime.resolve_intent(
            reloaded_a, {"intent_id": "cast-2", "type": "tide.cast", "tide_art": TIDE_OK_ID}, random.Random(9),
        )
        assert res_2["ok"] is True
        applied_2 = runtime.apply_event_batch(reloaded_a, res_2["event_batch"])
        assert applied_2["applied"] is True
        assert reloaded_a.modules["ruleset_runtime"]["state"]["tide_energy"] == 1
        assert len(reloaded_a.modules["ruleset_runtime"]["event_ledger"]) == 2

        # Timeout check: hung RPC fails within bounded timeout without corrupting saved state.
        saved_before = reg.save_package_state_path(room_a.game_key).read_text(encoding="utf-8-sig")
        with pytest.raises(RuntimeProbeError, match="timed out"):
            runtime.resolve_intent(
                reloaded_a, {"intent_id": "hang-1", "type": "tide.hang"}, random.Random(10),
            )
        assert reg.save_package_state_path(room_a.game_key).read_text(encoding="utf-8-sig") == saved_before

        # Re-prepare after timeout restart, then test B1: stopping the content pack revokes A fail-closed!
        runtime.prepare_extension_context(reloaded_a, TIDE_KIND, raw_records, authorization=auth_a)
        await host.stop(TIDE_PACK, keep_enabled=False)
        with pytest.raises(RuntimeProbeError, match="revoked"):
            ruleset_builder.choices(deps, TIDE_RULE, {}, "en", instance=reloaded_a)
        with pytest.raises(RuntimeProbeError, match="revoked"):
            runtime.resolve_intent(
                reloaded_a, {"intent_id": "after-revoke", "type": "tide.cast", "tide_art": TIDE_OK_ID}, random.Random(12),
            )
        # Room B still works normally.
        after_revoke_b = ruleset_builder.choices(deps, TIDE_RULE, {}, "en", instance=room_b)
        assert after_revoke_b["ok"] is True
    finally:
        source.close()


@pytest.mark.asyncio
async def test_d03_scoped_context_cache_is_bounded_and_evicts_oldest(tmp_path: Path) -> None:
    """Host context handle cache stays bounded at MAX_SCOPED_CONTEXTS and releases evicted entries."""
    from src.rulesets.external_types import MAX_SCOPED_CONTEXTS

    pkg = _pack_tide_runtime(tmp_path, timeout_seconds=2.0)
    pack_zip = _pack_tide_content(tmp_path / "content-pkg")
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    registry = RulesetRuntimeRegistry([])
    source = PluginRulesetRuntimeSource(registry)
    host.set_ruleset_runtime_listener(lambda: source.sync(host))
    try:
        await host.install_from_zip(pack_zip.read_bytes())
        await host.start(TIDE_PACK, require_enabled=False)
        await host.install_from_zip(pkg.read_bytes())
        await host.start("tide-runtime", require_enabled=False)
        runtime = registry.get(TIDE_RT, minimum_version=1)
        auth = DefinitionAuthorization(
            True, TIDE_RT, frozenset({TIDE_PACK}), frozenset({TIDE_KIND}), TIDE_PACK, TIDE_RT,
        )
        records = [{"id": TIDE_OK_ID, "data": {"name": "引潮", "tide_cost": 1}}]
        rooms = [_make_room(f"room-{i}", f"run-{i}") for i in range(MAX_SCOPED_CONTEXTS + 3)]
        for room in rooms:
            runtime.prepare_extension_context(room, TIDE_KIND, records, authorization=auth)
        assert len(runtime._extension_contexts) == MAX_SCOPED_CONTEXTS
        # Oldest 3 rooms were evicted; newest room remains bound.
        assert "web|room-0|bot|run-0" not in runtime._extension_contexts
        assert f"web|room-{MAX_SCOPED_CONTEXTS + 2}|bot|run-{MAX_SCOPED_CONTEXTS + 2}" in runtime._extension_contexts
        # Idempotent release returns True for active handle and False on second call.
        newest = rooms[-1]
        assert runtime.release_extension_context(newest) is True
        assert runtime.release_extension_context(newest) is False
    finally:
        source.close()


def test_d03_reject_client_overrides_deep_tuple_and_all_entrypoints() -> None:
    """B2: deep nesting, tuples, >max_depth, and secondary RPC entrypoints all fail closed."""
    from src.rulesets.contracts import RulesetCapabilities
    from src.rulesets.external_types import reject_client_extension_overrides
    from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter

    # Depth 5 nested dict.
    deep_5: Any = {"extension_context": {"handle": "forged"}}
    for _ in range(5):
        deep_5 = {"nested": deep_5}
    with pytest.raises(ValueError, match="reserved extension field"):
        reject_client_extension_overrides(deep_5)

    # Tuple-wrapped reserved key.
    with pytest.raises(ValueError, match="reserved extension field"):
        reject_client_extension_overrides({"items": ({"context_handle": "forged"},)})

    # Depth > 32 fails closed instead of silently returning.
    too_deep: Any = {"ok": True}
    for _ in range(35):
        too_deep = {"n": too_deep}
    with pytest.raises(ValueError, match="depth exceeded"):
        reject_client_extension_overrides(too_deep)

    adapter = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(),
        lambda req: {"request_id": req["request_id"], "ok": True, "result": {}},
    )
    inst = _make_room("r1", "run-1")
    poison = {"extension_context": {"handle": "evil"}}
    with pytest.raises(RuntimeProbeError):
        adapter.normalize_character_submission({"rule_id": TIDE_RULE}, poison)
    with pytest.raises(RuntimeProbeError):
        adapter.validate_intent(inst, poison)
    with pytest.raises(RuntimeProbeError):
        adapter.preview_intent(inst, poison, random.Random(1))
    with pytest.raises(RuntimeProbeError):
        adapter.prepare_intent_submission(poison, "u1", False, inst)


def test_d03_failed_replace_prepare_preserves_existing_handle() -> None:
    """B4: failing to prepare a replacement handle must keep the active handle intact."""
    from src.rulesets.contracts import RulesetCapabilities
    from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter

    fail_next = False

    def transport(req: dict[str, Any]) -> dict[str, Any]:
        op = req["operation"]
        if op == "negotiate_extension_types":
            return {
                "request_id": req["request_id"], "ok": True,
                "result": {"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]},
            }
        if op == "validate_definitions":
            return {
                "request_id": req["request_id"], "ok": True,
                "result": {"runtime_id": TIDE_RT, "runtime_version": 1, "ok": True, "accepted_ids": [r["id"] for r in req["payload"]["records"]], "diagnostics": []},
            }
        if op == "prepare_extension_context":
            if fail_next:
                return {"request_id": req["request_id"], "ok": False, "error": "boom"}
            return {
                "request_id": req["request_id"], "ok": True,
                "result": {
                    "runtime_id": TIDE_RT, "runtime_version": 1,
                    "game_scope": req["payload"]["game_scope"],
                    "content_digest": req["payload"]["content_digest"],
                    "handle": "ctx-original-1",
                },
            }
        return {"request_id": req["request_id"], "ok": True, "result": {}}

    adapter = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(extension_types=True), transport,
    )
    assert adapter.negotiate_extension_types().supported is True
    room = _make_room("room-atomic", "run-atomic")
    auth = DefinitionAuthorization(True, TIDE_RT, frozenset({TIDE_PACK}), frozenset({TIDE_KIND}), TIDE_PACK, TIDE_RT)
    ctx_1 = adapter.prepare_extension_context(
        room, TIDE_KIND, [{"id": TIDE_OK_ID, "data": {"tide_cost": 1}}], authorization=auth,
    )
    assert ctx_1.handle == "ctx-original-1"

    fail_next = True
    with pytest.raises(RuntimeProbeError, match="boom"):
        adapter.prepare_extension_context(
            room, TIDE_KIND, [{"id": TIDE_OK_ID, "data": {"tide_cost": 2}}], authorization=auth,
        )
    # Original handle stays alive and untouched!
    active = adapter._active_extension_context(room)
    assert active is not None and active["handle"] == "ctx-original-1"


@pytest.mark.asyncio
async def test_d03_projection_fallback_strips_gm_fields(tmp_path: Path) -> None:
    """B5: undeclared or failing projection RPC falls back to host _safe_non_gm_result."""
    broken_proj_server = _TIDE_E2E_SERVER.replace(
        '    if op == "project_intent_result":',
        '    if op == "project_intent_result":\n        raise RuntimeError("projection crashed")',
    )
    room = _make_room("room-proj", "run-proj")
    raw_result = {"ok": True, "applied": True, "gm_secret_tide_omen": "abyss-awakens", "internal_note": "secret"}

    # Case 1: intent_result_projection=False (undeclared)
    pkg1 = _pack_tide_runtime(
        tmp_path / "case1", plugin_id="tide-noproj",
        capabilities_override={"intent_result_projection": False},
    )
    host1 = PluginHost(tmp_path / "p1", tmp_path / "d1")
    reg1 = RulesetRuntimeRegistry([])
    src1 = PluginRulesetRuntimeSource(reg1)
    host1.set_ruleset_runtime_listener(lambda: src1.sync(host1))
    try:
        await host1.install_from_zip(pkg1.read_bytes())
        await host1.start("tide-noproj", require_enabled=False)
        rt1 = reg1.get(TIDE_RT, minimum_version=1)
        assert rt1.project_intent_result(room, raw_result, "p1", False) == {"ok": True, "applied": True}
        assert rt1.project_intent_result(room, raw_result, "gm-1", True)["gm_secret_tide_omen"] == "abyss-awakens"
    finally:
        src1.close()

    # Case 2: intent_result_projection=True, RPC crashes -> falls back to _safe_non_gm_result
    pkg2 = _pack_tide_runtime(
        tmp_path / "case2", plugin_id="tide-badproj",
        capabilities_override={"intent_result_projection": True},
        server=broken_proj_server,
    )
    host2 = PluginHost(tmp_path / "p2", tmp_path / "d2")
    reg2 = RulesetRuntimeRegistry([])
    src2 = PluginRulesetRuntimeSource(reg2)
    host2.set_ruleset_runtime_listener(lambda: src2.sync(host2))
    try:
        await host2.install_from_zip(pkg2.read_bytes())
        await host2.start("tide-badproj", require_enabled=False)
        rt2 = reg2.get(TIDE_RT, minimum_version=1)
        assert rt2.project_intent_result(room, raw_result, "p1", False) == {"ok": True, "applied": True}
        assert rt2.project_intent_result(room, raw_result, "gm-1", True)["gm_secret_tide_omen"] == "abyss-awakens"
    finally:
        src2.close()


@pytest.mark.asyncio
async def test_d03_delete_game_releases_extension_context_without_tombstone(tmp_path: Path) -> None:
    """R2-B1: game_lifecycle.delete_game uses dependencies.rulesets to release handles cleanly."""
    from types import SimpleNamespace
    from src.rulesets.contracts import RulesetCapabilities
    from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter
    from src.webui.services.game_lifecycle import delete_game

    released_calls: list[dict[str, Any]] = []

    def transport(req: dict[str, Any]) -> dict[str, Any]:
        op = req["operation"]
        if op == "negotiate_extension_types":
            return {
                "request_id": req["request_id"], "ok": True,
                "result": {"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]},
            }
        if op == "validate_definitions":
            return {
                "request_id": req["request_id"], "ok": True,
                "result": {"runtime_id": TIDE_RT, "runtime_version": 1, "ok": True, "accepted_ids": [TIDE_OK_ID], "diagnostics": []},
            }
        if op == "prepare_extension_context":
            return {
                "request_id": req["request_id"], "ok": True,
                "result": {
                    "runtime_id": TIDE_RT, "runtime_version": 1,
                    "game_scope": req["payload"]["game_scope"],
                    "content_digest": req["payload"]["content_digest"],
                    "handle": "ctx-delete-me",
                },
            }
        if op == "release_extension_context":
            released_calls.append(req["payload"])
            return {"request_id": req["request_id"], "ok": True, "result": {"released": True}}
        return {"request_id": req["request_id"], "ok": True, "result": {}}

    adapter = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(extension_types=True), transport,
    )
    assert adapter.negotiate_extension_types().supported is True
    registry = RulesetRuntimeRegistry([adapter])
    game_reg = GameRegistry(save_dir=tmp_path / "saves")
    room = _make_room("room-del", "run-del")
    game_reg.register(room)
    await game_reg.save(room)

    auth = DefinitionAuthorization(True, TIDE_RT, frozenset({TIDE_PACK}), frozenset({TIDE_KIND}), TIDE_PACK, TIDE_RT)
    adapter.prepare_extension_context(
        room, TIDE_KIND, [{"id": TIDE_OK_ID, "data": {"tide_cost": 1}}], authorization=auth,
    )
    assert "web|room-del|bot|run-del" in adapter._extension_contexts

    deps = SimpleNamespace(
        registry=game_reg,
        handler=None,
        rulesets=registry,
        lorebook=None,
        parse_game_key=lambda k: tuple(k.split("|")),
        cleanup_orphan_game_templates=lambda _wid: 0,
    )
    res = delete_game(deps, "web|room-del|bot")  # type: ignore[arg-type]
    assert res["ok"] is True
    assert len(released_calls) == 1
    assert released_calls[0]["handle"] == "ctx-delete-me"
    assert "web|room-del|bot|run-del" not in adapter._extension_contexts
    assert "web|room-del|bot|run-del" not in adapter._revoked_extension_scopes
