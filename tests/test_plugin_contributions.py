"""Unified mod contribution registry tests (content-pack contract line L1)."""

from __future__ import annotations

import ast
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from plugin_host_common import write_plugin
from src.localization.messages import t
from src.plugin_host import PluginHost
from src.plugin_host.contributions import (
    CONTRIBUTION_TYPES,
    LEGACY_PLUGIN_TYPE_KINDS,
    TRUST_TIERS,
    declared_trust_tier,
    has_explicit_mechanics,
    validate_manifest_contributions,
)
from src.plugin_host.mechanics_manifest import MECHANICS_CONTRIBUTION_FIELDS
from src.plugin_host.policy import (
    ALL_PERMISSIONS,
    PERMISSION_MESSAGE_KEYS,
    contribution_permission_blockers,
    effective_plugin_permissions,
    plugin_risk_level,
    plugin_update_policy,
    sandbox_enable_confirmation_required,
)
from src.plugin_host.support import PLUGIN_TYPE_SUPPORT, plugin_type_descriptor
from src.webui.services.module_validation import validate_module_package

ROOT = Path(__file__).resolve().parents[1]
WASM_BYTES = b"\x00asm\x01\x00\x00\x00"


def mechanics_entry(root: Path | None = None) -> dict:
    if root is not None:
        target = root / "mechanics" / "core.wasm"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(WASM_BYTES)
        digest = hashlib.sha256(WASM_BYTES).hexdigest()
    else:
        digest = hashlib.sha256(WASM_BYTES).hexdigest()
    return {
        "kind": "mechanics",
        "contribution_id": "core-mechanics",
        "entry": "mechanics/core.wasm",
        "sha256": f"sha256:{digest}",
        "api_version": 1,
        "hooks": ["derive", "available_actions", "resolve", "on_event"],
        "capabilities": ["rng", "state"],
        "state_schema_version": 1,
        "limits": {"fuel_per_call": 1000000, "timeout_ms": 250},
    }


def content_pack_manifest(**extra) -> dict:
    manifest = {"schema_version": 1, "id": "example-pack", "plugin_type": "content-pack"}
    manifest.update(extra)
    return manifest


def write_content_pack(root: Path, manifest: dict) -> Path:
    plugin_dir = root / "example-pack"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    return plugin_dir


# ---------------------------------------------------------------- registry


def test_registry_has_all_tier_descriptors() -> None:
    assert TRUST_TIERS == ("static", "sandbox", "trusted-process")
    assert len(CONTRIBUTION_TYPES) == 12
    assert CONTRIBUTION_TYPES["mechanics"].trust_tier == "sandbox"
    assert CONTRIBUTION_TYPES["views"].support == "supported"
    assert CONTRIBUTION_TYPES["views"].validator == "views_manifest"
    assert CONTRIBUTION_TYPES["views"].trust_tier == "static"
    assert CONTRIBUTION_TYPES["views"].inferred_permissions == ()


@pytest.mark.parametrize("plugin_type", sorted(LEGACY_PLUGIN_TYPE_KINDS))
def test_legacy_kind_permissions_match_plugin_type_descriptor(plugin_type: str) -> None:
    for kind in LEGACY_PLUGIN_TYPE_KINDS[plugin_type]:
        descriptor = CONTRIBUTION_TYPES[kind]
        assert descriptor.trust_tier in TRUST_TIERS
        assert descriptor.owner
        expected = tuple(plugin_type_descriptor(plugin_type).get("inferred_permissions") or ())
        assert descriptor.inferred_permissions == expected


def test_every_supported_plugin_type_maps_to_a_legacy_kind() -> None:
    supported = {
        item for item, descriptor in PLUGIN_TYPE_SUPPORT.items()
        if descriptor["level"] == "supported"
    }
    assert supported - set(LEGACY_PLUGIN_TYPE_KINDS) == set()
    assert PLUGIN_TYPE_SUPPORT["import-export"]["level"] == "reserved"
    assert "import-export" not in LEGACY_PLUGIN_TYPE_KINDS


def test_contributions_module_is_a_neutral_layer() -> None:
    tree = ast.parse((ROOT / "src" / "plugin_host" / "contributions.py").read_text(encoding="utf-8"))
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")
    joined = " ".join(imports)
    assert "rulesets" not in joined
    assert "webui" not in joined
    assert "wasmtime" not in joined


def test_mechanics_manifest_module_does_not_import_wasmtime_or_rulesets() -> None:
    source = (ROOT / "src" / "plugin_host" / "mechanics_manifest.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name not in {"wasmtime", "wasmer", "pywasm"}
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "") not in {"wasmtime", "wasmer", "pywasm"}
            assert "rulesets" not in (node.module or "")


