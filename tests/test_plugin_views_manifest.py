"""Declarative views manifest validation, report, CLI and guard tests (L4a)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from scripts import content_contract as content_contract_cli
from scripts.validate_content_module import validate_module
from src.plugin_host.contributions import (
    CONTRIBUTION_TYPES,
    validate_manifest_contributions,
)
from src.plugin_host.policy import contribution_permission_blockers, effective_plugin_permissions
from src.plugin_host.theme_contract import THEME_COPY_LOCALES  # noqa: F401 - import smoke
from src.plugin_host.views import (
    VIEW_DIAGNOSTICS,
    VIEW_TEXT_FORBIDDEN_PATTERN,
    VIEWS_CONTRIBUTION_FIELDS,
    parse_views_contributions,
)
from src.webui.services.module_validation import validate_module_package

ROOT = Path(__file__).resolve().parents[1]


def content_entry(**overrides) -> dict:
    entry = {
        "kind": "content",
        "contribution_id": "relics",
        "content_kind": "relic",
        "record_id_field": "id",
        "keys": ["id", "name", "rarity"],
        "required_keys": ["id", "name"],
        "directory": "content/relics",
    }
    entry.update(overrides)
    return entry


def views_entry(**overrides) -> dict:
    entry = {
        "kind": "views",
        "contribution_id": "ui",
        "templates": {
            "relic_entry": {
                "component": "card",
                "title": {"$t": "view.relic.title"},
                "children": [
                    {"component": "text", "text": {"$ref": "record.name"}},
                    {"component": "badge", "label": {"$ref": "record.rarity"}},
                ],
            },
        },
        "views": [
            {
                "view_id": "demo.relic_entry",
                "surface": "compendium_entry",
                "target": {"kind": "pack:demo:relic"},
                "template": "relic_entry",
            },
        ],
    }
    entry.update(overrides)
    return entry


def pack_manifest(*entries: dict, **extra) -> dict:
    manifest = {
        "schema_version": 1,
        "id": "demo",
        "plugin_type": "content-pack",
        "declared_contributions": list(entries),
    }
    manifest.update(extra)
    return manifest


def write_pack(base: Path, *, entries: list[dict], files: dict[str, object] | None = None) -> Path:
    pack = base / "demo"
    pack.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 1,
        "id": "demo",
        "name": "Demo Views Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "contributes": {},
        "declared_contributions": entries,
    }
    (pack / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (pack / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    for relative, payload in (files or {}).items():
        target = pack / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, str):
            target.write_text(payload, encoding="utf-8")
        else:
            target.write_text(json.dumps(payload), encoding="utf-8")
    return pack


def test_views_registry_descriptor_is_supported_static() -> None:
    descriptor = CONTRIBUTION_TYPES["views"]
    assert descriptor.support == "supported"
    assert descriptor.trust_tier == "static"
    assert descriptor.owner == "view"
    assert descriptor.validator == "views_manifest"
    assert descriptor.inferred_permissions == ()


def test_valid_views_manifest_and_trust_are_unchanged() -> None:
    manifest = pack_manifest(content_entry(), views_entry())
    result = validate_manifest_contributions(manifest)
    assert result.blockers == ()
    assert result.trust_tier == "static"
    explicit = [item.to_dict() for item in result.contributions if item.source == "explicit"]
    assert explicit == [
        {"id": "relics", "kind": "content", "source": "explicit", "trust_tier": "static", "owner": "content_module"},
        {"id": "ui", "kind": "views", "source": "explicit", "trust_tier": "static", "owner": "view"},
    ]
    assert "mechanics.execute" not in effective_plugin_permissions(manifest)
    assert contribution_permission_blockers(manifest) == ()
    assert set(VIEWS_CONTRIBUTION_FIELDS) == {"kind", "contribution_id", "templates", "views"}


def test_views_contribution_rejects_bad_shapes() -> None:
    cases = [
        (views_entry(templates={}), "views_field_unknown:templates"),
        (views_entry(templates="nope"), "views_field_unknown:templates"),
        (views_entry(views=[]), "views_field_unknown:views"),
        (views_entry(views={}), "views_field_unknown:views"),
        (views_entry(extra=1), "views_field_unknown:extra"),
    ]
    for entry, expected in cases:
        result = validate_manifest_contributions(pack_manifest(entry))
        assert expected in result.blockers, (entry, result.blockers)


def test_views_binding_fields_and_limits() -> None:
    base = views_entry()
    base["views"] = [
        base["views"][0],
        {**base["views"][0], "view_id": "Bad Id"},
        {**base["views"][0], "view_id": "demo.other", "surface": "banner"},
        {**base["views"][0], "view_id": "demo.other2", "target": {"kind": "pack:demo:ghost"}},
        {**base["views"][0], "view_id": "demo.other3", "target": {"kind": "pack:other:relic"}},
        {**base["views"][0], "view_id": "demo.other4", "template": "nope"},
        {**base["views"][0], "view_id": "demo.other5", "visibility": "party"},
        {**base["views"][0], "view_id": "demo.other6", "order": 101},
        {**base["views"][0], "view_id": "demo.other7", "extra": True},
        {**base["views"][0], "view_id": "demo.relic_entry"},
    ]
    blockers = validate_manifest_contributions(pack_manifest(content_entry(), base)).blockers
    assert "views_id_invalid:Bad Id" in blockers
    assert "views_surface_unknown:banner" in blockers
    assert "views_target_kind_unknown:pack:demo:ghost" in blockers
    assert "views_target_kind_unknown:pack:other:relic" in blockers
    assert "views_template_missing:nope" in blockers
    assert "views_visibility_invalid:party" in blockers
    assert "views_order_invalid:101" in blockers
    assert "views_field_unknown:extra" in blockers
    assert "views_id_duplicate:demo.relic_entry" in blockers


def test_builtin_target_kind_is_accepted() -> None:
    entry = views_entry(views=[{
        "view_id": "demo.item_card",
        "surface": "item_card",
        "target": {"kind": "item"},
        "template": "relic_entry",
    }])
    result = validate_manifest_contributions(pack_manifest(entry))
    assert result.blockers == ()


def test_template_and_binding_limits() -> None:
    many_templates = {
        f"t{index}": {"component": "text", "text": "x"} for index in range(33)
    }
    blockers = validate_manifest_contributions(pack_manifest(
        views_entry(templates=many_templates),
    )).blockers
    assert any(item.startswith("views_limit_exceeded:templates") for item in blockers)
    many_views = [
        {
            "view_id": f"demo.v{index}",
            "surface": "compendium_entry",
            "target": {"kind": "item"},
            "template": "relic_entry",
        }
        for index in range(65)
    ]
    blockers = validate_manifest_contributions(pack_manifest(
        views_entry(views=many_views),
    )).blockers
    assert any(item.startswith("views_limit_exceeded:views") for item in blockers)


def test_action_binding_requires_declared_mechanics_contribution() -> None:
    template = {
        "component": "button",
        "label": "Activate",
        "action": {"type": "mechanics.action", "action": "module:demo:ui.activate"},
    }
    entry = views_entry(templates={"entry": template}, views=[{
        "view_id": "demo.entry", "surface": "compendium_entry",
        "target": {"kind": "item"}, "template": "entry",
    }])
    blockers = validate_manifest_contributions(pack_manifest(entry)).blockers
    assert "view_action_invalid:button.action" in blockers


def test_views_locale_files_are_validated_with_directory(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path,
        entries=[content_entry(), views_entry()],
        files={
            "content/relics/sun.json": {"id": "sun", "name": "Sun", "rarity": "rare"},
            "locales/views/en.json": {
                "locale_schema_version": 1,
                "locale": "en",
                "strings": {"view.relic.title": "Relic"},
            },
        },
    )
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    assert validate_manifest_contributions(manifest, directory=pack).blockers == ()
    (pack / "locales" / "views" / "en.json").write_text(
        json.dumps({
            "locale_schema_version": 1,
            "locale": "en",
            "strings": {"view.relic.title": "<script>x</script>"},
        }),
        encoding="utf-8",
    )
    blockers = validate_manifest_contributions(manifest, directory=pack).blockers
    assert any(item.startswith("views_locale_invalid:") for item in blockers)


def test_module_validation_report_exposes_views_additively(tmp_path: Path) -> None:
    pack = write_pack(
        tmp_path,
        entries=[content_entry(), views_entry()],
        files={"content/relics/sun.json": {"id": "sun", "name": "Sun", "rarity": "rare"}},
    )
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    validation = validate_module_package(manifest, directory=pack)
    assert validation.blockers == ()
    assert validation.views == ({
        "contribution_id": "ui",
        "views": [{
            "view_id": "demo.relic_entry",
            "surface": "compendium_entry",
            "target_kind": "pack:demo:relic",
            "template": "relic_entry",
            "visibility": "player",
            "order": 0,
        }],
        "templates": ["relic_entry"],
        "locales": [],
    },)
    assert validation.preview()["views"] == [dict(item) for item in validation.views]
    report = validate_module(pack)
    assert report["ok"] is True
    assert report["views"] == validation.preview()["views"]


def test_legacy_pack_report_has_empty_views(tmp_path: Path) -> None:
    pack = tmp_path / "legacy"
    pack.mkdir()
    (pack / "plugin.json").write_text(json.dumps({
        "schema_version": 1,
        "id": "legacy",
        "name": "Legacy",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "contributes": {},
    }), encoding="utf-8")
    (pack / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    validation = validate_module_package(manifest, directory=pack)
    assert validation.views == ()
    assert validation.preview()["views"] == []
    report = validate_module(pack)
    assert report["views"] == []


def test_describe_views_cli_prints_vocabulary_and_pack(tmp_path: Path, capsys) -> None:
    assert content_contract_cli.main(["describe-views"]) == 0
    vocabulary = json.loads(capsys.readouterr().out)
    assert vocabulary["contract_scope"] == "declarative-views-v1"
    assert len(vocabulary["components"]) == 11
    assert len(vocabulary["surfaces"]) == 8
    assert vocabulary["diagnostics"] == list(VIEW_DIAGNOSTICS)

    pack = write_pack(
        tmp_path,
        entries=[content_entry(), views_entry()],
        files={"content/relics/sun.json": {"id": "sun", "name": "Sun", "rarity": "rare"}},
    )
    assert content_contract_cli.main(["describe-views", "--module", str(pack)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["contract_scope"] == "pack-views"
    assert payload["plugin_id"] == "demo"
    assert payload["views"][0]["views"][0]["surface"] == "compendium_entry"

    bad = write_pack(tmp_path / "bad", entries=[views_entry(views=[])])
    assert content_contract_cli.main(["describe-views", "--module", str(bad)]) == 1
    assert "describe-views blockers" in capsys.readouterr().err


def test_views_conformance_cli_passes_all_fixtures(capsys) -> None:
    assert content_contract_cli.main(["views-conformance", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["total"] >= 16
    assert report["passed"] == report["total"]
    assert report["failures"] == []


def test_views_diagnostics_guard_registered_codes() -> None:
    files = list((ROOT / "src" / "plugin_host" / "views").glob("*.py"))
    files.append(ROOT / "src" / "webui" / "services" / "view_projection.py")
    referenced: set[str] = set()
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name not in {"view_code", "view_diagnostic", "add"}:
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value.startswith(("view_", "views_")):
                base = first.value.split(":", 1)[0]
                assert base in VIEW_DIAGNOSTICS, (path.name, first.value)
                referenced.add(base)
    missing = set(VIEW_DIAGNOSTICS) - referenced - {"view_render_fallback"}
    assert missing == set()


def test_views_package_is_neutral_and_shares_theme_forbidden_pattern() -> None:
    import src.plugin_host.theme_contract as theme_contract

    theme_pattern = getattr(
        theme_contract,
        "THEME_COPY_FORBIDDEN_PATTERN",
        getattr(theme_contract, "_THEME_COPY_FORBIDDEN_PATTERN"),
    )
    assert VIEW_TEXT_FORBIDDEN_PATTERN.pattern == theme_pattern.pattern
    for path in (ROOT / "src" / "plugin_host" / "views").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imports: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")
        joined = " ".join(imports)
        assert "rulesets" not in joined, path.name
        assert "webui" not in joined, path.name
        assert "wasmtime" not in joined, path.name


def test_parse_views_contributions_reports_bindings() -> None:
    manifest = pack_manifest(content_entry(), views_entry())
    validation = parse_views_contributions(manifest)
    assert validation.blockers == ()
    assert len(validation.contributions) == 1
    contribution = validation.contributions[0]
    assert contribution.contribution_id == "ui"
    assert contribution.bindings[0].view_id == "demo.relic_entry"
    assert contribution.bindings[0].visibility == "player"
