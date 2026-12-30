"""C5 Slices B1+B2: contracts and catalog loading for the 6 growth prototype kinds.

B1 registers KindContracts, validators and schema exports; B2 additionally wires
``catalog._VALIDATORS`` and shared growth projection so loaded packages reach the
runtime derived bundle.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import src.rulesets.dnd2024  # noqa: F401 - register kind contracts
from src.content_modules.kind_contracts import kind_contract
from src.rulesets.dnd2024.content.catalog import CatalogLoadError, load_catalog_dir
from src.rulesets.dnd2024.content.contracts import CatalogContractError
from src.rulesets.dnd2024.content.kind_contracts import DND2024_KIND_CONTRACTS

RT = "core:dnd2024"
FIGHTER_V2 = {"source": "core:srd", "kind": "class", "id": "fighter"}


def test_growth_kind_contracts_policies_and_declared_only_remainder() -> None:
    supported = {c.kind: c for c in DND2024_KIND_CONTRACTS if c.support_level == "supported"}
    for kind, id_field in (
        ("class", "id"), ("subclass", "subclass_id"), ("class_feature", "prototype_id"),
        ("feat", "id"), ("species", "id"), ("background", "id"),
    ):
        contract = supported[kind]
        assert contract.owner_runtime == RT
        assert contract.record_id_field == id_field
        assert contract.base_allowed is False and contract.variant is None
        assert contract.composition is not None
        assert contract.composition.patch_operations == ("set", "unset")
        assert contract.composition.allow_tombstone is False
        assert id_field not in contract.composition.patch_fields
        assert "source_ref" not in contract.composition.patch_fields
        if kind in {"subclass", "class_feature"}:
            assert contract.ref_fields == ("class_ref",)
            assert "class_ref" not in contract.composition.patch_fields
        else:
            assert contract.ref_fields == ()


def test_b2_wires_growth_kinds_into_catalog_loading(tmp_path: Path) -> None:
    """B2 opens directory loading for all 6 growth kinds with owner_source defaulting."""
    from src.rulesets.dnd2024.content.catalog import _RECORD_ID_FIELDS, _VALIDATORS

    expected_ids = {
        "class": "id", "subclass": "subclass_id", "class_feature": "prototype_id",
        "feat": "id", "species": "id", "background": "id",
    }
    for kind, id_field in expected_ids.items():
        assert kind in _VALIDATORS
        assert _RECORD_ID_FIELDS[kind] == id_field

    (tmp_path / "feat_entry.json").write_text(
        '{"kind": "feat", "id": "feat_c5_wire", "category": "general"}', encoding="utf-8",
    )
    loaded = load_catalog_dir(tmp_path, source_label="module:pack-b2-probe")
    assert loaded.records[("feat", "feat_c5_wire")]["source_ref"] == "module:pack-b2-probe"

    (tmp_path / "unknown.json").write_text('{"kind": "not_a_kind", "id": "x"}', encoding="utf-8")
    with pytest.raises(CatalogLoadError) as exc_info:
        load_catalog_dir(tmp_path, source_label="module:pack-b2-probe")
    assert exc_info.value.code == "catalog_entry_kind_invalid"


@pytest.mark.parametrize("kind, record", [
    ("subclass", {
        "subclass_id": "sb_test", "class_ref": {"source_kind": "core", "source_id": "srd", "kind": "class", "id": "fighter"},
        "name": "S", "feature_ids_by_level": {"3": ["f1"]},
    }),
    ("class_feature", {
        "prototype_id": "proto1", "class_ref": FIGHTER_V2, "local_id": "f1",
        "name": "F1", "minimum_level": 3, "summary": "ok",
    }),
    ("feat", {"id": "feat_x", "category": "general"}),
    ("species", {"id": "sp_x", "speed": 30}),
    ("background", {"id": "bg_x", "name": "B"}),
])
def test_owner_source_fills_default_source_ref(kind: str, record: dict) -> None:
    contract = kind_contract(kind, owner_runtime=RT)
    result = contract.validate(record, owner_source="module:pack-a")
    assert result["source_ref"] == "module:pack-a"
    # Input dict must not be mutated by validator.
    assert "source_ref" not in record


@pytest.mark.parametrize("kind, record, code", [
    ("class", {"id": "c1", "name": "C", "hit_die": 8, "primary_ability_refs": ["ability:str"], "saving_throw_refs": ["ability:str"], "skill_choice": {"count": 1, "allowed_refs": []}, "source_ref": "module:pack-a", "description": 5}, "catalog_contract_invalid"),
    ("subclass", {"subclass_id": "s1", "class_ref": FIGHTER_V2, "name": "S", "feature_ids_by_level": {"21": ["x"]}, "source_ref": "module:pack-a"}, "catalog_contract_invalid"),
    ("subclass", {"subclass_id": "s1", "class_ref": {"source": "module:pack-a", "kind": "item", "id": "sword"}, "name": "S", "feature_ids_by_level": {"3": ["x"]}, "source_ref": "module:pack-a"}, "catalog_contract_invalid"),
    ("class_feature", {"prototype_id": "p1", "local_id": "Bad Local", "class_ref": FIGHTER_V2, "name": "N", "minimum_level": 3, "source_ref": "module:pack-a"}, "invalid_id"),
    ("feat", {"id": "bad feat space", "category": "origin", "source_ref": "module:pack-a"}, "invalid_id"),
    ("species", {"id": "sp_bad", "speed": -5, "source_ref": "module:pack-a"}, "catalog_contract_invalid"),
    ("species", {"id": "sp_bad2", "automation_level": "magic", "source_ref": "module:pack-a"}, "catalog_contract_invalid"),
    ("background", {"id": "bg_bad", "name": "B", "feat_ref": "item:sword", "source_ref": "module:pack-a"}, "catalog_contract_invalid"),
    ("feat", {"id": "feat_srcref", "category": "origin", "source_ref": "srd-5.2.1:p87:alert"}, "invalid_source_ref"),
])
def test_specific_negative_validation_codes(kind: str, record: dict, code: str) -> None:
    contract = kind_contract(kind, owner_runtime=RT)
    with pytest.raises(CatalogContractError) as exc_info:
        contract.validate(record, owner_source="module:pack-a")
    assert exc_info.value.code == code
