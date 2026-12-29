"""L5b2-B: DND runtime consumption of L5b composed catalogs (core:srd replacement).

Covers the six acceptance cases on the B task card plus restart consistency.
"""
from __future__ import annotations

from copy import deepcopy
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.rulesets.dnd2024.content.catalog import CATALOG_KINDS, core_catalog_sources
from src.webui import content_sources
from tests.test_module_install_hardening import _make_api, _zip_payload

RULESET_REQ = [{"id": "core:dnd2024", "minimum_version": 1}]
CORE_SRD = {"source_kind": "core", "source_id": "srd"}


def _monster(monster_id: str, name: str, hp: int, source_label: str) -> dict[str, Any]:
    return {
        "kind": "monster", "profile_id": monster_id, "name": name,
        "source_ref": source_label, "hp": hp, "armor_class": 12,
        "speed": 30, "speeds": {"walk": 30}, "cr": "1/4", "size": "small",
        "abilities": {"str": 6, "dex": 14, "con": 10, "int": 3, "wis": 12, "cha": 3},
        "attacks": [{"id": "bite", "damage": "1d4+1", "attack_bonus": 4}],
    }


def _item(item_id: str, source_label: str) -> dict[str, Any]:
    return {
        "kind": "item", "item_id": item_id, "name": "Brass Key",
        "source_ref": source_label, "category": "key_item", "description": "Original key desc",
    }


def _source_pack() -> dict[str, bytes]:
    label = "module:src-mod"
    manifest = {
        "schema_version": 1, "id": "src-mod", "name": "Source Module", "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog", "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": deepcopy(RULESET_REQ)},
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        "packs/dnd2024/monsters.json": json.dumps(_monster("baboon", "Module Baboon", 42, label)).encode("utf-8"),
        "packs/dnd2024/items.json": json.dumps(_item("brass_key", label)).encode("utf-8"),
    }


def _patch_pack(*, with_custom_kind: bool = True, core_hp: int = 77) -> dict[str, bytes]:
    contributions: list[dict[str, Any]] = []
    files: dict[str, bytes] = {}
    if with_custom_kind:
        contributions.append({
            "kind": "content", "contribution_id": "relic_decl", "content_kind": "relic_seed",
            "record_id_field": "relic_id", "keys": ["relic_id", "tier"], "required_keys": ["relic_id", "tier"],
            "composition": {"patch_fields": ["tier"], "patch_operations": ["set"]},
            "directory": "data/relics",
        })
        files["data/relics/r1.json"] = json.dumps({"relic_id": "r1", "tier": 1}).encode("utf-8")
    contributions.append({
        "kind": "definition_patch", "contribution_id": "balance_patch",
        "target": {"scope": "ruleset", "runtime_id": "core:dnd2024", "minimum_runtime_version": 1},
        "patches": [
            {
                "patch_id": "core_hp", "target_ref": {**CORE_SRD, "kind": "monster", "id": "baboon"},
                "operations": [{"op": "set", "field": "hp", "value": core_hp}],
                "expected": {"schema_version": 1},
            },
            {
                "patch_id": "item_desc",
                "target_ref": {"source_kind": "module", "source_id": "src-mod", "kind": "item", "id": "brass_key"},
                "operations": [{"op": "set", "field": "description", "value": "Patched key desc"}],
                "expected": {"schema_version": 1},
            },
        ],
    })
    manifest = {
        "schema_version": 1, "id": "patch-mod", "name": "Patch Mod", "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog", "declared_contributions": contributions,
        "requires": {"rulesets": deepcopy(RULESET_REQ), "plugins": [{"id": "src-mod", "minimum_version": "1.0"}]},
    }
    files["plugin.json"] = json.dumps(manifest).encode("utf-8")
    files["config.schema.json"] = json.dumps({
        "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
    }).encode("utf-8")
    return files


async def _install_enabled(api: Any, files: dict[str, bytes], pid: str) -> None:
    res = await api.import_module(_zip_payload(files, pid))
    assert res.get("ok", True) is not False, res
    enabled = await api.update_plugin_config(pid, {"enabled": True})
    assert enabled.get("ok") is True, enabled


def _inst(owning: str = "src-mod") -> SimpleNamespace:
    return SimpleNamespace(language="en", adventure_binding={"source_kind": "plugin", "source_id": owning})