# ------------------------------------------------------ legacy normalisation


def test_legacy_content_pack_normalises_to_content_contribution() -> None:
    result = validate_manifest_contributions({"plugin_type": "content-pack"})
    assert result.blockers == ()
    assert result.trust_tier == "static"
    assert [item.to_dict() for item in result.contributions] == [{
        "id": "legacy-content",
        "kind": "content",
        "source": "implicit",
        "trust_tier": "static",
        "owner": "content_module",
    }]


def test_legacy_adventure_packages_add_implicit_adventures_contribution() -> None:
    result = validate_manifest_contributions({
        "plugin_type": "content-pack",
        "adventure_packages": ["adventures/demo"],
    })
    assert [item.kind for item in result.contributions] == ["content", "adventures"]


def test_legacy_theme_and_runtime_keep_existing_trust_tiers() -> None:
    theme = validate_manifest_contributions({"plugin_type": "theme"})
    assert theme.trust_tier == "static"
    assert [item.kind for item in theme.contributions] == ["theme"]
    runtime = validate_manifest_contributions({"plugin_type": "ruleset-runtime"})
    assert runtime.trust_tier == "trusted-process"
    assert [item.kind for item in runtime.contributions] == ["ruleset-runtime"]


def test_unknown_and_reserved_plugin_types_have_no_contributions() -> None:
    assert validate_manifest_contributions({"plugin_type": "nope"}).contributions == ()
    assert validate_manifest_contributions({"plugin_type": "import-export"}).contributions == ()
    assert validate_manifest_contributions({"plugin_type": "nope"}).trust_tier == "static"


def test_legacy_manifest_reports_no_new_blockers() -> None:
    for manifest in (
        {"plugin_type": "content-pack", "contributes": {}},
        {"plugin_type": "theme"},
        {"plugin_type": "ruleset-runtime"},
    ):
        assert validate_manifest_contributions(manifest).blockers == ()


# ------------------------------------------------------- explicit structure


@pytest.mark.parametrize("plugin_type", ["theme", "tool", "provider", "ruleset-runtime", "unknown"])
def test_explicit_contributions_only_allowed_on_content_pack(plugin_type: str) -> None:
    result = validate_manifest_contributions({
        "plugin_type": plugin_type,
        "declared_contributions": [{"kind": "mechanics"}],
    })
    assert f"contributions_plugin_type_unsupported:{plugin_type}" in result.blockers


def test_missing_declared_contributions_key_is_implicit_only() -> None:
    result = validate_manifest_contributions(content_pack_manifest())
    assert result.blockers == ()
    assert [item.kind for item in result.contributions] == ["content"]


@pytest.mark.parametrize("raw", ["mechanics", [1, 2], {}, "[]"])
def test_declared_contributions_shape_must_be_object_array(raw) -> None:
    result = validate_manifest_contributions(content_pack_manifest(declared_contributions=raw))
    assert result.blockers == ("contributions_invalid",)


def test_empty_declared_contributions_is_reported_separately() -> None:
    result = validate_manifest_contributions(content_pack_manifest(declared_contributions=[]))
    assert result.blockers == ("contributions_empty",)


@pytest.mark.parametrize("raw_kind, expected", [
    ("nope", "contribution_kind_unknown:nope"),
    ("", "contribution_kind_unknown:missing"),
    (1, "contribution_kind_unknown:missing"),
    (None, "contribution_kind_unknown:missing"),
])
def test_unknown_or_missing_kind_is_rejected(raw_kind, expected: str) -> None:
    result = validate_manifest_contributions(content_pack_manifest(
        declared_contributions=[{"kind": raw_kind, "contribution_id": "x"}],
    ))
    assert result.blockers == (expected,)


def test_views_kind_requires_closed_declaration_fields() -> None:
    result = validate_manifest_contributions(content_pack_manifest(
        declared_contributions=[{"kind": "views", "contribution_id": "hero-view"}],
    ))
    assert result.blockers == (
        "views_field_unknown:templates",
        "views_field_unknown:views",
    )


# L2 opened ``content`` as an explicit content-pack contribution kind; the
# other legacy contribution kinds stay implicit-only.
@pytest.mark.parametrize("kind", ["adventures", "theme", "tool", "ruleset-runtime"])
def test_legacy_kinds_are_not_allowed_as_explicit_contributions(kind: str) -> None:
    result = validate_manifest_contributions(content_pack_manifest(
        declared_contributions=[{"kind": kind, "contribution_id": "legacy-like"}],
    ))
    assert result.blockers == (f"contribution_kind_incompatible:{kind}",)


