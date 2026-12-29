"""L5b manifest/target/policy/patch parsing and L5b1 host isolation tests."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.content_modules.composition_diagnostics import (
    DEFINITION_DIAGNOSTICS,
    DEFINITION_DIAGNOSTIC_CODES,
)
from src.content_modules.composition_manifest import (
    parse_composition_package,
    parse_custom_content_spec,
    parse_definition_patch_contribution,
)
from src.content_modules.composition_types import (
    CompositionTarget,
    SpecError,
    parse_definition_ref,
    parse_patch_ref,
    parse_target_spec,
)
from src.plugin_host.contributions import CONTRIBUTION_TYPES, validate_manifest_contributions
from src.webui.services.module_validation import validate_module_package

RULESET_TARGET = {
    "scope": "ruleset", "runtime_id": "core:dnd2024", "minimum_runtime_version": 1,
}
PATCH_TARGET_REF = {
    "source_kind": "module", "source_id": "pack-alpha", "kind": "relic_seed", "id": "ember",
}


def _manifest(
    contributions: list[dict[str, Any]],
    *,
    plugin_type: str = "content-pack",
    requires: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "pack-alpha",
        "name": "Alpha Pack",
        "version": "1.0.0",
        "plugin_type": plugin_type,
        "declared_contributions": contributions,
    }
    if requires is not None:
        data["requires"] = requires
    if extra:
        data.update(extra)
    return data


def _content_entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "kind": "content",
        "contribution_id": "relic_decl",
        "content_kind": "relic_seed",
        "record_id_field": "relic_id",
        "keys": ["relic_id", "name", "tier", "tags"],
        "required_keys": ["relic_id", "tier"],
        "directory": "content/relics",
    }
    entry.update(overrides)
    return entry


def _patch_contribution(**patch_overrides: Any) -> dict[str, Any]:
    patch: dict[str, Any] = {
        "patch_id": "tune_ember",
        "target_ref": dict(PATCH_TARGET_REF),
        "operations": [{"op": "set", "field": "tier", "value": 3}],
    }
    patch.update(patch_overrides)
    return {
        "kind": "definition_patch",
        "contribution_id": "balance_patch",
        "target": dict(RULESET_TARGET),
        "patches": [patch],
    }


def _write_record(directory: Path, relative: str, payload: Any) -> Path:
    path = directory / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _parse(manifest: dict[str, Any], directory: Path | None = None):
    return parse_composition_package(manifest, directory=directory, allow_extensions=True)


# ---- target shape and defaults --------------------------------------------


def test_target_closed_shape_and_normalization() -> None:
    target = parse_target_spec({
        "scope": "ruleset", "runtime_id": "core:dnd2024",
        "required_capabilities": ["deterministic_combat"],
    })
    assert target.required_capabilities == ("deterministic_combat",)
    assert target.to_dict() == {
        "scope": "ruleset", "runtime_id": "core:dnd2024", "minimum_runtime_version": 1,
        "required_capabilities": ["deterministic_combat"], "incompatible_capabilities": [],
    }
    assert parse_target_spec({"scope": "host", "minimum_runtime_version": 1}).to_dict() == {"scope": "host"}


@pytest.mark.parametrize("raw, detail", [
    ("ruleset", "object_required"),
    ({"scope": "adventure"}, "scope"),
    ({"scope": "ruleset", "runtime_id": ""}, None),
    ({"scope": "ruleset", "runtime_id": "core:dnd2024", "unknown": 1}, "unknown"),
    ({"scope": "host", "runtime_id": "core:dnd2024"}, "host_fields"),
    ({"scope": "host", "minimum_runtime_version": 2}, None),
    ({"scope": "ruleset", "runtime_id": "core:dnd2024", "minimum_runtime_version": True}, None),
    ({"scope": "ruleset", "runtime_id": "core:dnd2024", "minimum_runtime_version": 0}, None),
    ({"scope": "ruleset", "runtime_id": "core:dnd2024", "required_capabilities": ["Bad-Name"]}, None),
    ({"scope": "ruleset", "runtime_id": "core:dnd2024", "required_capabilities": ["combat", "combat"]}, None),
    ({"scope": "ruleset", "runtime_id": "core:dnd2024", "required_capabilities": ["combat"], "incompatible_capabilities": ["combat"]}, None),
    ({"scope": "ruleset", "runtime_id": "core:dnd2024", "required_capabilities": "deterministic_combat"}, None),
])
def test_target_invalid_inputs(raw: Any, detail: str | None) -> None:
    with pytest.raises(SpecError) as exc:
        parse_target_spec(raw)
    assert exc.value.code == "definition_target_invalid"
    if detail:
        assert exc.value.detail == detail


def test_default_target_derivation_and_ambiguity() -> None:
    none_req = _parse(_manifest([_content_entry()]))
    assert none_req.blockers == ()
    assert none_req.declarations[0].target == CompositionTarget("host")

    one_req = _parse(_manifest(
        [_content_entry()],
        requires={"rulesets": [{"id": "core:dnd2024", "minimum_version": 2}]},
    ))
    assert one_req.blockers == ()
    assert one_req.declarations[0].target.minimum_runtime_version == 2

    ambiguous = _parse(_manifest([_content_entry()], requires={
        "rulesets": [{"id": "core:dnd2024"}, {"id": "other:rules", "minimum_version": 1}],
    }))
    assert any(item.startswith("definition_target_ambiguous") for item in ambiguous.blockers)


@pytest.mark.parametrize("entry,requires,code", [
    (_content_entry(target=RULESET_TARGET), None, "definition_target_not_required"),
    (
        _content_entry(target={"scope": "ruleset", "runtime_id": "core:dnd2024", "minimum_runtime_version": 1}),
        {"rulesets": [{"id": "core:dnd2024", "minimum_version": 2}]},
        "definition_target_not_required",
    ),
])
def test_explicit_target_requires_hard_requirement(entry: dict, requires: Any, code: str) -> None:
    result = _parse(_manifest([entry], requires=requires))
    assert any(item.startswith(code) for item in result.blockers)


def test_self_runtime_target_declaration_allowed_without_requires() -> None:
    result = _parse(_manifest(
        [_patch_contribution()],
        plugin_type="ruleset-runtime",
        extra={"ruleset_runtime": {"runtime_id": "core:dnd2024", "runtime_version": 3}},
    ))
    assert result.blockers == ()
    assert len(result.patches) == 1


# ---- variant and composition wire policy -----------------------------------


def test_variant_declaration_builds_schema_and_keys() -> None:
    entry = _content_entry(
        keys=["relic_id", "name", "tier", "tags", "base", "overrides"],
        variant={"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["tier"]},
        composition={"patch_fields": ["tier", "tags"], "patch_operations": ["set", "append_unique"]},
    )
    result = _parse(_manifest([entry], requires={"rulesets": [{"id": "core:dnd2024"}]}))
    assert result.blockers == ()
    spec = result.declarations[0]
    assert spec.variant is not None
    assert spec.variant.required_keys == ("relic_id", "base")
    assert spec.composition is not None
    assert "tier" in spec.composition.patch_fields


@pytest.mark.parametrize("variant", [
    {"allowed_keys": ["relic_id", "tier", "base"], "override_keys": ["tier"]},  # missing overrides in allowed
    {"allowed_keys": ["name", "tier", "base", "overrides"], "override_keys": ["tier"]},  # missing record id
    {"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": []},
    {"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["tier", "tier"]},
    {"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["relic_id"]},
    {"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["unknown_field"]},
    {"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["tier"], "base_key": "extends"},
    {"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["tier"], "required_keys": ["base"]},
    {"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["tier"], "extra": True},
])
def test_variant_wire_rejections(variant: dict[str, Any]) -> None:
    keys = ["relic_id", "name", "tier", "tags", "base", "overrides"]
    result = _parse(_manifest([_content_entry(keys=keys, variant=variant)]))
    assert result.blockers
    assert all(item.startswith("definition_variant_invalid") for item in result.blockers)


def test_reserved_base_keys_without_variant_still_rejected() -> None:
    result = _parse(_manifest([_content_entry(keys=["relic_id", "tier", "base"])]))
    assert any(item.startswith("content_kind_schema_invalid") for item in result.blockers)


@pytest.mark.parametrize("policy", [
    {"patch_fields": ["relic_id"], "patch_operations": ["set"]},
    {"patch_fields": ["base"], "patch_operations": ["set"]},
    {"patch_fields": ["unknown"], "patch_operations": ["set"]},
    {"patch_fields": ["tier"], "patch_operations": ["tombstone"]},
    {"patch_fields": ["tier"], "patch_operations": ["merge"]},
    {"patch_fields": [], "patch_operations": ["set"]},
    {"patch_fields": ["tier"], "patch_operations": ["set", "set"]},
    {"patch_fields": ["tier"], "allow_tombstone": "yes"},
])
def test_composition_policy_rejections(policy: dict[str, Any]) -> None:
    result = _parse(_manifest([_content_entry(composition=policy)]))
    assert result.blockers


def test_composition_replace_whole_without_patch_fields_allowed() -> None:
    result = _parse(_manifest([_content_entry(
        composition={"patch_fields": [], "patch_operations": ["replace_whole"], "allow_tombstone": True},
    )]))
    assert result.blockers == ()
    assert result.declarations[0].composition is not None
    assert result.declarations[0].composition.patch_operations == ("replace_whole",)


# ---- definition_patch contribution wire ------------------------------------


@pytest.mark.parametrize("mutation, code", [
    ({"patch_id": "Bad-Patch"}, "definition_patch_id_invalid"),
    ({"patch_id": "1start"}, "definition_patch_id_invalid"),
    ({"target_ref": "relic_seed:ember"}, "definition_patch_target_invalid"),
    ({"target_ref": {"kind": "relic_seed", "id": "ember"}}, "definition_patch_target_invalid"),
    ({"target_ref": {**PATCH_TARGET_REF, "digest": "sha256:" + "0" * 64}}, "definition_patch_target_invalid"),
    ({"target_ref": {**PATCH_TARGET_REF, "source_kind": "adventure", "source_id": "a"}}, "definition_patch_target_invalid"),
    ({"target_ref": {**PATCH_TARGET_REF, "source_kind": "world", "source_id": "w"}}, "definition_patch_target_invalid"),
    ({"expected": {"digest": "bad"}}, "definition_patch_entry_invalid"),
    ({"expected": {"schema_version": 0}}, "definition_patch_entry_invalid"),
    ({"expected": {"other": 1}}, "definition_patch_entry_invalid"),
    ({"suggested_priority": 10001}, "definition_patch_priority_invalid"),
    ({"suggested_priority": -10001}, "definition_patch_priority_invalid"),
    ({"suggested_priority": True}, "definition_patch_priority_invalid"),
    ({"after": ["bad-ref"]}, "definition_patch_after_invalid"),
    ({"after": ["pack-alpha:balance_patch:tune_ember"]}, "definition_patch_after_self"),
    ({"after": ["pack-a:c:p"] * 2}, "definition_patch_after_invalid"),
    ({"after": ["pack-a:c:p"] * 65}, "definition_patch_after_invalid"),
    ({"optional": "yes"}, "definition_patch_entry_invalid"),
    ({"operations": []}, "definition_patch_operations_invalid"),
    ({"operations": [{"op": "set", "field": "tier", "value": 1}] * 33}, "definition_patch_operations_invalid"),
    ({"operations": [{"op": "inc", "field": "tier"}]}, "definition_patch_operation_unknown"),
    ({"operations": [{"op": "set", "field": "tier"}]}, "definition_patch_operation_invalid"),
    ({"operations": [{"op": "set", "field": "tier", "value": 1, "extra": 2}]}, "definition_patch_operation_invalid"),
    ({"operations": [{"op": "replace_whole"}]}, "definition_patch_operation_invalid"),
    ({"operations": [{"op": "tombstone"}, {"op": "set", "field": "tier", "value": 2}]}, "definition_patch_tombstone_operation_invalid"),
    ({"unknown_key": 1}, "definition_patch_entry_invalid"),
])
def test_patch_contribution_invalid_mutations(mutation: dict[str, Any], code: str) -> None:
    entry = _patch_contribution(**mutation)
    result = _parse(_manifest(
        [entry], requires={"rulesets": [{"id": "core:dnd2024"}]},
    ))
    assert any(item.startswith(code) for item in result.blockers), result.blockers


def test_patch_duplicate_ids_and_count_and_bytes_limits() -> None:
    dup = _patch_contribution()
    entry = {
        "kind": "definition_patch", "contribution_id": "balance_patch",
        "target": dict(RULESET_TARGET), "patches": [dup["patches"][0], dup["patches"][0]],
    }
    result = _parse(_manifest([entry], requires={"rulesets": [{"id": "core:dnd2024"}]}))
    assert any(item.startswith("definition_patch_id_duplicate") for item in result.blockers)

    many_patches = []
    for index in range(129):
        many_patches.append({**_patch_contribution()["patches"][0], "patch_id": f"p_{index}"})
    many_entry = {
        "kind": "definition_patch", "contribution_id": "many_patches",
        "target": dict(RULESET_TARGET), "patches": many_patches,
    }
    result = _parse(_manifest([many_entry], requires={"rulesets": [{"id": "core:dnd2024"}]}))
    assert any(item.startswith("definition_patch_entry_invalid") for item in result.blockers)

    big_value = "x" * (512 * 1024)
    big = _patch_contribution(operations=[{"op": "set", "field": "name", "value": big_value}])
    result = _parse(_manifest([big], requires={"rulesets": [{"id": "core:dnd2024"}]}))
    assert any(item.startswith("composition_budget_exceeded") for item in result.blockers)


def test_patch_contribution_requires_target_runtime_in_requires() -> None:
    missing_req = _parse(_manifest([_patch_contribution()]))
    assert any(item.startswith("definition_target_not_required:core:dnd2024") for item in missing_req.blockers)

    wrong_type = _parse(_manifest(
        [_patch_contribution()], plugin_type="ruleset-runtime",
        requires={"rulesets": [{"id": "core:dnd2024"}]},
    ))
    assert wrong_type.blockers == ()

    banned_type = _parse(_manifest(
        [_patch_contribution()], plugin_type="tool",
        requires={"rulesets": [{"id": "core:dnd2024"}]},
    ))
    assert banned_type.blockers == ("contributions_plugin_type_unsupported:tool",)


def test_patch_ref_helpers_strict() -> None:
    assert parse_patch_ref("pack-a:contrib_1:p_1") == ("pack-a", "contrib_1", "p_1")
    with pytest.raises(SpecError):
        parse_patch_ref("pack a:contrib_1:p_1")
    assert parse_definition_ref("relic_seed:ember", default_source="module:pack-alpha")["id"] == "ember"


# ---- record directory loading ----------------------------------------------


def test_record_loading_plain_and_variant_and_validation(tmp_path: Path) -> None:
    keys = ["relic_id", "name", "tier", "tags", "base", "overrides"]
    entry = _content_entry(
        keys=keys,
        variant={"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["tier"]},
    )
    _write_record(tmp_path, "content/relics/base.json", {"relic_id": "ember", "tier": 1})
    _write_record(tmp_path, "content/relics/var.json", {
        "relic_id": "ember_plus", "base": "relic_seed:ember", "overrides": {"tier": 2},
    })
    result = _parse(_manifest([entry]), tmp_path)
    assert result.blockers == ()
    assert set(result.records["relic_seed"]) == {"ember", "ember_plus"}

    bad_dir = tmp_path / "bad"
    _write_record(bad_dir, "content/relics/bad.json", {"relic_id": "x", "unknown": 1})
    result = _parse(_manifest([_content_entry()]), bad_dir)
    assert any(item.startswith("content_record_unknown_field:relic_seed.unknown") for item in result.blockers)


def test_record_loading_missing_directory_and_invalid_json(tmp_path: Path) -> None:
    result = _parse(_manifest([_content_entry()]), tmp_path)
    assert result.blockers == ("content_kind_directory_missing:content/relics",)

    _write_record(tmp_path, "content/relics/bad.json", {"relic_id": "ok", "tier": 1})
    (tmp_path / "content/relics/raw.json").write_text("{broken", encoding="utf-8")
    result = _parse(_manifest([_content_entry()]), tmp_path)
    assert any(item.startswith("content_record_invalid_json:relic_seed:raw.json") for item in result.blockers)


# ---- L5b1 host boundary (removed/flipped in L5b2) ---------------------------


def test_allow_extensions_false_rejects_new_fields_and_kind() -> None:
    variant_manifest = _manifest([_content_entry(variant={"allowed_keys": ["relic_id", "base", "overrides"], "override_keys": ["tier"]}, keys=["relic_id", "tier", "base", "overrides"])])
    result = parse_composition_package(variant_manifest, allow_extensions=False)
    assert result.blockers == ("contribution_field_unknown:content.variant",)

    patch_manifest = _manifest([_patch_contribution()], requires={"rulesets": [{"id": "core:dnd2024"}]})
    result = parse_composition_package(patch_manifest, allow_extensions=False)
    assert result.blockers == ("contribution_kind_unknown:definition_patch",)


def test_host_contributions_and_module_validation_accept_l5b_fields(tmp_path: Path) -> None:
    assert CONTRIBUTION_TYPES["definition_patch"].trust_tier == "static"
    (tmp_path / "content" / "relics").mkdir(parents=True, exist_ok=True)
    (tmp_path / "content" / "relics" / "ember.json").write_text(
        json.dumps({"relic_id": "ember", "tier": 1}), encoding="utf-8",
    )
    from src.rulesets.builtin import build_default_ruleset_registry
    from src.webui.services.module_composition import (
        ModuleCompositionContext, build_composition_provider,
    )
    from src.webui.services.module_validation import ModuleValidationDependencies

    deps = ModuleValidationDependencies(
        ruleset_registry=build_default_ruleset_registry(),
        composition_provider=build_composition_provider(ModuleCompositionContext(
            installed_plugins=(), ruleset_registry=build_default_ruleset_registry(),
        )),
    )
    variant_manifest = _manifest(
        [_content_entry(variant={"allowed_keys": ["relic_id", "base", "overrides"], "override_keys": ["tier"]}, keys=["relic_id", "tier", "base", "overrides"], composition={"patch_fields": ["tier"], "patch_operations": ["set"]})],
        requires={"rulesets": [{"id": "core:dnd2024"}]},
    )
    contribution_check = validate_manifest_contributions(variant_manifest, directory=tmp_path)
    assert contribution_check.blockers == (), contribution_check.blockers
    module_check = validate_module_package(variant_manifest, deps=deps, directory=tmp_path)
    assert module_check.blockers == (), module_check.blockers

    patch_manifest = _manifest(
        [
            _content_entry(composition={"patch_fields": ["tier"], "patch_operations": ["set"]}),
            _patch_contribution(expected={"schema_version": 1}),
        ],
        requires={"rulesets": [{"id": "core:dnd2024"}]},
    )
    contribution_check = validate_manifest_contributions(patch_manifest, directory=tmp_path)
    assert contribution_check.blockers == (), contribution_check.blockers
    module_check = validate_module_package(patch_manifest, deps=deps, directory=tmp_path)
    assert module_check.blockers == (), module_check.blockers


def test_diagnostic_codes_all_snake_case_and_unique() -> None:
    assert len(DEFINITION_DIAGNOSTIC_CODES) == len(DEFINITION_DIAGNOSTICS)
    for code, summary in DEFINITION_DIAGNOSTICS.items():
        assert code == code.lower() and " " not in code
        assert summary and summary.isascii()
