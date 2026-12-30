"""L2 integration: explicit custom content kinds through the module pipeline.

Covers manifest contribution validation, ``validate_module_package`` and the
CLI report, archive reports, ``ModuleResources`` read model, the
``describe-schema --module`` CLI, docs wording and unchanged legacy behaviour.
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from scripts import content_contract as content_contract_cli
from scripts.validate_content_module import validate_module, validate_package_archive
from src.content_modules.refs import CONTENT_KINDS, ContentRefError, parse_content_ref
from src.plugin_host.contributions import (
    EXPLICIT_CONTENT_PACK_KINDS,
    validate_manifest_contributions,
)
from src.plugin_host.policy import contribution_permission_blockers, effective_plugin_permissions
from src.plugin_host.support import PLUGIN_TYPE_SUPPORT
from src.webui.services.module_validation import (
    ModulePackageError,
    assert_module_package_installable,
    validate_module_package,
)
from tests.test_module_install_hardening import (
    MODULE_ID,
    _make_api,
    _module_files,
    _zip_payload,
)

ROOT = Path(__file__).resolve().parents[1]
PACK_ID = "relic-pack"


def relic_entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "kind": "content",
        "contribution_id": "relics",
        "content_kind": "relic",
        "schema_version": 1,
        "record_id_field": "relic_id",
        "keys": ["relic_id", "name", "description", "tier", "origin_ref"],
        "required_keys": ["relic_id", "name"],
        "enums": {"tier": ["minor", "major"]},
        "ref_fields": ["origin_ref"],
        "directory": "content/relics",
    }
    entry.update(overrides)
    return entry


def write_pack(
    base: Path,
    *,
    plugin_id: str = PACK_ID,
    entries: list[dict[str, Any]] | None = None,
    records: dict[str, Any] | None = None,
    manifest_extra: dict[str, Any] | None = None,
) -> Path:
    pack = base / plugin_id
    pack.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": "Relic Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "contributes": {},
    }
    if entries is not None:
        manifest["declared_contributions"] = entries
    if manifest_extra:
        manifest.update(manifest_extra)
    (pack / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (pack / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    for relative, payload in (records or {}).items():
        target = pack / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, bytes):
            target.write_bytes(payload)
        else:
            target.write_text(json.dumps(payload), encoding="utf-8")
    return pack


DEFAULT_RECORD = {
    "relic_id": "sun_relic",
    "name": "Sun Relic",
    "description": "A warm shard.",
    "tier": "major",
    "origin_ref": "item:crown",
}


# ------------------------------------------------------- manifest + package


def test_manifest_accepts_explicit_content_contribution() -> None:
    manifest = {
        "id": PACK_ID,
        "plugin_type": "content-pack",
        "declared_contributions": [relic_entry()],
    }
    result = validate_manifest_contributions(manifest)
    assert result.blockers == ()
    assert result.trust_tier == "static"
    explicit = [item.to_dict() for item in result.contributions if item.source == "explicit"]
    assert explicit == [{
        "id": "relics", "kind": "content", "source": "explicit",
        "trust_tier": "static", "owner": "content_module",
    }]
    assert "content" in EXPLICIT_CONTENT_PACK_KINDS
    assert "mechanics.execute" not in effective_plugin_permissions(manifest)
    assert contribution_permission_blockers(manifest) == ()


def test_content_contribution_still_requires_content_pack(tmp_path: Path) -> None:
    manifest = {
        "id": "theme-pack",
        "plugin_type": "theme",
        "declared_contributions": [relic_entry()],
    }
    result = validate_manifest_contributions(manifest)
    assert "contributions_plugin_type_unsupported:theme" in result.blockers
    validation = validate_module_package(manifest, directory=tmp_path)
    assert validation.content_kinds == ()
    assert "contributions_plugin_type_unsupported:theme" in validation.blockers


def test_valid_pack_report_and_preview_expose_content_kinds(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path,
        entries=[relic_entry()],
        records={"content/relics/sun.json": DEFAULT_RECORD},
    )
    report = validate_module(pack)
    assert report["ok"] is True, report["errors"]
    assert report["errors"] == []
    assert report["content_kinds"] == [{
        "contribution_id": "relics", "kind": "relic",
        "directory": "content/relics", "records": 1,
    }]
    assert report["trust_tier"] == "static"
    assert any(
        item == {"id": "relics", "kind": "content", "source": "explicit",
                 "trust_tier": "static", "owner": "content_module"}
        for item in report["contributions"]
    )
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    validation = validate_module_package(manifest, directory=pack, require_content_pack=True)
    assert validation.ok is True
    assert validation.preview()["content_kinds"] == report["content_kinds"]
    assert_module_package_installable(validation)


def test_bad_record_blocks_the_package_with_stable_token(tmp_path: Path) -> None:
    bad = dict(DEFAULT_RECORD, surprise="nope")
    pack = write_pack(
        tmp_path,
        entries=[relic_entry()],
        records={"content/relics/sun.json": bad},
    )
    report = validate_module(pack)
    assert report["ok"] is False
    assert "content_record_unknown_field:relic.surprise" in report["errors"]
    assert report["content_kinds"] == [{
        "contribution_id": "relics", "kind": "relic",
        "directory": "content/relics", "records": 0,
    }]
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    validation = validate_module_package(manifest, directory=pack, require_content_pack=True)
    with pytest.raises(ModulePackageError) as excinfo:
        assert_module_package_installable(validation)
    assert "content_record_unknown_field:relic.surprise" in excinfo.value.blockers
    # The blocker is not duplicated between the manifest pass and the kind pass.
    assert validation.blockers.count("content_record_unknown_field:relic.surprise") == 1


def test_bad_declaration_is_reported_once_by_the_shared_validator(tmp_path: Path) -> None:
    bad_entry = relic_entry(content_kind="monster")
    pack = write_pack(tmp_path, entries=[bad_entry], records={})
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    validation = validate_module_package(manifest, directory=pack, require_content_pack=True)
    assert validation.blockers.count("content_kind_reserved:monster") == 1
    assert validation.content_kinds == ()
    report = validate_module(pack)
    assert report["ok"] is False
    assert "content_kind_reserved:monster" in report["errors"]


def test_old_content_pack_report_has_empty_content_kinds(tmp_path: Path) -> None:
    pack = write_pack(tmp_path, entries=None, records={})
    report = validate_module(pack)
    assert report["ok"] is True
    assert report["content_kinds"] == []
    assert report["errors"] == []
    assert report["contributions"] == [{
        "id": "legacy-content", "kind": "content", "source": "implicit",
        "trust_tier": "static", "owner": "content_module",
    }]


def test_archive_report_carries_content_kinds(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path,
        entries=[relic_entry()],
        records={"content/relics/sun.json": DEFAULT_RECORD},
    )
    archive = tmp_path / f"{PACK_ID}.dfplugin"
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in sorted(pack.rglob("*")):
            if path.is_file():
                bundle.write(path, f"{PACK_ID}/{path.relative_to(pack).as_posix()}")
    report = validate_package_archive(archive)
    assert report["ok"] is True, report["errors"]
    assert report["content_kinds"] == [{
        "contribution_id": "relics", "kind": "relic",
        "directory": "content/relics", "records": 1,
    }]


# --------------------------------------------------------------- resources


def _module_pack_files(*, extra_entries: list[dict[str, Any]], records: dict[str, Any]) -> dict[str, bytes]:
    files = _module_files(adventure=False, catalog=False)
    manifest = json.loads(files["plugin.json"])
    manifest["declared_contributions"] = extra_entries
    files["plugin.json"] = json.dumps(manifest).encode("utf-8")
    for relative, payload in records.items():
        files[relative] = json.dumps(payload).encode("utf-8")
    return files


@pytest.mark.asyncio
async def test_module_resources_lists_reads_and_digests_custom_kinds(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        entries = [
            relic_entry(keys=[
                "relic_id", "name", "description", "summary", "tier", "origin_ref",
            ]),
            relic_entry(
                contribution_id="bare", content_kind="bare_entry",
                record_id_field="bare_id", keys=["bare_id"], required_keys=["bare_id"],
                enums={}, ref_fields=[], directory="content/bare",
            ),
        ]
        records = {
            "content/relics/sun.json": DEFAULT_RECORD,
            "content/relics/moon.json": {
                "relic_id": "moon_relic", "name": "Moon Relic", "summary": "A cold shard.",
            },
            "content/bare/bare.json": {"bare_id": "bare"},
        }
        files = _module_pack_files(extra_entries=entries, records=records)
        await api.import_module(_zip_payload(files))
        result = api.module_resources(MODULE_ID)
        assert result["ok"] is True
        rows = [row for row in result["resources"] if row["selector"]["origin"] == "content_kind"]
        assert [row["selector"] for row in rows] == [
            {"origin": "content_kind", "contribution_id": "relics", "kind": "relic", "key": "moon_relic"},
            {"origin": "content_kind", "contribution_id": "relics", "kind": "relic", "key": "sun_relic"},
            {"origin": "content_kind", "contribution_id": "bare", "kind": "bare_entry", "key": "bare"},
        ]
        by_key = {row["selector"]["key"]: row for row in rows}
        assert by_key["sun_relic"]["kind"] == "relic"
        assert by_key["sun_relic"]["title"] == "Sun Relic"
        assert by_key["sun_relic"]["description"] == "A warm shard."
        assert by_key["moon_relic"]["description"] == "A cold shard."
        assert by_key["bare"]["title"] == "bare" and by_key["bare"]["description"] == ""
        # Existing contribution resources are still listed.
        assert any(row["selector"]["origin"] == "contribution" for row in result["resources"])

        read = api.module_resource(MODULE_ID, by_key["sun_relic"]["selector"])
        assert read["ok"] is True
        resource = read["resource"]
        assert resource["payload"] == DEFAULT_RECORD
        assert resource["readonly"] is True
        assert resource["fork_target"] == ""
        assert resource["source_digest"].startswith("sha256:")
        with pytest.raises(ValueError):
            api.module_resource(MODULE_ID, {
                "origin": "content_kind", "contribution_id": "relics",
                "kind": "relic", "key": "missing",
            })
        with pytest.raises(ValueError):
            api.module_resource(MODULE_ID, {
                "origin": "content_kind", "contribution_id": "wrong",
                "kind": "relic", "key": "sun_relic",
            })

        service = api.module_resources_service
        first_digest = service.package_digest(MODULE_ID)
        installed = host.plugins[MODULE_ID].directory / "content" / "relics" / "sun.json"
        installed.write_text(json.dumps(dict(DEFAULT_RECORD, name="Renamed")), encoding="utf-8")
        assert service.package_digest(MODULE_ID) != first_digest
        updated = [row for row in api.module_resources(MODULE_ID)["resources"]
                   if row["selector"].get("key") == "sun_relic"]
        assert updated[0]["title"] == "Renamed"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_installed_module_with_broken_custom_records_fails_loudly(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        files = _module_pack_files(
            extra_entries=[relic_entry()],
            records={"content/relics/sun.json": DEFAULT_RECORD},
        )
        await api.import_module(_zip_payload(files))
        assert api.module_resources(MODULE_ID)["ok"] is True
        installed = host.plugins[MODULE_ID].directory / "content" / "relics" / "sun.json"
        installed.write_text("{broken", encoding="utf-8")
        with pytest.raises(ValueError, match="content_record_invalid_json:relic:sun.json"):
            api.module_resources(MODULE_ID)
        with pytest.raises(ValueError):
            api.module_resources_service.package_digest(MODULE_ID)
    finally:
        store.close()


@pytest.mark.asyncio
async def test_old_pack_resources_have_no_content_kind_rows(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await api.import_module(_zip_payload(_module_files(adventure=False, catalog=False)))
        result = api.module_resources(MODULE_ID)
        assert not [row for row in result["resources"] if row["selector"]["origin"] == "content_kind"]
    finally:
        store.close()


# ------------------------------------------------------------- describe CLI


def test_describe_schema_module_prints_pack_top_level_shapes(tmp_path: Path, capsys) -> None:
    pack = write_pack(
        tmp_path,
        entries=[relic_entry()],
        records={"content/relics/sun.json": DEFAULT_RECORD},
    )
    assert content_contract_cli.main(["describe-schema", "--module", str(pack)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "contract_scope": "pack-top-level-shape",
        "plugin_id": PACK_ID,
        "kinds": {
            "relic": {
                "owner_runtime": f"pack:{PACK_ID}",
                "support_level": "supported",
                "schema_version": 1,
                "record_id_field": "relic_id",
                "keys": ["description", "name", "origin_ref", "relic_id", "tier"],
                "required_keys": ["name", "relic_id"],
                "enums": {"tier": ["major", "minor"]},
                "ref_fields": ["origin_ref"],
                "base_allowed": False,
            },
        },
    }
    assert content_contract_cli.main(["describe-schema", "--module", str(pack), "relic"]) == 0
    filtered = json.loads(capsys.readouterr().out)
    assert list(filtered["kinds"]) == ["relic"]
    assert content_contract_cli.main(["describe-schema", "--module", str(pack), "nope"]) == 1
    assert "unknown kind: nope" in capsys.readouterr().err


def test_describe_schema_module_rejects_bad_pack_and_write_combo(tmp_path: Path, capsys) -> None:
    pack = write_pack(tmp_path, entries=[relic_entry()], records={})
    assert content_contract_cli.main(["describe-schema", "--module", str(pack), "--write"]) == 1
    assert "mutually exclusive" in capsys.readouterr().err
    assert content_contract_cli.main(["describe-schema", "--module", str(tmp_path / "missing")]) == 1
    assert "missing plugin.json" in capsys.readouterr().err

    broken = write_pack(
        tmp_path / "broken-root",
        entries=[relic_entry()],
        records={"content/relics/sun.json": dict(DEFAULT_RECORD, surprise=1)},
    )
    assert content_contract_cli.main(["describe-schema", "--module", str(broken)]) == 1
    err = capsys.readouterr().err
    assert "content_record_unknown_field:relic.surprise" in err

    invalid_json = tmp_path / "invalid-json" / "bad-pack"
    invalid_json.mkdir(parents=True)
    (invalid_json / "plugin.json").write_text("{bad", encoding="utf-8")
    assert content_contract_cli.main(["describe-schema", "--module", str(invalid_json)]) == 1
    assert "invalid plugin.json" in capsys.readouterr().err


# ------------------------------------------------------- guardrails / docs


def test_no_runtime_widening_or_new_dependencies() -> None:
    assert set(PLUGIN_TYPE_SUPPORT) == {
        "bot-extension", "channel-adapter", "content-pack", "import-export", "provider",
        "ruleset-runtime", "theme", "tool", "voice-pack",
    }
    assert "relic" not in CONTENT_KINDS
    with pytest.raises(ContentRefError):
        parse_content_ref("relic:sun_relic", default_source=f"module:{PACK_ID}")
    source = (ROOT / "src" / "content_modules" / "custom_kinds.py").read_text(encoding="utf-8")
    assert "wasmtime" not in source and "import subprocess" not in source
    assert "src.rulesets" not in source and "src.webui" not in source


@pytest.mark.parametrize("name, needle", [
    ("EXTENDING_CN.md", "不执行任何机制"),
    ("EXTENDING_EN.md", "executes no mechanics"),
])
def test_extending_docs_describe_custom_kinds_honestly(name: str, needle: str) -> None:
    text = (ROOT / "docs" / "plugins" / name).read_text(encoding="utf-8")
    item = next(section for section in text.split("\n### ") if 'kind: "content"' in section.splitlines()[0])
    assert "kind: \"content\"" in item
    assert "describe-schema --module" in item
    assert needle in item
    assert "ref_fields" in item and "256 KiB" in item