@pytest.mark.parametrize("contribution_id, expected", [
    ("A", "contribution_id_invalid:A"),
    ("-core", "contribution_id_invalid:-core"),
    ("", "contribution_id_invalid:missing"),
    (7, "contribution_id_invalid:missing"),
    ("a" * 65, "contribution_id_invalid:" + "a" * 65),
])
def test_contribution_id_must_match_pattern(contribution_id, expected: str) -> None:
    result = validate_manifest_contributions(content_pack_manifest(
        declared_contributions=[{"kind": "mechanics", "contribution_id": contribution_id}],
    ))
    assert expected in result.blockers


def test_duplicate_contribution_id_is_rejected() -> None:
    first = mechanics_entry()
    second = mechanics_entry()
    second["entry"] = "mechanics/other.wasm"
    result = validate_manifest_contributions(content_pack_manifest(declared_contributions=[first, second]))
    assert "contribution_id_duplicate:core-mechanics" in result.blockers
    explicit = [item for item in result.contributions if item.source == "explicit"]
    assert [item.id for item in explicit] == ["core-mechanics"]


def test_top_level_mechanics_key_is_not_an_explicit_contribution() -> None:
    manifest = content_pack_manifest(mechanics=mechanics_entry())
    result = validate_manifest_contributions(manifest)
    assert result.blockers == ()
    assert [item.kind for item in result.contributions] == ["content"]


def test_valid_mechanics_contribution_adds_sandbox_tier() -> None:
    manifest = content_pack_manifest(declared_contributions=[mechanics_entry()])
    result = validate_manifest_contributions(manifest)
    assert result.blockers == ()
    assert result.trust_tier == "sandbox"
    explicit = [item.to_dict() for item in result.contributions if item.source == "explicit"]
    assert explicit == [{
        "id": "core-mechanics",
        "kind": "mechanics",
        "source": "explicit",
        "trust_tier": "sandbox",
        "owner": "mechanics",
    }]


def test_mechanics_block_accepts_only_known_fields() -> None:
    entry = mechanics_entry()
    entry["surprise"] = True
    result = validate_manifest_contributions(content_pack_manifest(declared_contributions=[entry]))
    assert "contribution_field_unknown:mechanics.surprise" in result.blockers
    assert set(mechanics_entry()) <= MECHANICS_CONTRIBUTION_FIELDS


# ------------------------------------------------------- permissions & trust


def test_mechanics_permission_is_known_and_localised() -> None:
    assert "mechanics.execute" in ALL_PERMISSIONS
    key = PERMISSION_MESSAGE_KEYS["mechanics.execute"]
    assert key == "plugin_host.host.permission_mechanics_execute"
    assert t(key)
    for locale in ("zh-CN", "en"):
        text = (ROOT / "src" / "localization" / "locales" / "plugin_host" / f"host.{locale}.yml").read_text(
            encoding="utf-8",
        )
        assert "permission_mechanics_execute:" in text


def test_mechanics_permission_is_inferred_when_permissions_are_omitted() -> None:
    manifest = content_pack_manifest(declared_contributions=[mechanics_entry()])
    assert "mechanics.execute" in effective_plugin_permissions(manifest)
    assert contribution_permission_blockers(manifest) == ()


def test_explicit_permissions_without_mechanics_execute_are_blocked() -> None:
    manifest = content_pack_manifest(
        permissions=["content.read", "content.import"],
        declared_contributions=[mechanics_entry()],
    )
    assert contribution_permission_blockers(manifest) == ("mechanics_permission_required",)


def test_explicit_permissions_with_mechanics_execute_pass() -> None:
    manifest = content_pack_manifest(
        permissions=["content.read", "content.import", "mechanics.execute"],
        declared_contributions=[mechanics_entry()],
    )
    assert contribution_permission_blockers(manifest) == ()


def test_plain_content_pack_never_gains_execution_permission() -> None:
    manifest = content_pack_manifest()
    assert "mechanics.execute" not in effective_plugin_permissions(manifest)
    assert contribution_permission_blockers(manifest) == ()


# ----------------------------------------------------------- reports & host


