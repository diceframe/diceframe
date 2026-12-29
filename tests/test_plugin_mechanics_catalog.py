"""Mechanics contribution catalog tests (L3c)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from src.plugin_host.mechanics import catalog as catalog_module
from src.plugin_host.mechanics.catalog import MechanicsCatalog, MechanicsSource

GUEST = b"\x00asm\x01\x00\x00\x00"


def _entry(
    contribution_id: str = "core-mechanics",
    *,
    entry: str = "mechanics/core.wasm",
    digest: str | None = None,
    hooks: list[str] | None = None,
) -> dict:
    if digest is None:
        digest = "sha256:" + hashlib.sha256(GUEST).hexdigest()
    return {
        "kind": "mechanics",
        "contribution_id": contribution_id,
        "entry": entry,
        "sha256": digest,
        "api_version": 1,
        "hooks": hooks if hooks is not None else ["derive", "available_actions", "resolve", "on_event"],
        "capabilities": ["rng", "state"],
        "state_schema_version": 1,
        "limits": {"fuel_per_call": 500000, "timeout_ms": 100},
    }


def _manifest(plugin_id: str = "example-pack", **extra) -> dict:
    manifest = {
        "schema_version": 1,
        "id": plugin_id,
        "name": "Example",
        "version": "1.2.3",
        "description": "demo",
        "plugin_type": "content-pack",
        "permissions": ["mechanics.execute"],
    }
    manifest.update(extra)
    return manifest


def _write_pack(
    root: Path,
    plugin_id: str = "example-pack",
    *,
    entries: list[dict] | None = None,
    manifest_extra: dict | None = None,
    write_guest: bool = True,
    guest_bytes: bytes = GUEST,
) -> MechanicsSource:
    folder = root / plugin_id
    (folder / "mechanics").mkdir(parents=True, exist_ok=True)
    if write_guest:
        (folder / "mechanics" / "core.wasm").write_bytes(guest_bytes)
    manifest = _manifest(
        plugin_id,
        declared_contributions=entries if entries is not None else [_entry()],
        **(manifest_extra or {}),
    )
    (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    return MechanicsSource(plugin_id=plugin_id, directory=folder, manifest=manifest, enabled=True)


def test_valid_enabled_pack_is_catalogued_with_loadable_bytes(tmp_path) -> None:
    source = _write_pack(tmp_path)
    catalog = MechanicsCatalog.from_sources([source])

    assert catalog.diagnostics == ()
    assert len(catalog.entries) == 1
    entry = catalog.entries[0]
    assert entry.plugin_id == "example-pack"
    assert entry.contribution_id == "core-mechanics"
    assert entry.version == "1.2.3"
    assert entry.guest == GUEST
    assert entry.hooks == ("derive", "available_actions", "resolve", "on_event")
    assert entry.capabilities == ("rng", "state")
    assert entry.limits == {"fuel_per_call": 500000, "timeout_ms": 100}
    assert entry.pack_ns == "module:example-pack:core-mechanics"
    assert entry.order_key == ("example-pack", "core-mechanics")
    assert entry.entry_path == (source.directory / "mechanics" / "core.wasm").resolve()
    contribution = entry.to_contribution()
    assert contribution.plugin_id == "example-pack"
    assert contribution.contribution_id == "core-mechanics"
    assert contribution.digest == entry.digest
    assert contribution.limits is not None
    assert contribution.limits.fuel_per_call == 500000
    assert contribution.limits.timeout_ms == 100


def test_disabled_pack_is_skipped_silently(tmp_path) -> None:
    source = _write_pack(tmp_path)
    disabled = MechanicsSource(
        plugin_id=source.plugin_id,
        directory=source.directory,
        manifest=source.manifest,
        enabled=False,
    )
    catalog = MechanicsCatalog.from_sources([disabled])
    assert catalog.entries == ()
    assert catalog.diagnostics == ()


def test_non_content_pack_and_non_sandbox_are_excluded(tmp_path) -> None:
    theme = _write_pack(
        tmp_path, "theme-pack",
        entries=[],
        manifest_extra={"plugin_type": "theme"},
    )
    plain = _write_pack(tmp_path, "plain-pack", entries=[])
    catalog = MechanicsCatalog.from_sources([theme, plain])
    assert catalog.entries == ()
    assert catalog.diagnostics == ()


def test_content_pack_with_entrypoint_is_not_sandbox_and_is_excluded(tmp_path) -> None:
    from src.plugin_host.policy import plugin_risk_level

    source = _write_pack(
        tmp_path,
        "entry-pack",
        manifest_extra={"entrypoint": ["{python}", "-c", "pass"]},
    )
    assert plugin_risk_level(source.manifest) == "unrestricted-process"
    catalog = MechanicsCatalog.from_sources([source])
    assert catalog.entries == ()
    assert catalog.diagnostics == ()


def test_invalid_declaration_is_reported_as_diagnostic(tmp_path) -> None:
    bad = _entry(digest="sha256:" + "0" * 64)
    source = _write_pack(tmp_path, entries=[bad])
    catalog = MechanicsCatalog.from_sources([source])

    assert catalog.entries == ()
    assert len(catalog.diagnostics) == 1
    diagnostic = catalog.diagnostics[0]
    assert diagnostic.plugin_id == "example-pack"
    assert diagnostic.contribution_id == "core-mechanics"
    assert diagnostic.code == "mechanics_digest_mismatch"


def test_missing_entry_file_is_reported_and_skipped(tmp_path) -> None:
    source = _write_pack(tmp_path, write_guest=False)
    catalog = MechanicsCatalog.from_sources([source])
    assert catalog.entries == ()
    assert [item.code for item in catalog.diagnostics] == ["mechanics_entry_missing"]


def test_load_stage_failure_is_isolated_per_contribution(tmp_path, monkeypatch) -> None:
    source = _write_pack(
        tmp_path,
        entries=[_entry("core-mechanics"), _entry("second-mechanics")],
    )
    real_load = catalog_module._load_guest
    calls = {"count": 0}

    def flaky(directory, raw_entry, digest):
        calls["count"] += 1
        if calls["count"] == 1:
            return None, "mechanics_digest_mismatch"
        return real_load(directory, raw_entry, digest)

    monkeypatch.setattr(catalog_module, "_load_guest", flaky)
    catalog = MechanicsCatalog.from_sources([source])

    assert [entry.contribution_id for entry in catalog.entries] == ["second-mechanics"]
    assert [(item.code, item.contribution_id) for item in catalog.diagnostics] == [
        ("mechanics_digest_mismatch", "core-mechanics"),
    ]


def test_entries_sorted_by_plugin_then_contribution(tmp_path) -> None:
    second = _write_pack(tmp_path, "zeta-pack", entries=[_entry("b-core"), _entry("a-core")])
    first = _write_pack(tmp_path, "alpha-pack", entries=[_entry("core-mechanics")])
    catalog = MechanicsCatalog.from_sources([second, first])

    assert [entry.order_key for entry in catalog.entries] == [
        ("alpha-pack", "core-mechanics"),
        ("zeta-pack", "a-core"),
        ("zeta-pack", "b-core"),
    ]
    assert catalog.find("zeta-pack", "b-core") is not None
    assert catalog.find("zeta-pack", "missing") is None
    assert [entry.order_key for entry in catalog.entries_for_hook("derive")] == [
        ("alpha-pack", "core-mechanics"),
        ("zeta-pack", "a-core"),
        ("zeta-pack", "b-core"),
    ]
    assert catalog.entries_for_hook("resolve")[0].contribution_id == "core-mechanics"


def test_from_host_uses_public_mechanics_sources(tmp_path) -> None:
    source = _write_pack(tmp_path)

    class _Host:
        def __init__(self) -> None:
            self.calls = 0

        def mechanics_sources(self):
            self.calls += 1
            return (source,)

    host = _Host()
    catalog = MechanicsCatalog.from_host(host)
    assert host.calls == 1
    assert [entry.contribution_id for entry in catalog.entries] == ["core-mechanics"]


def test_catalog_entry_does_not_require_the_wasmtime_dependency() -> None:
    import ast

    source = Path(catalog_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")
    assert "wasmtime" not in " ".join(imports)
    assert isinstance(MechanicsSource, type)


def test_missing_contribution_id_gets_labeled_diagnostic(tmp_path) -> None:
    broken = _entry()
    broken.pop("contribution_id")
    source = _write_pack(tmp_path, entries=[broken])
    catalog = MechanicsCatalog.from_sources([source])
    assert catalog.entries == ()
    assert catalog.diagnostics[0].contribution_id == "<missing>"


@pytest.mark.parametrize("hook", ["derive", "available_actions", "resolve", "on_event"])
def test_entries_for_hook_filters_by_declared_hooks(tmp_path, hook: str) -> None:
    source = _write_pack(tmp_path, entries=[_entry(hooks=[hook])])
    catalog = MechanicsCatalog.from_sources([source])
    assert len(catalog.entries_for_hook(hook)) == 1
    others = {"derive", "available_actions", "resolve", "on_event"} - {hook}
    for other in others:
        assert catalog.entries_for_hook(other) == ()
