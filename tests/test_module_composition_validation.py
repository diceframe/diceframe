"""L5b2-A: content-pack-only composition declarations and install hard gate.

Core-owned under tests/ownership.toml (no direct src.rulesets.dnd2024 imports).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.plugin_host.contributions import CONTRIBUTION_TYPES, validate_manifest_contributions
from src.rulesets.builtin import build_default_ruleset_registry
from src.webui.services.module_composition import ModuleCompositionContext, build_composition_provider
from src.webui.services.module_validation import (
    ModuleValidationDependencies,
    validate_module_install,
)
from tests.test_module_install_hardening import _make_api, _zip_payload

RULESET_REQ = {"rulesets": [{"id": "core:dnd2024", "minimum_version": 1}]}
PATCH_TARGET = {"scope": "ruleset", "runtime_id": "core:dnd2024", "minimum_runtime_version": 1}


def _relic_entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "kind": "content", "contribution_id": "relic_decl", "content_kind": "relic_seed",
        "record_id_field": "relic_id", "keys": ["relic_id", "name", "tier", "tags"],
        "required_keys": ["relic_id", "tier"],
        "composition": {"patch_fields": ["tier", "tags"], "patch_operations": ["set", "append_unique"]},
        "directory": "data/relics",
    }
    entry.update(overrides)
    return entry


def _patch_entry(patches: list[dict[str, Any]], *, contribution_id: str = "patch_c") -> dict[str, Any]:
    return {
        "kind": "definition_patch", "contribution_id": contribution_id,
        "target": dict(PATCH_TARGET), "patches": patches,
    }


def _patch_item(
    patch_id: str, rec_id: str, ops: list[dict[str, Any]], *,
    source_id: str = "pack-alpha", priority: int = 0, optional: bool = False,
    with_expected: bool = True,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "patch_id": patch_id,
        "target_ref": {"source_kind": "module", "source_id": source_id, "kind": "relic_seed", "id": rec_id},
        "suggested_priority": priority, "optional": optional, "operations": ops,
    }
    if with_expected:
        item["expected"] = {"schema_version": 1}
    return item


def _pack_files(
    package_id: str, contributions: list[dict[str, Any]],
    records: dict[str, dict[str, Any]] | None = None, *,
    version: str = "1.0.0", plugin_type: str = "content-pack",
    requires: dict[str, Any] | None = None,
) -> dict[str, bytes]:
    manifest: dict[str, Any] = {
        "schema_version": 1, "id": package_id, "name": package_id, "version": version,
        "plugin_type": plugin_type, "declared_contributions": contributions,
        "config_schema": "config.schema.json",
    }
    if plugin_type == "content-pack":
        manifest["content_profile"] = "content-pack"
        manifest["content_delivery_mode"] = "catalog"
    if requires is not None:
        manifest["requires"] = requires
    files: dict[str, bytes] = {
        "plugin.json": json.dumps(manifest, ensure_ascii=False).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
    }
    for rel, payload in (records or {}).items():
        files[f"data/relics/{rel}.json"] = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return files


async def _install_enabled(api: Any, files: dict[str, bytes], package_id: str, *, overwrite: bool = False) -> None:
    await api.import_module(_zip_payload(files, package_id), overwrite=overwrite)
    enabled = await api.update_plugin_config(package_id, {"enabled": True})
    assert enabled.get("ok") is True, enabled


def test_patch_descriptor_static_no_permissions_and_non_content_pack_rejected(tmp_path: Path) -> None:
    desc = CONTRIBUTION_TYPES["definition_patch"]
    assert desc.trust_tier == "static" and desc.owner == "content_module" and desc.inferred_permissions == ()
    for plugin_type in ("tool", "ruleset-runtime"):
        manifest = _pack_files("pack-x", [_patch_entry([_patch_item("p", "e", [{"op": "set", "field": "tier", "value": 2}])])], plugin_type=plugin_type)
        manifest = json.loads(manifest["plugin.json"].decode("utf-8"))
        check = validate_manifest_contributions(manifest, directory=tmp_path)
        assert f"contributions_plugin_type_unsupported:{plugin_type}" in check.blockers


def test_pure_l2_preview_keeps_legacy_fields_and_empty_composition() -> None:
    from src.webui.services.module_validation import validate_module_package

    files = _pack_files("pack-l2", [], {"ember": {"relic_id": "ember", "tier": 1}})
    # Use pure legacy L2 contribution (no composition key).
    manifest = json.loads(files["plugin.json"].decode("utf-8"))
    manifest.pop("declared_contributions")
    manifest["declared_contributions"] = [{k: v for k, v in _relic_entry().items() if k != "composition"}]
    manifest["contributes"] = {"relics": ["data/relics/*.json"]}
    res = validate_module_package(manifest, directory=None)
    assert res.blockers == (), res.blockers
    pv = res.preview()
    assert pv["definition_composition"] == {}
    expected_legacy_keys = {
        "ok", "plugin_id", "content_profile", "content_delivery_mode", "requires",
        "effective_runtime_id", "blockers", "warnings", "blockers_count", "adventures",
        "catalogs", "diagnostics", "contributions", "trust_tier", "content_kinds",
    }
    assert expected_legacy_keys <= set(pv)


def _write_pack(root: Path, files: dict[str, bytes]) -> Path:
    for rel, payload in files.items():
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
    return root


def test_valid_variant_and_patch_packages_pass_preview_install_and_transaction(tmp_path: Path) -> None:
    entry = _relic_entry(
        keys=["relic_id", "name", "tier", "base", "overrides"],
        variant={"allowed_keys": ["relic_id", "name", "tier", "base", "overrides"], "override_keys": ["tier"]},
        composition={"patch_fields": ["tier"], "patch_operations": ["set", "append_unique"]},
    )
    alpha_files = _pack_files(
        "pack-alpha", [entry],
        {"base": {"relic_id": "base_trait", "tier": 1},
         "derived": {"relic_id": "derived_trait", "tier": 1, "base": "relic_seed:base_trait", "overrides": {"tier": 4}}},
        requires=RULESET_REQ,
    )
    alpha_manifest = json.loads(alpha_files["plugin.json"].decode("utf-8"))
    alpha_dir = _write_pack(tmp_path / "alpha", alpha_files)
    deps = ModuleValidationDependencies(
        ruleset_registry=build_default_ruleset_registry(),
        composition_provider=build_composition_provider(ModuleCompositionContext(
            installed_plugins=(), ruleset_registry=build_default_ruleset_registry(),
        )),
    )
    validation = validate_module_install(alpha_dir, alpha_manifest, deps=deps, require_content_pack=True)
    assert validation.trust_tier == "static", validation.blockers
    assert validation.definition_composition["snapshot_digest"].startswith("sha256:")

    # Patch pack patching a record in the candidate same-name replacement passes too.
    beta_files = _pack_files(
        "pack-alpha",
        [_patch_entry([_patch_item("t", "base_trait", [{"op": "set", "field": "tier", "value": 5}])])],
        {}, requires=RULESET_REQ,
    )
    beta_manifest = json.loads(beta_files["plugin.json"].decode("utf-8"))
    beta_dir = _write_pack(tmp_path / "beta", beta_files)
    # Candidate without pack-alpha records misses the target -> preview blocker and install raise.
    from src.webui.services.module_validation import ModulePackageError, validate_module_package
    miss_validation = validate_module_package(beta_manifest, directory=beta_dir, deps=deps, require_content_pack=True)
    assert "definition_patch_target_missing" in str(miss_validation.blockers)
    with pytest.raises(ModulePackageError, match="definition_patch_target_missing"):
        validate_module_install(beta_dir, beta_manifest, deps=deps, require_content_pack=True)


@pytest.mark.asyncio
async def test_variant_patch_end_to_end_install_and_hard_gate_consistency(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    api, host, store = _make_api(data_dir)
    try:
        entry = _relic_entry(
            keys=["relic_id", "name", "tier", "base", "overrides"],
            variant={"allowed_keys": ["relic_id", "name", "tier", "base", "overrides"], "override_keys": ["tier"]},
            composition={"patch_fields": ["tier"], "patch_operations": ["set", "append_unique"]},
        )
        alpha = _pack_files(
            "pack-alpha", [entry],
            {"base": {"relic_id": "base_trait", "tier": 1},
             "derived": {"relic_id": "derived_trait", "tier": 1, "base": "relic_seed:base_trait", "overrides": {"tier": 4}}},
            requires=RULESET_REQ,
        )
        pv_a = api.preview_module_import(_zip_payload(alpha, "pack-alpha"))
        assert pv_a["blockers"] == [], pv_a["blockers"]
        assert pv_a["trust_tier"] == "static"
        assert pv_a["definition_composition"]["snapshot_digest"].startswith("sha256:")
        await _install_enabled(api, alpha, "pack-alpha")

        # Negative gate matrix: preview blockers and install rejection must match exactly.
        from src.webui.services.module_validation import ModulePackageError

        dep_a = [{"id": "pack-alpha", "minimum_version": "1.0"}]
        cases = [
            ("noexp", [_patch_item("noexp", "derived_trait", [{"op": "set", "field": "tier", "value": 2}], with_expected=False)], dep_a, "definition_patch_expected_missing"),
            ("miss", [_patch_item("miss", "ghost_rec", [{"op": "set", "field": "tier", "value": 2}])], dep_a, "definition_patch_target_missing"),
            ("badf", [_patch_item("badf", "derived_trait", [{"op": "set", "field": "relic_id", "value": "x"}])], dep_a, "definition_patch"),
            ("nodep", [_patch_item("nodep", "derived_trait", [{"op": "set", "field": "tier", "value": 2}])], None, "definition_source_not_declared"),
        ]
        for idx, (tag, items, plugins_req, needle) in enumerate(cases):
            pid = f"pack-neg-{idx}"
            neg_req: dict[str, Any] = {"rulesets": RULESET_REQ["rulesets"]}
            if plugins_req is not None:
                neg_req["plugins"] = plugins_req
            files = _pack_files(pid, [_patch_entry(items, contribution_id="pc")], {}, requires=neg_req)
            pv = api.preview_module_import(_zip_payload(files, pid))
            assert pv["blockers"] and any(needle in b for b in pv["blockers"]), (tag, pv["blockers"])
            with pytest.raises(ModulePackageError) as exc_info:
                await api.import_module(_zip_payload(files, pid))
            assert tuple(pv["blockers"]) == exc_info.value.blockers, (tag, pv["blockers"], exc_info.value.blockers)
            assert pid not in host.plugins

        # requires.plugins version mismatch and disabled target package.
        version_bad = _pack_files(
            "pack-ver-bad",
            [_patch_entry([_patch_item("v", "derived_trait", [{"op": "set", "field": "tier", "value": 2}])])],
            {}, requires={"plugins": [{"id": "pack-alpha", "minimum_version": "9.0"}], "rulesets": RULESET_REQ["rulesets"]},
        )
        pv_v = api.preview_module_import(_zip_payload(version_bad, "pack-ver-bad"))
        assert pv_v["blockers"] and "definition_package_dependency_version" in str(pv_v["blockers"])
        with pytest.raises(ModulePackageError) as exc_v:
            await api.import_module(_zip_payload(version_bad, "pack-ver-bad"))
        assert tuple(pv_v["blockers"]) == exc_v.value.blockers

        await api.update_plugin_config("pack-alpha", {"enabled": False})
        dep_on_a = _pack_files(
            "pack-needs-a",
            [_patch_entry([_patch_item("p", "derived_trait", [{"op": "set", "field": "tier", "value": 2}])])],
            {}, requires={"plugins": [{"id": "pack-alpha", "minimum_version": "1.0"}], "rulesets": RULESET_REQ["rulesets"]},
        )
        pv_dis = api.preview_module_import(_zip_payload(dep_on_a, "pack-needs-a"))
        assert any("definition_target_package_disabled" in b for b in pv_dis["blockers"]), pv_dis["blockers"]
        with pytest.raises(ModulePackageError) as exc_dis:
            await api.import_module(_zip_payload(dep_on_a, "pack-needs-a"))
        assert tuple(pv_dis["blockers"]) == exc_dis.value.blockers
        await api.update_plugin_config("pack-alpha", {"enabled": True})
    finally:
        store.close()


@pytest.mark.asyncio
async def test_candidate_replacement_blocks_deletion_relied_on_by_patch(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    api, host, store = _make_api(data_dir)
    try:
        alpha_v1 = _pack_files("pack-alpha", [_relic_entry()], {"ember": {"relic_id": "ember", "tier": 1}}, requires=RULESET_REQ)
        await _install_enabled(api, alpha_v1, "pack-alpha")
        consumer = _pack_files(
            "pack-consumer",
            [_patch_entry([_patch_item("keep_ember", "ember", [{"op": "set", "field": "tier", "value": 5}])])],
            {}, requires={"plugins": [{"id": "pack-alpha", "minimum_version": "1.0"}], **RULESET_REQ},
        )
        await _install_enabled(api, consumer, "pack-consumer")

        # New pack-alpha deletes ember relied on by installed pack-consumer.
        alpha_v2 = _pack_files(
            "pack-alpha", [_relic_entry()], {"other": {"relic_id": "other_rec", "tier": 2}},
            version="2.0.0", requires=RULESET_REQ,
        )
        pv = api.preview_module_import(_zip_payload(alpha_v2, "pack-alpha"))
        assert any("definition_patch_target_missing" in b for b in pv["blockers"]), pv["blockers"]
        with pytest.raises(ValueError, match="definition_patch_target_missing"):
            await api.import_module(_zip_payload(alpha_v2, "pack-alpha"), overwrite=True)
        manifest_on_disk = json.loads((data_dir / "plugin-packages" / "pack-alpha" / "plugin.json").read_text(encoding="utf-8"))
        assert manifest_on_disk["version"] == "1.0.0"
        assert (data_dir / "plugin-packages" / "pack-alpha" / "data/relics/ember.json").is_file()
    finally:
        store.close()


@pytest.mark.asyncio
async def test_optional_cross_package_patch_missing_target_and_local_fail_closed(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        opt_files = _pack_files(
            "pack-opt",
            [_patch_entry([_patch_item("opt1", "ember", [{"op": "set", "field": "tier", "value": 3}], optional=True)])],
            {}, requires=RULESET_REQ,
        )
        pv = api.preview_module_import(_zip_payload(opt_files, "pack-opt"))
        assert pv["blockers"] == [], pv["blockers"]
        skipped = pv["definition_composition"]["excluded_optional_patches"]
        assert any(row["patch_ref"] == "pack-opt:patch_c:opt1" for row in skipped), skipped

        # Without an injected provider, cross-package local-only validation fails closed.
        local_deps = ModuleValidationDependencies(ruleset_registry=build_default_ruleset_registry())
        from src.webui.services.module_validation import validate_module_package
        cross_m = json.loads(opt_files["plugin.json"].decode("utf-8"))
        cross_m["declared_contributions"][0]["patches"][0]["optional"] = False
        res = validate_module_package(cross_m, deps=local_deps, directory=None)
        assert "definition_context_unavailable" in res.blockers
    finally:
        store.close()


def test_module_composition_within_card_line_budget() -> None:
    lines = Path("src/webui/services/module_composition.py").read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 350, len(lines)