def test_module_validation_report_carries_additive_contribution_fields(tmp_path: Path) -> None:
    manifest = content_pack_manifest(declared_contributions=[mechanics_entry(tmp_path)])
    validation = validate_module_package(manifest, directory=tmp_path, require_content_pack=True)
    assert validation.ok is True
    assert validation.trust_tier == "sandbox"
    assert {item["kind"] for item in validation.contributions} == {"content", "mechanics"}
    preview = validation.preview()
    assert preview["trust_tier"] == "sandbox"
    assert preview["contributions"] == [dict(item) for item in validation.contributions]
    assert preview["ok"] is True


def test_module_validation_blocks_bad_mechanics_and_keeps_legacy_fields(tmp_path: Path) -> None:
    entry = mechanics_entry(tmp_path)
    entry["api_version"] = 2
    manifest = content_pack_manifest(declared_contributions=[entry])
    validation = validate_module_package(manifest, directory=tmp_path, require_content_pack=True)
    assert validation.ok is False
    assert "mechanics_unsupported_api_version" in validation.blockers
    assert validation.diagnostics == ()
    assert validation.trust_tier == "static"
    assert {item["kind"] for item in validation.contributions} == {"content"}


def test_non_content_pack_with_contributions_is_blocked(tmp_path: Path) -> None:
    validation = validate_module_package(
        {"plugin_type": "theme", "declared_contributions": [{"kind": "mechanics"}]},
        directory=tmp_path,
    )
    assert "contributions_plugin_type_unsupported:theme" in validation.blockers


