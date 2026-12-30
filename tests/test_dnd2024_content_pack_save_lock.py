"""L5d1 acceptance: content-pack save lock (minimal read-only lock + GM re-stamp).

Covers semantic digest boundaries, cross-ruleset/generic impact boundary,
lazy non-polluting first-write stamping, live unlock on env restore, real HTTP
run_write_admission 409 payloads, hot-update lock, and GM re-stamp with stale guard.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine import module_hooks
from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.game_state_codec import GameStateCodec
from src.engine.modules import content_pack_lock as lock_mod
from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem
from src.webui.run_write_admission import run_write_admission
from src.webui.routes.games import register_games
from src.webui.services import content_pack_lock as svc
from tests.test_module_install_hardening import _make_api, _zip_payload

ROOT = Path(__file__).resolve().parents[1]
RT_ID = "core:dnd2024"


def _monster(mid: str, hp: int, label: str) -> dict[str, Any]:
    return {
        "kind": "monster", "profile_id": mid, "name": mid, "source_ref": label,
        "hp": hp, "armor_class": 12, "speed": 30, "speeds": {"walk": 30},
        "cr": "1/4", "size": "small",
        "abilities": {"str": 10, "dex": 12, "con": 10, "int": 10, "wis": 10, "cha": 10},
        "attacks": [{"id": "bite", "name": "Bite", "damage": "1d4", "attack_bonus": 2}],
    }


def _pack_files(pid: str, *, version: str = "1.0.0", hp: int = 20) -> dict[str, bytes]:
    label = f"module:{pid}"
    manifest = {
        "schema_version": 1, "id": pid, "name": pid, "version": version,
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog", "default_locale": "en",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        "packs/dnd2024/monsters.json": json.dumps([_monster("lock_wolf", hp, label)]).encode("utf-8"),
    }


def _coc_pack() -> dict[str, bytes]:
    manifest = {
        "schema_version": 1, "id": "coc-only", "name": "CoC Only", "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "requires": {"rulesets": [{"id": "core:coc7", "minimum_version": 1}]},
        "declared_contributions": [{
            "kind": "content", "contribution_id": "coc_item", "content_kind": "coc_relic",
            "record_id_field": "id", "keys": ["id", "name"], "required_keys": ["id"],
            "directory": "data/coc",
        }],
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        "data/coc/c1.json": json.dumps({"id": "c1", "name": "Coc Relic"}).encode("utf-8"),
    }


def _generic_pack() -> dict[str, bytes]:
    manifest = {
        "schema_version": 1, "id": "gen-other", "name": "Generic Other", "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog", "default_locale": "en",
        "declared_contributions": [
            {
                "kind": "content", "contribution_id": "lore_decl", "content_kind": "lore_note",
                "record_id_field": "id", "keys": ["id", "text"], "required_keys": ["id"],
                "directory": "data/lore",
            },
            {
                "kind": "views", "contribution_id": "ui",
                "templates": {"note_card": {"component": "card", "title": "Note", "children": [{"component": "text", "text": "hi"}]}},
                "views": [{
                    "view_id": "gen.note", "surface": "compendium_entry",
                    "target": {"kind": "pack:gen-other:lore_note"}, "template": "note_card",
                    "visibility": "player",
                }],
            },
        ],
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        "data/lore/n1.json": json.dumps({"id": "n1", "text": "Original"}).encode("utf-8"),
    }


async def _install(api: Any, files: dict[str, bytes], pid: str, *, overwrite: bool = False) -> None:
    payload = _zip_payload(files, pid)
    if overwrite:
        res = await api.import_module(payload, overwrite=True)
    else:
        pv = api.preview_module_import(payload)
        assert pv["blockers"] == [], (pid, pv["blockers"])
        res = await api.import_module(payload)
    assert res.get("ok", True) is not False, (pid, res)
    en = await api.update_plugin_config(pid, {"enabled": True})
    assert en.get("ok") is True, en


def _fake_rt(manifest: dict[str, Any], root: Path, **kw: Any) -> SimpleNamespace:
    data = {
        "manifest": manifest, "directory": root, "ruleset_catalogs_root": root,
        "ruleset_catalog_directories": tuple(manifest.get("ruleset_catalogs") or ()),
        "adventure_packages_root": None, "adventure_package_directories": (),
        "status": "active", "config": {"enabled": True},
    }
    data.update(kw)
    return SimpleNamespace(**data)


def _dnd_instance_binding() -> SimpleNamespace:
    return SimpleNamespace(
        adventure_binding={},
        modules={"ruleset_runtime": {"binding": {"id": RT_ID}}},
    )


def test_semantic_digest_scope_and_impact_domain(tmp_path: Path) -> None:
    root = tmp_path / "pack"
    (root / "packs/dnd2024").mkdir(parents=True)
    (root / "data/notes").mkdir(parents=True)
    (root / "locales/views").mkdir(parents=True)
    manifest = {
        "id": "p1", "version": "1.0.0", "plugin_type": "content-pack",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT_ID}]},
        "declared_contributions": [
            {"kind": "content", "content_kind": "note", "directory": "data/notes"},
            {"kind": "views", "templates": {"t": {"component": "card", "children": [{"component": "text", "text": "v1"}]}}, "views": []},
            {"kind": "mechanics", "contribution_id": "m1", "sha256": "sha256:aaa", "state_schema_version": 1},
        ],
    }
    (root / "packs/dnd2024/monsters.json").write_text('[{"id": "m", "hp": 10}]', encoding="utf-8")
    (root / "data/notes/n1.json").write_text('{"id": "n1", "tier": 1}', encoding="utf-8")
    (root / "locales/views/en.json").write_text('{"strings": {"k": "A"}}', encoding="utf-8")
    (root / "README.md").write_text("original readme", encoding="utf-8")
    rt = _fake_rt(manifest, root)
    svc.clear_digest_cache()
    d0 = svc.package_semantic_digest(rt)

    # README / locales display text changes never alter rule digest.
    (root / "README.md").write_text("edited readme", encoding="utf-8")
    (root / "locales/views/en.json").write_text('{"strings": {"k": "B"}}', encoding="utf-8")
    m_views = json.loads(json.dumps(manifest))
    m_views["declared_contributions"][1]["templates"]["t"]["children"][0]["text"] = "changed view copy"
    assert svc.package_semantic_digest(_fake_rt(m_views, root)) == d0

    # Rule data, custom kind schema and mechanics sha changes do alter digest.
    (root / "packs/dnd2024/monsters.json").write_text('[{"id": "m", "hp": 25}]', encoding="utf-8")
    d_hp = svc.package_semantic_digest(rt)
    assert d_hp != d0
    (root / "packs/dnd2024/monsters.json").write_text('[{"id": "m", "hp": 10}]', encoding="utf-8")
    assert svc.package_semantic_digest(rt) == d0
    m_mech = json.loads(json.dumps(manifest))
    m_mech["declared_contributions"][2]["sha256"] = "sha256:bbb"
    assert svc.package_semantic_digest(_fake_rt(m_mech, root)) != d0

    # Impact domain: CoC-only pack, generic unreferenced pack and CoC-only patch never enter DND stamp.
    runtimes = [
        _fake_rt({"id": "dnd-p", "version": "1.0.0", "plugin_type": "content-pack", "requires": {"rulesets": [{"id": RT_ID}]}}, tmp_path),
        _fake_rt({"id": "coc-p", "version": "1.0.0", "plugin_type": "content-pack", "requires": {"rulesets": [{"id": "core:coc7"}]}}, tmp_path),
        _fake_rt({"id": "gen-free", "version": "1.0.0", "plugin_type": "content-pack"}, tmp_path),
        _fake_rt({"id": "gen-bound", "version": "1.0.0", "plugin_type": "content-pack"}, tmp_path),
        _fake_rt({"id": "dnd-patch", "version": "1.0.0", "plugin_type": "content-pack", "declared_contributions": [
            {"kind": "definition_patch", "contribution_id": "p", "target": {"scope": "ruleset", "runtime_id": RT_ID}, "patches": []},
        ]}, tmp_path),
        _fake_rt({"id": "coc-patch", "version": "1.0.0", "plugin_type": "content-pack", "declared_contributions": [
            {"kind": "definition_patch", "contribution_id": "p", "target": {"scope": "ruleset", "runtime_id": "core:coc7"}, "patches": []},
        ]}, tmp_path),
    ]
    inst_ns = _dnd_instance_binding()
    inst_ns.adventure_binding = {"source_kind": "plugin", "source_id": "gen-bound"}
    domain = svc.candidate_entries(runtimes, inst_ns, RT_ID)
    assert set(domain) == {"dnd-p", "gen-bound", "dnd-patch"}, domain
    # Explicit pids lookup bypasses domain filter (for checking stamped baseline).
    looked_up = svc.candidate_entries(runtimes, inst_ns, RT_ID, pids={"coc-p", "gen-free"})
    assert set(looked_up) == {"coc-p", "gen-free"}


def _make_real_game(api: Any, tag: str) -> GameInstance:
    dnd_rt = api._ruleset_registry.get(RT_ID)
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    sheet = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Arden"})
    inst = GameInstance(
        game_key=("web", f"l5d1-{tag}", "bot"), rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    inst.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    inst.players["p1"] = {"character_name": "Bryn", "character_sheet": sheet}
    assert inst.bind_ruleset_runtime(sheet["rule_binding"])
    inst.state = GameState.ACTIVE_ACTION
    api._reg.register(inst)
    return inst


async def _http_client(api: Any) -> TestClient:
    @web.middleware
    async def identity(req: web.Request, handler: Any) -> web.Response:
        req["user_id"] = req.headers.get("X-Test-User", "gm")
        req["owner_authenticated"] = req.headers.get("X-Test-Owner", "0") == "1"
        return await handler(req)

    async def dummy_write(req: web.Request) -> web.Response:
        return web.json_response({"ok": True, "route": "write"})

    app = web.Application(middlewares=[identity, run_write_admission])
    app["api"] = api
    register_games(app)
    app.router.add_post("/api/games/{game_key}/test-write", dummy_write)
    client = TestClient(TestServer(app))
    await client.start_server()
    return client


@pytest.mark.asyncio
async def test_first_write_stamps_lazy_domain_and_save_roundtrip(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        # Vanilla game without content packs never materializes a lock slot.
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
        )
        clean = _make_real_game(api, "clean")
        assert "content_pack_lock" not in clean.modules
        async with clean.authoritative_write() as allowed:
            assert allowed is True
        assert "content_pack_lock" not in clean.modules

        await _install(api, _pack_files("lock-src"), "lock-src")
        await _install(api, _generic_pack(), "gen-other")

        inst = _make_real_game(api, "stamp")
        assert lock_mod.evaluate(inst)["stamped"] is False

        # Allowed hook must be pure read-only: never stamps or short-circuits later hooks.
        module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, "l5d1_probe_owner", lambda i: True)
        try:
            assert lock_mod._write_allowed(inst) is None
            assert module_hooks.ask(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, inst, default="fallback") is True
            assert "content_pack_lock" not in inst.modules
        finally:
            module_hooks.unregister_owner("l5d1_probe_owner")
        assert module_hooks.ask(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, inst, default=None) is None
        # Even entering authoritative_write without persisting must not stamp the save.
        async with inst.authoritative_write() as allowed:
            assert allowed is True
        assert "content_pack_lock" not in inst.modules

        # Persist through real registry save -> stamps lazily and writes state.json cleanly.
        await api.save_game_instance(inst)
        pkgs = inst.modules["content_pack_lock"]["packages"]
        assert set(pkgs) == {"lock-src"}, pkgs
        assert pkgs["lock-src"]["version"] == "1.0.0"
        saved = next((tmp_path / "data").rglob("state.json"))
        raw = json.loads(saved.read_text(encoding="utf-8"))
        assert raw["modules"]["content_pack_lock"]["packages"] == pkgs
        restored = GameStateCodec.decode(raw, instance_type=GameInstance, state_type=GameState)
        assert lock_mod.evaluate(restored)["stamped"] is True
        assert restored.modules["content_pack_lock"]["packages"] == pkgs
    finally:
        store.close()


@pytest.mark.asyncio
async def test_disable_locks_http_and_intents_and_reenable_auto_unlocks(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
        )
        await _install(api, _pack_files("lock-src"), "lock-src")
        inst = _make_real_game(api, "lock-http")
        async with inst.authoritative_write() as allowed:
            assert allowed is True
            await api.save_game_instance(inst)
        assert "lock-src" in inst.modules["content_pack_lock"]["packages"]

        client = await _http_client(api)
        try:
            gk = "|".join(inst.game_key)
            base_url = f"/api/games/{gk}"
            r0 = await client.post(f"{base_url}/test-write")
            assert r0.status == 200

            # Disable stamped pack -> real write gate, real intent and HTTP middleware all lock.
            assert (await api.update_plugin_config("lock-src", {"enabled": False}))["ok"] is True
            assert inst.run_writable() is False
            async with inst.authoritative_write() as allowed:
                assert allowed is False

            r_lock = await client.post(f"{base_url}/test-write")
            assert r_lock.status == 409
            body = await r_lock.json()
            assert body["error_code"] == "RUN_READ_ONLY"
            assert body["content_pack_lock"]["locked"] is True
            assert body["content_pack_lock"]["diffs"][0]["id"] == "lock-src"
            assert "lock-src" in body["error"]
            rule = RuleSystem(RuleBundleLoader().load_rule(ROOT / "templates" / "rules", "dnd2024_srd", "en"))
            api._ruleset_gameplay_dependencies = dataclasses.replace(
                api._ruleset_gameplay_dependencies, load_rule_for_game=lambda inst: rule,
            )
            combat_payload = {
                "type": "combat.start", "expected_version": 0, "submitted_by": "gm",
                "mode": "sandbox", "encounter_preset_id": "goblin_patrol", "player_positions": {"gm": 10},
            }
            denied_start = await api.ruleset_submit_intent(
                gk, "gm", True, {**combat_payload, "intent_id": "l5d1-locked-start"},
            )
            assert denied_start.get("ok") is False, denied_start

            status = await client.get(f"{base_url}/content-pack-lock")
            assert status.status == 200
            sbody = await status.json()
            assert sbody["locked"] is True and sbody["diffs"][0]["change"] == "not_enabled"

            p_status = await client.get(f"{base_url}/content-pack-lock", headers={"X-Test-User": "p1"})
            assert p_status.status == 403

            # Restore environment -> automatic unlock with zero restamp.
            assert (await api.update_plugin_config("lock-src", {"enabled": True}))["ok"] is True
            assert inst.run_writable() is True
            r_ok = await client.post(f"{base_url}/test-write")
            assert r_ok.status == 200
            allowed_start = await api.ruleset_submit_intent(
                gk, "gm", True, {**combat_payload, "intent_id": "l5d1-unlocked-start"},
            )
            assert allowed_start.get("ok") is True, allowed_start
        finally:
            await client.close()
    finally:
        store.close()


@pytest.mark.asyncio
async def test_hot_update_locks_and_gm_restamp_with_stale_guard(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
        )
        await _install(api, _pack_files("lock-src", version="1.0.0", hp=20), "lock-src")
        inst = _make_real_game(api, "hot")
        async with inst.authoritative_write() as allowed:
            assert allowed is True
            await api.save_game_instance(inst)

        client = await _http_client(api)
        try:
            gk = "|".join(inst.game_key)
            base_url = f"/api/games/{gk}"
            confirm = {"X-TRPG-Confirm": "true"}

            # Real hot update via import_module(overwrite=True) to version 1.1.0 and new HP.
            # Production cache invalidation must take effect without manually clearing _DIGEST_CACHE.
            await _install(api, _pack_files("lock-src", version="1.1.0", hp=35), "lock-src", overwrite=True)
            assert inst.run_writable() is False

            # Missing confirmation header is rejected with 403.
            assert (await client.post(f"{base_url}/content-pack-lock/restamp", json={"expected_fingerprint": "x"})).status == 403
            # Non-GM cannot restamp or inspect.
            assert (await client.post(f"{base_url}/content-pack-lock/restamp", json={"expected_fingerprint": "x"}, headers={**confirm, "X-Test-User": "p1"})).status == 403
            # HTTP write still locked.
            r_locked = await client.post(f"{base_url}/test-write")
            assert r_locked.status == 409 and "lock-src" in (await r_locked.json())["error"]

            # Stale fingerprint rejected without changing stamp.
            s1 = await (await client.get(f"{base_url}/content-pack-lock")).json()
            r_stale = await client.post(f"{base_url}/content-pack-lock/restamp", json={"expected_fingerprint": "sha256:wrong"}, headers=confirm)
            assert r_stale.status == 409
            assert (await r_stale.json())["error_code"] == "STALE_GUARD"
            assert inst.run_writable() is False

            # Correct fingerprint re-stamps atomically and persists.
            r_ok = await client.post(
                f"{base_url}/content-pack-lock/restamp",
                json={"expected_fingerprint": s1["stamp_fingerprint"]},
                headers=confirm,
            )
            assert r_ok.status == 200, await r_ok.text()
            r_json = await r_ok.json()
            assert r_json["ok"] is True and r_json["locked"] is False
            assert inst.run_writable() is True
            pkgs = inst.modules["content_pack_lock"]["packages"]
            assert pkgs["lock-src"]["version"] == "1.1.0"
            assert (await client.post(f"{base_url}/test-write")).status == 200

            # Corrupt slot schema fails closed, and GM can still recover via re-stamp.
            inst.modules["content_pack_lock"]["schema_version"] = 999
            assert inst.run_writable() is False
            s_bad = await (await client.get(f"{base_url}/content-pack-lock")).json()
            r_fix = await client.post(
                f"{base_url}/content-pack-lock/restamp",
                json={"expected_fingerprint": s_bad["stamp_fingerprint"]},
                headers=confirm,
            )
            assert r_fix.status == 200
            assert inst.run_writable() is True

            # Remove all stamped packs from environment and restamp to empty domain:
            # the old baseline slot must be dropped so the save is not re-locked by old stamp.
            assert (await api.update_plugin_config("lock-src", {"enabled": False}))["ok"] is True
            assert inst.run_writable() is False
            s_empty = await (await client.get(f"{base_url}/content-pack-lock")).json()
            r_empty = await client.post(
                f"{base_url}/content-pack-lock/restamp",
                json={"expected_fingerprint": s_empty["stamp_fingerprint"]},
                headers=confirm,
            )
            assert r_empty.status == 200 and (await r_empty.json())["ok"] is True
            assert "content_pack_lock" not in inst.modules
            assert inst.run_writable() is True
            assert "content_pack_lock" not in inst.modules
        finally:
            await client.close()
    finally:
        store.close()


@pytest.mark.asyncio
async def test_legacy_unstamped_save_not_polluted_by_recovery_periodic_save_or_denied_post(tmp_path: Path) -> None:
    """P0-1: recover_all, save_all_active, run_writable and 403 POST never stamp legacy saves."""
    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
            revision_provider=lambda: getattr(_host, "mechanics_revision", None),
        )
        # Save an unstamped legacy game to disk BEFORE any content pack is enabled.
        inst = _make_real_game(api, "legacy")
        await api.save_game_instance(inst)
        assert "content_pack_lock" not in inst.modules

        # Now install/enable a content pack and reload via recover_all().
        await _install(api, _pack_files("lock-src"), "lock-src")
        api._reg._instances.clear()
        recovered = await api._reg.recover_all()
        assert len(recovered) == 1
        reloaded = recovered[0]
        assert "content_pack_lock" not in reloaded.modules

        # Read-only check and periodic save_all_active must keep the legacy save unstamped.
        assert reloaded.run_writable() is True
        await api._reg.save_all_active()
        assert "content_pack_lock" not in reloaded.modules

        # A 403-rejected POST going through run_write_admission must not stamp it either.
        client = await _http_client(api)
        try:
            gk = "|".join(reloaded.game_key)
            r403 = await client.post(
                f"/api/games/{gk}/roll-requests",
                json={"run_id": reloaded.run_id, "formula": "d20", "target_uids": ["p1"], "operation_id": "op1"},
                headers={"X-Test-User": "p1"},
            )
            assert r403.status == 403
            assert "content_pack_lock" not in reloaded.modules

            # Only a real persisted authoritative write stamps the legacy save.
            r_ok = await client.post(
                f"/api/games/{gk}/roll-requests",
                json={"run_id": reloaded.run_id, "formula": "d20", "target_uids": ["p1"], "operation_id": "op2"},
                headers={"X-Test-User": "gm"},
            )
            assert r_ok.status == 200
            assert "lock-src" in reloaded.modules["content_pack_lock"]["packages"]
        finally:
            await client.close()
    finally:
        store.close()


@pytest.mark.asyncio
async def test_locked_save_blocks_run_story_lorebooks_and_manual_rolls_direct(tmp_path: Path) -> None:
    """P0-2: direct service writers (run_story, game_lorebooks, manual_rolls) obey content_pack_lock."""
    from src.engine.participant_view import Viewer
    from src.webui.services.game_lorebooks import GameLorebookDependencies, GameLorebookService

    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
            revision_provider=lambda: getattr(_host, "mechanics_revision", None),
        )
        await _install(api, _pack_files("lock-src"), "lock-src")
        inst = _make_real_game(api, "bypass")
        gk = "|".join(inst.game_key)
        await api.save_game_instance(inst)
        assert "lock-src" in inst.modules["content_pack_lock"]["packages"]

        # Create one manual roll while unlocked so we can test resolve/cancel when locked.
        created = await api.create_manual_roll_request(
            gk, "gm",
            {"run_id": inst.run_id, "formula": "d20", "target_uids": ["p1"], "operation_id": "pre-lock"},
            is_gm=True,
        )
        assert created.get("ok") is True
        rid = created["request"]["id"]

        # Lock the save by disabling the stamped pack.
        assert (await api.update_plugin_config("lock-src", {"enabled": False}))["ok"] is True
        assert inst.run_writable() is False

        # 1) RunStoryService.mutate blocks prepare/materials/commit under lock.
        gm_viewer = Viewer(kind="gm", uid="gm")
        for action in ("prepare", "materials", "commit"):
            res = await api.run_story.mutate(gk, gm_viewer, action, {"run_id": inst.run_id})
            assert res.get("ok") is False and res.get("error_code") == "RUN_READ_ONLY", (action, res)
            assert res.get("content_pack_lock", {}).get("locked") is True

        # 2) ManualRollService direct calls (bypassing HTTP middleware) are all blocked.
        for call_res in (
            await api.create_manual_roll_request(
                gk, "gm", {"run_id": inst.run_id, "formula": "d20", "target_uids": ["p1"], "operation_id": "op-locked"}, is_gm=True,
            ),
            await api.resolve_manual_roll_request(gk, "p1", rid, {"run_id": inst.run_id}, is_gm=False),
            await api.cancel_manual_roll_request(gk, "gm", rid, {"run_id": inst.run_id}, is_gm=True),
            await api.quick_manual_roll(gk, "p1", {"run_id": inst.run_id, "formula": "d20", "operation_id": "q-locked"}, is_gm=False),
        ):
            assert call_res.get("ok") is False and call_res.get("error_code") == "RUN_READ_ONLY", call_res

        # 3) GameLorebookService.apply direct call (Agent / UI action path) is blocked.
        lb_svc = GameLorebookService(GameLorebookDependencies(
            store=store,
            get_game=api.get_game_instance,
            list_books=lambda: {"books": []},
            save_instance=api.save_game_instance,
        ))
        lb_res = await lb_svc.apply(gk, [], "gm")
        assert lb_res.get("ok") is False and lb_res.get("error_code") == "RUN_READ_ONLY", lb_res
    finally:
        store.close()


@pytest.mark.asyncio
async def test_restamp_refuses_ended_and_finale_frozen_runs(tmp_path: Path) -> None:
    """P0-3: restamp never penetrates GameState.ENDED or run_finale freeze."""
    from src.engine.modules import run_finale

    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
            revision_provider=lambda: getattr(_host, "mechanics_revision", None),
        )
        await _install(api, _pack_files("lock-src"), "lock-src")
        inst = _make_real_game(api, "frozen")
        await api.save_game_instance(inst)
        fp = lock_mod.evaluate(inst)["stamp_fingerprint"]

        # Freeze via run_finale.prepare, then disable content pack.
        run_finale.prepare(inst)
        assert run_finale.writable(inst) is False
        assert (await api.update_plugin_config("lock-src", {"enabled": False}))["ok"] is True

        status_f, body_f = await svc.restamp_game_lock(inst, api.save_game_instance, fp)
        assert status_f == 409 and body_f["error_code"] == "RUN_READ_ONLY"
        assert "lock-src" in inst.modules["content_pack_lock"]["packages"]

        # Archive as ENDED -> restamp must return 409 RUN_ENDED.
        inst.state = GameState.ENDED
        status_e, body_e = await svc.restamp_game_lock(inst, api.save_game_instance, fp)
        assert status_e == 409 and body_e["error_code"] == "RUN_ENDED"
        assert "lock-src" in inst.modules["content_pack_lock"]["packages"]
    finally:
        store.close()


def test_digest_scans_subdirectories_adventures_contributes_and_domain_coverage(tmp_path: Path) -> None:
    """P0-4 & P1-1: recursive subdirs, adventure content, contributes, host/mechanics/content domain."""
    root = tmp_path / "pack"
    (root / "packs/dnd2024/nested").mkdir(parents=True)
    (root / "packs/dnd2024/locales").mkdir(parents=True)
    (root / "adventures/adv1/content/npcs").mkdir(parents=True)
    (root / "adventures/adv1/locales").mkdir(parents=True)
    (root / "lore").mkdir(parents=True)
    (root / "mech").mkdir(parents=True)
    (root / "packs/dnd2024/nested/extra.json").write_text('[{"id": "x", "hp": 5}]', encoding="utf-8")
    (root / "packs/dnd2024/locales/en.json").write_text('{"x": "A"}', encoding="utf-8")
    (root / "adventures/adv1/content/npcs/boss.json").write_text('{"id": "boss", "hp": 40}', encoding="utf-8")
    (root / "adventures/adv1/locales/zh-CN.json").write_text('{"boss": "首领"}', encoding="utf-8")
    (root / "lore/world_book.json").write_text('{"id": "b1", "entries": [{"content": "v1"}]}', encoding="utf-8")
    (root / "mech/hook.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00v1")

    manifest = {
        "id": "deep-pack", "version": "1.0.0", "plugin_type": "content-pack",
        "ruleset_catalogs": ["packs/dnd2024"],
        "contributes": {"lorebooks": ["lore/*.json"]},
        "declared_contributions": [
            {"kind": "mechanics", "contribution_id": "m1", "entry": "mech/hook.wasm", "sha256": "sha256:aaa"},
        ],
    }
    rt = _fake_rt(
        manifest, root,
        adventure_packages_root=root / "adventures",
        adventure_package_directories=("adv1",),
    )
    svc.clear_digest_cache()
    d0 = svc.package_semantic_digest(rt)

    # Locales under nested catalog/adventure folders remain excluded from rule digest.
    (root / "packs/dnd2024/locales/en.json").write_text('{"x": "B"}', encoding="utf-8")
    (root / "adventures/adv1/locales/zh-CN.json").write_text('{"boss": "大首领"}', encoding="utf-8")
    assert svc.package_semantic_digest(rt) == d0

    # Nested ruleset catalog change alters digest.
    (root / "packs/dnd2024/nested/extra.json").write_text('[{"id": "x", "hp": 99}]', encoding="utf-8")
    assert svc.package_semantic_digest(rt) != d0
    (root / "packs/dnd2024/nested/extra.json").write_text('[{"id": "x", "hp": 5}]', encoding="utf-8")
    assert svc.package_semantic_digest(rt) == d0

    # Adventure nested content change alters digest.
    (root / "adventures/adv1/content/npcs/boss.json").write_text('{"id": "boss", "hp": 80}', encoding="utf-8")
    assert svc.package_semantic_digest(rt) != d0
    (root / "adventures/adv1/content/npcs/boss.json").write_text('{"id": "boss", "hp": 40}', encoding="utf-8")
    assert svc.package_semantic_digest(rt) == d0

    # contributes lorebook change alters digest.
    (root / "lore/world_book.json").write_text('{"id": "b1", "entries": [{"content": "v2"}]}', encoding="utf-8")
    assert svc.package_semantic_digest(rt) != d0
    (root / "lore/world_book.json").write_text('{"id": "b1", "entries": [{"content": "v1"}]}', encoding="utf-8")
    assert svc.package_semantic_digest(rt) == d0

    # WASM binary tampering on disk alters digest even without manifest change.
    (root / "mech/hook.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00v2")
    assert svc.package_semantic_digest(rt) != d0

    # P1-1 domain coverage: host patch not short-circuited by requires.rulesets,
    # mechanics without prior state, and targeted L5b content all enter domain.
    runtimes = [
        _fake_rt({
            "id": "coc-plus-host-patch", "version": "1.0.0", "plugin_type": "content-pack",
            "requires": {"rulesets": [{"id": "core:coc7"}]},
            "declared_contributions": [
                {"kind": "definition_patch", "contribution_id": "hp", "target": {"scope": "host"}, "patches": []},
            ],
        }, tmp_path),
        _fake_rt({
            "id": "wasm-mech", "version": "1.0.0", "plugin_type": "content-pack",
            "declared_contributions": [
                {"kind": "mechanics", "contribution_id": "m1", "entry": "mech/hook.wasm", "sha256": "sha256:aaa"},
            ],
        }, tmp_path),
        _fake_rt({
            "id": "l5b-targeted-content", "version": "1.0.0", "plugin_type": "content-pack",
            "declared_contributions": [
                {
                    "kind": "content", "contribution_id": "c1", "content_kind": "custom_feat",
                    "target": {"scope": "ruleset", "runtime_id": RT_ID}, "directory": "data",
                },
            ],
        }, tmp_path),
    ]
    domain = svc.candidate_entries(runtimes, _dnd_instance_binding(), RT_ID)
    assert set(domain) == {"coc-plus-host-patch", "wasm-mech", "l5b-targeted-content"}, domain


@pytest.mark.asyncio
async def test_added_definition_patch_and_reset_preflight_and_recovery_and_exempt_routes(tmp_path: Path) -> None:
    """P1-1 (patch_added), P1-2 (preflight fail-closed), P1-4 (recovery phase), P2-2/P2-3."""
    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
            revision_provider=lambda: getattr(_host, "mechanics_revision", None),
        )
        await _install(api, _pack_files("lock-src"), "lock-src")
        inst = _make_real_game(api, "drift")
        await api.save_game_instance(inst)
        assert inst.run_writable() is True

        # P1-1: Newly enabled definition_patch targeting this ruleset locks the stamped save,
        # and L5b composition failure locks the save and refuses restamp.
        patch_rt = _fake_rt({
            "id": "new-patch-pack", "version": "1.0.0", "plugin_type": "content-pack",
            "declared_contributions": [{
                "kind": "definition_patch", "contribution_id": "p1",
                "target": {"scope": "ruleset", "runtime_id": RT_ID},
                "patches": [],
            }],
        }, tmp_path)
        _host.plugins["new-patch-pack"] = patch_rt
        svc.clear_digest_cache()
        ev = lock_mod.evaluate(inst)
        assert ev["locked"] is True
        assert any(d.get("id") == "new-patch-pack" and d.get("change") == "patch_added" for d in ev["diffs"]), ev
        _host.plugins.pop("new-patch-pack", None)
        svc.clear_digest_cache()
        assert lock_mod.evaluate(inst)["locked"] is False

        # Composition failure locks save and blocks restamp until composition recovers.
        prev_checker = svc._service_composition_checker
        svc._service_composition_checker = lambda _rts, _srt, _drt: "patch_conflict:monster/goblin"
        svc.clear_digest_cache()
        try:
            ev_comp = lock_mod.evaluate(inst)
            assert ev_comp["locked"] is True
            assert any(d.get("change") == "composition_failed" for d in ev_comp["diffs"]), ev_comp
            st_c, body_c = await svc.restamp_game_lock(inst, api.save_game_instance, ev_comp["stamp_fingerprint"])
            assert st_c == 409 and body_c["error_code"] == "RUN_READ_ONLY"
        finally:
            svc._service_composition_checker = prev_checker
            svc.clear_digest_cache()

        # P1-2: Inventory failure during reset/new-run preflight raises instead of wiping stamp.
        def _boom(_inst: Any, _pids: Any = None) -> dict[str, Any]:
            raise RuntimeError("inventory offline")

        old_provider = lock_mod._inventory_provider
        lock_mod.set_inventory_provider(_boom)
        try:
            with pytest.raises(RuntimeError, match="inventory offline"):
                module_hooks.run(module_hooks.INSTANCE_RESET_PREFLIGHT, inst)
            with pytest.raises(RuntimeError, match="inventory offline"):
                module_hooks.run(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, inst)
            assert "lock-src" in inst.modules["content_pack_lock"]["packages"]
        finally:
            lock_mod.set_inventory_provider(old_provider)

        # P1-4: Locked save crashed in ACTIVE_JUDGMENT still normalizes to PAUSED on recover_all.
        inst.state = GameState.ACTIVE_JUDGMENT
        await api.save_game_instance(inst)
        assert (await api.update_plugin_config("lock-src", {"enabled": False}))["ok"] is True
        api._reg._instances.clear()
        recovered = await api._reg.recover_all()
        assert len(recovered) == 1
        rec_inst = recovered[0]
        assert rec_inst.state == GameState.PAUSED
        assert lock_mod.evaluate(rec_inst)["locked"] is True

        # P2-2 & P2-3: Locked save allows verify-room-password and broadcasts real state_version on restamp.
        rec_inst.set_room_password("secret123")
        from src.engine.modules import ruleset_runtime
        ruleset_runtime.state(rec_inst)["version"] = 7
        broadcasts: list[tuple[str, dict[str, Any]]] = []

        class _FakePool:
            async def broadcast(self, key: str, event: dict[str, Any]) -> None:
                broadcasts.append((key, event))

        client = await _http_client(api)
        client.app["connection_pool"] = _FakePool()
        try:
            gk = "|".join(rec_inst.game_key)
            r_pw = await client.post(f"/api/games/{gk}/verify-room-password", json={"password": "secret123"})
            assert r_pw.status == 200, await r_pw.text()

            # Restamp broadcasts real state_version=7 instead of hardcoded 0.
            fp = lock_mod.evaluate(rec_inst)["stamp_fingerprint"]
            r_rs = await client.post(
                f"/api/games/{gk}/content-pack-lock/restamp",
                json={"expected_fingerprint": fp},
                headers={"X-TRPG-Confirm": "true"},
            )
            assert r_rs.status == 200, await r_rs.text()
            assert any(
                ev.get("type") == "ruleset_state_changed" and ev.get("state_version") == 7
                for _, ev in broadcasts
            ), broadcasts

            # Locked save can also be deleted via DELETE /api/games/{game_key} (consistent with batch-delete).
            assert (await api.update_plugin_config("lock-src", {"enabled": True}))["ok"] is True
            async with rec_inst.authoritative_write():
                await api.save_game_instance(rec_inst)
            assert (await api.update_plugin_config("lock-src", {"enabled": False}))["ok"] is True
            assert rec_inst.run_writable() is False
            r_del = await client.delete(f"/api/games/{gk}", headers={"X-TRPG-Confirm": "true"})
            assert r_del.status == 200, await r_del.text()
        finally:
            await client.close()
    finally:
        store.close()


@pytest.mark.asyncio
async def test_adversarial_recheck_rollback_fences_luck_timeout_and_provider_none(tmp_path: Path) -> None:
    """Covers adversarial round-2 P0/P1 fixes: rollback, fences, luck timeout, historical_rewrite, provider=None."""
    from src.webui.routes.run_story import _classify_generate_error

    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
            revision_provider=lambda: getattr(_host, "mechanics_revision", None),
        )
        await _install(api, _pack_files("lock-src"), "lock-src")
        inst = _make_real_game(api, "recheck")

        # 1) historical_rewrite stamps legacy unstamped save on persist.
        await api.save_game_instance(inst)
        inst.modules.pop("content_pack_lock", None)
        async with inst.historical_rewrite() as entered:
            assert entered is True
            await api.save_game_instance(inst)
        assert "lock-src" in inst.modules["content_pack_lock"]["packages"]

        # 2) Lock save -> system_decline_luck / push refuse to mutate under lock.
        assert (await api.update_plugin_config("lock-src", {"enabled": False}))["ok"] is True
        assert inst.run_writable() is False
        r_luck = await inst.system_decline_luck("chk-1")
        r_push = await inst.system_decline_push("chk-1")
        assert r_luck.get("ok") is False and r_luck.get("code") == "RUN_READ_ONLY"
        assert r_push.get("ok") is False and r_push.get("code") == "RUN_READ_ONLY"

        # 3) restamp_game_lock: _process_lock busy -> 409 ROUND_PROCESSING;
        # stale instance identity -> 409 STALE_GUARD; save OSError -> rolls back memory slot.
        fp = lock_mod.evaluate(inst)["stamp_fingerprint"]
        async with inst._process_lock:
            st_busy, body_busy = await svc.restamp_game_lock(inst, api.save_game_instance, fp)
            assert st_busy == 409 and body_busy["error_code"] == "ROUND_PROCESSING"
        st_stale, body_stale = await svc.restamp_game_lock(
            inst, api.save_game_instance, fp, get_instance=lambda: None,
        )
        assert st_stale == 409 and body_stale["error_code"] == "STALE_GUARD"

        async def _fail_save(_inst: Any) -> None:
            raise OSError("disk full")

        with pytest.raises(OSError, match="disk full"):
            await svc.restamp_game_lock(inst, _fail_save, fp)
        assert "lock-src" in inst.modules["content_pack_lock"]["packages"]
        assert inst.run_writable() is False

        # 4) Stamped save + _inventory_provider is None -> preflight & restamp fail closed.
        old_provider = lock_mod._inventory_provider
        lock_mod.set_inventory_provider(None)
        try:
            with pytest.raises(RuntimeError, match="unavailable"):
                module_hooks.run(module_hooks.INSTANCE_RESET_PREFLIGHT, inst)
            with pytest.raises(RuntimeError, match="unavailable"):
                module_hooks.run(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, inst)
            assert "lock-src" in inst.modules["content_pack_lock"]["packages"]
        finally:
            lock_mod.set_inventory_provider(old_provider)

        # 5) run_story generate lock error maps to localized RUN_READ_ONLY.
        code, msg = _classify_generate_error(ValueError("the run is read-only because content packs changed"))
        assert code == "RUN_READ_ONLY" and msg and "because content packs changed" not in msg
    finally:
        store.close()
