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

        # Allowed hook must return None so it never short-circuits later module hooks.
        module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, "l5d1_probe_owner", lambda i: True)
        try:
            assert lock_mod._write_allowed(inst) is None
            assert module_hooks.ask(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, inst, default="fallback") is True
        finally:
            module_hooks.unregister_owner("l5d1_probe_owner")
        assert module_hooks.ask(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, inst, default=None) is None

        pkgs = inst.modules["content_pack_lock"]["packages"]
        assert set(pkgs) == {"lock-src"}, pkgs
        assert pkgs["lock-src"]["version"] == "1.0.0"

        # Persist through real registry save and verify state.json + decode round-trip.
        await api.save_game_instance(inst)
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

        client = await _http_client(api)
        try:
            gk = "|".join(inst.game_key)
            base_url = f"/api/games/{gk}"

            # Real hot update via import_module(overwrite=True) to version 1.1.0 and new HP.
            await _install(api, _pack_files("lock-src", version="1.1.0", hp=35), "lock-src", overwrite=True)
            svc.clear_digest_cache()
            assert inst.run_writable() is False

            # Non-GM cannot restamp or inspect.
            assert (await client.post(f"{base_url}/content-pack-lock/restamp", json={"expected_fingerprint": "x"}, headers={"X-Test-User": "p1"})).status == 403
            # HTTP write still locked.
            r_locked = await client.post(f"{base_url}/test-write")
            assert r_locked.status == 409 and "lock-src" in (await r_locked.json())["error"]

            # Stale fingerprint rejected without changing stamp.
            s1 = await (await client.get(f"{base_url}/content-pack-lock")).json()
            r_stale = await client.post(f"{base_url}/content-pack-lock/restamp", json={"expected_fingerprint": "sha256:wrong"})
            assert r_stale.status == 409
            assert (await r_stale.json())["error_code"] == "STALE_GUARD"
            assert inst.run_writable() is False

            # Correct fingerprint re-stamps atomically and persists.
            r_ok = await client.post(
                f"{base_url}/content-pack-lock/restamp",
                json={"expected_fingerprint": s1["stamp_fingerprint"]},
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
            )
            assert r_empty.status == 200 and (await r_empty.json())["ok"] is True
            assert "content_pack_lock" not in inst.modules
            assert inst.run_writable() is True
            assert "content_pack_lock" not in inst.modules
        finally:
            await client.close()
    finally:
        store.close()
