"""G1 in-game acceptance: native monster/item patches share one derived bundle view.

Runs through real WebAPI plugin install/enable, real GameInstance, EncounterPricing,
monster_records, character items and real combat.start via ruleset_submit_intent.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import ruleset_runtime
from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem
from src.rulesets.dnd2024.encounters.gate import EncounterPricing
from src.rulesets.dnd2024.encounters.loading import monster_records
from src.rulesets.dnd2024 import projections
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from tests.test_module_install_hardening import _make_api, _zip_payload

ROOT = Path(__file__).resolve().parents[1]
RT_ID = "core:dnd2024"


def _monster(pid: str, name: str, hp: int, source_label: str) -> dict[str, Any]:
    return {
        "kind": "monster", "profile_id": pid, "name": name, "source_ref": source_label,
        "hp": hp, "armor_class": 13, "speed": 30, "speeds": {"walk": 30}, "cr": "1/4", "size": "small",
        "abilities": {"str": 10, "dex": 14, "con": 10, "int": 3, "wis": 12, "cha": 6},
        "attacks": [{"id": "bite", "name": "Bite", "damage": "1d6+1", "attack_bonus": 4}],
    }


def _packs() -> tuple[dict[str, bytes], dict[str, bytes]]:
    label = "module:g1-src"
    src_manifest = {
        "schema_version": 1, "id": "g1-src", "name": "G1 Source", "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog", "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
    }
    src = {
        "plugin.json": json.dumps(src_manifest).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        "packs/dnd2024/monsters.json": json.dumps([
            _monster("probe_wolf", "Probe Wolf", 44, label),
        ]).encode("utf-8"),
        "packs/dnd2024/encounters.json": json.dumps([
            {
                "kind": "encounter_profile", "encounter_id": "wolf_fight", "name": "Wolf Fight",
                "source_ref": label, "difficulty": "standard",
                "enemies": [{"ref": "monster:probe_wolf", "count": 2}],
            },
            {
                "kind": "encounter_profile", "encounter_id": "bab_ref_fight", "name": "Bab Ref Fight",
                "source_ref": "core:srd", "difficulty": "standard",
                "enemies": [{"ref": "monster:baboon", "count": 1}],
            },
        ]).encode("utf-8"),
        "packs/dnd2024/items.json": json.dumps([
            {
                "kind": "item", "item_id": "custom_blade", "name": "Custom Blade",
                "source_ref": label, "category": "key_item", "description": "Original blade desc",
                "ruleset_item_ref": "item:longsword",
            },
            {
                "kind": "item", "item_id": "module_trinket_only", "name": "Only Wrapper",
                "source_ref": label, "category": "key_item", "description": "Pure wrapper",
            },
        ]).encode("utf-8"),
    }

    patch_manifest = {
        "schema_version": 1, "id": "g1-patch", "name": "G1 Patch", "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "requires": {
            "rulesets": [{"id": RT_ID, "minimum_version": 1}],
            "plugins": [{"id": "g1-src", "minimum_version": "1.0"}],
        },
        "declared_contributions": [{
            "kind": "definition_patch", "contribution_id": "balance",
            "target": {"scope": "ruleset", "runtime_id": RT_ID, "minimum_runtime_version": 1},
            "patches": [
                {
                    "patch_id": "goblin_hp",
                    "target_ref": {"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "goblin-warrior"},
                    "operations": [{"op": "set", "field": "hp", "value": 77}],
                    "expected": {"schema_version": 1},
                },
                {
                    "patch_id": "blade_name",
                    "target_ref": {"source_kind": "module", "source_id": "g1-src", "kind": "item", "id": "custom_blade"},
                    "operations": [
                        {"op": "set", "field": "name", "value": "Moonlit Greatsword"},
                        {"op": "set", "field": "description", "value": "Patched moonlight desc"},
                    ],
                    "expected": {"schema_version": 1},
                },
            ],
        }],
    }
    patch = {
        "plugin.json": json.dumps(patch_manifest).encode("utf-8"),
        "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
    }
    return src, patch


async def _install_enabled(api: Any, files: dict[str, bytes], pid: str) -> None:
    pv = api.preview_module_import(_zip_payload(files, pid))
    assert pv["blockers"] == [], pv["blockers"]
    res = await api.import_module(_zip_payload(files, pid))
    assert res.get("ok", True) is not False, res
    en = await api.update_plugin_config(pid, {"enabled": True})
    assert en.get("ok") is True, en


def _make_game(api: Any, suffix: str) -> GameInstance:
    dnd_rt = api._ruleset_registry.get(RT_ID)
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    sheet = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Arden"})
    instance = GameInstance(
        game_key=("web", f"g1-{suffix}", "bot"), rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    instance.state = GameState.ACTIVE_ACTION
    api._reg.register(instance)
    return instance


def _load_rule_for_game() -> RuleSystem:
    return RuleSystem(RuleBundleLoader().load_rule(ROOT / "templates" / "rules", "dnd2024_srd", "en"))


@pytest.mark.asyncio
async def test_monster_patch_agrees_across_catalog_pricing_and_real_combat(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        src, patch = _packs()
        await _install_enabled(api, src, "g1-src")
        await _install_enabled(api, patch, "g1-patch")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        rule = _load_rule_for_game()
        api._ruleset_gameplay_dependencies = dataclasses.replace(
            api._ruleset_gameplay_dependencies, load_rule_for_game=lambda inst: rule,
        )
        inst = _make_game(api, "mon")
        bound_view = SimpleNamespace(
            language="en",
            adventure_binding={"source_kind": "plugin", "source_id": "g1-src"},
        )
        assert monster_records(dnd_rt._content_bundle("en", bound_view))["goblin-warrior"]["hp"] == 77

        cat_hp = dnd_rt.content_catalog(inst).records_for("monster")["goblin-warrior"]["hp"]
        assert cat_hp == 77

        cb = dnd_rt._content_bundle("en", inst)
        bundle_hp = monster_records(cb)["goblin-warrior"]["hp"]
        pricing_hp = EncounterPricing.for_instance(inst, cb).catalog["goblin-warrior"]["hp"]
        assert bundle_hp == cat_hp, (bundle_hp, cat_hp)
        assert pricing_hp == cat_hp, (pricing_hp, cat_hp)

        # Pure load_bundle is untouched.
        assert monster_records(dnd_rt.load_bundle("en"))["goblin-warrior"]["hp"] != 77

        # creature-ref presets expand from monster_records(engine.bundle), not client statblocks.
        gk = "|".join(inst.game_key)
        start = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "combat.start", "intent_id": "g1-bab-start", "expected_version": 0,
            "submitted_by": "gm", "mode": "sandbox", "encounter_preset_id": "goblin_patrol",
            "player_positions": {"gm": 10},
        })
        assert start.get("ok") is True, start
        enemies = ruleset_runtime.state(inst)["combat"]["enemies"]
        assert list(enemies.values())[0]["hp"] == 77
    finally:
        store.close()


@pytest.mark.asyncio
async def test_custom_monster_from_ruleset_catalog_enters_bundle_and_pricing(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        src, _patch = _packs()
        await _install_enabled(api, src, "g1-src")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "wolf")

        cb = dnd_rt._content_bundle("en", inst)
        assert monster_records(cb)["probe_wolf"]["hp"] == 44
        assert EncounterPricing.for_instance(inst, cb).catalog["probe_wolf"]["hp"] == 44
        cat_ids = set(dnd_rt.content_catalog(inst).records_for("monster"))
        # Non-adventure module custom monster is also visible via global view / bundle.
        assert "probe_wolf" in cat_ids

        rule = _load_rule_for_game()
        api._ruleset_gameplay_dependencies = dataclasses.replace(
            api._ruleset_gameplay_dependencies, load_rule_for_game=lambda inst: rule,
        )
        gk = "|".join(inst.game_key)
        start = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "combat.start", "intent_id": "g1-wolf-start", "expected_version": 0,
            "submitted_by": "gm", "mode": "sandbox", "encounter_preset_id": "wolf_fight",
            "player_positions": {"gm": 10},
        })
        assert start.get("ok") is True, start
        spawned = [e["hp"] for e in ruleset_runtime.state(inst)["combat"]["enemies"].values()]
        assert sorted(spawned) == [44, 44]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_item_metadata_patch_reaches_derived_bundle_without_faking_entities(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        src, patch = _packs()
        await _install_enabled(api, src, "g1-src")
        await _install_enabled(api, patch, "g1-patch")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "item")

        base_ls = dnd_rt.load_bundle("en").get("item", "longsword")
        assert base_ls is not None and base_ls["name"] != "Moonlit Greatsword"

        cb = dnd_rt._content_bundle("en", inst)
        ls = cb.get("item", "longsword")
        assert ls is not None
        assert ls["name"] == "Moonlit Greatsword", ls
        assert ls["description"] == "Patched moonlight desc", ls
        cat_item = dnd_rt.content_catalog(inst).records_for("item")["custom_blade"]
        assert cat_item["name"] == ls["name"] and cat_item["description"] == ls["description"]
        # Combat catalog rebuilds cleanly from the derived bundle; item damage is untouched.
        cc = projections.combat_catalog(cb, validated=True)
        assert cc.weapons["longsword"]["damage"] == base_ls["damage"]
        assert ls["damage"] == base_ls["damage"]
        # Unmapped wrapper item never creates a fake entities["item"] row.
        assert "module_trinket_only" not in cb.entities["item"]
        # Pure load_bundle remains unpatched.
        assert dnd_rt.load_bundle("en").get("item", "longsword") == base_ls
    finally:
        store.close()


@pytest.mark.asyncio
async def test_disable_and_tamper_restore_pure_srd_bundle_and_spells(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.rulesets.dnd2024.content import composed_bundle as dnd_cb

    api, _host, store = _make_api(tmp_path / "data")
    try:
        src, patch = _packs()
        await _install_enabled(api, src, "g1-src")
        await _install_enabled(api, patch, "g1-patch")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "restore")
        pure = dnd_rt.load_bundle("en")
        pure_spell_count = len(Dnd2024SpellCatalog.from_bundle(pure).spells)
        pure_item_count = len(pure.list("item"))
        assert pure_spell_count == 339 and pure_item_count >= 362

        composed = dnd_rt._content_bundle("en", inst)
        assert monster_records(composed)["goblin-warrior"]["hp"] == 77
        assert len(projections.spell_catalog(composed).spells) == pure_spell_count

        # Disable only the patch: baboon reverts, item name falls back to source pack wrapper.
        await api.update_plugin_config("g1-patch", {"enabled": False})
        restored = dnd_rt._content_bundle("en", inst)
        assert monster_records(restored)["goblin-warrior"]["hp"] == monster_records(pure)["goblin-warrior"]["hp"]
        assert restored.get("item", "longsword")["name"] == "Custom Blade"

        # Disable the source pack too: fast path returns the exact pure SRD bundle object.
        await api.update_plugin_config("g1-src", {"enabled": False})
        pure_again = dnd_rt._content_bundle("en", inst)
        assert pure_again is pure
        assert "probe_wolf" not in monster_records(pure_again)
        assert pure_again.get("item", "longsword")["name"] == "Longsword"
        assert "module_trinket_only" not in pure_again.entities["item"]
        assert len(Dnd2024SpellCatalog.from_bundle(pure_again).spells) == 339
        assert len(pure_again.list("item")) == pure_item_count

        # Build failure falls back as a whole (monsters, items, spells together) with warning.
        await api.update_plugin_config("g1-src", {"enabled": True})
        await api.update_plugin_config("g1-patch", {"enabled": True})

        def _boom(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("tampered derived view")

        monkeypatch.setattr(dnd_cb, "build_composed_dnd_bundle", _boom)
        with caplog.at_level("WARNING", logger="trpg"):
            fallback = dnd_rt._content_bundle("en", inst)
        assert "falling back to base SRD bundle" in caplog.text
        assert fallback is pure
        assert monster_records(fallback)["goblin-warrior"]["hp"] != 77
        assert fallback.get("item", "longsword")["name"] == "Longsword"
        assert len(projections.spell_catalog(fallback).spells) == pure_spell_count
    finally:
        store.close()


@pytest.mark.asyncio
async def test_n02_multi_pack_disk_tamper_falls_back_atomically_and_never_caches_fallback(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        src, patch = _packs()
        await _install_enabled(api, src, "g1-src")
        await _install_enabled(api, patch, "g1-patch")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "n02")
        pure = dnd_rt.load_bundle("en")

        ok_bundle = dnd_rt._content_bundle("en", inst)
        assert monster_records(ok_bundle)["goblin-warrior"]["hp"] == 77
        assert ok_bundle.get("item", "longsword")["name"] == "Moonlit Greatsword"

        # Tamper g1-src catalog file on disk so strict composition fails across the whole multi-pack batch.
        monsters_path = Path(host.plugins["g1-src"].directory) / "packs/dnd2024/monsters.json"
        original_monsters = monsters_path.read_text(encoding="utf-8")
        tampered = json.loads(original_monsters)
        tampered[0]["unknown_bad_field"] = True
        monsters_path.write_text(json.dumps(tampered), encoding="utf-8")

        with caplog.at_level("WARNING", logger="trpg"):
            fallback = dnd_rt._content_bundle("en", inst)
        assert fallback is pure
        assert "falling back to base SRD bundle" in caplog.text
        assert monster_records(fallback)["goblin-warrior"]["hp"] != 77
        assert fallback.get("item", "longsword")["name"] == "Longsword"
        assert "probe_wolf" not in monster_records(fallback)

        # Restore disk file -> fallback was NOT cached, so composed view immediately recovers.
        monsters_path.write_text(original_monsters, encoding="utf-8")
        recovered = dnd_rt._content_bundle("en", inst)
        assert monster_records(recovered)["goblin-warrior"]["hp"] == 77
        assert recovered.get("item", "longsword")["name"] == "Moonlit Greatsword"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_n05_pure_reward_same_id_never_overwrites_and_priority_not_inverted(
    tmp_path: Path,
) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        # Pack with pure reward item named "longsword" (NO ruleset_item_ref) must NOT alter builtin longsword.
        reward_pack = {
            "plugin.json": json.dumps({
                "schema_version": 1, "id": "aa-reward", "name": "Reward Pack", "version": "1.0.0",
                "plugin_type": "content-pack", "content_profile": "content-pack",
                "content_delivery_mode": "catalog", "ruleset_catalogs": ["packs/dnd2024"],
                "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            }).encode("utf-8"),
            "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
            "packs/dnd2024/items.json": json.dumps([{
                "kind": "item", "item_id": "longsword", "name": "Prop Longsword Token",
                "source_ref": "module:aa-reward", "category": "key_item", "description": "Quest prop only",
            }]).encode("utf-8"),
        }
        await _install_enabled(api, reward_pack, "aa-reward")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "n05-pure")
        cb = dnd_rt._content_bundle("en", inst)
        assert cb.get("item", "longsword")["name"] == "Longsword"

        # Two explicit ruleset_item_ref packs targeting item:longsword with DIFFERENT item_ids:
        # higher priority (alphabetical aa-high, or owning module zz-low) must win.
        high_pack = {
            "plugin.json": json.dumps({
                "schema_version": 1, "id": "aa-high", "name": "High Pack", "version": "1.0.0",
                "plugin_type": "content-pack", "content_profile": "content-pack",
                "content_delivery_mode": "catalog", "ruleset_catalogs": ["packs/dnd2024"],
                "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            }).encode("utf-8"),
            "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
            "packs/dnd2024/items.json": json.dumps([{
                "kind": "item", "item_id": "high_blade", "name": "High Priority Blade",
                "source_ref": "module:aa-high", "category": "key_item", "description": "High desc",
                "ruleset_item_ref": "item:longsword",
            }]).encode("utf-8"),
        }
        low_pack = {
            "plugin.json": json.dumps({
                "schema_version": 1, "id": "zz-low", "name": "Low Pack", "version": "1.0.0",
                "plugin_type": "content-pack", "content_profile": "content-pack",
                "content_delivery_mode": "catalog", "ruleset_catalogs": ["packs/dnd2024"],
                "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            }).encode("utf-8"),
            "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
            "packs/dnd2024/items.json": json.dumps([{
                "kind": "item", "item_id": "low_blade", "name": "Low Priority Blade",
                "source_ref": "module:zz-low", "category": "key_item", "description": "Low desc",
                "ruleset_item_ref": "item:longsword",
            }]).encode("utf-8"),
        }
        await _install_enabled(api, high_pack, "aa-high")
        await _install_enabled(api, low_pack, "zz-low")

        # Global order: module:aa-high < module:zz-low -> High Priority Blade wins (not inverted).
        global_cb = dnd_rt._content_bundle("en", inst)
        assert global_cb.get("item", "longsword")["name"] == "High Priority Blade"
        assert dnd_rt.resolve_item_reference("item:longsword", "en") == "High Priority Blade"

        # Bound to zz-low: owning module zz-low wins over aa-high without cross-game cache leak.
        bound_zz = SimpleNamespace(
            language="en",
            adventure_binding={"source_kind": "plugin", "source_id": "zz-low", "adventure_id": "adv-zz", "content_version": "1"},
        )
        zz_cb = dnd_rt._content_bundle("en", bound_zz)
        assert zz_cb.get("item", "longsword")["name"] == "Low Priority Blade"
        # Original unbound game still sees High Priority Blade (zero cross-game leakage).
        assert dnd_rt._content_bundle("en", inst).get("item", "longsword")["name"] == "High Priority Blade"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_zh_cn_switch_and_legacy_save_equipment_reconcile_preserved(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        src, patch = _packs()
        await _install_enabled(api, src, "g1-src")
        await _install_enabled(api, patch, "g1-patch")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "zh-reconcile")
        inst.language = "zh-CN"

        zh_cb = dnd_rt._content_bundle("zh-CN", inst)
        assert zh_cb.get("item", "longsword")["name"] == "Moonlit Greatsword"

        # Legacy save carrying only localized base SRD name "长剑" (no item_ref / item_key)
        # must still reconcile cleanly to canonical item:longsword.
        reconciler = dnd_rt._reconciler(zh_cb, instance=inst)
        assert reconciler._resolve_item_id({"name": "长剑"}) == "longsword"
        assert reconciler._resolve_item_id({"name": "Longsword"}) == "longsword"
        assert reconciler._resolve_item_id({"name": "Moonlit Greatsword"}) == "longsword"

        # Uninstall packs restores zh-CN baseline name and pure SRD bundle.
        await api.uninstall_plugin("g1-patch")
        await api.uninstall_plugin("g1-src")
        pure_zh = dnd_rt.load_bundle("zh-CN")
        restored_zh = dnd_rt._content_bundle("zh-CN", inst)
        assert restored_zh is pure_zh
        assert restored_zh.get("item", "longsword")["name"] == "长剑"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_monster_unset_patch_speed_zero_provenance_and_empty_base_mc(tmp_path: Path) -> None:
    from src.rulesets.dnd2024.content.composed_bundle import _rebuild_monster_entities

    # Unit checks for speed=0 and empty base_mc.
    rebuilt_empty = _rebuild_monster_entities({}, {
        "static_ooze": {
            "profile_id": "static_ooze", "name": "Static Ooze", "source_ref": "module:x",
            "hp": 12, "armor_class": 8, "speed": 0, "cr": "0", "size": "small",
            "abilities": {"str": 10, "dex": 6, "con": 12, "int": 1, "wis": 6, "cha": 1},
            "attacks": [{"id": "slam", "name": "Slam", "damage": "1d4", "attack_bonus": 2}],
        },
    })
    assert "srd_monsters" in rebuilt_empty
    entries = rebuilt_empty["srd_monsters"]["entries"]
    assert len(entries) == 1 and entries[0]["id"] == "static_ooze"
    assert entries[0]["speeds"] == {"walk": 0}

    # Integration check: unset traits + set speed=0 on SRD monster preserves provenance and deletes traits.
    api, _host, store = _make_api(tmp_path / "data")
    try:
        patch_pack = {
            "plugin.json": json.dumps({
                "schema_version": 1, "id": "g1-unset", "name": "Unset Patch", "version": "1.0.0",
                "plugin_type": "content-pack", "content_profile": "content-pack",
                "content_delivery_mode": "catalog",
                "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
                "declared_contributions": [{
                    "kind": "definition_patch", "contribution_id": "unset-mon",
                    "target": {"scope": "ruleset", "runtime_id": RT_ID, "minimum_runtime_version": 1},
                    "patches": [{
                        "patch_id": "baboon_unset_and_immobile",
                        "target_ref": {"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "baboon"},
                        "operations": [
                            {"op": "unset", "field": "traits"},
                            {"op": "set", "field": "speed", "value": 0},
                        ],
                        "expected": {"schema_version": 1},
                    }],
                }],
            }).encode("utf-8"),
            "config.schema.json": json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        }
        await _install_enabled(api, patch_pack, "g1-unset")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "unset")
        pure_baboon = monster_records(dnd_rt.load_bundle("en"))["baboon"]
        assert pure_baboon.get("traits")
        assert str(pure_baboon.get("source_ref") or "").startswith("srd-5.2.1:")

        cb = dnd_rt._content_bundle("en", inst)
        patched_baboon = monster_records(cb)["baboon"]
        assert "traits" not in patched_baboon
        assert patched_baboon["speeds"]["walk"] == 0
        assert patched_baboon["speeds"]["climb"] == pure_baboon["speeds"]["climb"]
        assert patched_baboon["source_ref"] == pure_baboon["source_ref"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_bundle_cache_hit_and_adventure_local_fast_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.webui import content_sources

    api, _host, store = _make_api(tmp_path / "data")
    try:
        src, patch = _packs()
        await _install_enabled(api, src, "g1-src")
        await _install_enabled(api, patch, "g1-patch")
        dnd_rt = api._ruleset_registry.get(RT_ID)
        inst = _make_game(api, "cache")
        inst.adventure_binding = {
            "source_kind": "plugin", "source_id": "g1-src",
            "adventure_id": "cache-probe", "content_version": "1",
        }

        compose_calls = 0
        real_compose = content_sources.build_composed_dnd_sources

        def _counting_compose(*args: Any, **kwargs: Any) -> Any:
            nonlocal compose_calls
            compose_calls += 1
            return real_compose(*args, **kwargs)

        monkeypatch.setattr(content_sources, "build_composed_dnd_sources", _counting_compose)

        b1 = dnd_rt._content_bundle("en", inst)
        b2 = dnd_rt._content_bundle("en", inst)
        assert b1 is b2
        assert compose_calls == 1

        # Locale change misses cache cleanly and caches separately.
        b_zh = dnd_rt._content_bundle("zh-CN", inst)
        assert b_zh is not b1
        assert compose_calls == 2
        assert dnd_rt._content_bundle("zh-CN", inst) is b_zh
        assert compose_calls == 2

        # With all modules disabled, an adventure-local monster still enters derived bundle (not bypassed by fast path).
        await api.update_plugin_config("g1-patch", {"enabled": False})
        await api.update_plugin_config("g1-src", {"enabled": False})
        adv_monster = _monster("adv_local_imp", "Adventure Imp", 55, "adventure:adv-local")
        monkeypatch.setattr(
            dnd_rt,
            "_adventure_local_catalog_source",
            lambda _inst, _loc="": ("adventure:adv-local", {"monster": {"adv_local_imp": adv_monster}}),
        )
        b_adv = dnd_rt._content_bundle("en", inst)
        assert monster_records(b_adv)["adv_local_imp"]["hp"] == 55
    finally:
        store.close()