def test_cli_report_exposes_contributions_and_trust_tier(tmp_path: Path) -> None:
    from scripts.validate_content_module import validate_module

    manifest = content_pack_manifest(id="example-pack", contributes={})
    plugin_dir = write_content_pack(tmp_path, manifest)
    entry = mechanics_entry(plugin_dir)
    manifest["declared_contributions"] = [entry]
    (plugin_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    report = validate_module(plugin_dir)
    assert report["ok"] is True
    assert report["trust_tier"] == "sandbox"
    assert {item["kind"] for item in report["contributions"]} == {"content", "mechanics"}


def test_host_detail_exposes_trust_tier_and_declared_contributions(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    write_plugin(plugins, "sandbox-pack", plugin_type="content-pack", entrypoint=False)
    entry = mechanics_entry(plugins / "sandbox-pack")
    manifest_path = plugins / "sandbox-pack" / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["declared_contributions"] = [entry]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    detail = host.public_detail("sandbox-pack")
    assert detail["trust_tier"] == "sandbox"
    assert [item["kind"] for item in detail["declared_contributions"]] == ["mechanics"]
    assert "contributions" in detail and isinstance(detail["contributions"], list)
    assert "mechanics.execute" in detail["permissions"]


# -------------------------------------------------------------- regressions


def test_owner_values_are_singular_domain_nouns() -> None:
    owners = {item.owner for item in CONTRIBUTION_TYPES.values()}
    assert owners == {
        "content_module", "adventure", "theme", "voice", "tool", "provider",
        "bot", "channel", "ruleset_runtime", "mechanics", "view",
    }
    assert CONTRIBUTION_TYPES["views"].owner == "view"


def test_reserved_legacy_prefix_contribution_id_is_rejected() -> None:
    result = validate_manifest_contributions(content_pack_manifest(
        declared_contributions=[mechanics_entry() | {"contribution_id": "legacy-content"}],
    ))
    assert result.blockers == ("contribution_id_reserved:legacy-content",)
    explicit = [item for item in result.contributions if item.source == "explicit"]
    assert explicit == []


@pytest.mark.parametrize("legacy_key", ["contributions", "mechanics", "views", "contribution"])
def test_near_miss_manifest_keys_emit_warning_only(legacy_key: str) -> None:
    manifest = content_pack_manifest(**{legacy_key: mechanics_entry()})
    result = validate_manifest_contributions(manifest)
    assert result.blockers == ()
    assert result.warnings == (f"manifest_key_typo_suspected:{legacy_key}",)
    assert [item.source for item in result.contributions] == ["implicit"]


def test_valid_declared_contributions_have_no_typo_warning() -> None:
    manifest = content_pack_manifest(declared_contributions=[mechanics_entry()])
    assert validate_manifest_contributions(manifest).warnings == ()


def test_non_content_pack_explicit_mechanics_does_not_infer_permission() -> None:
    manifest = {"plugin_type": "theme", "declared_contributions": [{"kind": "mechanics"}]}
    assert "mechanics.execute" not in effective_plugin_permissions(manifest)
    result = validate_manifest_contributions(manifest)
    assert "contributions_plugin_type_unsupported:theme" in result.blockers
    assert contribution_permission_blockers(manifest) == ()


def test_invalid_mechanics_declaration_does_not_infer_permission() -> None:
    entry = mechanics_entry()
    entry["api_version"] = 2
    manifest = content_pack_manifest(declared_contributions=[entry])
    assert "mechanics.execute" not in effective_plugin_permissions(manifest)
    assert contribution_permission_blockers(manifest) == ()
    assert "mechanics_unsupported_api_version" in validate_manifest_contributions(manifest).blockers


def test_update_policy_never_auto_updates_non_static_trust_tier() -> None:
    sandbox = content_pack_manifest(declared_contributions=[mechanics_entry()])
    assert plugin_update_policy(sandbox) == "notify"
    malformed = mechanics_entry()
    malformed["api_version"] = 2
    assert plugin_update_policy(content_pack_manifest(declared_contributions=[malformed])) == "notify"
    assert plugin_update_policy(content_pack_manifest()) == "automatic"


def test_archive_report_carries_contributions_and_trust_tier(tmp_path: Path) -> None:
    from scripts.validate_content_module import validate_package_archive

    plugin_dir = tmp_path / "pkg" / "sandbox-pack"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "mechanics").mkdir()
    (plugin_dir / "mechanics" / "core.wasm").write_bytes(WASM_BYTES)
    manifest = {
        "schema_version": 1,
        "id": "sandbox-pack",
        "plugin_type": "content-pack",
        "declared_contributions": [mechanics_entry()],
    }
    (plugin_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text('{"type": "object", "properties": {}}', encoding="utf-8")
    archive = tmp_path / "sandbox-pack.dfplugin"
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in sorted(plugin_dir.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(plugin_dir.parent).as_posix())
    report = validate_package_archive(archive)
    assert report["ok"] is True, report["errors"]
    assert report["trust_tier"] == "sandbox"
    assert {item["kind"] for item in report["contributions"]} == {"content", "mechanics"}


def test_cli_reports_each_contribution_blocker_independent_of_locale(tmp_path: Path) -> None:
    from scripts.validate_content_module import validate_module, validate_package_archive
    from src.localization.messages import reset_request_language, set_request_language

    manifest = content_pack_manifest(declared_contributions=[
        {"kind": "bad-alpha", "contribution_id": "alpha"},
        {"kind": "bad-beta", "contribution_id": "beta"},
    ])
    pack = write_content_pack(tmp_path, manifest)
    expected = ["contribution_kind_unknown:bad-alpha", "contribution_kind_unknown:bad-beta"]
    for language in ("zh-CN", "en"):
        token = set_request_language(language)
        try:
            report = validate_module(pack)
        finally:
            reset_request_language(token)
        assert report["ok"] is False
        assert report["errors"] == expected

    archive = tmp_path / "example-pack.dfplugin"
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in sorted(pack.iterdir()):
            bundle.write(path, f"{pack.name}/{path.name}")
    report = validate_package_archive(archive)
    assert report["ok"] is False
    assert report["errors"] == expected


def test_whitespace_padded_contribution_kind_is_rejected_and_fails_safe_to_sandbox() -> None:
    padded_mechanics = {**mechanics_entry(), "kind": " mechanics "}
    manifest = content_pack_manifest(
        permissions=["mechanics.execute"],
        declared_contributions=[padded_mechanics],
    )
    result = validate_manifest_contributions(manifest)
    assert result.blockers == ("contribution_kind_unknown: mechanics ",)
    assert [item for item in result.contributions if item.source == "explicit"] == []

    # Fail-safe policy classification: never downgrade whitespace-padded mechanics to declarative.
    assert declared_trust_tier(manifest) == "sandbox"
    assert has_explicit_mechanics(manifest) is True
    assert plugin_risk_level(manifest) == "sandbox"
    assert plugin_update_policy(manifest) == "notify"
    assert sandbox_enable_confirmation_required(manifest, {"enabled": True}) is True

    padded_id = {**mechanics_entry(), "contribution_id": " core-mechanics "}
    id_result = validate_manifest_contributions(content_pack_manifest(declared_contributions=[padded_id]))
    assert id_result.blockers == ("contribution_id_invalid: core-mechanics ",)

    padded_views = content_pack_manifest(declared_contributions=[{"kind": " views ", "contribution_id": "ui"}])
    assert validate_manifest_contributions(padded_views).blockers == ("contribution_kind_unknown: views ",)

    padded_content = content_pack_manifest(declared_contributions=[{"kind": " content ", "contribution_id": "relics"}])
    assert validate_manifest_contributions(padded_content).blockers == ("contribution_kind_unknown: content ",)
