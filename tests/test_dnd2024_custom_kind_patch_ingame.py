"""G2 in-game acceptance: custom content kind Patches reach live game views.

Runs through real WebAPI plugin install/enable and real api.game_views on a real
GameInstance, while ModuleResources and module_views keep single-pack raw records.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.webui import content_sources
from tests.test_module_install_hardening import _make_api, _zip_payload

ROOT = Path(__file__).resolve().parents[1]
RT_ID = "core:dnd2024"


def _src_pack() -> dict[str, bytes]:
    manifest = {
        "schema_version": 1, "id": "g2-src", "name": "G2 Source", "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog", "default_locale": "en",
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
        "declared_contributions": [
            {
                "kind": "content", "contribution_id": "relic_decl", "content_kind": "relic_seed",
                "record_id_field": "relic_id", "keys": ["relic_id", "name", "tier"],
                "required_keys": ["relic_id", "tier"],
                "composition": {"patch_fields": ["tier"], "patch_operations": ["set"]},
                "directory": "data/relics",
            },
            {
                "kind": "views", "contribution_id": "ui",
                "templates": {
                    "relic_tier_card": {
                        "component": "card",
                        "title": {"$t": "view.relic.title"},
                        "children": [
                            {"component": "text", "text": {"$ref": "record.tier"}},
                            {"component": "text", "text": {"$ref": "record.name"}},
                        ],
                    },
                },
                "views": [{
                    "view_id": "g2.relic_tier", "surface": "character_sheet_block",
                    "target": {"kind": "pack:g2-src:relic_seed"}, "template": "relic_tier_card",
                    "visibility": "player",
                }],
            },
        ],
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        "data/relics/r1.json": json.dumps({"relic_id": "r1", "name": "Sun Seed", "tier": 1}).encode("utf-8"),
        "locales/views/en.json": json.dumps({"locale_schema_version": 1, "locale": "en", "strings": {"view.relic.title": "Relic Tier"}}).encode("utf-8"),
        "locales/views/zh-CN.json": json.dumps({"locale_schema_version": 1, "locale": "zh-CN", "strings": {"view.relic.title": "圣物层级"}}).encode("utf-8"),
    }


def _patch_pack() -> dict[str, bytes]:
    manifest = {
        "schema_version": 1, "id": "g2-patch", "name": "G2 Patch", "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog", "default_locale": "en",
        "requires": {
            "rulesets": [{"id": RT_ID, "minimum_version": 1}],
            "plugins": [{"id": "g2-src", "minimum_version": "1.0"}],
        },
        "declared_contributions": [{
            "kind": "definition_patch", "contribution_id": "balance",
            "target": {"scope": "ruleset", "runtime_id": RT_ID, "minimum_runtime_version": 1},
            "patches": [{
                "patch_id": "relic_tier_up",
                "target_ref": {"source_kind": "module", "source_id": "g2-src", "kind": "relic_seed", "id": "r1"},
                "operations": [{"op": "set", "field": "tier", "value": 9}],
                "expected": {"schema_version": 1},
            }],
        }],
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
    }


async def _install_enabled(api: Any, files: dict[str, bytes], pid: str) -> None:
    pv = api.preview_module_import(_zip_payload(files, pid))
    assert pv["blockers"] == [], pv["blockers"]
    res = await api.import_module(_zip_payload(files, pid))
    assert res.get("ok", True) is not False, res
    en = await api.update_plugin_config(pid, {"enabled": True})
    assert en.get("ok") is True, en


def _make_game(api: Any) -> GameInstance:
    dnd_rt = api._ruleset_registry.get(RT_ID)
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    sheet = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Arden"})
    instance = GameInstance(
        game_key=("web", "g2-custom-kind", "bot"), rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    instance.state = GameState.ACTIVE_ACTION
    api._reg.register(instance)
    return instance


def _rendered_texts(surfaces: list[dict[str, Any]]) -> list[str]:
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key in ("text", "badge"):
                if isinstance(node.get(key), (str, int)):
                    found.append(str(node[key]))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for row in surfaces:
        if str(row.get("view_id", "")) == "g2.relic_tier":
            walk(row.get("root"))
    return found


async def _game_view_texts(api: Any, inst: GameInstance) -> list[str]:
    gk = "|".join(inst.game_key)
    res = await api.game_views(gk, "gm", True, surface="character_sheet_block", language="en")
    assert res.get("ok") is True, res
    return _rendered_texts(res.get("surfaces") or [])


def test_custom_kind_never_enters_dnd_catalog_guard() -> None:
    # Negative guard lives in test_dnd2024_definition_composition.py; also assert here.
    from tests.test_dnd2024_definition_composition import test_custom_kind_records_stay_out_of_dnd_catalog_projection
    test_custom_kind_records_stay_out_of_dnd_catalog_projection()


@pytest.mark.asyncio
async def test_custom_kind_patch_changes_in_game_view_record_value(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _src_pack(), "g2-src")
        await _install_enabled(api, _patch_pack(), "g2-patch")
        inst = _make_game(api)

        texts = await _game_view_texts(api, inst)
        assert "9" in texts, texts
        assert "1" not in texts, texts

        # ModuleResources raw single-pack API and module_views stay uncomposed.
        raw = api.module_resources_service.content_kinds("g2-src").records["relic_seed"]["r1"]
        assert raw["tier"] == 1
        module_views = api.module_views("g2-src", surface="character_sheet_block", language="en")
        assert _rendered_texts(module_views["surfaces"]) == ["1", "Sun Seed"]

        # Custom kind records never enter DndContentCatalog built-in buckets.
        dnd_rt = api._ruleset_registry.get(RT_ID)
        cat = dnd_rt.content_catalog(inst)
        from src.rulesets.dnd2024.content.catalog import CATALOG_KINDS
        assert "relic_seed" not in CATALOG_KINDS
        with pytest.raises(Exception, match="relic_seed"):
            cat.records_for("relic_seed")
    finally:
        store.close()


@pytest.mark.asyncio
async def test_disable_patch_pack_restores_tier_one_in_game_view(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    api, _host, store = _make_api(data_dir)
    try:
        await _install_enabled(api, _src_pack(), "g2-src")
        await _install_enabled(api, _patch_pack(), "g2-patch")
        inst = _make_game(api)
        assert "9" in await _game_view_texts(api, inst)

        await api.update_plugin_config("g2-patch", {"enabled": False})
        assert await _game_view_texts(api, inst) == ["1", "Sun Seed"]

        # Source pack on-disk record file was never rewritten.
        runtime = api.module_resources_service.runtime("g2-src")
        on_disk = json.loads((Path(runtime.directory) / "data/relics/r1.json").read_text(encoding="utf-8"))
        assert on_disk["tier"] == 1
    finally:
        store.close()


@pytest.mark.asyncio
async def test_module_detail_module_views_remains_raw_and_compatible(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _src_pack(), "g2-src")
        await _install_enabled(api, _patch_pack(), "g2-patch")
        baseline = api.module_views("g2-src")
        assert baseline["ok"] is True and baseline["module_id"] == "g2-src"
        assert baseline["surfaces"][0]["target"] == {"kind": "pack:g2-src:relic_seed"}
        assert _rendered_texts(baseline["surfaces"]) == ["1", "Sun Seed"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_composition_failure_falls_back_to_raw_custom_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _src_pack(), "g2-src")
        await _install_enabled(api, _patch_pack(), "g2-patch")
        inst = _make_game(api)
        assert "9" in await _game_view_texts(api, inst)

        original = content_sources.build_composed_dnd_sources

        def _flaky(runtimes: Any, *, ruleset_registry: Any = None, custom_records_out: Any = None) -> Any:
            if custom_records_out is not None:
                custom_records_out["stale"] = {"relic_seed": {"r1": {"relic_id": "r1", "tier": 777}}}
            return original(runtimes, ruleset_registry=ruleset_registry, custom_records_out=None)[0], None

        monkeypatch.setattr(content_sources, "build_composed_dnd_sources", _flaky)
        # Raw fallback when composition reports fallback (core_composed is None).
        assert await _game_view_texts(api, inst) == ["1", "Sun Seed"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_real_disk_tamper_and_provider_exception_fall_back_to_raw(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dataclasses

    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _src_pack(), "g2-src")
        await _install_enabled(api, _patch_pack(), "g2-patch")
        # Install a sibling catalog pack whose disk file we will tamper to break strict composition
        # while g2-src's raw r1.json remains valid on disk.
        sibling = {
            "plugin.json": json.dumps({
                "schema_version": 1, "id": "g2-sibling", "name": "Sibling", "version": "1.0.0",
                "plugin_type": "content-pack", "content_profile": "content-pack",
                "content_delivery_mode": "catalog", "ruleset_catalogs": ["packs/dnd2024"],
                "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            }).encode("utf-8"),
            "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
            "packs/dnd2024/items.json": json.dumps([{
                "kind": "item", "item_id": "sib_coin", "name": "Sibling Coin",
                "source_ref": "module:g2-sibling", "category": "key_item", "description": "Valid",
            }]).encode("utf-8"),
        }
        await _install_enabled(api, sibling, "g2-sibling")
        inst = _make_game(api)
        assert "9" in await _game_view_texts(api, inst)

        # 1) Real disk tamper breaks composition -> game_views falls back to raw tier=1.
        sib_file = Path(host.plugins["g2-sibling"].directory) / "packs/dnd2024/items.json"
        original_sib = sib_file.read_text(encoding="utf-8")
        sib_file.write_text("{not valid json", encoding="utf-8")
        with caplog.at_level("WARNING", logger="trpg"):
            assert await _game_view_texts(api, inst) == ["1", "Sun Seed"]

        # Restoring disk file immediately recovers composed tier=9 (failure was not cached).
        sib_file.write_text(original_sib, encoding="utf-8")
        assert "9" in await _game_view_texts(api, inst)

        # 2) Provider raising an exception logs warning and falls back to raw tier=1.
        def _raising_provider() -> tuple[dict[str, Any], bool]:
            raise RuntimeError("synthetic custom view provider failure")

        api._ruleset_gameplay_dependencies = dataclasses.replace(
            api._ruleset_gameplay_dependencies,
            custom_view_records_provider=_raising_provider,
        )
        with caplog.at_level("WARNING", logger="trpg"):
            assert await _game_view_texts(api, inst) == ["1", "Sun Seed"]
        assert "custom view records provider failed" in caplog.text
    finally:
        store.close()


@pytest.mark.asyncio
async def test_custom_kind_variant_renders_expanded_fields_in_game_views(tmp_path: Path) -> None:
    variant_pack = {
        "plugin.json": json.dumps({
            "schema_version": 1, "id": "g2-variant", "name": "G2 Variant", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "content-pack",
            "content_delivery_mode": "catalog", "default_locale": "en",
            "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            "declared_contributions": [
                {
                    "kind": "content", "contribution_id": "sigil_decl", "content_kind": "sigil_entry",
                    "record_id_field": "sigil_id", "keys": ["sigil_id", "name", "power", "base", "overrides"],
                    "required_keys": ["sigil_id", "name", "power"],
                    "variant": {"allowed_keys": ["sigil_id", "name", "power", "base", "overrides"], "override_keys": ["power"]},
                    "directory": "data/sigils",
                },
                {
                    "kind": "views", "contribution_id": "ui",
                    "templates": {
                        "sigil_card": {
                            "component": "card",
                            "title": {"$t": "view.sigil.title"},
                            "children": [
                                {"component": "text", "text": {"$ref": "record.name"}},
                                {"component": "text", "text": {"$ref": "record.power"}},
                            ],
                        },
                    },
                    "views": [{
                        "view_id": "g2.sigil_view", "surface": "character_sheet_block",
                        "target": {"kind": "pack:g2-variant:sigil_entry"}, "template": "sigil_card",
                        "visibility": "player",
                    }],
                },
            ],
        }).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        # Lexicographically first id "a_child" is a variant inheriting name from "z_base" and overriding power=42.
        "data/sigils/a_child.json": json.dumps({
            "sigil_id": "a_child", "base": "sigil_entry:z_base", "overrides": {"power": 42},
        }).encode("utf-8"),
        "data/sigils/z_base.json": json.dumps({
            "sigil_id": "z_base", "name": "Astral Sigil", "power": 10,
        }).encode("utf-8"),
        "locales/views/en.json": json.dumps({"locale_schema_version": 1, "locale": "en", "strings": {"view.sigil.title": "Sigil"}}).encode("utf-8"),
    }
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, variant_pack, "g2-variant")
        inst = _make_game(api)
        gk = "|".join(inst.game_key)
        res = await api.game_views(gk, "gm", True, surface="character_sheet_block", language="en")
        assert res.get("ok") is True, res
        sigil_surfaces = [s for s in (res.get("surfaces") or []) if s.get("view_id") == "g2.sigil_view"]
        assert sigil_surfaces
        children = sigil_surfaces[0]["root"]["children"]
        rendered = [str(c.get("text")) for c in children]
        assert rendered == ["Astral Sigil", "42"], rendered
    finally:
        store.close()


@pytest.mark.asyncio
async def test_non_dnd_ruleset_pack_and_uncomposed_l2_pack_coexist_cleanly(tmp_path: Path) -> None:
    coc_pack = {
        "plugin.json": json.dumps({
            "schema_version": 1, "id": "g2-coc-custom", "name": "CoC Custom", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "content-pack",
            "content_delivery_mode": "catalog", "default_locale": "en",
            "requires": {"rulesets": [{"id": "coc7:advanced", "minimum_version": 1}]},
            "declared_contributions": [{
                "kind": "content", "contribution_id": "clue_decl", "content_kind": "mythos_clue",
                "record_id_field": "clue_id", "keys": ["clue_id", "label"],
                "required_keys": ["clue_id", "label"],
                "target": {"scope": "ruleset", "runtime_id": "coc7:advanced", "minimum_runtime_version": 1},
                "composition": {"patch_fields": ["label"], "patch_operations": ["set"]},
                "directory": "data/clues",
            }],
        }).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        "data/clues/c1.json": json.dumps({"clue_id": "c1", "label": "Torn Ledger"}).encode("utf-8"),
    }
    plain_l2_pack = {
        "plugin.json": json.dumps({
            "schema_version": 1, "id": "g2-plain-l2", "name": "Plain L2", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "content-pack",
            "content_delivery_mode": "catalog", "default_locale": "en",
            "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            "declared_contributions": [
                {
                    "kind": "content", "contribution_id": "note_decl", "content_kind": "plain_note",
                    "record_id_field": "note_id", "keys": ["note_id", "title"],
                    "required_keys": ["note_id", "title"],
                    "directory": "data/notes",
                },
                {
                    "kind": "views", "contribution_id": "ui",
                    "templates": {
                        "note_card": {
                            "component": "card",
                            "title": {"$t": "view.note.title"},
                            "children": [{"component": "text", "text": {"$ref": "record.title"}}],
                        },
                    },
                    "views": [{
                        "view_id": "g2.plain_note", "surface": "character_sheet_block",
                        "target": {"kind": "pack:g2-plain-l2:plain_note"}, "template": "note_card",
                        "visibility": "player",
                    }],
                },
            ],
        }).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        "data/notes/n1.json": json.dumps({"note_id": "n1", "title": "Untouched L2 Note"}).encode("utf-8"),
        "locales/views/en.json": json.dumps({"locale_schema_version": 1, "locale": "en", "strings": {"view.note.title": "Note"}}).encode("utf-8"),
    }
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _src_pack(), "g2-src")
        await _install_enabled(api, _patch_pack(), "g2-patch")
        await _install_enabled(api, coc_pack, "g2-coc-custom")
        await _install_enabled(api, plain_l2_pack, "g2-plain-l2")
        inst = _make_game(api)

        # CoC7 L5b target must NOT break D&D composition.
        assert "9" in await _game_view_texts(api, inst)

        # Uncomposed plain L2 pack must NOT be wiped to {} when D&D L5b composition runs.
        gk = "|".join(inst.game_key)
        res = await api.game_views(gk, "gm", True, surface="character_sheet_block", language="en")
        assert res.get("ok") is True, res
        note_surfaces = [s for s in (res.get("surfaces") or []) if s.get("view_id") == "g2.plain_note"]
        assert note_surfaces
        assert note_surfaces[0]["root"]["children"][0]["text"] == "Untouched L2 Note"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_game_views_skips_custom_provider_when_no_pack_target_view(tmp_path: Path) -> None:
    import dataclasses

    builtin_view_pack = {
        "plugin.json": json.dumps({
            "schema_version": 1, "id": "g2-builtin-only", "name": "Builtin Only", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "content-pack",
            "content_delivery_mode": "catalog", "default_locale": "en",
            "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            "declared_contributions": [{
                "kind": "views", "contribution_id": "ui",
                "templates": {
                    "simple_card": {
                        "component": "card",
                        "title": {"$t": "view.simple.title"},
                        "children": [{"component": "text", "text": {"$t": "view.simple.body"}}],
                    },
                },
                "views": [{
                    "view_id": "g2.simple", "surface": "character_sheet_block",
                    "target": {"kind": "lorebook"}, "template": "simple_card",
                    "visibility": "player",
                }],
            }],
        }).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        "locales/views/en.json": json.dumps({
            "locale_schema_version": 1, "locale": "en",
            "strings": {"view.simple.title": "Simple", "view.simple.body": "Hello"},
        }).encode("utf-8"),
    }
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, builtin_view_pack, "g2-builtin-only")
        inst = _make_game(api)
        called = 0

        def _spy_provider() -> tuple[dict[str, Any], bool]:
            nonlocal called
            called += 1
            return {}, False

        api._ruleset_gameplay_dependencies = dataclasses.replace(
            api._ruleset_gameplay_dependencies,
            custom_view_records_provider=_spy_provider,
        )
        gk = "|".join(inst.game_key)
        res = await api.game_views(gk, "gm", True, surface="character_sheet_block", language="en")
        assert res.get("ok") is True, res
        assert called == 0
    finally:
        store.close()
