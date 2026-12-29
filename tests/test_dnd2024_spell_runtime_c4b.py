"""C4b: native composed spells reach builder, selection, combat and locale_loader.

Verifies the derived bundle snapshot (dataclasses.replace + _derived prefill)
serves projections.spell_catalog and spell_effects while load_bundle itself keeps
every strict SRD check (339 rows, srd-5.2.1:p source_ref, exact labels/descriptions).
"""
from __future__ import annotations

from copy import deepcopy
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.rulesets.dnd2024 import projections
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.rulesets.dnd2024.spells.descriptions import spell_descriptions
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from tests.test_module_install_hardening import _make_api, _zip_payload

RT = "core:dnd2024"


def _ember_bolt(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": "ember_bolt", "name": "Ember Bolt", "level": 1,
        "school": "evocation", "casting_time": "1 action", "range": "60 feet",
        "duration": "Instantaneous", "ritual": False, "concentration": False,
        "components": ["V", "S"], "class_refs": ["class:wizard", "class:sorcerer"],
        "material_consumed": False, "material_cost_specified": False,
        "material_text": "A tiny ember crystal",
        "effect": {
            "mode": "saving_throw", "save": "dex", "damage": "2d6",
            "damage_type": "fire", "range_kind": "feet", "range": 60,
        },
    }
    row.update(overrides)
    return row


def _spell_pack(pid: str = "pack-c4-spell", *, with_l5b: bool = True) -> dict[str, bytes]:
    spell = _ember_bolt()
    spell["source_ref"] = f"module:{pid}"
    contributions: list[dict[str, Any]] = []
    if with_l5b:
        from src.rulesets.dnd2024.content.contracts import build_core_spell_records
        patched = deepcopy(build_core_spell_records()["acid_splash"]["effect"])
        patched["damage"] = "3d6"
        patched["range"] = 90
        contributions.append({
            "kind": "definition_patch", "contribution_id": "acid_tune",
            "target": {"scope": "ruleset", "runtime_id": RT, "minimum_runtime_version": 1},
            "patches": [{
                "patch_id": "acid_range_dmg",
                "target_ref": {"source_kind": "core", "source_id": "srd", "kind": "spell", "id": "acid_splash"},
                "operations": [{"op": "set", "field": "effect", "value": patched}],
                "expected": {"schema_version": 1},
            }],
        })
    manifest: dict[str, Any] = {
        "schema_version": 1, "id": pid, "name": pid, "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT, "minimum_version": 1}]},
    }
    if contributions:
        manifest["declared_contributions"] = contributions
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        "packs/dnd2024/spells.json": json.dumps(
            [{"kind": "spell", **spell}], ensure_ascii=False,
        ).encode("utf-8"),
    }


async def _install_enabled(api: Any, files: dict[str, bytes], pid: str) -> None:
    pv = api.preview_module_import(_zip_payload(files, pid))
    assert pv["blockers"] == [], pv["blockers"]
    await api.import_module(_zip_payload(files, pid))
    res = await api.update_plugin_config(pid, {"enabled": True})
    assert res.get("ok") is True, res


def _inst(owning: str = "pack-c4-spell") -> SimpleNamespace:
    return SimpleNamespace(language="en", adventure_binding={"source_kind": "plugin", "source_id": owning})


