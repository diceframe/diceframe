"""C04 regression: atomic explicit-creation confirmation and per-save selection.

Exercises the real WebAPI / PluginHost / GameHandler / GameRegistry / LorebookStore
path (only the LLM client is a local fake).  Verifies:
- internal-only creation gate (default off), negotiation never silently drops
  ``module_selection`` and falls back to a legacy game, and already-created
  explicit games stay protected after the creation switch is turned off again;
- before first authoritative persistence, ``module_selection`` and the matching
  ``content_pack_lock`` marker land on disk together with schema_version >= 49,
  and an ``explicit_games_only`` package stays writable on its own explicit save
  while staying invisible/unstamped to legacy saves;
- stale confirmation replay after package content edit (same version), package
  disable/permission change, or requested-list tamper returns diffs and leaves
  no game, seat, world template, book binding, lock slot, or save file behind;
- reordered requested roots and language switch do not change the rule revision;
- forged character background submission at creation, at join, or via library
  card adoption outside the game's selected closure is rejected;
- concurrent and sequential double-click with one ``creation_request_id`` yields
  one game only; conflicting reuse is rejected; cross-owner ids never share;
- failure during player creation, opening generation, and mid-create package
  drift roll back game, seats, world template, bindings, locks, new library cards
  and temporary files;
- reset and restart preserve the explicit pair without rebinding to global set.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

import src.engine.modules.content_pack_lock as lock_mod
import src.engine.modules.module_selection as sel_mod
from src.commands.game_handler import GameHandler
from src.engine.game_instance import GameInstance, GameRegistry
from src.lorebook.matcher import KeywordMatcher
from src.lorebook.store import LorebookStore
from src.plugin_host.availability_scope import AVAILABILITY_EXPLICIT_GAMES_ONLY
from src.plugin_host.host import PluginHost
from src.webui.api import WebAPI
from src.webui.routes.game_lifecycle_routes import api_create_game, api_preview_game
from src.webui.services import content_pack_lock as lock_svc
from src.rulesets.builtin import build_default_ruleset_registry
from tests.test_module_install_hardening import _zip_payload
from tests.test_webui_create_flow import FakeLLMClient, _write_world

RT_ID = "core:dnd2024"
BG_PID = "pack-c04-bg"
OTHER_PID = "pack-c04-other"
DEP_PID = "pack-c04-dep"
BG_ID = "c04_harborlight"
OTHER_BG_ID = "c04_woodsoul"
ENV_GATE = "DICEFRAME_MODULE_SELECTION_CREATE"


def _bg_pack(pid: str, bg_id: str, name: str, *, deps: dict[str, str] | None = None) -> dict[str, bytes]:
    manifest: dict[str, Any] = {
        "schema_version": 1, "id": pid, "name": pid, "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
    }
    if deps:
        manifest["requires"]["plugins"] = [
            {"id": dep, "minimum_version": ver} for dep, ver in sorted(deps.items())
        ]
    bg = {
        "kind": "background", "id": bg_id, "name": name,
        "ability_refs": ["ability:int", "ability:wis"],
        "skill_refs": ["skill:arcana"],
        "feat_ref": "feat:alert",
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        "packs/dnd2024/growth.json": json.dumps([bg]).encode("utf-8"),
    }


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: Any):
    data_dir = tmp_path / "data"
    worlds_dir = tmp_path / "worlds"
    prompts_dir = tmp_path / "prompts"
    rules_dir = tmp_path / "rules"
    for directory in (data_dir, worlds_dir, prompts_dir, rules_dir):
        directory.mkdir(parents=True, exist_ok=True)
    (prompts_dir / "gm_system_zh.md").write_text("You are the GM.", encoding="utf-8")
    (rules_dir / "dnd2024_srd.json").write_text(json.dumps({
        "rule_id": "dnd2024_srd",
        "rule_name": "DND SRD",
        "runtime": {"id": RT_ID, "minimum_version": 1},
        "dice_system": "d20",
    }), encoding="utf-8")
    _write_world(worlds_dir, "template_world", default_rule="dnd2024_srd")

    saved_providers = (
        lock_mod._inventory_provider,
        lock_mod._environment_drift_provider,
        lock_mod._selection_guard,
    )
    monkeypatch.delenv(ENV_GATE, raising=False)

    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    lorebook.open()
    host = PluginHost(plugins_dir=data_dir / "plugin-packages", data_dir=data_dir / "plugins")
    llm = FakeLLMClient()
    handler = GameHandler(
        registry=registry,
        llm_client=llm,
        lorebook_matcher=KeywordMatcher(),
        lorebook_store=lorebook,
        memory_store=None,
        prompts_dir=prompts_dir,
        rules_dir=rules_dir,
        worlds_dir=worlds_dir,
    )
    api = WebAPI(
        registry=registry,
        lorebook=lorebook,
        memory=None,
        rules_dir=rules_dir,
        handler=handler,
        llm_client=llm,
        worlds_dir=worlds_dir,
        adventures_dir=data_dir / "adventures",
        plugin_host=host,
        ruleset_registry=build_default_ruleset_registry(),
        config_state={},
        save_config=lambda: None,
    )
    api.attach_package_hooks(host)
    ns = SimpleNamespace(
        api=api, host=host, lorebook=lorebook, registry=registry,
        worlds_dir=worlds_dir, data_dir=data_dir, llm=llm, tmp_path=tmp_path,
    )
    try:
        yield ns
    finally:
        lock_mod._inventory_provider, lock_mod._environment_drift_provider, lock_mod._selection_guard = saved_providers
        lorebook.close()


async def _install_pack(env: Any, pid: str, files: dict[str, bytes], *, scope: str = AVAILABILITY_EXPLICIT_GAMES_ONLY) -> None:
    api, host = env.api, env.host
    payload = _zip_payload(files, pid)
    pv = api.preview_module_import(payload)
    assert pv["blockers"] == [], (pid, pv["blockers"])
    res = await api.import_module(payload)
    assert res.get("ok", True) is not False, (pid, res)
    en = await api.update_plugin_config(pid, {"enabled": True})
    assert en.get("ok") is True, en
    sc = api.set_plugin_availability_scope(pid, scope)
    assert sc.get("ok") is True, sc
    assert host.plugins[pid].config.get("enabled") is True


async def _three_packs(env: Any) -> None:
    await _install_pack(env, BG_PID, _bg_pack(BG_PID, BG_ID, "Harborlight C04"))
    await _install_pack(env, OTHER_PID, _bg_pack(OTHER_PID, OTHER_BG_ID, "Woodsoul C04"))
    await _install_pack(
        env, DEP_PID,
        _bg_pack(DEP_PID, "c04_dep_bg", "Dep C04", deps={BG_PID: "1.0.0"}),
    )


def _enable_gate(monkeypatch: Any) -> None:
    monkeypatch.setenv(ENV_GATE, "1")


def _sel(requested: list[str]) -> dict[str, Any]:
    return {"schema_version": 1, "requested": requested}


def _preset_draft(env: Any, background_ref: str, name: str = "Hero") -> dict[str, Any]:
    runtime = env.api._ruleset_registry.resolve({"runtime": {"id": RT_ID, "minimum_version": 1}})
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    return {**preset["draft"], "locale": "en", "name": name, "background_ref": background_ref}


def _build_card_for(env: Any, requested: list[str], background_ref: str, name: str) -> dict[str, Any]:
    api = env.api
    opened = api.open_builder_context({
        "owner_uid": "gm1", "rule_id": "dnd2024_srd", "language": "en",
        "module_selection": _sel(requested),
    })
    assert opened.get("ok") is True, opened
    draft = {**_preset_draft(env, background_ref, name), "context_id": opened["context_id"]}
    fin = api.ruleset_builder_finalize("dnd2024_srd", draft, "en", owner_uid="gm1")
    assert fin.get("character"), fin
    return fin["character"]


def _preview(env: Any, requested: list[str], **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "rule_id": "dnd2024_srd", "language": "en", "world_id": "template_world",
        "module_selection": _sel(requested), "viewer_is_gm": True,
    }
    payload.update(overrides)
    result = env.api.game_creation_preview(payload)
    assert result.get("ok") is True, result
    return result


_REQ_SEQ = 0


def _new_req_id() -> str:
    global _REQ_SEQ
    _REQ_SEQ += 1
    return f"req-c04-{_REQ_SEQ}"


async def _create_explicit(
    env: Any, requested: list[str], character: dict[str, Any], *,
    revision: str | None = None, world_id: str = "template_world",
    selection: dict[str, Any] | None = None, **extra: Any,
) -> dict[str, Any]:
    if revision is None:
        revision = _preview(env, requested, world_id=world_id).get("selection_revision", "")
    payload: dict[str, Any] = dict(
        rule_id="dnd2024_srd", players=[character], language="en", solo=True,
        gm_uid="gm1", module_selection=_sel(requested) if selection is None else selection,
        selection_revision=revision, creation_request_id=_new_req_id(),
    )
    payload.update(extra)
    return await env.api.create_game(world_id, **payload)


def _save_files(env: Any) -> set[Path]:
    root = env.registry.save_dir
    return set(root.rglob("*")) if root.exists() else set()


def _explicit_instances(env: Any) -> list[Any]:
    return [inst for inst in env.registry.list_all() if sel_mod.has_evidence(inst)]


def _all_game_bindings(env: Any) -> list[dict[str, Any]]:
    return list(env.lorebook.list_bindings(scope_kind="game"))


def _persisted_payload(env: Any, game_key_str: str) -> dict[str, Any]:
    parsed = env.api._parse_key(game_key_str)
    sp = env.registry.save_package_state_path(parsed)
    for path in (sp, sp.with_name("state.backup.json")):
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    raise AssertionError("persisted state file not found")


# ---- gate & negotiation ----------------------------------------------------


@pytest.mark.asyncio
async def test_gate_off_rejects_selection_without_legacy_fallback_and_keeps_protection(env, monkeypatch) -> None:
    await _three_packs(env)
    pv = _preview(env, [BG_PID])
    closed_create = await env.api.create_game(
        "template_world", rule_id="dnd2024_srd", solo=True, gm_uid="gm1",
        module_selection=_sel([BG_PID]), selection_revision=pv["selection_revision"],
    )
    assert closed_create["ok"] is False
    assert closed_create["error_code"] == "module_selection_create_disabled"
    assert _explicit_instances(env) == []
    assert _save_files(env) == set()

    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "Protected Hero")
    created = await _create_explicit(env, [BG_PID], card)
    assert created.get("ok") is True, created
    gk = created["game_key"]
    parsed = env.api._parse_key(gk)

    # Turn the creation switch off: existing explicit save remains valid and writable.
    monkeypatch.delenv(ENV_GATE, raising=False)
    inst = env.registry.get(parsed)
    assert sel_mod.inspect_selection(inst)["mode"] == sel_mod.MODE_EXPLICIT
    assert lock_mod.evaluate(inst)["locked"] is False
    assert inst.run_writable() is True

    # Still protected against half-write tamper once switch is off.
    inst.modules.pop("module_selection")
    assert sel_mod.inspect_selection(inst)["locked"] is True
    assert inst.run_writable() is False


@pytest.mark.asyncio
async def test_public_create_route_never_drops_selection_or_bypasses_gate(env, monkeypatch) -> None:
    await _three_packs(env)
    app = web.Application()
    app["api"] = env.api
    app.router.add_post("/api/games/create", api_create_game)

    async with TestClient(TestServer(app)) as client:
        # Gate OFF (default): HTTP must not silently create a legacy game.
        resp = await client.post("/api/games/create", json={
            "world_id": "template_world", "rule_id": "dnd2024_srd", "solo": True,
            "module_selection": _sel([BG_PID]), "selection_revision": "sha256:forged",
        })
        body = await resp.json()
        assert resp.status != 200 or body.get("ok") is False, body
        assert body.get("ok") is False
        assert body.get("error_code") == "module_selection_create_disabled"
        assert env.registry.list_all() == []

        # Gate ON, bad revision: 4xx / non-200 or ok False with code, still nothing created.
        _enable_gate(monkeypatch)
        resp2 = await client.post("/api/games/create", json={
            "world_id": "template_world", "rule_id": "dnd2024_srd", "solo": True,
            "module_selection": _sel([BG_PID]), "selection_revision": "sha256:forged",
        })
        body2 = await resp2.json()
        assert body2.get("ok") is False and body2.get("error_code")
        assert env.registry.list_all() == []
        assert _save_files(env) == set()


@pytest.mark.asyncio
async def test_malformed_selection_and_selection_without_revision_rejected_cleanly(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "Hero")
    for bad_sel in (
        {"schema_version": 2, "requested": [BG_PID]},
        {"schema_version": 1, "requested": "not-a-list"},
        {"schema_version": 1, "requested": ["pack-does-not-exist"]},
    ):
        pv = _preview(env, [BG_PID])
        res = await _create_explicit(env, [BG_PID], card, selection=bad_sel, revision=pv["selection_revision"])
        assert res["ok"] is False and res.get("error_code"), (bad_sel, res)
    # revision supplied without module_selection is malformed, never a legacy game
    res2 = await env.api.create_game(
        "template_world", rule_id="dnd2024_srd", players=[card], solo=True,
        selection_revision="sha256:abc",
    )
    assert res2["ok"] is False and res2.get("error_code")
    assert env.registry.list_all() == []
    assert _save_files(env) == set()


# ---- atomic write & lock consistency --------------------------------------


@pytest.mark.asyncio
async def test_explicit_pair_written_before_first_persist_and_roundtrips_with_candidate_scope(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card_a = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "Alpha")
    pv = _preview(env, [BG_PID, DEP_PID], world_id="c04_explicit_world")
    assert pv["can_continue"] is True, pv
    closure_ids = [row["id"] for row in pv["ordered_modules"]]
    assert BG_PID in closure_ids and DEP_PID in closure_ids

    res = await _create_explicit(
        env, [BG_PID, DEP_PID], card_a, revision=pv["selection_revision"],
        create_lorebook=True, world_id="c04_explicit_world",
    )
    assert res.get("ok") is True, res
    gk = res["game_key"]
    inst = env.registry.get(env.api._parse_key(gk))
    assert inst is not None
    assert inst.instance_schema_version >= 49

    status = sel_mod.inspect_selection(inst)
    assert status["mode"] == sel_mod.MODE_EXPLICIT and status["locked"] is False
    assert set(status["selected_ids"]) == set(closure_ids)
    assert status["requested"] == sorted(set([BG_PID, DEP_PID]))

    # Candidate package is outside global scope; explicit save is still writable.
    assert BG_PID not in {rt.manifest["id"] for rt in env.host.global_scope_plugins()}
    ev = lock_mod.evaluate(inst)
    assert ev["locked"] is False, ev["diffs"]
    assert inst.run_writable() is True

    # Disk copy has BOTH slots + marker (not patched on after commit).
    data = _persisted_payload(env, gk)
    assert int(data.get("instance_schema_version", 0)) >= 49
    mods = data["modules"]
    assert mods["module_selection"]["record_digest"] == status["record_digest"]
    assert mods["content_pack_lock"]["selection_digest"] == status["record_digest"]
    assert mods["content_pack_lock"]["stamp_fingerprint"] == mods["module_selection"]["lock_fingerprint"]

    # Fresh registry reload reproduces the exact pair and scoped character.
    fresh = GameRegistry(env.registry.save_dir)
    loaded = await fresh.load(env.api._parse_key(gk))
    assert loaded is not None
    lstat = sel_mod.inspect_selection(loaded)
    assert lstat["mode"] == sel_mod.MODE_EXPLICIT and lstat["record_digest"] == status["record_digest"]
    assert lock_mod.evaluate(loaded)["locked"] is False

    # Scoped dnd content bundle sees the selected background; legacy save does not.
    runtime = env.api._ruleset_registry.resolve({"runtime": {"id": RT_ID, "minimum_version": 1}})
    assert runtime._content_bundle("en", instance=loaded).get("background", BG_ID) is not None
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    legacy_card = runtime.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Legacy"})
    legacy = await env.api.create_game("template_world", rule_id="dnd2024_srd", solo=True, players=[legacy_card])
    assert legacy.get("ok") is True, legacy
    linst = env.registry.get(env.api._parse_key(legacy["game_key"]))
    assert "module_selection" not in linst.modules
    assert lock_mod.evaluate(linst)["locked"] is False
    assert runtime._content_bundle("en", instance=linst).get("background", BG_ID) is None


# ---- stale confirmation (V05) ---------------------------------------------


@pytest.mark.asyncio
async def test_content_edit_same_version_replay_returns_diffs_and_creates_nothing(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "Stale Hero")
    pv = _preview(env, [BG_PID], world_id="c04_stale_world")
    rev_old = pv["selection_revision"]

    # Edit the pack's catalog JSON in place WITHOUT bumping manifest version.
    rt = env.host.plugins[BG_PID]
    growth = Path(rt.directory) / "packs" / "dnd2024" / "growth.json"
    rows = json.loads(growth.read_text(encoding="utf-8"))
    rows[0]["name"] = "Harborlight C04 Changed Semantics Longer"
    growth.write_text(json.dumps(rows), encoding="utf-8")

    before_games = [inst.game_key for inst in env.registry.list_all()]
    before_saves = _save_files(env)
    res = await _create_explicit(
        env, [BG_PID], card, revision=rev_old, world_id="c04_stale_world", create_lorebook=True,
    )
    assert res["ok"] is False, res
    assert res["error_code"] == "module_selection_stale"
    assert res.get("diffs"), res
    assert any(d.get("id") == BG_PID and d.get("change") == "digest_changed" for d in res["diffs"]), res["diffs"]
    assert res.get("keep_draft") is True or res.get("requires_reconfirmation") is True
    assert [inst.game_key for inst in env.registry.list_all()] == before_games
    assert _save_files(env) == before_saves
    assert not (env.worlds_dir / "c04_stale_world.json").exists()
    assert _all_game_bindings(env) == []


@pytest.mark.asyncio
async def test_permission_or_enable_revocation_after_preview_blocks_creation(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "Revoked Hero")
    pv = _preview(env, [BG_PID], world_id="c04_revoke_world")

    disabled = await env.api.update_plugin_config(BG_PID, {"enabled": False})
    assert disabled.get("ok") is True, disabled

    before_saves = _save_files(env)
    res = await _create_explicit(env, [BG_PID], card, revision=pv["selection_revision"], world_id="c04_revoke_world")
    assert res["ok"] is False and res["error_code"] in {
        "module_selection_stale", "MODULE_SELECTION_BLOCKED",
    }, res
    assert env.registry.list_all() == []
    assert _save_files(env) == before_saves
    assert not (env.worlds_dir / "c04_revoke_world.json").exists()


@pytest.mark.asyncio
async def test_tampered_requested_or_wrong_revision_and_locale_reorder_rules(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID, OTHER_PID], f"background:{BG_ID}", "Multi")

    pv_a = _preview(env, [BG_PID, OTHER_PID])
    pv_reorder = _preview(env, [OTHER_PID, BG_PID])
    pv_lang = _preview(env, [OTHER_PID, BG_PID], language="zh-CN")
    assert pv_reorder["selection_revision"] == pv_a["selection_revision"]
    assert pv_lang["selection_revision"] == pv_a["selection_revision"]

    # Tamper requested roots while reusing the confirmed revision.
    bad = await _create_explicit(
        env, [BG_PID, OTHER_PID], card, revision=pv_a["selection_revision"],
        selection=_sel([BG_PID]),
    )
    assert bad["ok"] is False and bad["error_code"] == "module_selection_stale"
    assert env.registry.list_all() == []

    # Empty selection with no adventure owner cannot express a non-empty lock stamp -> clean error, zero side effects.
    pv_empty = _preview(env, [])
    empty_res = await _create_explicit(
        env, [], card, revision=pv_empty["selection_revision"], selection=_sel([]), world_id="c04_empty_world",
    )
    assert empty_res["ok"] is False and empty_res.get("error_code")
    assert env.registry.list_all() == []
    assert not (env.worlds_dir / "c04_empty_world.json").exists()


# ---- V07 / V08 forged references at creation, join, adopt ------------------


@pytest.mark.asyncio
async def test_forged_background_rejected_at_creation_join_and_card_adoption(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card_a = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "Alpha")
    res_a = await _create_explicit(env, [BG_PID], card_a, world_id="template_world")
    assert res_a.get("ok") is True, res_a
    gk_a = res_a["game_key"]
    inst_a = env.registry.get(env.api._parse_key(gk_a))
    sheet_a = inst_a.players[next(iter(inst_a.players))]["character_sheet"]
    assert BG_ID in json.dumps(sheet_a)

    # B has closure [OTHER_PID] only: preview a closure card for OTHER and build a legitimate B card.
    pv_b = _preview(env, [OTHER_PID], world_id="template_world")
    assert OTHER_PID in {row["id"] for row in pv_b["ordered_modules"]}
    card_b = _build_card_for(env, [OTHER_PID], f"background:{OTHER_BG_ID}", "Beta")

    # 1) B submits A's background directly in creation draft -> rejected preflight, nothing left.
    forged_at_create = _preset_draft(env, f"background:{BG_ID}", "Forged")
    before_saves = _save_files(env)
    before_cards = env.api.list_character_cards()["total"]
    res_b_bad = await _create_explicit(
        env, [OTHER_PID], forged_at_create, revision=pv_b["selection_revision"], world_id="c04_b_forge_world",
        create_lorebook=True,
    )
    assert res_b_bad["ok"] is False, res_b_bad
    assert len(env.registry.list_all()) == 1
    assert _save_files(env) == before_saves
    assert not (env.worlds_dir / "c04_b_forge_world.json").exists()
    assert env.api.list_character_cards()["total"] == before_cards

    # 2) Legitimate B opens, then direct join and library-card adoption with A's background fail.
    res_b = await _create_explicit(env, [OTHER_PID], card_b, world_id="template_world")
    assert res_b.get("ok") is True, res_b
    gk_b = res_b["game_key"]
    inst_b = env.registry.get(env.api._parse_key(gk_b))

    join_bad = await env.api.create_player(gk_b, forged_at_create, assign_new_id=True)
    assert join_bad.get("ok") is False, join_bad
    assert len(inst_b.players) == 1

    # Seed A's context-scoped card directly into the library (explicit-pack-only
    # backgrounds are intentionally rejected by global save_character_card, so
    # simulate an existing/imported library blueprint without weakening checks).
    from src.webui.services import character_cards

    card_id = "card_c04_forge_a"
    row = {**character_cards.to_library_card(card_a), "id": card_id}
    deps = env.api._character_card_dependencies
    existing = character_cards.read_library(deps)
    character_cards.write_library(deps, [*existing, row])
    seat_uid = next(iter(inst_b.players))
    before_sheet = deepcopy(inst_b.players[seat_uid])
    adopt = await env.api.adopt_ruleset_character_card(gk_b, seat_uid, card_id, gm_authority=True)
    assert adopt.get("ok") is False, adopt
    assert adopt.get("error_code") == "INVALID_RULESET_CHARACTER", adopt
    assert f"background:{BG_ID}" in str(adopt.get("error") or ""), adopt
    assert inst_b.players[seat_uid] == before_sheet


# ---- V18 double click / idempotency ---------------------------------------


@pytest.mark.asyncio
async def test_concurrent_and_sequential_double_click_produce_one_game(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "DoubleClick")
    rev = _preview(env, [BG_PID])["selection_revision"]

    kw = dict(
        rule_id="dnd2024_srd", players=[card], language="en", solo=True, gm_uid="gm1",
        module_selection=_sel([BG_PID]), selection_revision=rev, creation_request_id="req-double-1",
    )
    r1, r2 = await asyncio.gather(
        env.api.create_game("template_world", **kw),
        env.api.create_game("template_world", **kw),
    )
    assert r1.get("ok") is True and r2.get("ok") is True, (r1, r2)
    assert r1["game_key"] == r2["game_key"]
    assert len(env.registry.list_all()) == 1

    r3 = await env.api.create_game("template_world", **kw)
    assert r3.get("ok") is True and r3["game_key"] == r1["game_key"]
    assert len(env.registry.list_all()) == 1

    # Same creation_request_id with different selection intent -> conflict, not a second game or wrong receipt.
    other_card = _build_card_for(env, [OTHER_PID], f"background:{OTHER_BG_ID}", "OtherReq")
    r4 = await env.api.create_game(
        "template_world", rule_id="dnd2024_srd", players=[other_card], language="en", solo=True, gm_uid="gm1",
        module_selection=_sel([OTHER_PID]), selection_revision=_preview(env, [OTHER_PID])["selection_revision"],
        creation_request_id="req-double-1",
    )
    assert r4.get("ok") is False and r4.get("error_code")
    assert len(env.registry.list_all()) == 1

    # Cross-owner reuse of the same client request id does not leak the first owner's receipt.
    r5 = await env.api.create_game("template_world", **{**kw, "gm_uid": "gm2"})
    assert r5.get("ok") is True, r5
    assert r5["game_key"] != r1["game_key"]
    assert len(env.registry.list_all()) == 2


# ---- failure & mid-create drift atomicity ---------------------------------


def _snapshot_world_and_books(env: Any) -> tuple[set[str], set[str], set[str]]:
    templates = {p.name for p in env.worlds_dir.glob("*.json")}
    worlds = {str(w.get("id") or w.get("world_id") or "") for w in env.lorebook.list_worlds()} if hasattr(env.lorebook, "list_worlds") else set()
    cards = {str(c["id"]) for c in env.api.list_character_cards()["cards"]}
    return templates, worlds, cards


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_point", ["player_second", "opening"])
async def test_creation_failure_rolls_back_game_cards_world_books_locks_and_tempfiles(env, monkeypatch, failure_point) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card1 = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "FirstSeat")
    card2 = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "SecondSeat")
    pv = _preview(env, [BG_PID], world_id="c04_fail_world")
    rev = pv["selection_revision"]
    templates0, worlds0, cards0 = _snapshot_world_and_books(env)
    saves0 = _save_files(env)

    if failure_point == "player_second":
        orig_create_player = env.api.create_player
        calls = []

        async def flaky_player(game_key, character, **kw):
            calls.append(character.get("name") or character.get("character_name"))
            if len(calls) == 2:
                return {"ok": False, "error": "injected second seat failure", "error_code": "INJECTED"}
            return await orig_create_player(game_key, character, **kw)

        monkeypatch.setattr(env.api, "create_player", flaky_player)
    else:
        async def boom_start_game(instance):
            raise RuntimeError("injected opening failure")

        monkeypatch.setattr(env.api._game_lifecycle._dependencies.handler, "start_game", boom_start_game)

    res = await env.api.create_game(
        "c04_fail_world", rule_id="dnd2024_srd", players=[card1, card2], language="en", solo=True,
        gm_uid="gm1", custom_world=True, create_lorebook=True, module_selection=_sel([BG_PID]),
        selection_revision=rev, creation_request_id=_new_req_id(),
    )
    assert res["ok"] is False and res.get("error_code"), res
    if failure_point == "player_second":
        assert len(calls) == 2, (calls, res)
    assert env.registry.list_all() == []
    assert _save_files(env) == saves0
    t1, w1, c1 = _snapshot_world_and_books(env)
    assert t1 == templates0, (templates0, t1)
    assert w1 == worlds0
    assert c1 == cards0
    assert _all_game_bindings(env) == []
    assert not (env.data_dir / "saves" / "c04_fail_world").exists()


@pytest.mark.asyncio
async def test_mid_create_drift_between_pair_install_and_commit_is_rejected_and_rolled_back(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "DriftHero")
    rev = _preview(env, [BG_PID], world_id="c04_drift_world")["selection_revision"]
    saves0 = _save_files(env)

    # Mutate selected package content right after opening started (pair already installed,
    # players already persisted once) but BEFORE transaction.commit.
    orig_start = env.api._game_lifecycle._dependencies.handler.start_game
    mutated = {"done": False}

    async def start_then_mutate(instance):
        # First persistence already happened during create_player: pair must be on disk & consistent.
        data = _persisted_payload(env, "|".join(instance.game_key))
        assert data["modules"]["module_selection"]["package_ids"] == [BG_PID]
        assert data["modules"]["content_pack_lock"]["selection_digest"] == data["modules"]["module_selection"]["record_digest"]
        narration = await orig_start(instance)
        rt = env.host.plugins[BG_PID]
        growth = Path(rt.directory) / "packs" / "dnd2024" / "growth.json"
        rows = json.loads(growth.read_text(encoding="utf-8"))
        rows[0]["name"] = "Drifted During Opening Longer"
        growth.write_text(json.dumps(rows), encoding="utf-8")
        lock_svc.clear_digest_cache()
        mutated["done"] = True
        return narration

    monkeypatch.setattr(env.api._game_lifecycle._dependencies.handler, "start_game", start_then_mutate)
    res = await env.api.create_game(
        "c04_drift_world", rule_id="dnd2024_srd", players=[card], language="en", solo=True,
        gm_uid="gm1", custom_world=True, create_lorebook=True, module_selection=_sel([BG_PID]),
        selection_revision=rev, creation_request_id=_new_req_id(),
    )
    assert mutated["done"] is True
    assert res["ok"] is False and res.get("error_code"), res
    assert env.registry.list_all() == []
    assert _save_files(env) == saves0
    assert not (env.worlds_dir / "c04_drift_world.json").exists()
    assert _all_game_bindings(env) == []


# ---- reset / restart preserve selection -----------------------------------


@pytest.mark.asyncio
async def test_reset_and_restart_preserve_explicit_selection_without_global_rebind(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "ResetHero")
    res = await _create_explicit(env, [BG_PID], card)
    assert res.get("ok") is True, res
    gk = res["game_key"]
    parsed = env.api._parse_key(gk)
    inst0 = env.registry.get(parsed)
    rec0 = deepcopy(inst0.modules["module_selection"])

    # Global scope now has unrelated extra package enabled; reset/restart must not fold it in.
    await _install_pack(env, "pack-c04-global-extra", _bg_pack("pack-c04-global-extra", "c04_global_bg", "Global Extra"), scope="global")

    # restart_game preserves seats; reset_game wipes seats for a fresh run. Run restart first.
    r_restart = await env.api.restart_game(gk)
    assert r_restart.get("ok") is True, r_restart
    inst_r = env.registry.get(parsed)
    assert sel_mod.inspect_selection(inst_r)["mode"] == sel_mod.MODE_EXPLICIT
    assert inst_r.modules["module_selection"] == rec0
    assert lock_mod.evaluate(inst_r)["locked"] is False

    r_reset = await env.api.reset_game(gk)
    assert r_reset.get("ok") is True, r_reset
    inst2 = env.registry.get(parsed)
    assert sel_mod.inspect_selection(inst2)["mode"] == sel_mod.MODE_EXPLICIT
    assert inst2.modules["module_selection"] == rec0
    assert lock_mod.evaluate(inst2)["locked"] is False


# ---- C04 independent-review regressions (revision coverage, precise rollback, receipts) ----


def _global_card(env: Any, name: str) -> dict[str, Any]:
    runtime = env.api._ruleset_registry.resolve({"runtime": {"id": RT_ID, "minimum_version": 1}})
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    draft = {**preset["draft"], "locale": "en", "name": name}
    fin = env.api.ruleset_builder_finalize("dnd2024_srd", draft, "en")
    assert fin.get("character"), fin
    return fin["character"]


@pytest.mark.asyncio
async def test_world_template_edit_stales_revision_but_language_switch_does_not(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "WorldRevHero")
    rev_en = _preview(env, [BG_PID], language="en")["selection_revision"]
    rev_zh = _preview(env, [BG_PID], language="zh-CN")["selection_revision"]
    assert rev_en == rev_zh

    tpath = env.worlds_dir / "template_world.json"
    tpl = json.loads(tpath.read_text(encoding="utf-8"))
    tpl["description"] = "UNCONFIRMED TEMPLATE EDIT AFTER PREVIEW"
    tpath.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")

    res = await _create_explicit(env, [BG_PID], card, revision=rev_en, world_id="template_world")
    assert res.get("ok") is False and res.get("error_code") == "module_selection_stale", res
    assert any(d.get("change") == "world_content_changed" for d in res.get("diffs", [])), res
    assert env.registry.list_all() == []
    assert tpath.exists()


@pytest.mark.asyncio
async def test_world_template_toctou_between_prepare_and_materialize_rejected(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "ToctouHero")
    rev = _preview(env, [BG_PID], world_id="template_world")["selection_revision"]

    port = env.api._explicit_selection
    orig_prepare = port.prepare
    tpath = env.worlds_dir / "template_world.json"
    calls: list[int] = []

    def prepare_then_edit(**kw: Any) -> dict[str, Any]:
        prepared = orig_prepare(**kw)
        if prepared.get("ok"):
            calls.append(1)
            tpl = json.loads(tpath.read_text(encoding="utf-8"))
            tpl["description"] = "TOCTOU WORLD TEMPLATE MUTATION"
            tpath.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")
        return prepared

    monkeypatch.setattr(port, "prepare", prepare_then_edit)
    res = await _create_explicit(env, [BG_PID], card, revision=rev, world_id="template_world")
    assert len(calls) == 1
    assert res.get("ok") is False and res.get("error_code") == "module_selection_stale", res
    assert any(d.get("change") == "world_content_changed" for d in res.get("diffs", [])), res
    assert env.registry.list_all() == []
    assert tpath.exists() and "TOCTOU WORLD TEMPLATE MUTATION" in tpath.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_adventure_version_digest_change_stales_revision_and_materialization_check(env, monkeypatch) -> None:
    await _three_packs(env)
    port = env.api._explicit_selection
    state = {"version": "1.0.0", "content_digest": "sha256:aaaa"}

    def fake_bind(adventure_id, runtime, world_id, language, skind, sid, rule_id):
        return {
            "adventure_id": adventure_id, "source_kind": skind or "world", "source_id": sid or "",
            "version": state["version"], "content_digest": state["content_digest"],
        }

    port.set_preview_overrides(lambda: {"resolve_adventure_binding": fake_bind})
    try:
        pv = port.preview({
            "rule_id": "dnd2024_srd", "language": "en", "world_id": "template_world",
            "adventure_id": "adv_c04", "adventure_source_kind": "world", "adventure_source_id": "",
            "module_selection": _sel([BG_PID]), "viewer_is_gm": False,
        })
        assert pv.get("ok") is True, pv
        rev = pv["selection_revision"]
        prep = port.prepare(
            rule_id="dnd2024_srd", language="en", world_id="template_world",
            adventure_id="adv_c04", adventure_source_kind="world", adventure_source_id="",
            module_selection=_sel([BG_PID]), selection_revision=rev,
        )
        assert prep.get("ok") is True, prep

        state["version"] = "1.1.0"
        state["content_digest"] = "sha256:bbbb"
        pv2 = port.preview({
            "rule_id": "dnd2024_srd", "language": "en", "world_id": "template_world",
            "adventure_id": "adv_c04", "adventure_source_kind": "world", "adventure_source_id": "",
            "module_selection": _sel([BG_PID]), "viewer_is_gm": False,
        })
        assert pv2["selection_revision"] != rev
        prep2 = port.prepare(
            rule_id="dnd2024_srd", language="en", world_id="template_world",
            adventure_id="adv_c04", adventure_source_kind="world", adventure_source_id="",
            module_selection=_sel([BG_PID]), selection_revision=rev,
        )
        assert prep2.get("ok") is False and prep2.get("error_code") == "module_selection_stale", prep2
        assert any(d.get("change") == "adventure_changed" for d in prep2.get("diffs", [])), prep2

        # TOCTOU check with binding mutated after prepare succeeds.
        state["version"] = "1.0.0"
        state["content_digest"] = "sha256:aaaa"
        prep3 = port.prepare(
            rule_id="dnd2024_srd", language="en", world_id="template_world",
            adventure_id="adv_c04", adventure_source_kind="world", adventure_source_id="",
            module_selection=_sel([BG_PID]), selection_revision=rev,
        )
        assert prep3.get("ok") is True, prep3
        state["content_digest"] = "sha256:cccc"
        diffs = port.verify_materialization_inputs(
            prep3["fingerprints"], world_id="template_world", adventure_id="adv_c04",
            adventure_binding=fake_bind("adv_c04", None, "template_world", "en", "world", "", "dnd2024_srd"),
        )
        assert diffs and any(d.get("change") == "adventure_changed" for d in diffs), diffs
    finally:
        port.set_preview_overrides(None)


@pytest.mark.asyncio
async def test_rollback_preserves_concurrent_cards_and_deletes_only_own(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    seed_res = env.api.save_character_card(_global_card(env, "PreExistingSeed"))
    assert seed_res.get("ok") is True, seed_res
    seed_id = str(seed_res["card"]["id"])

    legacy_card = _global_card(env, "LegacySeatBase")
    r_l = await env.api.create_game("template_world", rule_id="dnd2024_srd", players=[legacy_card], language="en", solo=True, gm_uid="gmL")
    assert r_l.get("ok") is True, r_l
    gk_l = r_l["game_key"]

    ids_before_a = {str(c["id"]) for c in env.api.list_character_cards()["cards"]}
    rev = _preview(env, [BG_PID], world_id="template_world")["selection_revision"]
    hook_evidence: dict[str, Any] = {}

    async def concurrent_then_fail(instance):
        own_ids = {str(c["id"]) for c in env.api.list_character_cards()["cards"]}
        direct_res = env.api.save_character_card({**_global_card(env, "ConcurrentDirect"), "rule_id": "dnd2024_srd"})
        join_res = await env.api.create_player(gk_l, _global_card(env, "ConcurrentJoinL"), assign_new_id=True)
        cards_now = env.api.list_character_cards()["cards"]
        hook_evidence["direct_ok"] = direct_res.get("ok")
        hook_evidence["join_ok"] = join_res.get("ok")
        hook_evidence["direct_id"] = str((direct_res.get("card") or {}).get("id") or "")
        hook_evidence["ids_added_in_window"] = {str(c["id"]) for c in cards_now} - own_ids
        hook_evidence["names_at_end"] = {str(c["id"]): str(c.get("character_name")) for c in cards_now}
        raise RuntimeError("injected opening failure after concurrent saves")

    monkeypatch.setattr(env.api._game_lifecycle._dependencies.handler, "start_game", concurrent_then_fail)
    res_a = await _create_explicit(
        env, [BG_PID], _global_card(env, "OwnSeatA"), revision=rev, world_id="template_world", gm_uid="gmA",
        creation_request_id="req-rollback-cards-a",
    )
    assert res_a.get("ok") is False and res_a.get("error_code") == "GAME_CREATE_FAILED", res_a
    assert hook_evidence["direct_ok"] is True and hook_evidence["join_ok"] is True, hook_evidence

    cards_after = env.api.list_character_cards()["cards"]
    ids_after = {str(c["id"]) for c in cards_after}
    names_after = [str(c.get("character_name")) for c in cards_after]

    own_ids_in_window = [
        cid for cid, name in hook_evidence["names_at_end"].items() if name == "OwnSeatA" and cid not in ids_before_a
    ]
    assert len(own_ids_in_window) == 1, hook_evidence["names_at_end"]
    assert own_ids_in_window[0] not in ids_after, "own transaction card survived rollback"
    assert "ConcurrentDirect" in names_after and "ConcurrentJoinL" in names_after
    assert hook_evidence["direct_id"] in ids_after
    assert seed_id in ids_after
    inst_l = env.registry.get(env.api._parse_key(gk_l))
    assert len(inst_l.players) == 2


@pytest.mark.asyncio
async def test_rollback_cleans_legacy_lorebook_copy_new_and_existing_worlds(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _global_card(env, "LoreCopyHero")
    lb = env.lorebook
    lb.create_world("src_lb_c04_reg", "Source World")
    lb.add_entry({"id": "src_e1", "world_id": "src_lb_c04_reg", "name": "Sword", "content": "lore", "keywords": ["sword"]})
    lb.create_world("c04_lb_pre_reg", "Pre-existing World")
    lb.add_entry({"id": "orig_e", "world_id": "c04_lb_pre_reg", "name": "Orig", "content": "orig", "keywords": ["orig"]})

    calls: list[int] = []

    async def boom_start(instance):
        calls.append(1)
        raise RuntimeError("injected opening failure")

    monkeypatch.setattr(env.api._game_lifecycle._dependencies.handler, "start_game", boom_start)
    res_a = await _create_explicit(
        env, [BG_PID], card, world_id="c04_lb_new_reg", lorebook_world_id="src_lb_c04_reg",
        blank_lorebook=True, custom_world=False, create_lorebook=False, gm_uid="gm1",
    )
    res_b = await _create_explicit(
        env, [BG_PID], card, world_id="c04_lb_pre_reg", lorebook_world_id="src_lb_c04_reg",
        blank_lorebook=True, custom_world=False, create_lorebook=False, gm_uid="gm1",
    )
    assert len(calls) == 2, (res_a, res_b)
    assert res_a.get("error_code") == "GAME_CREATE_FAILED" and res_b.get("error_code") == "GAME_CREATE_FAILED"
    assert lb.get_world("c04_lb_new_reg") is None and list(lb.list_entries("c04_lb_new_reg")) == []
    assert [e["id"] for e in lb.list_entries("c04_lb_pre_reg")] == ["orig_e"]


@pytest.mark.asyncio
async def test_receipt_missing_id_reorder_fingerprint_and_deleted_game_replay(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID, OTHER_PID], f"background:{BG_ID}", "RcptHero")
    rev = _preview(env, [BG_PID, OTHER_PID])["selection_revision"]

    async def no_id_create():
        return await env.api.create_game(
            "template_world", rule_id="dnd2024_srd", players=[card], language="en", solo=True, gm_uid="gm1",
            module_selection=_sel([BG_PID]), selection_revision=rev, creation_request_id="",
        )

    missing_res, concurrent_missing = await asyncio.gather(no_id_create(), no_id_create())
    assert missing_res.get("ok") is False and missing_res.get("error_code") == "module_selection_invalid"
    assert concurrent_missing.get("ok") is False
    assert env.registry.list_all() == []

    kw = dict(
        rule_id="dnd2024_srd", players=[card], language="en", solo=True, gm_uid="gm1",
        selection_revision=rev, creation_request_id="req-ord-c04",
    )
    r1 = await env.api.create_game("template_world", module_selection=_sel([BG_PID, OTHER_PID]), **kw)
    r2 = await env.api.create_game("template_world", module_selection=_sel([OTHER_PID, BG_PID]), **kw)
    assert r1.get("ok") is True and r2.get("ok") is True, (r1, r2)
    assert r2.get("creation_reused") is True and r1["game_key"] == r2["game_key"]
    assert len(env.registry.list_all()) == 1

    r_name = await env.api.create_game(
        "template_world", game_name="ChangedGameName", module_selection=_sel([BG_PID, OTHER_PID]), **kw,
    )
    assert r_name.get("ok") is False and r_name.get("error_code") == "module_selection_request_conflict", r_name
    r_lang = await env.api.create_game(
        "template_world", module_selection=_sel([BG_PID, OTHER_PID]), **{**kw, "language": "zh-CN"},
    )
    assert r_lang.get("ok") is False and r_lang.get("error_code") == "module_selection_request_conflict", r_lang
    assert len(env.registry.list_all()) == 1

    del_kw = {
        **kw, "creation_request_id": "req-del-c04", "players": [_global_card(env, "DelHero")],
        "selection_revision": _preview(env, [BG_PID])["selection_revision"],
    }
    r_del1 = await env.api.create_game("template_world", module_selection=_sel([BG_PID]), **del_kw)
    assert r_del1.get("ok") is True, r_del1
    old_gk = r_del1["game_key"]
    d = env.api.delete_game(old_gk)
    assert d.get("ok") is True and env.registry.get(env.api._parse_key(old_gk)) is None

    r_del2 = await env.api.create_game("template_world", module_selection=_sel([BG_PID]), **del_kw)
    assert r_del2.get("ok") is True, r_del2
    assert not r_del2.get("creation_reused")
    assert env.registry.get(env.api._parse_key(r_del2["game_key"])) is not None


@pytest.mark.asyncio
async def test_preview_and_create_routes_reject_bad_bodies_and_missing_request_id(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    card = _build_card_for(env, [BG_PID], f"background:{BG_ID}", "RouteHero")
    rev = _preview(env, [BG_PID], world_id="template_world")["selection_revision"]
    app = web.Application()
    app["api"] = env.api
    app.router.add_post("/api/games/create", api_create_game)
    app.router.add_post("/api/games/creation-preview", api_preview_game)

    async with TestClient(TestServer(app)) as client:
        r1 = await client.post("/api/games/creation-preview", json=[1, 2])
        assert r1.status == 400, (r1.status, await r1.text())
        assert (await r1.json()).get("ok") is False

        r2 = await client.post(
            "/api/games/creation-preview", data="{not-json", headers={"Content-Type": "application/json"},
        )
        assert r2.status == 400

        r3 = await client.post("/api/games/create", json={
            "world_id": "template_world", "rule_id": "dnd2024_srd", "solo": True,
            "players": [card], "module_selection": _sel([BG_PID]), "selection_revision": rev,
        })
        body3 = await r3.json()
        assert r3.status == 400 and body3.get("error_code") == "module_selection_invalid", (r3.status, body3)
    assert env.registry.list_all() == []


@pytest.mark.asyncio
async def test_rollback_removes_library_card_when_save_instance_fails_after_card_write(env, monkeypatch) -> None:
    await _three_packs(env)
    _enable_gate(monkeypatch)
    seed_res = env.api.save_character_card(_global_card(env, "SeedBeforeSaveFail"))
    assert seed_res.get("ok") is True
    seed_id = str(seed_res["card"]["id"])
    saves0 = _save_files(env)
    rev = _preview(env, [BG_PID], world_id="c04_savefail_world")["selection_revision"]

    orig_save = env.registry.save
    observed: dict[str, Any] = {"calls": 0, "card_ids_at_fail": []}

    async def fail_first_save(instance):
        names = {str(c.get("character_name")): str(c.get("id")) for c in env.api.list_character_cards()["cards"]}
        if "SaveFailSeat" in names and observed["calls"] == 0:
            observed["calls"] += 1
            observed["card_ids_at_fail"] = [names["SaveFailSeat"]]
            raise OSError("simulated disk failure on first state.json write")
        return await orig_save(instance)

    monkeypatch.setattr(env.registry, "save", fail_first_save)
    res = await _create_explicit(
        env, [BG_PID], _global_card(env, "SaveFailSeat"), revision=rev,
        world_id="c04_savefail_world", custom_world=True, create_lorebook=True,
        gm_uid="gm1", creation_request_id="req-savefail-1",
    )
    assert observed["calls"] == 1, (observed, res)
    assert res.get("ok") is False, res
    ids_after = {str(c["id"]) for c in env.api.list_character_cards()["cards"]}
    assert observed["card_ids_at_fail"][0] not in ids_after, "card written before failed save_instance leaked"
    assert seed_id in ids_after
    assert env.registry.list_all() == []
    assert _save_files(env) == saves0
