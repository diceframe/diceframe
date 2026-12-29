"""Static checks for the synthetic ``views-demo`` example package (L4b)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.validate_content_module import validate_module
from src.plugin_host.contributions import validate_manifest_contributions
from src.webui.services.module_validation import validate_module_package

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "plugins" / "examples" / "views-demo"


def test_views_demo_manifest_and_package_validate() -> None:
    manifest = json.loads((PACK / "plugin.json").read_text(encoding="utf-8"))
    result = validate_manifest_contributions(manifest, directory=PACK)
    assert result.blockers == ()
    validation = validate_module_package(manifest, directory=PACK)
    assert validation.blockers == ()
    assert validation.views[0]["contribution_id"] == "ui"
    declared_views = validation.views[0]["views"]
    assert [v["surface"] for v in declared_views] == ["compendium_entry", "character_sheet_block"]
    assert [v["view_id"] for v in declared_views] == ["demo.relic_entry", "demo.relic_sheet"]
    assert validation.views[0]["locales"] == ["en", "zh-CN"]
    views_entry = next(e for e in manifest["declared_contributions"] if e["kind"] == "views")
    raw_templates = json.dumps(views_entry["templates"])
    assert '"button"' not in raw_templates
    assert '"inspect"' not in raw_templates


def test_views_demo_cli_report_is_ok() -> None:
    report = validate_module(PACK)
    assert report["ok"] is True, report["errors"]
    assert report["views"][0]["templates"] == ["relic_entry", "relic_sheet_card"]
    assert report["content_kinds"][0]["kind"] == "relic"


def test_views_demo_text_is_synthetic_and_has_no_html() -> None:
    for path in PACK.rglob("*"):
        if path.suffix in {".json", ".md"}:
            text = path.read_text(encoding="utf-8")
            assert "<script" not in text.lower()
            assert "javascript:" not in text.lower()
    en = json.loads((PACK / "locales" / "views" / "en.json").read_text(encoding="utf-8"))
    zh = json.loads((PACK / "locales" / "views" / "zh-CN.json").read_text(encoding="utf-8"))
    assert set(en["strings"]) == set(zh["strings"])