@pytest.mark.asyncio
async def test_pure_load_bundle_srd_checks_never_relaxed(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        dnd_rt = api._ruleset_registry.get(RT)
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        # Pure load_bundle is untouched: still 339 strict SRD spells and descriptions.
        b = dnd_rt.load_bundle("en")
        assert len(b.get("spell_catalog", "srd_spells")["spells"]) == 339
        strict_cat = Dnd2024SpellCatalog.from_bundle(b)
        assert len(strict_cat.spells) == 339 and len(strict_cat.descriptions) == 339
        assert len(spell_descriptions(b)) == 339
        assert strict_cat.spells["acid_splash"]["range"] != 90
        assert "ember_bolt" not in strict_cat.spells
        # Standalone runtime without wired provider also returns pure base bundle.
        from src.rulesets.dnd2024.runtime import Dnd2024Runtime
        standalone = Dnd2024Runtime()
        assert len(projections.spell_catalog(standalone._content_bundle("en")).spells) == 339
    finally:
        store.close()


@pytest.mark.asyncio
async def test_composed_bundle_serves_projections_selection_and_combat_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        cb = dnd_rt._content_bundle("en")

        # projections.spell_catalog must hit the prefilled _derived entry (not strict from_bundle).
        cat = projections.spell_catalog(cb)
        assert cat is projections.spell_catalog(cb)
        assert "ember_bolt" in cat.spells
        got = cat.get("spell:ember_bolt")
        assert got is not None and got["name"] == "Ember Bolt"
        assert got["material_text"] == "A tiny ember crystal"
        assert got["description"] is None  # third-party spell without description is allowed
        assert len(cat.spells) == 340

        # Combat catalog and selection see composed spell_effects from the same snapshot.
        cc = Dnd2024CombatCatalog.from_bundle(cb, validate_items=False)
        assert cc.spell_effects["acid_splash"]["damage"] == "3d6"
        assert cc.spell_effects["acid_splash"]["range"] == 90
        assert cc.spell_effects["ember_bolt"]["damage"] == "2d6"
        sel = Dnd2024SpellSelection(cb)
        assert sel.automation_status("spell:ember_bolt") == "automated"
        assert sel.automation_status("spell:acid_splash") == "automated"
        opts = sel.options("class:wizard", 1)
        ids = [s["id"] for s in opts["leveled_spells"]]
        assert "ember_bolt" in ids

        # Real runtime entry: builder_choices exposes the third-party spell on wizard list.
        choices = dnd_rt.builder_choices(None, {"locale": "en", "class_ref": "class:wizard"})
        wizard_spells = [s["id"] for s in choices["class_spells"]["leveled_spells"]]
        assert "ember_bolt" in wizard_spells

        # Real runtime combat engine via _combat_engine: spells, catalog and locale_loader.
        monkeypatch.setattr(dnd_rt, "load_adventure", lambda *a, **k: None)
        engine = dnd_rt._combat_engine(_inst(), access=None, locale="en")
        assert engine.spells.spells.get("ember_bolt") is not None
        assert engine.catalog.spell_effects["acid_splash"]["damage"] == "3d6"
        zh_loaded = engine.locale_loader("zh-CN")
        assert "ember_bolt" in projections.spell_catalog(zh_loaded).spells
        assert zh_loaded.get("combat_catalog", "srd_combat_core")["spell_effects"]["acid_splash"]["damage"] == "3d6"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_pure_ruleset_catalog_spell_without_l5b_fields_enters_view(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack("pack-plain-spell", with_l5b=False), "pack-plain-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert "ember_bolt" in cat.spells and len(cat.spells) == 340
    finally:
        store.close()


@pytest.mark.asyncio
async def test_disable_restores_pure_srd_view(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        assert "ember_bolt" in projections.spell_catalog(dnd_rt._content_bundle("en")).spells
        await api.update_plugin_config("pack-c4-spell", {"enabled": False})
        disabled_cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert "ember_bolt" not in disabled_cat.spells and len(disabled_cat.spells) == 339
    finally:
        store.close()


@pytest.mark.asyncio
async def test_tampered_spell_pack_falls_back_to_pure_srd_with_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.rulesets.dnd2024.spells import composed_bundle as cb_mod

    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        assert "ember_bolt" in projections.spell_catalog(dnd_rt._content_bundle("en")).spells

        # Direct second-tier gate: derived bundle build/validation raises -> warning + pure SRD.
        real_build = cb_mod.build_composed_spell_bundle

        def _boom(*a: Any, **k: Any) -> Any:
            raise ValueError("synthetic derived bundle cross-check failure")

        monkeypatch.setattr(cb_mod, "build_composed_spell_bundle", _boom)
        with caplog.at_level(logging.WARNING):
            cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert len(cat.spells) == 339 and "ember_bolt" not in cat.spells
        assert any("composed spell bundle" in r.getMessage() for r in caplog.records)
        monkeypatch.setattr(cb_mod, "build_composed_spell_bundle", real_build)

        # Disk tamper: strict composition or derived bundle validation rejects and falls back.
        target = Path(host.plugins["pack-c4-spell"].directory) / "packs/dnd2024/spells.json"
        payload = json.loads(target.read_text(encoding="utf-8"))
        payload[0]["unknown_bad_field"] = True
        target.write_text(json.dumps(payload), encoding="utf-8")
        with caplog.at_level(logging.WARNING):
            cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert len(cat.spells) == 339 and "ember_bolt" not in cat.spells
    finally:
        store.close()


@pytest.mark.asyncio
async def test_zh_cn_locale_loader_and_reconcile_use_composed_view(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.rulesets.dnd2024.character.reconciliation import Dnd2024CharacterStateReconciler

    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        monkeypatch.setattr(dnd_rt, "load_adventure", lambda *a, **k: None)
        inst = _inst()
        inst.language = "zh-CN"

        # 1) Combat engine locale_loader("zh-CN") sees composed labels + patched spell_effects.
        engine = dnd_rt._combat_engine(inst, access=None, locale="zh-CN")
        zh_bundle = engine.locale_loader("zh-CN")
        zh_cat = projections.spell_catalog(zh_bundle)
        assert "ember_bolt" in zh_cat.spells and len(zh_cat.spells) == 340
        assert zh_cat.labels.get("acid_splash")
        assert zh_bundle.get("combat_catalog", "srd_combat_core")["spell_effects"]["acid_splash"]["damage"] == "3d6"

        # 2) apply_narrative_hp_delta passes self._content_bundle as locale_loader to Dnd2024CombatEngine.
        seen_loader_bundles: list[Any] = []
        import src.rulesets.dnd2024.runtime as rt_mod
        from src.rulesets.dnd2024 import narrative_health

        def _fake_combat_engine(bundle: Any, **kw: Any) -> Any:
            return SimpleNamespace(locale_loader=kw["locale_loader"])

        def _fake_settle(engine_arg: Any, instance: Any, user_id: str, delta: int) -> int:
            seen_loader_bundles.append(engine_arg.locale_loader("zh-CN"))
            return delta

        monkeypatch.setattr(rt_mod, "Dnd2024CombatEngine", _fake_combat_engine)
        monkeypatch.setattr(narrative_health, "settle_narrative_hp", _fake_settle)
        assert dnd_rt.apply_narrative_hp_delta(inst, "u1", -3) == -3
        assert seen_loader_bundles and "ember_bolt" in projections.spell_catalog(seen_loader_bundles[0]).spells

        # 3) reconcile_character_state builds reconciler + locale_bundles from composed view in zh-CN.
        seen_reconcile_bundles: list[list[Any]] = []
        real_reconciler_cls = Dnd2024CharacterStateReconciler

        def _spy_reconciler(bundle: Any, *, locale_bundles: Any = ()) -> Any:
            seen_reconcile_bundles.append(list(locale_bundles))
            rec = real_reconciler_cls(bundle, locale_bundles=locale_bundles)
            return SimpleNamespace(reconcile=lambda *a, **k: None)

        monkeypatch.setattr(rt_mod, "Dnd2024CharacterStateReconciler", _spy_reconciler)
        sheet = {"ruleset_character": {"locale": "zh-CN"}}
        inst.get_character_sheet = lambda uid: sheet
        inst.set_character_sheet = lambda uid, s: None
        dnd_rt.reconcile_character_state(inst, "u1", frozenset({"equipment"}))
        assert seen_reconcile_bundles and seen_reconcile_bundles[0]
        for lb in seen_reconcile_bundles[0]:
            assert "ember_bolt" in projections.spell_catalog(lb).spells
            assert lb.get("combat_catalog", "srd_combat_core")["spell_effects"]["acid_splash"]["damage"] == "3d6"
    finally:
        store.close()



@pytest.mark.asyncio
async def test_invalid_spell_material_flags_block_preview(tmp_path: Path) -> None:
    api, _, store = _make_api(tmp_path / "data")
    try:
        files = _spell_pack(with_l5b=False)
        path = "packs/dnd2024/spells.json"
        rows = json.loads(files[path])
        rows[0]["material_consumed"] = "false"
        files[path] = json.dumps(rows).encode()
        result = api.preview_module_import(_zip_payload(files, "pack-c4-spell"))
        assert any("material_consumed" in item for item in result["blockers"]), result
    finally:
        store.close()


@pytest.mark.asyncio
async def test_composition_failure_falls_back_even_with_another_valid_spell_pack(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        await _install_enabled(api, _spell_pack("pack-c4-other", with_l5b=False), "pack-c4-other")
        runtime = api._ruleset_registry.get(RT)

        target = Path(host.plugins["pack-c4-spell"].directory) / "packs/dnd2024/spells.json"
        rows = json.loads(target.read_text(encoding="utf-8"))
        rows[0]["unknown_field"] = True
        target.write_text(json.dumps(rows), encoding="utf-8")
        assert "ember_bolt" not in projections.spell_catalog(runtime._content_bundle("en")).spells
    finally:
        store.close()



def test_offline_report_keeps_spell_composition_and_version_range(tmp_path: Path) -> None:
    from scripts.validate_content_module import validate_module, validate_package_archive

    files = _spell_pack("pack-c4-spell")
    manifest = json.loads(files["plugin.json"])
    manifest["requires"]["rulesets"][0]["maximum_version"] = 1
    manifest["kind_schema_versions"] = {"spell": 1}
    files["plugin.json"] = json.dumps(manifest).encode()
    directory = tmp_path / "pack-c4-spell"
    for name, data in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    archive = tmp_path / "pack-c4-spell.dfplugin"
    archive.write_bytes(_zip_payload(files, "pack-c4-spell"))
    for report in (validate_module(directory), validate_package_archive(archive)):
        assert report["ok"], report["errors"]
        assert report["kind_schema_versions"] == {"spell": 1}
        assert report["definition_composition"]["ok"]
        assert report["views"] == []



@pytest.mark.asyncio
async def test_custom_spell_build_cast_and_spend_slot(tmp_path: Path) -> None:
    from src.engine.modules import ruleset_runtime
    from src.rulesets.dnd2024.play import EncounterAccess
    from tests.rulesets.test_dnd2024_combat import SequenceRng, _instance, _start

    api, _, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(with_l5b=False), "pack-c4-spell")
        runtime = api._ruleset_registry.get(RT)
        _, instance = _instance(wizard=True)
        choices = runtime.builder_choices(None, {"locale": "en"})
        preset = next(row for row in choices["quick_presets"] if row["id"] == "curious_arcanist")
        draft = deepcopy(preset["draft"])
        for key in ("prepared_spell_ids", "spellbook_ids"):
            ids = draft["class_spell_choices"][key]
            ids[ids.index("magic_missile")] = "ember_bolt"

        character = runtime.finalize_character(None, {**draft, "locale": "en", "name": "Arden"})
        instance.players["gm"]["character_sheet"] = character
        engine = runtime._combat_engine(instance, access=EncounterAccess.sandbox(), locale="en")
        _start(engine, instance, position=30)
        result = engine.resolve_intent(instance, {
            "intent_id": "custom-spell-1", "type": "cast_spell", "expected_version": 1,
            "submitted_by": "gm", "actor_id": "player:gm",
            "target_ids": ["enemy:goblin-1"], "spell_ref": "spell:ember_bolt", "slot_level": 1,
        }, SequenceRng([1, 2, 3]))
        engine.apply_batch(instance, result["event_batch"])
        spellcasting = instance.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]
        assert spellcasting["slots_current"] == {"1": 1}
        assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 13
        assert any(row["type"] == "dnd2024.spell.cast" for row in result["event_batch"]["events"])
    finally:
        store.close()