def _values(cat: Any) -> tuple[Any, Any]:
    core_baboon = cat.resolve_ref({"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "baboon"}, default_source="core:srd")
    item = cat.resolve_ref({"source_kind": "module", "source_id": "src-mod", "kind": "item", "id": "brass_key"}, default_source="module:src-mod")
    return (core_baboon or {}).get("hp"), (item or {}).get("description")


@pytest.mark.asyncio
async def test_legacy_packs_without_l5b_use_exact_legacy_path(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _source_pack(), "src-mod")
        runtimes = list(host.plugins.values())
        ms, core = content_sources.composed_catalog_sources(runtimes, ruleset_registry=api._ruleset_registry)
        assert core is None
        assert ms == content_sources.load_module_catalogs(runtimes)
        expected_labels = [s.label for s in core_catalog_sources()]
        web_labels = [s.label for s in api.module_catalog().sources()]
        assert web_labels == sorted(expected_labels + ["module:src-mod"], key=lambda label: (label.startswith("module:") is False, label))
        rt = api._ruleset_registry.get("core:dnd2024")
        assert _values(rt.content_catalog(_inst())) == (3, "Original key desc")
        assert _values(api.module_catalog()) == (3, "Original key desc")
    finally:
        store.close()


@pytest.mark.asyncio
async def test_enabled_patch_pack_applies_everywhere_and_survives_restart(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    data_dir = tmp_path / "data"
    api, host, store = _make_api(data_dir)
    try:
        await _install_enabled(api, _source_pack(), "src-mod")
        await _install_enabled(api, _patch_pack(), "patch-mod")
        with caplog.at_level(logging.WARNING):
            web_cat = api.module_catalog()
            dnd_rt = api._ruleset_registry.get("core:dnd2024")
            rt_cat = dnd_rt.content_catalog(_inst())
        assert _values(web_cat) == (77, "Patched key desc"), _values(web_cat)
        assert _values(rt_cat) == (77, "Patched key desc"), _values(rt_cat)
        labels = [s.label for s in rt_cat.sources()]
        assert labels.count("core:srd") == 1
        assert labels.index("module:src-mod") < labels.index("core:srd")
        assert not [r.getMessage() for r in caplog.records if "duplicate ref" in r.getMessage() or "L5b runtime composition" in r.getMessage()]
    finally:
        store.close()

    api2, host2, store2 = _make_api(data_dir)
    try:
        host2.discover()
        assert api2._ruleset_registry.get("core:dnd2024").content_catalog(_inst()) is not None
        assert _values(api2._ruleset_registry.get("core:dnd2024").content_catalog(_inst())) == (77, "Patched key desc")
        assert _values(api2.module_catalog()) == (77, "Patched key desc")
    finally:
        store2.close()


@pytest.mark.asyncio
async def test_owning_module_priority_preserved_over_composed_core_srd(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _source_pack(), "src-mod")
        await _install_enabled(api, _patch_pack(), "patch-mod")
        cat = api._ruleset_registry.get("core:dnd2024").content_catalog(_inst("src-mod"))
        assert cat.records_for("monster")["baboon"]["hp"] == 42
        assert cat.records_for("monster")["baboon"]["name"] == "Module Baboon"
        assert _values(cat)[0] == 77
    finally:
        store.close()


@pytest.mark.asyncio
async def test_disable_and_uninstall_restore_originals_and_disk_untouched(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _source_pack(), "src-mod")
        await _install_enabled(api, _patch_pack(), "patch-mod")
        src_dir = Path(host.plugins["src-mod"].directory)
        before = {p.relative_to(src_dir).as_posix(): p.read_bytes() for p in src_dir.rglob("*.json") if p.name != "plugin.json"}
        rt = api._ruleset_registry.get("core:dnd2024")
        assert _values(api.module_catalog()) == (77, "Patched key desc")

        await api.update_plugin_config("patch-mod", {"enabled": False})
        assert _values(api.module_catalog()) == (3, "Original key desc")
        assert _values(rt.content_catalog(_inst())) == (3, "Original key desc")

        await api.update_plugin_config("patch-mod", {"enabled": True})
        assert _values(api.module_catalog()) == (77, "Patched key desc")
        un = await api.uninstall_plugin("patch-mod")
        assert un.get("ok", True) is not False, un
        assert _values(api.module_catalog()) == (3, "Original key desc")
        assert _values(rt.content_catalog(_inst())) == (3, "Original key desc")

        after = {p.relative_to(src_dir).as_posix(): p.read_bytes() for p in src_dir.rglob("*.json") if p.name != "plugin.json"}
        assert before == after
    finally:
        store.close()


@pytest.mark.asyncio
async def test_tampered_patch_pack_disk_file_warns_and_falls_back(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _source_pack(), "src-mod")
        await _install_enabled(api, _patch_pack(), "patch-mod")
        assert _values(api.module_catalog()) == (77, "Patched key desc")
        tampered = Path(host.plugins["patch-mod"].directory) / "data" / "relics" / "r1.json"
        tampered.write_bytes(b'{"relic_id": "r1", "tier": 999, "unknown_bad_key": 1')
        with caplog.at_level(logging.WARNING):
            web_cat = api.module_catalog()
            rt_cat = api._ruleset_registry.get("core:dnd2024").content_catalog(_inst())
        assert _values(web_cat) == (3, "Original key desc")
        assert _values(rt_cat) == (3, "Original key desc")
        assert any("L5b runtime composition" in r.getMessage() for r in caplog.records), [r.getMessage() for r in caplog.records]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_custom_kind_never_enters_dnd_catalog(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _source_pack(), "src-mod")
        await _install_enabled(api, _patch_pack(), "patch-mod")
        ms, core = content_sources.composed_catalog_sources(list(host.plugins.values()), ruleset_registry=api._ruleset_registry)
        assert core is not None
        assert all(not label.startswith("core:") for label, _ in ms)
        assert all(label == "core:srd" for label, _ in core)
        for _, nested in [*ms, *core]:
            assert set(nested) <= set(CATALOG_KINDS)
            assert "relic_seed" not in nested
        for cat in (api.module_catalog(), api._ruleset_registry.get("core:dnd2024").content_catalog(_inst())):
            for src in cat.sources():
                assert all(kind in CATALOG_KINDS for kind, _ in src.records)
    finally:
        store.close()



@pytest.mark.asyncio
async def test_legacy_source_update_preserves_patch_target(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _source_pack(), "src-mod")
        await _install_enabled(api, _patch_pack(), "patch-mod")

        changed = _source_pack()
        manifest = json.loads(changed["plugin.json"])
        manifest["version"] = "1.0.1"
        changed["plugin.json"] = json.dumps(manifest).encode()
        path = "packs/dnd2024/items.json"
        changed[path] = json.dumps(_item("iron_key", "module:src-mod")).encode()
        archive = _zip_payload(changed, "src-mod")
        report = api.preview_module_import(archive)
        assert any("definition_patch_target_missing" in token for token in report["blockers"])
        with pytest.raises(ValueError, match="definition_patch_target_missing"):
            await api.import_module(archive, overwrite=True)
        assert host.plugins["src-mod"].manifest["version"] == "1.0.0"
        assert _values(api.module_catalog()) == (77, "Patched key desc")
    finally:
        store.close()


@pytest.mark.asyncio
async def test_host_only_composition_keeps_dnd_catalog(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _source_pack(), "src-mod")
        before = _values(api.module_catalog())
        pack = _patch_pack()
        manifest = json.loads(pack["plugin.json"])
        manifest["declared_contributions"] = manifest["declared_contributions"][:1]
        manifest["declared_contributions"][0]["target"] = {"scope": "host"}
        manifest["requires"] = {"rulesets": RULESET_REQ}
        pack["plugin.json"] = json.dumps(manifest).encode()
        await _install_enabled(api, pack, "patch-mod")
        assert _values(api.module_catalog()) == before
        runtime = api._ruleset_registry.get("core:dnd2024")
        assert _values(runtime.content_catalog(_inst())) == before
    finally:
        store.close()


def test_offline_core_patch_uses_builtin_sources(tmp_path: Path) -> None:
    from scripts.validate_content_module import validate_module

    pack = _patch_pack(with_custom_kind=False)
    manifest = json.loads(pack["plugin.json"])
    manifest["declared_contributions"][0]["patches"] = manifest["declared_contributions"][0]["patches"][:1]
    manifest["requires"] = {"rulesets": RULESET_REQ}
    pack["plugin.json"] = json.dumps(manifest).encode()
    root = tmp_path / "patch-mod"
    for name, data in pack.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    report = validate_module(root)
    assert report["ok"], report["errors"]
