"""C5 Slice B: native growth prototypes from ruleset_catalogs reach runtime.

Covers the closed loop from a real ``.dfplugin`` package (preview hard gate ->
install -> enable -> derived bundle / runtime entries) for the 6 growth kinds,
plus shared-assembler invariants, collision rejection, and pure SRD isolation.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import pytest

import src.rulesets.dnd2024  # noqa: F401 - register kind contracts
from src.content_modules.kind_contracts import kind_contract
from src.rulesets.dnd2024.character.species import validate_species_declarations
from src.rulesets.dnd2024.content.catalog import (
    CatalogLoadError,
    core_catalog_sources,
    load_catalog_dir,
    validate_composed_catalog_records,
)
from src.rulesets.dnd2024.content.composed_bundle import build_composed_dnd_bundle
from src.rulesets.dnd2024.content.contracts import GROWTH_KINDS
from src.rulesets.dnd2024.content.growth_compose import (
    build_growth_entities,
    core_growth_records,
)
from src.rulesets.dnd2024.features.feat_models import load_feat_definitions
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.progression.catalog import Dnd2024ProgressionCatalog
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.content_sources import core_l5b_base_sources
from src.webui.services.module_composition import (
    load_package_material,
    run_local_validation_composition,
)
from src.webui.services.module_validation import ModulePackageError
from tests.test_module_install_hardening import _make_api, _zip_payload

RT = "core:dnd2024"
FIGHTER_REF = {"source": "core:srd", "kind": "class", "id": "fighter"}


def _pack(
    pid: str,
    records: list[dict[str, Any]],
    *,
    patches: list[dict[str, Any]] | None = None,
    filename: str = "growth.json",
) -> dict[str, bytes]:
    manifest: dict[str, Any] = {
        "schema_version": 1, "id": pid, "name": pid, "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT, "minimum_version": 1}]},
    }
    if patches is not None:
        manifest["declared_contributions"] = [{
            "kind": "definition_patch", "contribution_id": "c5_patches",
            "target": {"scope": "ruleset", "runtime_id": RT, "minimum_runtime_version": 1},
            "patches": patches,
        }]
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        f"packs/dnd2024/{filename}": json.dumps(records, ensure_ascii=False).encode("utf-8"),
    }


def _write_tree(root: Path, files: dict[str, bytes]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root


async def _install_enabled(api: Any, files: dict[str, bytes], pid: str) -> None:
    pv = api.preview_module_import(_zip_payload(files, pid))
    assert pv["blockers"] == [], pv["blockers"]
    await api.import_module(_zip_payload(files, pid))
    res = await api.update_plugin_config(pid, {"enabled": True})
    assert res.get("ok") is True, res


async def _assert_preview_and_install_reject(api: Any, host: Any, files: dict[str, bytes], pid: str) -> list[str]:
    pv = api.preview_module_import(_zip_payload(files, pid))
    assert pv["blockers"], f"{pid} unexpectedly passed offline preview"
    with pytest.raises((ModulePackageError, ValueError)) as exc_info:
        await api.import_module(_zip_payload(files, pid))
    blockers = getattr(exc_info.value, "blockers", None)
    if blockers is not None:
        assert tuple(pv["blockers"]) == tuple(blockers)
    assert pid not in host.plugins
    return list(pv["blockers"])


def _subclass_record(sub_id: str, features_by_level: dict[str, list[str]], *, name: str = "合成子职", class_ref: Any = None) -> dict[str, Any]:
    return {
        "kind": "subclass", "subclass_id": sub_id,
        "class_ref": FIGHTER_REF if class_ref is None else class_ref,
        "name": name, "description": f"{name} 的合成描述。",
        "feature_ids_by_level": features_by_level,
    }


def _feature_proto(proto_id: str, local_id: str, minimum_level: int, name: str) -> dict[str, Any]:
    return {
        "kind": "class_feature", "prototype_id": proto_id, "local_id": local_id,
        "class_ref": FIGHTER_REF, "name": name, "minimum_level": minimum_level,
        "summary": f"{name} synthetic summary.",
        "parameters": {"initiative_advantage": True},
    }


@pytest.fixture()
def api_env(tmp_path: Path):
    api, host, store = _make_api(tmp_path / "data")
    try:
        yield api, host, tmp_path
    finally:
        store.close()


def test_core_growth_records_self_validate_and_pure_assembly_is_pure() -> None:
    base = Dnd2024Runtime().load_bundle("en")
    snapshot_before = deepcopy(base.entities)
    protos = core_growth_records(base.entities)
    assert set(protos) == set(GROWTH_KINDS)
    assert len(protos["class"]) == 12 and len(protos["subclass"]) == 12
    assert len(protos["feat"]) == 21 and len(protos["species"]) == 9 and len(protos["background"]) == 4
    assert len(protos["class_feature"]) >= 231
    for kind, bucket in protos.items():
        contract = kind_contract(kind, owner_runtime=RT)
        for record in bucket.values():
            contract.validate(record, owner_source="core:srd")

    sub_proto = {k: v for k, v in _subclass_record("c5_demo_sub", {"3": ["c5_demo_feat"]}).items() if k != "kind"}
    feat_proto = {k: v for k, v in _feature_proto("c5_demo_proto", "c5_demo_feat", 3, "Demo").items() if k != "kind"}
    grouped = {"module:synthetic": {
        "subclass": {"c5_demo_sub": sub_proto},
        "class_feature": {"c5_demo_proto": feat_proto},
    }}
    first = build_growth_entities(base.entities, grouped)
    second = build_growth_entities(base.entities, grouped)
    assert first == second
    assert base.entities == snapshot_before  # pure function: never mutates input


def test_ruleset_catalogs_record_ids_match_l5b_source_records(tmp_path: Path) -> None:
    files = _pack("pack-c5-ids", [
        _subclass_record("sub_rec_id", {"3": ["f_a"]}),
        _feature_proto("proto_rec_id", "f_a", 3, "F A"),
    ])
    tree = _write_tree(tmp_path / "pack", files)
    loaded = load_catalog_dir(tree / "packs" / "dnd2024", source_label="module:pack-c5-ids")
    assert loaded.lookup("subclass", "sub_rec_id") is not None
    assert loaded.lookup("class_feature", "proto_rec_id") is not None

    material = load_package_material(json.loads(files["plugin.json"]), tree, enabled=True, default_runtime_id=RT)
    assert material.blockers == (), material.blockers
    assert len(material.legacy_sources) == 1
    assert material.legacy_sources[0].lookup("subclass", "sub_rec_id") is not None


@pytest.mark.asyncio
async def test_new_feat_species_background_reach_derived_bundle_and_builder(api_env) -> None:
    api, _host, _tmp = api_env
    files = _pack("pack-c5-trio", [
        {
            "kind": "feat", "id": "c5_origin_ember", "name": "Ember Resolve",
            "category": "origin", "summary": "Synthetic origin feat.",
            "ability_increase": {"allowed": ["int"], "points": 1, "maximum": 20},
        },
        {
            "kind": "species", "id": "c5_stonefolk", "name": "Stonefolk Test", "speed": 25,
            "size_options": ["medium"], "senses": {"darkvision": 60},
            "traits": [{"id": "c5_stone_skin", "source_ref": "module:pack-c5-trio", "automation_level": "guided"}],
            "trait_rules": [{
                "id": "c5_stone_rule", "trait_id": "c5_stone_skin", "trigger": "passive",
                "effects": [{"kind": "damage_resistance", "damage_type": "poison"}],
            }],
        },
        {
            "kind": "background", "id": "c5_candlekeeper", "name": "Candlekeeper Test",
            "ability_refs": ["ability:int", "ability:wis", "ability:cha"],
            "skill_refs": ["skill:arcana", "skill:insight"],
            "feat_ref": "feat:c5_origin_ember",
            "equipment_package_refs": ["equipment_package:acolyte_a"],
        },
    ])
    await _install_enabled(api, files, "pack-c5-trio")
    dnd_rt = api._ruleset_registry.get(RT)
    cb = dnd_rt._content_bundle("en")

    assert cb.get("feat", "c5_origin_ember")["name"] == "Ember Resolve"
    assert cb.get("species", "c5_stonefolk")["speed"] == 25
    assert cb.get("background", "c5_candlekeeper")["feat_ref"] == "feat:c5_origin_ember"
    assert "c5_origin_ember" in load_feat_definitions(cb)
    validate_species_declarations(cb)

    # Pure SRD load_bundle stays untouched.
    pure = dnd_rt.load_bundle("en")
    assert pure.get("feat", "c5_origin_ember") is None
    assert pure.get("species", "c5_stonefolk") is None

    # Real runtime builder choices expose the third-party species / background / origin feat.
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    assert "c5_stonefolk" in json.dumps(choices["species"])
    assert "c5_candlekeeper" in json.dumps(choices["backgrounds"])
    assert "c5_origin_ember" in json.dumps(choices["origin_feats"])


@pytest.mark.asyncio
async def test_multi_subclass_pure_catalog_pack_reaches_runtime_advancement(api_env) -> None:
    api, _host, _tmp = api_env
    files = _pack("pack-c5-sub", [
        _subclass_record("c5_nightblade", {"3": ["c5_night_strike"], "6": ["c5_night_ward"]}, name="夜刃"),
        _feature_proto("c5_nb_strike_proto", "c5_night_strike", 3, "夜刃突袭"),
        _feature_proto("c5_nb_ward_proto", "c5_night_ward", 6, "夜刃护壁"),
    ])
    await _install_enabled(api, files, "pack-c5-sub")
    dnd_rt = api._ruleset_registry.get(RT)

    # Build a real level-2 fighter on pure SRD, then advance on the installed runtime.
    pure = dnd_rt.load_bundle("en")
    from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
    engine0 = Dnd2024AdvancementEngine(pure)
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    card = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "夜刃测试者"})["ruleset_character"]
    while int(card["build"]["level"]) < 2:
        card = engine0.apply_next_level(card, {})

    preview = dnd_rt.preview_advancement(None, card, {})
    req = next(row for row in preview["requirements"] if row["id"] == "subclass_ref")
    values = [opt["value"] for opt in req["options"]]
    assert values == ["subclass:champion", "subclass:c5_nightblade"]
    assert dnd_rt.preview_advancement(None, card, {"subclass_ref": "subclass:c5_nightblade"})["ok"] is True

    advanced = dnd_rt.apply_advancement(None, card, {"subclass_ref": "subclass:c5_nightblade"})
    char_rules = advanced.get("ruleset_character", advanced)
    assert char_rules["features"]["subclass_ref"] == "subclass:c5_nightblade"
    assert any(
        row.get("choices", {}).get("subclass_ref") == "subclass:c5_nightblade"
        for row in char_rules["progression"]["history"]
    )

    cb = dnd_rt._content_bundle("en")
    resolver = Dnd2024ClassFeatureResolver(cb)
    assert resolver.has_feature(char_rules, "c5_night_strike", owner="subclass:c5_nightblade")
    assert not resolver.has_feature(char_rules, "improved_critical", owner="subclass:champion")

    # Repair path also accepts the new subclass for a card missing subclass_ref.
    five_card = deepcopy(card)
    engine_cb = Dnd2024AdvancementEngine(cb)
    while int(five_card["build"]["level"]) < 5:
        req_ids = {r["id"] for r in engine_cb.preview_next_level(five_card)["requirements"]}
        answers: dict[str, Any] = {}
        if "subclass_ref" in req_ids:
            answers["subclass_ref"] = "subclass:c5_nightblade"
        if "ability_score_increases" in req_ids:
            answers["ability_score_increases"] = {"str": 2}
        five_card = engine_cb.apply_next_level(five_card, answers)
    missing_sub = deepcopy(five_card)
    missing_sub["features"].pop("subclass_ref", None)
    missing_rows = engine_cb.missing_choices(missing_sub)
    sub_missing = next(r for r in missing_rows if r["id"] == "subclass_ref")
    assert [o["value"] for o in sub_missing["options"]] == ["subclass:champion", "subclass:c5_nightblade"]
    repaired = engine_cb.repair_choices(missing_sub, {"subclass_ref": "subclass:c5_nightblade"})
    assert repaired["features"]["subclass_ref"] == "subclass:c5_nightblade"


@pytest.mark.asyncio
async def test_two_packages_add_distinct_subclasses_without_mutual_patches(api_env) -> None:
    api, _host, _tmp = api_env
    p1 = _pack("pack-c5-alpha", [
        _subclass_record("c5_sub_alpha", {"3": ["c5_feat_alpha"]}, name="阿尔法流"),
        _feature_proto("c5_proto_alpha", "c5_feat_alpha", 3, "阿尔法击"),
    ])
    p2 = _pack("pack-c5-beta", [
        _subclass_record("c5_sub_beta", {"3": ["c5_feat_beta"]}, name="贝塔流"),
        _feature_proto("c5_proto_beta", "c5_feat_beta", 3, "贝塔击"),
    ])
    await _install_enabled(api, p1, "pack-c5-alpha")
    await _install_enabled(api, p2, "pack-c5-beta")

    dnd_rt = api._ruleset_registry.get(RT)
    cb = dnd_rt._content_bundle("en")
    catalog = Dnd2024ProgressionCatalog.from_bundle(cb)
    assert [r["id"] for r in catalog.subclasses_for_class("class:fighter")] == [
        "champion", "c5_sub_alpha", "c5_sub_beta",
    ]
    # Pure SRD remains untouched; lore class_ref on subclasses points to class:fighter.
    assert all(r["class_ref"] == "class:fighter" for r in catalog.subclasses_for_class("class:fighter"))


@pytest.mark.asyncio
async def test_l5b_patch_on_core_prototypes_and_whitelist_and_expected_enforced(api_env) -> None:
    api, _host, _tmp = api_env
    files = _pack("pack-c5-patch", [], patches=[{
        "patch_id": "feat_summary",
        "target_ref": {"source": "core:srd", "kind": "feat", "id": "alert"},
        "operations": [{"op": "set", "field": "summary", "value": "C5 patched alert summary"}],
        "expected": {"schema_version": 1},
    }])
    # Patch-only packages (empty ruleset_catalogs file) need a valid non-empty catalog or omit ruleset_catalogs.
    manifest = json.loads(files["plugin.json"])
    manifest.pop("ruleset_catalogs")
    files["plugin.json"] = json.dumps(manifest).encode("utf-8")
    del files["packs/dnd2024/growth.json"]

    await _install_enabled(api, files, "pack-c5-patch")
    dnd_rt = api._ruleset_registry.get(RT)
    cb = dnd_rt._content_bundle("en")
    assert cb.get("feat", "alert")["summary"] == "C5 patched alert summary"
    assert dnd_rt.load_bundle("en").get("feat", "alert")["summary"] != "C5 patched alert summary"

    # Non-whitelisted field Patch (subclass class_ref) is forbidden by KindContract policy.
    bad_field = _pack("pack-c5-patch-badfield", None, patches=[{
        "patch_id": "bad_field",
        "target_ref": {"source": "core:srd", "kind": "subclass", "id": "champion"},
        "operations": [{"op": "set", "field": "class_ref", "value": "class:rogue"}],
        "expected": {"schema_version": 1},
    }])
    bm = json.loads(bad_field["plugin.json"])
    bm.pop("ruleset_catalogs")
    bad_field["plugin.json"] = json.dumps(bm).encode("utf-8")
    bad_field.pop("packs/dnd2024/growth.json")
    pv_bad = api.preview_module_import(_zip_payload(bad_field, "pack-c5-patch-badfield"))
    assert any("definition_patch_field_forbidden" in b for b in pv_bad["blockers"])

    # Tampered expected schema_version is rejected by L5b optimistic expected check.
    bad_expected = _pack("pack-c5-patch-badexpected", None, patches=[{
        "patch_id": "bad_expected",
        "target_ref": {"source": "core:srd", "kind": "feat", "id": "alert"},
        "operations": [{"op": "set", "field": "summary", "value": "x"}],
        "expected": {"schema_version": 99},
    }])
    em = json.loads(bad_expected["plugin.json"])
    em.pop("ruleset_catalogs")
    bad_expected["plugin.json"] = json.dumps(em).encode("utf-8")
    bad_expected.pop("packs/dnd2024/growth.json")
    pv_exp = api.preview_module_import(_zip_payload(bad_expected, "pack-c5-patch-badexpected"))
    assert pv_exp["blockers"], pv_exp


@pytest.mark.asyncio
@pytest.mark.parametrize("tag, records", [
    ("str-ref", [
        _subclass_record("c5_bad_str", {"3": ["x1"]}, class_ref="class:fighter"),
        _feature_proto("c5_bad_str_p", "x1", 3, "X1"),
    ]),
    ("start-lvl", [
        _subclass_record("c5_early_sub", {"1": ["x2"]}, name="早授子职"),
        _feature_proto("c5_early_p", "x2", 1, "X2"),
    ]),
    ("sub-col", [
        _subclass_record("champion", {"3": ["x3"]}, name="撞名子职"),
        _feature_proto("c5_col_p", "x3", 3, "X3"),
    ]),
    ("lvl-mis", [
        _subclass_record("c5_lvl_sub", {"3": ["x4"]}),
        _feature_proto("c5_lvl_p", "x4", 5, "X4"),
    ]),
    ("ghost-f", [
        _subclass_record("c5_ghost_sub", {"3": ["c5_ghost_undeclared"]}),
    ]),
    ("feat-col", [
        {"kind": "feat", "id": "alert", "name": "假 Alert", "category": "origin"},
    ]),
])
async def test_invalid_growth_packages_fail_offline_preview_and_install(api_env, tag, records) -> None:
    api, host, _tmp = api_env
    pid = f"pack-c5-neg-{tag}"
    files = _pack(pid, records)
    await _assert_preview_and_install_reject(api, host, files, pid)


@pytest.mark.asyncio
async def test_patch_subclass_name_and_cross_package_post_validate_collision(api_env) -> None:
    api, _host, _tmp = api_env
    # Patch core subclass name (whitelisted) via L5b and observe derived labels.
    files = _pack("pack-c5-subname", [], patches=[{
        "patch_id": "sub_name",
        "target_ref": {"source": "core:srd", "kind": "subclass", "id": "champion"},
        "operations": [{"op": "set", "field": "name", "value": "Patched Champion Label"}],
        "expected": {"schema_version": 1},
    }])
    m = json.loads(files["plugin.json"])
    m.pop("ruleset_catalogs")
    files["plugin.json"] = json.dumps(m).encode("utf-8")
    files.pop("packs/dnd2024/growth.json")
    await _install_enabled(api, files, "pack-c5-subname")
    dnd_rt = api._ruleset_registry.get(RT)
    cb = dnd_rt._content_bundle("en")
    assert cb.get("subclass_catalog", "srd_subclasses")["labels"]["champion"] == "Patched Champion Label"
    # In zh-CN derived view the patched name still applies and untouched SRD labels stay localized.
    zh_base = dnd_rt.load_bundle("zh-CN")
    zh_cb = build_composed_dnd_bundle(zh_base, [], None)
    base_sc_labels = zh_base.get("subclass_catalog", "srd_subclasses")["labels"]
    zh_sc_labels = zh_cb.get("subclass_catalog", "srd_subclasses")["labels"]
    untouched_sid = next(sid for sid in base_sc_labels if sid != "champion")
    assert zh_sc_labels[untouched_sid] == base_sc_labels[untouched_sid]
    zh_cb_patch = dnd_rt._content_bundle("zh-CN")
    zh_patch_labels = zh_cb_patch.get("subclass_catalog", "srd_subclasses")["labels"]
    assert zh_patch_labels["champion"] == "Patched Champion Label"
    assert zh_patch_labels[untouched_sid] == base_sc_labels[untouched_sid]

    # Patching only description (not name) on another core subclass must keep its localized label.
    desc_files = _pack("pack-c5-subdesc", [], patches=[{
        "patch_id": "sub_desc",
        "target_ref": {"source": "core:srd", "kind": "subclass", "id": "college_of_lore"},
        "operations": [{"op": "set", "field": "description", "value": "Lore patch text"}],
        "expected": {"schema_version": 1},
    }])
    m_desc = json.loads(desc_files["plugin.json"])
    m_desc.pop("ruleset_catalogs")
    desc_files["plugin.json"] = json.dumps(m_desc).encode("utf-8")
    desc_files.pop("packs/dnd2024/growth.json")
    await _install_enabled(api, desc_files, "pack-c5-subdesc")
    zh_cb_desc = dnd_rt._content_bundle("zh-CN")
    assert zh_cb_desc.get("subclass_catalog", "srd_subclasses")["labels"]["college_of_lore"] == base_sc_labels["college_of_lore"]
    assert zh_cb_desc.get("subclass_catalog", "srd_subclasses")["summaries"]["college_of_lore"] == "Lore patch text"

    # Q1 collision on runtime subclass_id across two non-core sources fails validate_composed_catalog_records.
    rec_a = {k: v for k, v in _subclass_record("same_sub_key", {"3": ["f_a"]}).items() if k != "kind"}
    rec_b = {k: v for k, v in _subclass_record("same_sub_key", {"3": ["f_b"]}).items() if k != "kind"}
    f_a = {k: v for k, v in _feature_proto("pa", "f_a", 3, "FA").items() if k != "kind"}
    f_b = {k: v for k, v in _feature_proto("pb", "f_b", 3, "FB").items() if k != "kind"}
    grouped = {
        "module:pack-a": {"subclass": {"same_sub_key": rec_a}, "class_feature": {"pa": f_a}},
        "module:pack-b": {"subclass": {"same_sub_key": rec_b}, "class_feature": {"pb": f_b}},
    }
    with pytest.raises(CatalogLoadError, match="collision|growth projection"):
        validate_composed_catalog_records(grouped)


@pytest.mark.asyncio
async def test_base_sources_consistency_fallback_composition_and_old_save(api_env) -> None:
    api, _host, _tmp = api_env
    dnd_rt = api._ruleset_registry.get(RT)
    for provider in (
        core_catalog_sources(),
        core_l5b_base_sources(),
        dnd_rt.core_content_sources(),
    ):
        present_growth = {kind for src in provider if src.label == "core:srd" for (kind, _rid) in src.records}
        assert set(GROWTH_KINDS) <= present_growth, provider

    # run_local_validation_composition default fallback (runtime.core_content_sources) composes growth Patch cleanly.
    p = _pack("pack-c5-fallback", [], patches=[{
        "patch_id": "patch_feat",
        "target_ref": {"source": "core:srd", "kind": "feat", "id": "alert"},
        "operations": [{"op": "set", "field": "summary", "value": "fallback patch summary"}],
        "expected": {"schema_version": 1},
    }])
    m = json.loads(p["plugin.json"])
    m.pop("ruleset_catalogs")
    p["plugin.json"] = json.dumps(m).encode("utf-8")
    p.pop("packs/dnd2024/growth.json")
    tree = _write_tree(_tmp / "fallback_pack", p)
    blockers, summary = run_local_validation_composition(json.loads(p["plugin.json"]), tree)
    assert blockers == [], (blockers, summary)
    assert summary["ok"] is True

    # Old-save character (SRD champion) resolves identically on derived and pure bundles.
    legacy_card = {
        "ruleset_runtime": {"id": RT},
        "ruleset_character": {
            "build": {"level": 5, "class_levels": [{"class_ref": "class:fighter", "level": 5}]},
            "features": {"subclass_ref": "subclass:champion"},
        },
    }
    pure_resolver = Dnd2024ClassFeatureResolver(dnd_rt.load_bundle("en"))
    cb = dnd_rt._content_bundle("en")
    derived_resolver = Dnd2024ClassFeatureResolver(cb)
    expected_ids = {d.id for d in pure_resolver.features_for(legacy_card["ruleset_character"])}
    assert {d.id for d in derived_resolver.features_for(legacy_card["ruleset_character"])} == expected_ids
    assert "improved_critical" in expected_ids
