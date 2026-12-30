"""G4 resident CI golden matrix: v1 supported extension shapes in real DND games.

Every slice runs through real WebAPI install/enable, a real GameInstance and
real routes (api.game_views, api.ruleset_submit_intent, runtime builder/catalog).
"""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
from typing import Any
import zipfile

import pytest

from src.content_modules.refs import CONTENT_KIND_REGISTRY
from src.engine.modules import content_pack_lock as content_pack_lock_mod
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024 import projections
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.encounters.gate import EncounterPricing
from src.rulesets.dnd2024.encounters.loading import monster_records
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.webui.services.view_projection import (
    IN_GAME_MOUNTED_VIEW_SURFACES,
    _module_applies_to_game,
)
from tests.test_dnd2024_composed_catalog_ingame import (
    _install_enabled as _install_files,
    _load_rule_for_game,
    _make_game,
    _packs as _g1_packs,
)
from tests.test_dnd2024_custom_kind_patch_ingame import (
    _game_view_texts,
    _patch_pack as _g2_patch_pack,
    _src_pack as _g2_src_pack,
)
from tests.test_dnd2024_content_pack_save_lock import _http_client
from tests.test_dnd2024_mechanics_actionbar_ingame import (
    PULSE_ACTION,
    _mech_pack,
)
from tests.test_dnd2024_spell_runtime_c4b import _spell_pack
from tests.test_module_install_hardening import _make_api

ROOT = Path(__file__).resolve().parents[1]
RT_ID = "core:dnd2024"
VIEWS_DEMO_DIR = ROOT / "plugins" / "examples" / "views-demo"
MECH_DEMO_DIR = ROOT / "plugins" / "examples" / "mechanics-demo"


def _dir_zip(pack_dir: Path) -> bytes:
    arc_root = pack_dir.name
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(pack_dir.rglob("*")):
            if p.is_file():
                rel = str(p.relative_to(pack_dir)).replace("\\", "/")
                zf.writestr(f"{arc_root}/{rel}", p.read_bytes())
    return buf.getvalue()


async def _install_zip(api: Any, payload: bytes, pid: str, *, sandbox: bool = False) -> None:
    pv = api.preview_module_import(payload)
    assert pv["blockers"] == [], (pid, pv["blockers"])
    res = await api.import_module(payload)
    assert res.get("ok", True) is not False, (pid, res)
    cfg: dict[str, Any] = {"enabled": True}
    if sandbox:
        cfg["confirm_sandbox"] = True
    en = await api.update_plugin_config(pid, cfg)
    assert en.get("ok") is True, (pid, en)


