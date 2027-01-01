"""T07 PR-2: D&D item catalog ``value_gp`` + Plan ``catalogs.items`` pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from df_import_fixture import build_sample, sample_plan
from src.content_modules.kind_contracts import kind_contract
from src.rulesets.builtin import build_default_ruleset_registry
from tools.df_import.build import _has_catalogs, render_plugin_files
from tools.df_import.doctor import doctor
from tools.df_import.plan import check_plan, normalize_plan

_OWNER_RUNTIME = "core:dnd2024"


@pytest.fixture(scope="module", autouse=True)
def _ensure_kind_contracts_registered() -> None:
    # Neutral registry builder triggers built-in ruleset kind registration
    # without importing src.rulesets.dnd2024 directly in a core-owned test.
    build_default_ruleset_registry()


def _item_validator() -> Any:
    contract = kind_contract("item", owner_runtime=_OWNER_RUNTIME)
    assert contract.validator is not None
    return contract.validator


def _base_item(**overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "item_id": "sun_pendant",
        "name": "Sun Pendant",
        "category": "treasure",
        "description": "A heavy gold sun medallion.",
        "value_gp": 250,
    }
    item.update(overrides)
    return item


def _blocker_codes(plan: dict[str, Any]) -> set[str]:
    return {
        item["code"]
        for item in check_plan(plan)
        if item.get("severity") == "blocker"
    }


def test_item_contract_declares_value_gp_optional_and_patchable() -> None:
    contract = kind_contract("item", owner_runtime=_OWNER_RUNTIME)
    assert "value_gp" in contract.keys
    assert "value_gp" not in contract.required_keys
    assert contract.composition is not None
    assert "value_gp" in contract.composition.patch_fields


@pytest.mark.parametrize(
    "raw_value",
    [0, 1, 12.5, 0.25, 1_000_000_000],
)
def test_validate_item_record_accepts_non_negative_finite_value_gp(raw_value: float) -> None:
    validate = _item_validator()
    record = validate(_base_item(value_gp=raw_value))
    assert record["value_gp"] == raw_value
    # Plan-only metadata never leaks through the rule contract validator.
    assert "source_pages" not in record


@pytest.mark.parametrize("raw_item", [_base_item(value_gp=None), {k: v for k, v in _base_item().items() if k != "value_gp"}])
def test_validate_item_record_omits_missing_or_none_value_gp(raw_item: dict[str, Any]) -> None:
    validate = _item_validator()
    record = validate(raw_item)
    assert "value_gp" not in record


@pytest.mark.parametrize(
    "bad_value",
    [-1, -0.5, True, False, "25", 1_000_000_001, float("nan"), float("inf"), float("-inf"), []],
)
def test_validate_item_record_rejects_invalid_value_gp(bad_value: Any) -> None:
    validate = _item_validator()
    with pytest.raises(Exception) as caught:
        validate(_base_item(value_gp=bad_value))
    exc = caught.value
    assert getattr(exc, "code", "") != ""
    assert "value_gp" in str(exc)


def test_item_catalog_survives_build_and_doctor_catalog_loader(tmp_path: Path) -> None:
    plan = sample_plan()
    plugin_id = str(plan["module"]["plugin_id"])
    plan["catalogs"]["items"] = [
        _base_item(source_pages=[3, 4]),
        {
            "item_id": "silvered_blade",
            "name": "Silvered Blade",
            "category": "equipment",
            "description": "Alchemically silvered longsword.",
            "ruleset_item_ref": "item:longsword",
            "value_gp": 75,
        },
        {
            "item_id": "mystery_relic",
            "name": "Mystery Relic",
            "category": "treasure",
            "value_gp": None,
        },
    ]
    assert _blocker_codes(plan) == set()

    build_dir = build_sample(tmp_path, plan)
    items_file = build_dir / "packs" / "dnd2024" / "items.json"
    assert items_file.is_file()
    records = json.loads(items_file.read_text(encoding="utf-8"))
    assert [row["item_id"] for row in records] == [
        "sun_pendant", "silvered_blade", "mystery_relic",
    ]
    for row in records:
        assert row["kind"] == "item"
        assert row["source_ref"] == f"module:{plugin_id}"
        assert "source_pages" not in row

    assert records[0]["value_gp"] == 250
    assert "ruleset_item_ref" not in records[0]
    assert records[1]["value_gp"] == 75
    assert records[1]["ruleset_item_ref"] == "item:longsword"
    assert "value_gp" not in records[2]

    manifest = json.loads((build_dir / "plugin.json").read_text(encoding="utf-8"))
    assert "packs/dnd2024" in manifest.get("ruleset_catalogs", [])

    # doctor runs load_catalog_dir + validate_catalog_source on packs/dnd2024.
    work_root = (tmp_path / "work").resolve()
    report = doctor(plan, build_dir, work_root=work_root, run_smoke_checks=False)
    assert report["checks"]["package"] is True, report["issues"]
    assert report["checks"]["catalog_contract"] is True, report["issues"]
    assert report["ok"] is True, report["issues"]

    # Item catalog records never get mixed into lorebook entries.
    lorebook_files = list((build_dir / "content" / "lorebooks").glob("*.json"))
    assert lorebook_files
    lorebook_text = "\n".join(path.read_text(encoding="utf-8") for path in lorebook_files)
    assert "Sun Pendant" not in lorebook_text
    assert "sun_pendant" not in lorebook_text


def test_items_only_catalog_builds_manifest_and_skips_empty_items_file() -> None:
    assert _has_catalogs({"items": [_base_item()]}) is True
    assert _has_catalogs({"monsters": [], "encounters": [], "npcs": [], "items": []}) is False

    only_items = sample_plan()
    only_items["catalogs"]["monsters"] = []
    only_items["catalogs"]["npcs"] = []
    only_items["catalogs"]["encounters"] = []
    only_items["catalogs"]["items"] = [_base_item()]
    files = render_plugin_files(only_items)
    assert "packs/dnd2024/items.json" in files
    items_payload = files["packs/dnd2024/items.json"]
    assert len(items_payload) == 1 and items_payload[0]["kind"] == "item"
    assert files["plugin.json"].get("ruleset_catalogs") == ["packs/dnd2024"]

    empty_plan = sample_plan()
    assert "items" in normalize_plan(empty_plan)["catalogs"]
    empty_files = render_plugin_files(empty_plan)
    assert "packs/dnd2024/items.json" not in empty_files


@pytest.mark.parametrize(
    "records,expected_code",
    [
        ([_base_item(item_id="Bad ID")], "plan_id_rule_invalid"),
        ([_base_item(item_id="a" * 65)], "plan_id_rule_invalid"),
        ([_base_item(item_id=123)], "plan_field_invalid"),
        ([_base_item(category="weapon")], "plan_field_invalid"),
        ([_base_item(ruleset_item_ref="longsword")], "plan_field_invalid"),
        ([_base_item(value_gp=-1)], "plan_field_invalid"),
        ([_base_item(value_gp=True)], "plan_field_invalid"),
        ([_base_item(value_gp="25")], "plan_field_invalid"),
        ([_base_item(tier=1)], "plan_unknown_field"),
        ([_base_item(type="item")], "plan_unknown_field"),
        ([_base_item(visibility="gm")], "plan_unknown_field"),
        ([_base_item(source_ref="module:spoofed")], "plan_unknown_field"),
        ([_base_item(), _base_item(name="Duplicate Sun")], "plan_duplicate_id"),
        ([_base_item(item_id="")], "plan_field_invalid"),
        (["not-an-object"], "plan_field_invalid"),
    ],
)
def test_plan_check_rejects_invalid_item_entries(records: list[Any], expected_code: str) -> None:
    plan = sample_plan()
    plan["catalogs"]["items"] = records
    assert expected_code in _blocker_codes(plan)


def test_plan_check_rejects_non_list_items_and_unknown_catalogs_key() -> None:
    plan = sample_plan()
    plan["catalogs"]["items"] = {"item_id": "sun_pendant"}
    assert "plan_field_invalid" in _blocker_codes(plan)

    plan = sample_plan()
    plan["catalogs"]["loot"] = []
    assert "plan_unknown_field" in _blocker_codes(plan)
