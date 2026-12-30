"""C3: per-kind kind_schema_versions, requires.rulesets closed integer ranges.

Core-owned: exercises plugin_host and WebAPI via ruleset-neutral helpers without
importing ``src.rulesets.dnd2024`` directly (see tests/ownership.toml).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.content_modules.kind_contracts import kind_contract, registered_kind_contracts
from src.plugin_host.kind_schema_versions import (
    MAX_KIND_SCHEMA_VERSIONS,
    marketplace_kind_schema_versions,
    parse_kind_schema_versions,
)
from src.plugin_host.marketplace import _normalize_market_item, _normalize_market_items
from src.plugin_host.requirements import (
    marketplace_ruleset_requirements,
    parse_ruleset_requirements,
    ruleset_version_satisfies,
)
from src.plugin_host.storage import PluginStorage
from src.rulesets.builtin import build_default_ruleset_registry
from src.rulesets.registry import (
    IncompatibleRulesetRuntimeError,
    InvalidRulesetBindingError,
    RulesetRuntimeRegistry,
    UnknownRulesetRuntimeError,
)
from src.webui.services.module_validation import (
    ModulePackageError,
    ModuleValidationDependencies,
    validate_module_install,
    validate_module_package,
)
from tests.test_module_install_hardening import (
    _FakeMarketplace,
    _make_api,
    _module_files,
    _zip_payload,
)
from scripts.validate_content_module import (
    validate_module as cli_validate_module,
    validate_package_archive,
)

DND_ID = "core:dnd2024"


def _with_manifest(files: dict[str, bytes], **overrides: Any) -> dict[str, bytes]:
    manifest = json.loads(files["plugin.json"].decode("utf-8"))
    manifest.update(overrides)
    files = dict(files)
    files["plugin.json"] = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    return files


def _base_files(plugin_id: str = "pack-c3", requires: dict[str, Any] | None = None, **extra: Any) -> dict[str, bytes]:
    files = _module_files(
        plugin_id=plugin_id, profile="content-pack", delivery="catalog",
        adventure=False, content=True, catalog=False, requires=requires,
    )
    if extra:
        files = _with_manifest(files, **extra)
    return files


def _custom_kind_files(
    plugin_id: str = "pack-ck",
    *,
    kind_version: int | None = 1,
    content_schema_version: Any = ...,
    versions_declared: bool = True,
) -> dict[str, bytes]:
    entry: dict[str, Any] = {
        "kind": "content",
        "contribution_id": "relic_decl",
        "content_kind": "relic_seed",
        "record_id_field": "relic_id",
        "keys": ["relic_id", "tier"],
        "required_keys": ["relic_id", "tier"],
        "directory": "data/relics",
    }
    if content_schema_version is not ...:
        entry["schema_version"] = content_schema_version
    manifest_extra: dict[str, Any] = {"declared_contributions": [entry]}
    if versions_declared:
        manifest_extra["kind_schema_versions"] = (
            {"relic_seed": kind_version} if kind_version is not None else {}
        )
    files = _module_files(
        plugin_id=plugin_id, profile="content-pack", delivery="catalog",
        adventure=False, content=False, requires={"rulesets": [{"id": DND_ID, "minimum_version": 1}]},
    )
    files = _with_manifest(files, contributes={}, **manifest_extra)
    files["data/relics/ember.json"] = json.dumps({"relic_id": "ember", "tier": 1}).encode("utf-8")
    return files


class _Deps:
    def __init__(self, registry: Any = None, default_runtime: str = DND_ID) -> None:
        self.ruleset_registry = registry if registry is not None else build_default_ruleset_registry()
        self.default_runtime_requirement = lambda: {"id": default_runtime, "minimum_version": 1}


class _RuntimeAtVersion:
    def __init__(self, inner: Any, version: int) -> None:
        self._inner = inner
        self.runtime_id = inner.runtime_id
        self.runtime_version = version

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _registry_with_runtime_version(version: int) -> RulesetRuntimeRegistry:
    inner = build_default_ruleset_registry().get(DND_ID)
    return RulesetRuntimeRegistry([_RuntimeAtVersion(inner, version)])


# ---- requires.rulesets closed integer range parsing ------------------------


def test_ruleset_range_parse_legacy_shape_unchanged_and_bounds() -> None:
    legacy = parse_ruleset_requirements({"requires": {"rulesets": [{"id": DND_ID}]}})
    assert legacy == [{"id": DND_ID, "minimum_version": 1}]
    ranged = parse_ruleset_requirements({
        "requires": {"rulesets": [{"id": DND_ID, "minimum_version": 2, "maximum_version": 2}]},
    })
    assert ranged == [{"id": DND_ID, "minimum_version": 2, "maximum_version": 2}]
    assert ruleset_version_satisfies(ranged[0], 2) is True
    assert ruleset_version_satisfies(ranged[0], 1) is False
    assert ruleset_version_satisfies(ranged[0], 3) is False
    assert ruleset_version_satisfies({"id": DND_ID, "minimum_version": 1}, 99) is True

    bad_entries = [
        {"id": DND_ID, "maximum_version": True},
        {"id": DND_ID, "maximum_version": "2"},
        {"id": DND_ID, "maximum_version": 0},
        {"id": DND_ID, "minimum_version": 3, "maximum_version": 2},
        {"id": DND_ID, "version_range": ">=1 <3"},
    ]
    for entry in bad_entries:
        with pytest.raises(ValueError):
            parse_ruleset_requirements({"requires": {"rulesets": [entry]}})


def test_marketplace_ruleset_requirements_tolerant_subset() -> None:
    raw = {
        "requires": {
            "rulesets": [
                {"id": " core:dnd2024 ", "minimum_version": 1, "maximum_version": 2},
                {"id": "core:dnd2024", "minimum_version": 5},  # duplicate dropped
                {"id": "core:broken", "maximum_version": 1, "minimum_version": 3},  # invalid range
                "not-a-dict",
                {"id": "", "minimum_version": 1},
                {"id": "core:defaults"},
            ]
        }
    }
    assert marketplace_ruleset_requirements(raw) == [
        {"id": DND_ID, "minimum_version": 1, "maximum_version": 2},
        {"id": "core:defaults", "minimum_version": 1},
    ]
    assert marketplace_ruleset_requirements({"requires": {"rulesets": "core:dnd2024"}}) == []
    assert marketplace_ruleset_requirements("garbage") == []  # type: ignore[arg-type]


def test_registry_get_enforces_optional_maximum_version() -> None:
    registry = _registry_with_runtime_version(3)
    assert registry.get(DND_ID, minimum_version=2, maximum_version=3).runtime_version == 3
    with pytest.raises(IncompatibleRulesetRuntimeError, match="exceeds maximum"):
        registry.get(DND_ID, minimum_version=1, maximum_version=2)
    with pytest.raises(IncompatibleRulesetRuntimeError):
        registry.get(DND_ID, minimum_version=4)
    with pytest.raises(InvalidRulesetBindingError):
        registry.get(DND_ID, maximum_version=0)
    with pytest.raises(UnknownRulesetRuntimeError):
        registry.get("core:absent", maximum_version=2)


# ---- kind_schema_versions shape & semantics --------------------------------


def test_kind_schema_versions_strict_and_tolerant_parsers() -> None:
    assert parse_kind_schema_versions({}) == {}
    assert parse_kind_schema_versions({"kind_schema_versions": None}) == {}
    assert parse_kind_schema_versions({"kind_schema_versions": {"monster": 1, "item": 1}}) == {"item": 1, "monster": 1}
    for bad in ("monster", [1], {"monster": True}, {"monster": 0}, {"monster": "1"}, {"Bad-Kind": 1}, {"1abc": 1}, {"": 1}):
        with pytest.raises(ValueError):
            parse_kind_schema_versions({"kind_schema_versions": bad})
    with pytest.raises(ValueError):
        parse_kind_schema_versions({
            "kind_schema_versions": {f"kind_{i}": 1 for i in range(MAX_KIND_SCHEMA_VERSIONS + 1)},
        })
    assert marketplace_kind_schema_versions({"kind_schema_versions": {
        "monster": 1, "item": "x", "Bad": 1, "valid_kind": 2,
    }}) == {"monster": 1, "valid_kind": 2}
    assert marketplace_kind_schema_versions({"kind_schema_versions": [1, 2]}) == {}


def test_kind_schema_version_support_custom_independence_and_declared_only(tmp_path: Path) -> None:
    deps = _Deps()
    # Monster v1 is supported without listing unrelated kinds (per-kind granularity).
    ok = validate_module_package(
        json.loads(_base_files(kind_schema_versions={"monster": 1})["plugin.json"].decode("utf-8")),
        deps=deps, directory=None,
    )
    assert ok.blockers == (), ok.blockers
    assert ok.kind_schema_versions == {"monster": 1}
    assert ok.preview()["kind_schema_versions"] == {"monster": 1}
    # Custom kind declared by this package compares against its own schema_version.
    files = _custom_kind_files(kind_version=1)
    m = json.loads(files["plugin.json"].decode("utf-8"))
    v = validate_module_package(m, deps=deps, directory=_write_tree(tmp_path, "c1", files, "pack-ck"))
    assert v.blockers == (), v.blockers

    mismatch = dict(m, kind_schema_versions={"relic_seed": 2})
    vm = validate_module_package(mismatch, deps=deps, directory=None)
    assert "kind_schema_version_conflict:relic_seed" in vm.blockers

    undeclared_custom = dict(m, kind_schema_versions={"undeclared_kind": 1})
    vu = validate_module_package(undeclared_custom, deps=deps, directory=None)
    assert "kind_schema_version_kind_unknown:undeclared_kind" in vu.blockers

    # spell and class are now supported native kinds (C4/C5); class_extension remains declared_only.
    spell_ok = validate_module_package(
        json.loads(_base_files(kind_schema_versions={"spell": 1})["plugin.json"].decode("utf-8")),
        deps=deps, directory=None,
    )
    assert spell_ok.blockers == (), spell_ok.blockers

    # Ensure we exercise real contract lookup for a non-1 version and declared_only kinds.
    supported_contract = kind_contract("monster", DND_ID)
    bad_version = int(supported_contract.schema_version) + 1
    for versions, expected_token in [
        ({"monster": bad_version}, f"kind_schema_version_unsupported:monster:{bad_version}"),
        ({"class_extension": 1}, "kind_schema_version_kind_unsupported:class_extension"),
    ]:
        manifest = json.loads(_base_files(kind_schema_versions=versions)["plugin.json"].decode("utf-8"))
        res = validate_module_package(manifest, deps=deps, directory=None)
        assert expected_token in res.blockers, (versions, res.blockers)
    # Sanity: default contract table lookup still exposes expected ownership.
    assert registered_kind_contracts(owner_runtime=DND_ID)


def _write_tree(base: Path, tag: str, files: dict[str, bytes], root_name: str) -> Path:
    root = base / tag / root_name
    for rel, payload in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    return root


# ---- storage / install transaction / preview hard gates --------------------


def test_storage_load_runtime_rejects_c3_shape_without_webapi_validator(tmp_path: Path) -> None:
    storage = PluginStorage(tmp_path / "data", {})
    for tag, overrides, match in [
        ("bad-max", {"requires": {"rulesets": [{"id": DND_ID, "minimum_version": 3, "maximum_version": 1}]}}, "maximum_version"),
        ("bad-ksv", {"kind_schema_versions": {"monster": "one"}}, "kind_schema_versions"),
    ]:
        files = _base_files(plugin_id="pack-raw", **overrides)
        directory = _write_tree(tmp_path, tag, files, "pack-raw")
        with pytest.raises(ValueError, match=match):
            storage.load_runtime(directory, require_directory_match=False)


@pytest.mark.asyncio
async def test_preview_and_install_transaction_reject_range_and_kind_versions(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    api, host, store = _make_api(data_dir)
    try:
        # 1) Monster schema version newer than host contract: preview and install agree.
        bad_kind = _base_files("pack-bad-kind", kind_schema_versions={"monster": 99})
        pv = api.preview_module_import(_zip_payload(bad_kind, "pack-bad-kind"))
        assert "kind_schema_version_unsupported:monster:99" in pv["blockers"], pv["blockers"]
        with pytest.raises((ModulePackageError, ValueError)) as exc_info:
            await api.import_module(_zip_payload(bad_kind, "pack-bad-kind"))
        assert "kind_schema_version_unsupported" in str(exc_info.value)
        assert "pack-bad-kind" not in host.plugins
        assert not (data_dir / "plugin-packages" / "pack-bad-kind").exists()

        # 2) Closed interval syntax invalid (max < min) rejected identically.
        bad_range = _base_files(
            "pack-bad-range",
            requires={"rulesets": [{"id": DND_ID, "minimum_version": 2, "maximum_version": 1}]},
        )
        with pytest.raises(ValueError, match="maximum_version"):
            api.preview_module_import(_zip_payload(bad_range, "pack-bad-range"))
        with pytest.raises(ValueError, match="maximum_version"):
            await api.import_module(_zip_payload(bad_range, "pack-bad-range"))
        assert "pack-bad-range" not in host.plugins

        # 3) Valid closed interval on current runtime passes and records range in preview/requires.
        good = _base_files(
            "pack-good-range",
            requires={"rulesets": [{"id": DND_ID, "minimum_version": 1, "maximum_version": 1}]},
            kind_schema_versions={"monster": 1},
        )
        pvg = api.preview_module_import(_zip_payload(good, "pack-good-range"))
        assert pvg["blockers"] == [], pvg["blockers"]
        assert pvg["requires"] == [{"id": DND_ID, "minimum_version": 1, "maximum_version": 1}]
        await api.import_module(_zip_payload(good, "pack-good-range"))
        assert "pack-good-range" in host.plugins
    finally:
        store.close()


@pytest.mark.asyncio
async def test_upper_bound_exceeded_is_distinct_blocker_and_non_content_pack_synced(tmp_path: Path) -> None:
    files = _base_files(
        "pack-above",
        requires={"rulesets": [{"id": DND_ID, "minimum_version": 1, "maximum_version": 1}]},
    )
    directory = _write_tree(tmp_path, "above", files, "pack-above")
    manifest = json.loads(files["plugin.json"].decode("utf-8"))
    deps_v2 = ModuleValidationDependencies(ruleset_registry=_registry_with_runtime_version(2))

    # Exact install gate function used by WebAPI transaction rejects with explicit upper-bound token.
    with pytest.raises(ModulePackageError) as exc_info:
        validate_module_install(directory, manifest, deps=deps_v2)
    assert "ruleset_runtime_version_above_maximum:core:dnd2024<=1" in str(exc_info.value)

    # Lower bound missing still uses legacy token (not conflated with upper bound).
    deps_v1 = ModuleValidationDependencies(ruleset_registry=_registry_with_runtime_version(1))
    manifest_min2 = json.loads(_base_files(requires={"rulesets": [{"id": DND_ID, "minimum_version": 2}]})["plugin.json"].decode("utf-8"))
    res_min = validate_module_package(manifest_min2, deps=deps_v1, directory=None)
    assert res_min.blockers == (f"ruleset_runtime_missing:{DND_ID}>=2",)

    # Non-content-pack: legacy minimum-only missing stays non-blocking, new upper-bound excess blocks.
    np_base = {
        "id": "np-c3", "name": "NP", "version": "1.0.0", "plugin_type": "tool",
        "requires": {"rulesets": [{"id": DND_ID, "minimum_version": 5}]},
    }
    assert validate_module_package(np_base, deps=deps_v1, directory=None).blockers == ()
    np_range = dict(np_base, requires={"rulesets": [{"id": DND_ID, "minimum_version": 1, "maximum_version": 1}]})
    res_np = validate_module_package(np_range, deps=deps_v2, directory=None)
    assert "ruleset_runtime_version_above_maximum:core:dnd2024<=1" in res_np.blockers
    assert np_base["requires"]["rulesets"][0]["minimum_version"] == 5


@pytest.mark.asyncio
async def test_marketplace_install_uses_same_c3_transaction_gate(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    api, host, store = _make_api(data_dir)
    try:
        bad_payload = _zip_payload(
            _base_files("pack-mkt-bad", kind_schema_versions={"monster": 42}), "pack-mkt-bad",
        )
        host.marketplace = _FakeMarketplace(bad_payload, "pack-mkt-bad")
        with pytest.raises(ValueError, match="kind_schema_version_unsupported"):
            await api.install_marketplace_plugin("pack-mkt-bad")
        assert "pack-mkt-bad" not in host.plugins

        good_payload = _zip_payload(
            _base_files(
                "pack-mkt-good",
                requires={"rulesets": [{"id": DND_ID, "minimum_version": 1, "maximum_version": 1}]},
                kind_schema_versions={"monster": 1},
            ),
            "pack-mkt-good",
        )
        host.marketplace = _FakeMarketplace(good_payload, "pack-mkt-good")
        result = await api.install_marketplace_plugin("pack-mkt-good")
        assert "pack-mkt-good" in host.plugins, result
    finally:
        store.close()


# ---- deprecation warnings, compatible_rulesets labels, market & CLI sync ---


def test_deprecation_warnings_non_blocking_and_compatible_rulesets_label_only() -> None:
    deps = _Deps()
    implicit = json.loads(_base_files(requires={"rulesets": [{"id": DND_ID}]})["plugin.json"].decode("utf-8"))
    implicit["compatible_rulesets"] = ["coc7"]  # label only: unregistered CoC runtime must not block
    res = validate_module_package(implicit, deps=deps, directory=None)
    assert res.blockers == (), res.blockers
    assert f"deprecated_implicit_ruleset_minimum_version:{DND_ID}" in res.warnings

    explicit_files = _custom_kind_files(
        plugin_id="pack-ck-explicit", content_schema_version=1, kind_version=1,
    )
    explicit_manifest = json.loads(explicit_files["plugin.json"].decode("utf-8"))
    exp_res = validate_module_package(explicit_manifest, deps=deps, directory=None)
    assert not any(w.startswith("deprecated_") for w in exp_res.warnings), exp_res.warnings

    # Omit schema_version and kind_schema_versions to simulate legacy L2 declaration.
    implicit_ck = _custom_kind_files(plugin_id="pack-ck-implicit")
    ck_manifest = json.loads(implicit_ck["plugin.json"].decode("utf-8"))
    ck_manifest["declared_contributions"][0].pop("schema_version", None)
    ck_manifest.pop("kind_schema_versions")
    res_ck = validate_module_package(ck_manifest, deps=deps, directory=None)
    assert res_ck.blockers == (), res_ck.blockers
    assert "deprecated_implicit_content_schema_version:relic_seed" in res_ck.warnings


def test_market_item_and_cli_report_sync(tmp_path: Path) -> None:
    manifest = {
        "id": "mkt-c3", "name": "C3 Pack", "version": "1.0.0", "plugin_type": "content-pack",
        "compatible_rulesets": ["dnd2024"],
        "requires": {"rulesets": [{"id": DND_ID, "minimum_version": 1, "maximum_version": 2}]},
        "kind_schema_versions": {"monster": 1, "bad_entry": True},
    }
    item = _normalize_market_item({"manifest": manifest, "version": "1.0.0"})
    assert item is not None
    # normalize_ruleset_label strips "core:", so both labels collapse to "dnd2024".
    assert item["ruleset_targets"] == ["dnd2024"]
    assert item["ruleset_requirements"] == [{"id": DND_ID, "minimum_version": 1, "maximum_version": 2}]
    assert item["kind_schema_versions"] == {"monster": 1}  # bad bool entry filtered for untrusted index

    # Untrusted broken fields never crash whole marketplace normalization.
    broken_items = _normalize_market_items([
        {"manifest": {"id": "b1", "requires": {"rulesets": "oops"}, "kind_schema_versions": [1]}},
        {"manifest": {"id": "b2", "requires": {"rulesets": [{"id": "x", "maximum_version": True}]} }},
    ])
    assert len(broken_items) == 2
    assert all(entry["ruleset_requirements"] == [] and entry["kind_schema_versions"] == {} for entry in broken_items)

    # CLI report keys include kind_schema_versions and ranged ruleset_requires.
    files = _custom_kind_files(
        plugin_id="pack-cli", kind_version=1, content_schema_version=1,
    )
    manifest_dict = json.loads(files["plugin.json"].decode("utf-8"))
    manifest_dict["requires"] = {"rulesets": [{"id": DND_ID, "minimum_version": 1, "maximum_version": 1}]}
    manifest_dict["kind_schema_versions"] = {"relic_seed": 1}
    files["plugin.json"] = json.dumps(manifest_dict, ensure_ascii=False).encode("utf-8")
    plugin_dir = _write_tree(tmp_path, "cli", files, "pack-cli")
    report = cli_validate_module(plugin_dir)
    assert report["ok"] is True, report["errors"]
    assert report["kind_schema_versions"] == {"relic_seed": 1}
    assert report["ruleset_requires"] == [{"id": DND_ID, "minimum_version": 1, "maximum_version": 1}]

    archive_path = tmp_path / "pack-cli-1.0.0.zip"
    archive_path.write_bytes(_zip_payload(files, "pack-cli"))
    archive_report = validate_package_archive(archive_path)
    assert archive_report["ok"] is True, archive_report["errors"]
    assert archive_report["kind_schema_versions"] == {"relic_seed": 1}
