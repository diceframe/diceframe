"""One content pack may contribute an adventure plus data resources.

A Creator-authored pack is one ``content-pack`` that can ship a compiled
adventure *and* the rules, world template and lorebook the adventure needs.
These tests pin the shared contract: validation, build, install and the
content catalogue all accept that shape, while invalid declarations still
fail closed and legacy single-kind packs keep their existing path.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

import pytest

from src.creator.projects import CreatorProjectStore
from src.plugin_host import PluginHost
from src.webui.services import plugins as plugin_service
from src.webui.services.module_validation import validate_module_package
from src.webui.services.modules import ModuleDependencies, list_modules

ROOT = Path(__file__).resolve().parents[1]
ADVENTURE_FIXTURE = ROOT / "templates" / "adventures" / "lighthouse_summer"


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _config_schema() -> dict:
    return {
        "type": "object",
        "properties": {"enabled": {"type": "boolean", "default": False, "ui": {"control": "switch"}}},
    }


def _mixed_manifest(plugin_id: str = "mixed-pack", **overrides) -> dict:
    manifest = {
        "schema_version": 1,
        "content_schema_version": 2,
        "id": plugin_id,
        "name": "Mixed Pack",
        "version": "1.0.0",
        "description": "Adventure plus the data it needs",
        "plugin_type": "content-pack",
        "config_schema": "config.schema.json",
        "content_profile": "adventure-module",
        "content_delivery_mode": "catalog",
        "contributes": {
            "rules": ["content/rules/*.json"],
            "world_templates": ["content/worlds/*.json"],
            "lorebooks": ["content/lorebooks/*.json"],
            "adventure_resources": ["adventures/*/adventure.json"],
        },
        "adventure_packages": ["adventures/summer"],
    }
    manifest.update(overrides)
    return manifest


def _write_mixed_pack(
    root: Path,
    plugin_id: str = "mixed-pack",
    *,
    manifest: dict | None = None,
    with_adventure: bool = True,
) -> Path:
    pack = root / plugin_id
    _write_json(pack / "plugin.json", manifest or _mixed_manifest(plugin_id))
    _write_json(pack / "config.schema.json", _config_schema())
    _write_json(pack / "content" / "rules" / "mixed_rule.json", {
        "rule_id": "mixed_rule", "rule_name": "Mixed Rule", "attributes": [],
    })
    _write_json(pack / "content" / "worlds" / "mixed_world.json", {
        "world_id": "mixed_world", "world_name": "Mixed World", "default_rule": "mixed_rule",
    })
    _write_json(pack / "content" / "lorebooks" / "mixed_book.json", {
        "id": "mixed_book", "name": "Mixed Book",
        "entries": [{"id": "e1", "name": "Place", "type": "location", "keywords": ["p"], "content": "text"}],
    })
    if with_adventure:
        shutil.copytree(ADVENTURE_FIXTURE, pack / "adventures" / "summer")
    return pack


def _enable(host: PluginHost, plugin_id: str) -> None:
    asyncio.run(host.update_config(plugin_id, {"enabled": True}))


def test_mixed_pack_installs_and_registers_every_contribution(tmp_path: Path):
    pack_root = _write_mixed_pack(tmp_path / "plugins")
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    details = host.discover()

    assert details[0]["status"] != "failed", details[0]["error"]
    _enable(host, "mixed-pack")

    assert {item["key"] for item in host.list_contributions("rule")} == {"mixed_rule"}
    assert {item["key"] for item in host.list_contributions("world_template")} == {"mixed_world"}
    assert {item["key"] for item in host.list_contributions("lorebook")} == {"mixed_book"}
    assert {item["key"] for item in host.list_contributions("adventure")} == {"lighthouse_summer"}
    assert host.plugins["mixed-pack"].adventure_package_directories == ("summer",)

    # The catalogue is the joint failure point: a V2 adventure resource lives
    # under ``adventures/`` and must not abort the whole content library.
    resources = host.list_content_resources()
    assert [row["id"] for row in resources["rule"]] == ["mixed_rule"]
    assert [row["id"] for row in resources["lorebook"]] == ["mixed_book"]
    assert [row["id"] for row in resources["adventure"]] == ["lighthouse_summer"]
    assert resources["adventure"][0]["plugin_id"] == "mixed-pack"
    assert host.load_world_template("mixed_world")["world_name"] == "Mixed World"

    module = list_modules(ModuleDependencies(plugin_host=host, adventure_registry=None))["modules"][0]
    assert module["adventure_count"] == 1
    assert module["content_counts"]["rule"] == 1
    assert module["content_counts"]["world_template"] == 1
    assert module["content_counts"]["lorebook"] == 1
    assert {"adventure", "rules", "materials"} <= set(module["capabilities"])

    # Nothing was silently dropped when the package was read.
    assert pack_root.exists()


def test_creator_build_and_install_mixed_pack(tmp_path: Path):
    pack = _write_mixed_pack(tmp_path / "source")
    probe = PluginHost(tmp_path / "probe-plugins", tmp_path / "probe-data")

    def package_checker(payload: bytes) -> list[str]:
        errors: list[str] = []

        def collect(directory: Path, manifest: dict) -> None:
            try:
                validate_module_package(manifest, directory=directory)
            except ValueError as exc:
                errors.append(str(exc))

        probe.validate_package(payload, collect)
        return errors

    store = CreatorProjectStore(tmp_path / "creator.json", package_checker=package_checker)
    project_id = store.create("alice", "Mixed")["project"]["id"]
    files = {
        path.relative_to(pack).as_posix(): path.read_text(encoding="utf-8")
        for path in pack.rglob("*") if path.is_file()
    }
    store.update("alice", project_id, expected_revision=0, files=files)

    checked = store.validate("alice", project_id)
    assert checked["ok"] is True, checked["errors"]
    assert checked["installable"] is True, checked["package_check"]
    built = store.build("alice", project_id, expected_revision=checked["revision"])
    assert built["ok"] is True, built.get("package_check")

    install_host = PluginHost(tmp_path / "installed", tmp_path / "installed-data")
    asyncio.run(install_host.install_from_zip(built["payload"], overwrite=True))
    install_host.discover()
    _enable(install_host, "mixed-pack")

    resources = install_host.list_content_resources()
    assert [row["id"] for row in resources["rule"]] == ["mixed_rule"]
    assert [row["id"] for row in resources["lorebook"]] == ["mixed_book"]
    assert [row["id"] for row in resources["adventure"]] == ["lighthouse_summer"]
    assert install_host.plugins["mixed-pack"].adventure_package_directories == ("summer",)


def test_export_manifest_keeps_data_contributions_with_adventure():
    manifest = plugin_service.build_content_pack_manifest(
        "exported-pack", "Exported", "1.0.0", "desc",
        True, True, False, has_lorebooks=True, has_adventures=True,
        adventure_directories=["summer"],
    )

    contributes = manifest["contributes"]
    assert contributes["world_templates"] == ["content/worlds/*.json"]
    assert contributes["rules"] == ["content/rules/*.json"]
    assert contributes["lorebooks"] == ["content/lorebooks/*.json"]
    # Only the adventure graph is a catalogue resource; manifest.json and the
    # per-locale files are not.
    assert contributes["adventure_resources"] == ["adventures/*/adventure.json"]
    assert manifest["adventure_packages"] == ["adventures/summer"]
    assert manifest["content_profile"] == "adventure-module"
    assert manifest["content_delivery_mode"] == "catalog"


def test_v2_resource_outside_content_dir_still_fails_closed(tmp_path: Path):
    manifest = _mixed_manifest("outside-pack", contributes={"rules": ["rules/*.json"]})
    manifest.pop("adventure_packages")
    pack = tmp_path / "plugins" / "outside-pack"
    _write_json(pack / "plugin.json", manifest)
    _write_json(pack / "config.schema.json", _config_schema())
    _write_json(pack / "rules" / "legacy_rule.json", {"rule_id": "legacy_rule", "rule_name": "R"})
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()
    _enable(host, "outside-pack")

    with pytest.raises(ValueError, match="content"):
        host.list_content_resources("rule")


def test_mixed_pack_with_missing_adventure_directory_is_rejected(tmp_path: Path):
    pack = _write_mixed_pack(tmp_path / "plugins", with_adventure=False)
    validation = validate_module_package(_mixed_manifest(), directory=pack)

    assert validation.ok is False
    assert any(blocker.startswith("adventure_package_invalid:summer") for blocker in validation.blockers)

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    details = host.discover()
    assert details[0]["status"] == "failed"
    assert host.plugins["mixed-pack"].status == "failed"


def test_legacy_single_kind_pack_keeps_its_catalog_path(tmp_path: Path):
    pack = tmp_path / "plugins" / "legacy-pack"
    _write_json(pack / "plugin.json", {
        "schema_version": 1,
        "id": "legacy-pack",
        "name": "Legacy Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "config_schema": "config.schema.json",
        "contributes": {"rules": ["rules/*.json"]},
    })
    _write_json(pack / "config.schema.json", _config_schema())
    _write_json(pack / "rules" / "legacy_rule.json", {"rule_id": "legacy_rule", "rule_name": "Legacy"})
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()
    _enable(host, "legacy-pack")

    # V1 packs may still keep resources outside ``content/``; the V2 location
    # rule must not leak into legacy packages.
    assert [row["id"] for row in host.list_content_resources("rule")["rule"]] == ["legacy_rule"]