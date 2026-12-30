"""C4a: native `spell` KindContract, L5b composition gate, and lore-entry coexistence.

Native catalog `spell` records travel via module `ruleset_catalogs` (never the
custom-kind `content` declaration); lore-entry `spell`/`class` routing in
`refs.py` stays unchanged.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import pytest

from src.content_modules.composition import compose_definitions
from src.content_modules.composition_manifest import parse_composition_package
from src.content_modules.composition_types import (
    CompositionPackage, CompositionRequest, CompositionStrategy,
    DefinitionSource, RuntimeTargetMetadata, SourceRecord, parse_target_spec,
)
from src.content_modules.kind_contracts import kind_contract, registered_kind_contracts
from src.content_modules.refs import CONTENT_KIND_REGISTRY
from src.rulesets.dnd2024.content.catalog import (
    CatalogSource, load_catalog_dir,
)
from src.rulesets.dnd2024.content.contracts import (
    SPELL_RECORD_KEYS, SPELL_REQUIRED_KEYS, CatalogContractError,
    build_core_spell_records, validate_spell_record,
)
from src.webui.services.module_validation import ModulePackageError
from tests.test_module_install_hardening import _make_api, _zip_payload

RT = "core:dnd2024"
TARGET = {"scope": "ruleset", "runtime_id": RT, "minimum_runtime_version": 1}


def _third_party_spell(**overrides: Any) -> dict[str, Any]:
    base = build_core_spell_records()
    row = deepcopy(base["acid_splash"])
    row.pop("effect", None)
    row.pop("description", None)
    row.pop("material_text", None)
    row.update({
        "id": "ember_jet", "name": "Ember Jet", "level": 1,
        "class_refs": ["class:sorcerer", "class:wizard"],
        "source_ref": "module:pack-spells", "material_text": "A pinch of red ash",
    })
    row.update(overrides)
    return row


def _core_spell_base_sources(core: dict[str, dict[str, Any]]) -> tuple[DefinitionSource, ...]:
    return (DefinitionSource(
        label="core:srd", package_id="",
        records=tuple(
            SourceRecord(kind="spell", record_id=sid, value=rec, target=None, schema_version=1)
            for sid, rec in sorted(core.items())
        ),
        kind_owners={"spell": RT},
    ),)


def _patch_entry(patches: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "kind": "definition_patch", "contribution_id": "spell_tuning",
        "target": dict(TARGET), "patches": patches,
    }


def _patch_item(patch_id: str, spell_id: str, ops: list[dict[str, Any]], source_id: str = "srd") -> dict[str, Any]:
    return {
        "patch_id": patch_id,
        "target_ref": {
            "source_kind": "core" if source_id == "srd" else "module",
            "source_id": source_id, "kind": "spell", "id": spell_id,
        },
        "operations": ops, "expected": {"schema_version": 1},
    }


def _pack_files(
    pid: str, contributions: list[dict[str, Any]], spells: list[dict[str, Any]] | None = None,
) -> dict[str, bytes]:
    manifest: dict[str, Any] = {
        "schema_version": 1, "id": pid, "name": pid, "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog", "declared_contributions": contributions,
        "requires": {"rulesets": [{"id": RT, "minimum_version": 1}]},
    }
    files: dict[str, bytes] = {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
    }
    if spells is not None:
        manifest["ruleset_catalogs"] = ["packs/dnd2024"]
        files["plugin.json"] = json.dumps(manifest).encode("utf-8")
        files["packs/dnd2024/spells.json"] = json.dumps(
            [{"kind": "spell", **s} for s in spells], ensure_ascii=False,
        ).encode("utf-8")
    return files


def test_spell_kind_contract_shape_and_policy() -> None:
    c = kind_contract("spell", owner_runtime=RT)
    assert c.support_level == "supported" and c.record_id_field == "id"
    assert c.base_allowed is False and c.variant is None
    assert len(c.keys) == 17 and tuple(sorted(c.keys)) == c.keys
    assert {"material_text", "name", "description", "effect"} <= set(c.keys)
    assert set(c.required_keys) == set(SPELL_REQUIRED_KEYS) and len(c.required_keys) == 14
    assert {"ritual", "concentration", "name"} <= set(c.required_keys)
    assert not {"material_text", "description", "effect"} & set(c.required_keys)
    assert set(SPELL_RECORD_KEYS) == set(c.keys)
    assert c.composition is not None
    assert c.composition.patch_operations == ("set", "unset")
    assert c.composition.allow_tombstone is False
    assert "effect" in c.composition.patch_fields
    assert "id" not in c.composition.patch_fields and "source_ref" not in c.composition.patch_fields


def test_all_339_srd_rows_and_material_text_pass_native_validation() -> None:
    core = build_core_spell_records()
    assert len(core) == 339
    assert sum(1 for r in core.values() if "material_text" in r) == 188
    for rec in core.values():
        validated = validate_spell_record(rec, owner_source="core:srd")
        assert validated["id"] == rec["id"]


def test_spell_record_validator_rejects_bad_shapes_and_provenance_spoof() -> None:
    ok = validate_spell_record(_third_party_spell(), owner_source="module:pack-spells")
    assert ok["material_text"] == "A pinch of red ash"
    filled = _third_party_spell()
    filled.pop("source_ref")
    assert validate_spell_record(filled, owner_source="module:pack-spells")["source_ref"] == "module:pack-spells"

    bad_cases = [
        _third_party_spell(ritual="yes"),
        _third_party_spell(name=""),
        _third_party_spell(class_refs=["wizard"]),
        _third_party_spell(class_refs=["class:"]),
        _third_party_spell(level=True),
        _third_party_spell(level=10),
        _third_party_spell(school="not_a_school"),
        _third_party_spell(extra_key=1),
        _third_party_spell(source_ref="srd-5.2.1:p107:spoof"),
        _third_party_spell(material_text=123),
    ]
    for bad in bad_cases:
        with pytest.raises(CatalogContractError):
            validate_spell_record(bad, owner_source="module:pack-spells")
    missing_rit = _third_party_spell()
    missing_rit.pop("ritual")
    with pytest.raises(CatalogContractError):
        validate_spell_record(missing_rit, owner_source="module:pack-spells")
    # Fields without a separate value-type check in _validate_spell_fields must still
    # be enforced by SPELL_REQUIRED_KEYS (describe-schema required parity).
    for required_key in SPELL_REQUIRED_KEYS:
        incomplete = _third_party_spell()
        incomplete.pop(required_key, None)
        # source_ref is auto-filled from owner_source when omitted.
        owner = "" if required_key == "source_ref" else "module:pack-spells"
        with pytest.raises(CatalogContractError):
            validate_spell_record(incomplete, owner_source=owner)
    with pytest.raises(CatalogContractError):
        validate_spell_record(_third_party_spell(source_ref="srd-5.2.1:nope"), owner_source="core:srd")


def test_spell_effect_validated_at_install_with_core_tables_and_cross_checks() -> None:
    good_eff = deepcopy(build_core_spell_records()["fireball"]["effect"])
    assert validate_spell_record(_third_party_spell(effect=good_eff), owner_source="module:pack-spells")["effect"] == good_eff

    bad_mode = {**good_eff, "mode": "nonexistent_mode"}
    bad_shape = deepcopy(good_eff)
    bad_shape["healing"] = "2d8"  # area mode does not accept healing key
    bad_cond = {**good_eff, "condition": "totally_fake_cond_xyz", "condition_duration": "1 minute"}
    for bad_effect in (bad_mode, bad_shape, bad_cond):
        with pytest.raises(CatalogContractError):
            validate_spell_record(_third_party_spell(effect=bad_effect), owner_source="module:pack-spells")


def test_l5b_composition_patches_srd_spell_effect_set_unset_and_required_guard() -> None:
    core = build_core_spell_records()
    base_sources = _core_spell_base_sources(core)
    base_fireball_effect = core["fireball"]["effect"]
    new_effect = deepcopy(base_fireball_effect)
    new_effect["range"] = 200

    def run(ops: list[dict[str, Any]]):
        spec_patches = parse_composition_package(
            {"id": "pack-a", "plugin_type": "content-pack",
             "requires": {"rulesets": [{"id": RT, "minimum_version": 1}]},
             "declared_contributions": [
                 _patch_entry([_patch_item("p1", "fireball", ops)]),
             ]}, allow_extensions=True,
        )
        assert spec_patches.blockers == (), spec_patches.blockers
        pkg = CompositionPackage(
            package_id="pack-a", package_version="1.0.0", package_digest="sha256:" + "0" * 64,
            patches=spec_patches.patches,
            requires_rulesets=({"id": RT, "minimum_version": 1},),
        )
        return compose_definitions(CompositionRequest(
            target=parse_target_spec(TARGET),
            runtime=RuntimeTargetMetadata(RT, 1, {}),
            base_sources=base_sources, packages=(pkg,),
            base_kind_contracts=registered_kind_contracts(owner_runtime=RT),
            strategy=CompositionStrategy(require_expected=True),
        ))

    res_set = run([{"op": "set", "field": "effect", "value": new_effect}])
    assert res_set.ok, res_set.blockers
    core_src = next(s for s in res_set.resolved_sources if s.label == "core:srd")
    fb = next(r.value for r in core_src.records if r.kind == "spell" and r.record_id == "fireball")
    assert fb["effect"]["range"] == 200 and fb["effect"] != base_fireball_effect

    res_unset = run([{"op": "unset", "field": "effect"}])
    assert res_unset.ok, res_unset.blockers
    core_src2 = next(s for s in res_unset.resolved_sources if s.label == "core:srd")
    fb2 = next(r.value for r in core_src2.records if r.kind == "spell" and r.record_id == "fireball")
    assert "effect" not in fb2

    res_req = run([{"op": "unset", "field": "level"}])
    assert not res_req.ok and any("definition_patch_unset_required" in b for b in res_req.blockers)

    res_bad_eff = run([{"op": "set", "field": "effect", "value": {"mode": "nonexistent_mode"}}])
    assert not res_bad_eff.ok

    # Custom-kind `content` declaration cannot claim native `spell`.
    check = parse_composition_package({
        "id": "pack-a", "plugin_type": "content-pack",
        "declared_contributions": [{
            "kind": "content", "contribution_id": "spell_c", "content_kind": "spell",
            "record_id_field": "id", "keys": ["id"], "required_keys": ["id"],
            "directory": "data/spells",
        }],
    }, allow_extensions=True)
    assert check.blockers and check.blockers[0].startswith("content_kind_")


@pytest.mark.asyncio
async def test_ruleset_catalogs_spell_and_patch_pass_webapi_install_gate(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        new_spell = _third_party_spell(source_ref="module:pack-spells")
        new_effect = deepcopy(build_core_spell_records()["fireball"]["effect"])
        new_effect["range"] = 220
        patch = _patch_entry([_patch_item("tune_fb", "fireball", [{"op": "set", "field": "effect", "value": new_effect}])])
        files = _pack_files("pack-spells", [patch], spells=[new_spell])
        pv = api.preview_module_import(_zip_payload(files, "pack-spells"))
        assert pv["blockers"] == [], pv["blockers"]
        assert pv["definition_composition"]["ok"] is True
        res = await api.import_module(_zip_payload(files, "pack-spells"))
        assert res.get("ok", True) is not False, res
        en = await api.update_plugin_config("pack-spells", {"enabled": True})
        assert en.get("ok") is True, en

        loaded = load_catalog_dir(
            Path(host.plugins["pack-spells"].directory) / "packs/dnd2024",
            source_label="module:pack-spells",
        )
        assert ("spell", "ember_jet") in loaded.records
        assert loaded.records[("spell", "ember_jet")]["material_text"] == "A pinch of red ash"

        # Negative parity: Patch setting an invalid spell effect is rejected identically in preview and install.
        bad_patch = _patch_entry([_patch_item(
            "bad_eff", "fireball",
            [{"op": "set", "field": "effect", "value": {"mode": "not_a_mode"}}],
        )])
        bad_files = _pack_files("pack-spells-bad", [bad_patch], spells=[])
        pv_bad = api.preview_module_import(_zip_payload(bad_files, "pack-spells-bad"))
        assert pv_bad["blockers"], pv_bad
        with pytest.raises(ModulePackageError) as exc_info:
            await api.import_module(_zip_payload(bad_files, "pack-spells-bad"))
        assert tuple(pv_bad["blockers"]) == exc_info.value.blockers
        assert "pack-spells-bad" not in host.plugins
    finally:
        store.close()


def test_lore_entry_routing_untouched_and_growth_kinds_ruleset_scoped() -> None:
    for kind in ("spell", "class"):
        spec = CONTENT_KIND_REGISTRY.spec(kind)
        assert (spec.authority, spec.portable_schema, spec.import_target, spec.runtime_projection) == (
            "content_package", "lore-entry", "lorebook_entry", "lorebook",
        )
    for kind in ("subclass", "class_feature", "feat", "species", "background"):
        spec = CONTENT_KIND_REGISTRY.spec(kind)
        assert spec.authority == "ruleset" and spec.import_target == "catalog"
    assert kind_contract("class", owner_runtime=RT).support_level == "supported"