def _walk_nodes(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def visit(n: Any) -> None:
        if isinstance(n, dict):
            found.append(n)
            for v in n.values():
                visit(v)
        elif isinstance(n, list):
            for item in n:
                visit(item)

    visit(node)
    return found


def _patch_dnd_rule_loader(api: Any) -> None:
    import dataclasses

    rule = _load_rule_for_game()
    api._ruleset_gameplay_dependencies = dataclasses.replace(
        api._ruleset_gameplay_dependencies, load_rule_for_game=lambda inst: rule,
    )


async def _views_demo_game_rows(api: Any, inst: Any, surface: str = "") -> list[dict[str, Any]]:
    res = await api.game_views("|".join(inst.game_key), "gm", True, surface=surface, language="en")
    assert res.get("ok") is True, res
    return [r for r in res["surfaces"] if r.get("module_id") == "views-demo"]


@pytest.mark.asyncio
async def test_views_demo_has_reachable_in_game_surface_and_no_dead_buttons(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_zip(api, _dir_zip(VIEWS_DEMO_DIR), "views-demo")
        inst = _make_game(api, "vd-reach")
        _patch_dnd_rule_loader(api)

        rows = await _views_demo_game_rows(api, inst)
        assert rows, "views-demo produced no game_views rows"
        mounted_rows = [r for r in rows if r["in_game_mounted"] is True]
        assert mounted_rows and any(r["surface"] == "character_sheet_block" for r in mounted_rows), rows
        assert any(r["view_id"] == "demo.relic_sheet" for r in mounted_rows), rows

        for row in rows:
            buttons = [n for n in _walk_nodes(row["root"]) if n.get("component") == "button"]
            assert buttons == [], (row["view_id"], buttons)
            for action in [n["action"] for n in _walk_nodes(row["root"]) if "action" in n]:
                if isinstance(action, dict) and action.get("type") == "intent":
                    assert action.get("name") != "inspect", action
    finally:
        store.close()


@pytest.mark.asyncio
async def test_unmounted_surfaces_are_marked_not_in_game_mounted(tmp_path: Path) -> None:
    assert IN_GAME_MOUNTED_VIEW_SURFACES == frozenset({
        "character_sheet_block", "action_bar", "ledger_card", "choice_dialog",
    })
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_zip(api, _dir_zip(VIEWS_DEMO_DIR), "views-demo")
        inst = _make_game(api, "vd-mounted-flag")

        compendium_rows = await _views_demo_game_rows(api, inst, surface="compendium_entry")
        assert compendium_rows and all(r["in_game_mounted"] is False for r in compendium_rows)
        sheet_rows = await _views_demo_game_rows(api, inst, surface="character_sheet_block")
        assert sheet_rows and all(r["in_game_mounted"] is True for r in sheet_rows)

        # module_views keeps its original surface row shape (no in_game_mounted key added).
        module_views = api.module_views("views-demo")
        assert module_views["ok"] is True
        assert all("in_game_mounted" not in r for r in module_views["surfaces"])
    finally:
        store.close()


def test_legacy_lore_entry_routing_and_list_requires_scope_unit() -> None:
    for kind in ("npc", "item", "spell", "class"):
        spec = CONTENT_KIND_REGISTRY.spec(kind)
        assert spec.authority == "content_package"
        assert spec.portable_schema == "lore-entry"
        assert spec.import_target == "lorebook_entry"
        assert spec.runtime_projection == "lorebook"

    # Legacy list-format requires exclusion.
    legacy_manifest = {"requires": [{"id": "core:coc7"}]}
    assert _module_applies_to_game(legacy_manifest, "mx-other", "core:dnd2024", "") is False
    assert _module_applies_to_game(legacy_manifest, "mx-other", "core:coc7", "") is True

    # Modern dict-format requires.rulesets exclusion + whitespace normalization.
    modern_manifest = {"requires": {"rulesets": [{"id": " core:coc7 ", "minimum_version": 1}]}}
    assert _module_applies_to_game(modern_manifest, "mx-modern-coc", "core:dnd2024", "") is False
    assert _module_applies_to_game(modern_manifest, "mx-modern-coc", " core:coc7 ", "") is True


@pytest.mark.asyncio
async def test_modern_dict_requires_rulesets_views_pack_does_not_leak_into_dnd_game(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        coc_views_manifest = {
            "schema_version": 1, "id": "mx-coc-only", "name": "MX CoC Only", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "content-pack",
            "content_delivery_mode": "catalog", "default_locale": "en",
            "requires": {"rulesets": [{"id": "coc7:advanced", "minimum_version": 1}]},
            "declared_contributions": [{
                "kind": "views", "contribution_id": "ui",
                "templates": {"coc_card": {"component": "card", "title": "CoC", "children": [
                    {"component": "text", "text": "coc-only-secret"},
                ]}},
                "views": [{
                    "view_id": "mx.coc_only", "surface": "character_sheet_block",
                    "target": {"kind": "lorebook"}, "template": "coc_card", "visibility": "player",
                }],
            }],
        }
        coc_files = {
            "plugin.json": json.dumps(coc_views_manifest).encode("utf-8"),
            "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        }
        await _install_files(api, coc_files, "mx-coc-only")
        inst = _make_game(api, "mx-coc-isolation")
        _patch_dnd_rule_loader(api)
        res = await api.game_views("|".join(inst.game_key), "gm", True, language="en")
        assert res.get("ok") is True, res
        assert all(r.get("module_id") != "mx-coc-only" for r in res["surfaces"]), res["surfaces"]
        assert all(r.get("view_id") != "mx.coc_only" for r in res["surfaces"]), res["surfaces"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_extension_in_game_matrix(tmp_path: Path) -> None:
    pytest.importorskip("wasmtime")
    api, _host, store = _make_api(tmp_path / "data")
    try:
        # Install all golden packs side-by-side on one real WebAPI instance.
        src_g1, patch_g1 = _g1_packs()
        await _install_files(api, src_g1, "g1-src")
        await _install_files(api, patch_g1, "g1-patch")
        await _install_files(api, _g2_src_pack(), "g2-src")
        await _install_files(api, _g2_patch_pack(), "g2-patch")
        await _install_files(api, _spell_pack("mx-spell"), "mx-spell")
        await _install_zip(api, _mech_pack(), "g3-mech", sandbox=True)
        await _install_zip(api, _dir_zip(MECH_DEMO_DIR), "mechanics-demo", sandbox=True)
        await _install_zip(api, _dir_zip(VIEWS_DEMO_DIR), "views-demo")
        # Modern ruleset-scoped pack positively applies to this DND game.
        other_views_manifest = {
            "schema_version": 1, "id": "mx-dnd-only", "name": "MX DND Only", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "content-pack",
            "content_delivery_mode": "catalog", "default_locale": "en",
            "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            "declared_contributions": [{
                "kind": "views", "contribution_id": "ui",
                "templates": {"card_one": {"component": "card", "title": "DND", "children": [
                    {"component": "text", "text": "dnd-only-body"},
                ]}},
                "views": [{
                    "view_id": "mx.dnd_only", "surface": "character_sheet_block",
                    "target": {"kind": "lorebook"}, "template": "card_one", "visibility": "player",
                }],
            }],
        }
        other_files = {
            "plugin.json": json.dumps(other_views_manifest).encode("utf-8"),
            "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        }
        await _install_files(api, other_files, "mx-dnd-only")
        # Modern dict-format requires.rulesets for another ruleset must NOT leak into this DND game.
        coc_views_manifest = {
            "schema_version": 1, "id": "mx-coc-only", "name": "MX CoC Only", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "content-pack",
            "content_delivery_mode": "catalog", "default_locale": "en",
            "requires": {"rulesets": [{"id": "coc7:advanced", "minimum_version": 1}]},
            "declared_contributions": [{
                "kind": "views", "contribution_id": "ui",
                "templates": {"coc_card": {"component": "card", "title": "CoC", "children": [
                    {"component": "text", "text": "coc-only-body"},
                ]}},
                "views": [{
                    "view_id": "mx.coc_only", "surface": "character_sheet_block",
                    "target": {"kind": "lorebook"}, "template": "coc_card", "visibility": "player",
                }],
            }],
        }
        coc_files = {
            "plugin.json": json.dumps(coc_views_manifest).encode("utf-8"),
            "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        }
        await _install_files(api, coc_files, "mx-coc-only")

        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "mx-all")
        _patch_dnd_rule_loader(api)
        gk = "|".join(inst.game_key)
        pure = dnd_rt.load_bundle("en")

        # 1. G1 monsters: catalog / bundle / pricing agree; custom monster present.
        cb = dnd_rt._content_bundle("en", inst)
        assert dnd_rt.content_catalog(inst).records_for("monster")["goblin-warrior"]["hp"] == 77
        assert monster_records(cb)["goblin-warrior"]["hp"] == 77
        assert monster_records(cb)["probe_wolf"]["hp"] == 44
        pricing = EncounterPricing.for_instance(inst, cb).catalog
        assert pricing["goblin-warrior"]["hp"] == 77 and pricing["probe_wolf"]["hp"] == 44
        assert monster_records(pure)["goblin-warrior"]["hp"] != 77

        # 2. G1 items: metadata mapped to existing entity row, damage untouched, no fake rows.
        ls = cb.get("item", "longsword")
        assert ls["name"] == "Moonlit Greatsword" and ls["description"] == "Patched moonlight desc"
        assert ls["damage"] == pure.get("item", "longsword")["damage"]
        assert "module_trinket_only" not in cb.entities["item"]

        # 3. C4b spells: composed spell & Patch active via projections/selection/builder; pure 339 intact.
        spell_cat = projections.spell_catalog(cb)
        assert "ember_bolt" in spell_cat.spells
        assert Dnd2024CombatCatalog.from_bundle(cb, validate_items=False).spell_effects["acid_splash"]["damage"] == "3d6"
        choices = dnd_rt.builder_choices(None, {"locale": "en", "class_ref": "class:wizard"})
        assert "ember_bolt" in [s["id"] for s in choices["class_spells"]["leveled_spells"]]
        assert len(Dnd2024SpellCatalog.from_bundle(pure).spells) == 339
        assert "ember_bolt" not in Dnd2024SpellCatalog.from_bundle(pure).spells

        # 4. G3 mechanics: no-views pack surfaces clickable pulse button; click runs real route.
        bar_res = await api.game_views(gk, "gm", True, surface="action_bar", language="en")
        assert bar_res.get("ok") is True, bar_res
        bar_nodes = _walk_nodes(bar_res["surfaces"])
        pulse_btns = [
            n for n in bar_nodes
            if n.get("component") == "button"
            and isinstance(n.get("action"), dict)
            and n["action"].get("action") == PULSE_ACTION
        ]
        assert len(pulse_btns) == 1, bar_nodes
        sent = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "mechanics.action", "action": PULSE_ACTION,
            "action_id": "mx-pulse-1", "params": pulse_btns[0]["action"].get("params", {}),
        })
        assert sent.get("ok") is True, sent

        # Official mechanics-demo: offered strike with required target has NO fabricated-target button.
        mech_demo_nodes = [
            n for r in bar_res["surfaces"] if (r.get("target") or {}).get("kind") == "mechanics"
            for n in _walk_nodes(r)
        ]
        assert any(n.get("component") == "text" and n.get("text") == "strike" for n in mech_demo_nodes), mech_demo_nodes
        assert all(
            not (n.get("component") == "button" and str((n.get("action") or {}).get("action") or "").endswith(".strike"))
            for n in mech_demo_nodes
        ), mech_demo_nodes

        # 5. G2 custom kind Patch in game_views + G4 views-demo + surface mount flags + ruleset scope.
        assert await _game_view_texts(api, inst) == ["9", "Sun Seed"]
        sheet_res = await api.game_views(gk, "gm", True, surface="character_sheet_block", language="en")
        assert sheet_res.get("ok") is True
        assert all(r.get("in_game_mounted") is True for r in sheet_res["surfaces"] if r.get("surface") == "character_sheet_block")
        assert any(r.get("module_id") == "views-demo" and r.get("view_id") == "demo.relic_sheet" for r in sheet_res["surfaces"])
        assert any(r.get("module_id") == "mx-dnd-only" and r.get("view_id") == "mx.dnd_only" for r in sheet_res["surfaces"])
        assert all(r.get("module_id") != "mx-coc-only" for r in sheet_res["surfaces"])
        assert all(r.get("module_id") != "views-demo" or all(n.get("component") != "button" for n in _walk_nodes(r["root"])) for r in sheet_res["surfaces"])

        unfiltered = await api.game_views(gk, "gm", True, language="en")
        vd_entry = next(r for r in unfiltered["surfaces"] if r.get("view_id") == "demo.relic_entry")
        assert vd_entry["in_game_mounted"] is False and vd_entry["surface"] == "compendium_entry"

        # 6. Disable G2 patch pack -> custom kind game view immediately restores tier 1.
        en_off = await api.update_plugin_config("g2-patch", {"enabled": False})
        assert en_off.get("ok") is True, en_off
        assert await _game_view_texts(api, inst) == ["1", "Sun Seed"]

        # 6b. L5d1 cross-feature contract: disabling a stamped pack locks the save
        # against gameplay writes until the GM explicitly re-stamps via HTTP.
        lock_state = content_pack_lock_mod.evaluate(inst)
        assert lock_state["locked"] is True and inst.run_writable() is False, lock_state
        assert any(d.get("id") == "g2-patch" and d.get("change") == "not_enabled" for d in lock_state["diffs"])
        lock_client = await _http_client(api)
        try:
            lock_base = f"/api/games/{'|'.join(inst.game_key)}"
            r_locked_http = await lock_client.post(f"{lock_base}/test-write")
            assert r_locked_http.status == 409 and "g2-patch" in (await r_locked_http.json())["error"]
            r_restamp = await lock_client.post(
                f"{lock_base}/content-pack-lock/restamp",
                json={"expected_fingerprint": lock_state["stamp_fingerprint"]},
                headers={"X-TRPG-Confirm": "true"},
            )
            assert r_restamp.status == 200, await r_restamp.text()
            assert inst.run_writable() is True
        finally:
            await lock_client.close()

        # 7. G1 custom monster via encounter_profile ref preset in real combat.start.
        start = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "combat.start", "intent_id": "mx-wolf-start", "expected_version": 0,
            "submitted_by": "gm", "mode": "sandbox", "encounter_preset_id": "wolf_fight",
            "player_positions": {"gm": 10},
        })
        assert start.get("ok") is True, start
        spawned = sorted(e["hp"] for e in ruleset_runtime.state(inst)["combat"]["enemies"].values())
        assert spawned == [44, 44], spawned
    finally:
        store.close()
