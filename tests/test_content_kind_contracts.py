"""C0: neutral kind-contract registry and the D&D 2024 descriptors.

Pins the registry key shape ``(owner_runtime, kind)``, the five supported
descriptors being sourced from the content-contract constants/validators
(no second field list), the seven ``declared_only`` placeholders carrying no
schema surface, unchanged ``spell``/``class`` routing, and that the neutral
module never imports a ruleset or webui module.
"""

from __future__ import annotations

import ast
import copy
import sys
from pathlib import Path
from typing import Any

import pytest

from src.content_modules import kind_contracts as neutral
from src.content_modules.kind_contracts import (
    KindContract,
    KindContractRegistry,
    VariantSchema,
    kind_contract,
    register_kind_contract,
    registered_kind_contracts,
)
from src.content_modules.refs import CONTENT_KINDS, CONTENT_KIND_REGISTRY
import src.rulesets.dnd2024  # noqa: F401 - triggers kind-contract registration
from src.rulesets.dnd2024.content.catalog import _RECORD_ID_FIELDS
from src.rulesets.dnd2024.content.contracts import (
    BACKGROUND_PROTOTYPE_REQUIRED,
    CLASS_FEATURE_PROTOTYPE_REQUIRED,
    CLASS_PROTOTYPE_REQUIRED,
    FEAT_PROTOTYPE_REQUIRED,
    SPECIES_PROTOTYPE_REQUIRED,
    SUBCLASS_PROTOTYPE_REQUIRED,
    validate_background_prototype,
    validate_class_feature_prototype,
    validate_class_prototype,
    validate_feat_prototype,
    validate_species_prototype,
    validate_subclass_prototype,
    CATALOG_KINDS,
    SPELL_REQUIRED_KEYS,
    validate_spell_record,
    ENCOUNTER_DIFFICULTIES,
    ENCOUNTER_PROFILE_KEYS,
    EVENT_TABLE_RECORD_KEYS,
    ITEM_CATEGORIES,
    ITEM_RECORD_KEYS,
    CatalogContractError,
    validate_encounter_profile,
    validate_event_table,
    validate_item_record,
    validate_monster_profile,
    validate_npc_statblock,
)
from src.rulesets.dnd2024.content.kind_contracts import (
    DND2024_KIND_CONTRACTS,
    DND2024_OWNER_RUNTIME,
    register,
)
from src.rulesets.dnd2024.statblock_schema import (
    CREATURE_TYPES,
    STATBLOCK_OVERRIDE_KEYS,
    STATBLOCK_PROFILE_KEYS,
    VARIANT_AUTHOR_KEYS,
)

ROOT = Path(__file__).resolve().parents[1]
SUPPORTED_KINDS = {
    "monster", "npc_statblock", "item", "encounter_profile", "event_table", "spell",
    "class", "subclass", "class_feature", "feat", "species", "background",
}
DECLARED_ONLY_KINDS = {"class_extension", "feature", "hazard", "trap", "reward"}


def _dnd_contracts() -> dict[str, KindContract]:
    return {
        contract.kind: contract
        for contract in registered_kind_contracts(owner_runtime=DND2024_OWNER_RUNTIME)
    }


def _valid_supported(**overrides: Any) -> KindContract:
    fields: dict[str, Any] = {
        "kind": "item",
        "owner_runtime": "core:test",
        "record_id_field": "item_id",
        "keys": ("item_id", "name"),
        "required_keys": ("item_id",),
        "validator": lambda record: record,
    }
    fields.update(overrides)
    return KindContract(**fields)


def test_registered_supported_and_declared_only_match_the_vocabulary() -> None:
    contracts = _dnd_contracts()
    supported = {kind for kind, contract in contracts.items() if contract.support_level == "supported"}
    declared_only = {kind for kind, contract in contracts.items() if contract.support_level == "declared_only"}

    assert supported == set(CATALOG_KINDS)
    assert supported == SUPPORTED_KINDS
    assert declared_only == DECLARED_ONLY_KINDS
    assert len(contracts) == len(SUPPORTED_KINDS | DECLARED_ONLY_KINDS)
    assert set(contracts) <= set(CONTENT_KINDS)
    for contract in contracts.values():
        assert contract.owner_runtime == DND2024_OWNER_RUNTIME == "core:dnd2024"
        assert contract.schema_version == 1
    # No contracts have leaked into another runtime namespace.
    assert registered_kind_contracts() == registered_kind_contracts(owner_runtime=DND2024_OWNER_RUNTIME)


def test_supported_contracts_source_keys_and_validators_from_contracts() -> None:
    contracts = _dnd_contracts()
    validators = {
        "monster": validate_monster_profile,
        "npc_statblock": validate_npc_statblock,
        "item": validate_item_record,
        "encounter_profile": validate_encounter_profile,
        "event_table": validate_event_table,
        "spell": validate_spell_record,
        "class": validate_class_prototype,
        "subclass": validate_subclass_prototype,
        "class_feature": validate_class_feature_prototype,
        "feat": validate_feat_prototype,
        "species": validate_species_prototype,
        "background": validate_background_prototype,
    }
    expected_required = {
        "monster": ("profile_id", "name", "abilities"),
        "npc_statblock": ("statblock_id", "name", "abilities"),
        "item": ("item_id", "name", "category"),
        "encounter_profile": ("encounter_id", "name", "difficulty", "enemies"),
        "event_table": ("event_id", "environments"),
        "spell": tuple(sorted(SPELL_REQUIRED_KEYS)),
        "class": CLASS_PROTOTYPE_REQUIRED,
        "subclass": SUBCLASS_PROTOTYPE_REQUIRED,
        "class_feature": CLASS_FEATURE_PROTOTYPE_REQUIRED,
        "feat": FEAT_PROTOTYPE_REQUIRED,
        "species": SPECIES_PROTOTYPE_REQUIRED,
        "background": BACKGROUND_PROTOTYPE_REQUIRED,
    }
    for kind in SUPPORTED_KINDS:
        contract = contracts[kind]
        assert contract.validator is validators[kind]
        assert contract.support_level == "supported"
        assert _RECORD_ID_FIELDS.get(kind, contract.record_id_field) == contract.record_id_field
        assert contract.record_id_field in contract.keys
        assert contract.keys == tuple(sorted(contract.keys))
        assert len(set(contract.keys)) == len(contract.keys)
        assert set(contract.required_keys) <= set(contract.keys)
        assert contract.required_keys == expected_required[kind]
        for field, values in contract.enums:
            assert field in contract.keys
            assert values
            assert len(set(values)) == len(values)

    monster = contracts["monster"]
    npc = contracts["npc_statblock"]
    assert monster.keys == tuple(sorted(set(STATBLOCK_PROFILE_KEYS) | set(VARIANT_AUTHOR_KEYS)))
    assert npc.keys == tuple(
        sorted(
            (set(STATBLOCK_PROFILE_KEYS) - {"profile_id"})
            | {"statblock_id"}
            | set(VARIANT_AUTHOR_KEYS)
        )
    )
    # V1 author fields are top-level record keys, never stat-block profile fields.
    assert {"base", "overrides"} <= set(monster.keys) and {"base", "overrides"} <= set(npc.keys)
    assert not ({"base", "overrides"} & set(STATBLOCK_PROFILE_KEYS))
    assert monster.base_allowed is True and npc.base_allowed is True
    assert contracts["item"].base_allowed is False
    assert contracts["encounter_profile"].base_allowed is False
    assert contracts["event_table"].base_allowed is False

    # Variants have their own minimal shape, separate from the plain stat-block
    # required keys/enums: identity + base required, overrides optional.
    for kind, id_field in (("monster", "profile_id"), ("npc_statblock", "statblock_id")):
        variant = contracts[kind].variant
        assert isinstance(variant, VariantSchema)
        assert variant.base_key == "base"
        assert variant.overrides_key == "overrides"
        assert variant.allowed_keys == tuple(sorted({
            id_field, "name", "description", "source_ref", *VARIANT_AUTHOR_KEYS,
        }))
        assert variant.required_keys == (id_field, "base")
        assert variant.override_keys == tuple(sorted(STATBLOCK_OVERRIDE_KEYS))
        assert set(variant.allowed_keys) <= set(contracts[kind].keys)
        assert set(variant.override_keys) <= set(contracts[kind].keys)
        # The variant's required fields are not the stat block's required fields.
        assert set(variant.required_keys) != set(contracts[kind].required_keys)
        assert "abilities" not in variant.required_keys
    for kind in ("item", "encounter_profile", "event_table"):
        assert contracts[kind].variant is None

    assert contracts["item"].keys == tuple(sorted(ITEM_RECORD_KEYS))
    assert contracts["encounter_profile"].keys == tuple(sorted(ENCOUNTER_PROFILE_KEYS))
    assert contracts["event_table"].keys == tuple(sorted(EVENT_TABLE_RECORD_KEYS))
    assert dict(contracts["item"].enums) == {
        "category": tuple(sorted(ITEM_CATEGORIES)),
    }
    assert dict(contracts["encounter_profile"].enums) == {
        "difficulty": tuple(sorted(ENCOUNTER_DIFFICULTIES)),
    }
    assert dict(contracts["monster"].enums) == {
        "creature_type": tuple(sorted(CREATURE_TYPES)),
    }
    assert dict(contracts["npc_statblock"].enums) == {
        "creature_type": tuple(sorted(CREATURE_TYPES)),
    }
    assert contracts["event_table"].enums == ()


def test_declared_only_placeholders_carry_no_schema_surface() -> None:
    contracts = _dnd_contracts()
    for kind in DECLARED_ONLY_KINDS:
        contract = contracts[kind]
        assert contract.support_level == "declared_only"
        assert contract.validator is None
        assert contract.keys == ()
        assert contract.required_keys == ()
        assert contract.enums == ()
        assert contract.record_id_field == ""
        assert contract.base_allowed is False


def test_spell_and_class_routing_unchanged() -> None:
    for kind in ("spell", "class"):
        spec = CONTENT_KIND_REGISTRY.spec(kind)
        assert spec.authority == "content_package"
        assert spec.portable_schema == "lore-entry"
        assert spec.import_target == "lorebook_entry"
        assert spec.runtime_projection == "lorebook"


def test_lookup_requires_owner_runtime() -> None:
    contract = kind_contract("item", owner_runtime="core:dnd2024")
    assert contract.kind == "item"
    assert kind_contract("spell", owner_runtime="core:dnd2024").support_level == "supported"
    assert kind_contract("class", owner_runtime="core:dnd2024").support_level == "supported"
    with pytest.raises(TypeError):
        kind_contract("item")  # type: ignore[call-arg]
    with pytest.raises(KeyError):
        kind_contract("item", owner_runtime="core:other")
    with pytest.raises(KeyError):
        kind_contract("portrait_asset", owner_runtime="core:dnd2024")


def test_kind_contract_validate_runs_legacy_and_source_scoped_validators() -> None:
    monster = kind_contract("monster", owner_runtime=DND2024_OWNER_RUNTIME)
    item = kind_contract("item", owner_runtime=DND2024_OWNER_RUNTIME)
    assert monster.accepts_owner_source is True
    assert item.accepts_owner_source is False

    variant = {
        "profile_id": "goblin_chief",
        "base": {
            "source": "module:test-module", "kind": "monster", "id": "test_goblin",
        },
    }
    with pytest.raises(CatalogContractError):
        monster.validate(copy.deepcopy(variant))
    validated = monster.validate(
        copy.deepcopy(variant), owner_source="module:test-module",
    )
    assert validated["profile_id"] == "goblin_chief"

    # Legacy one-argument validators still work and ignore owner_source.
    legacy = _valid_supported()
    assert legacy.accepts_owner_source is False
    assert legacy.validate({"item_id": "x"}, owner_source="module:m") == {"item_id": "x"}
    item_record = {
        "item_id": "brass_key", "name": "Brass Key", "category": "key_item",
        "source_ref": "module:test-module",
    }
    assert item.validate(item_record, owner_source="module:test-module")["item_id"] == "brass_key"

    with pytest.raises(ValueError):
        kind_contract("spell", owner_runtime=DND2024_OWNER_RUNTIME).validate({})


def test_variant_schema_matches_validator_acceptance() -> None:
    contracts = _dnd_contracts()
    monster = contracts["monster"]
    npc = contracts["npc_statblock"]
    minimal_monster = {"profile_id": "clone", "base": "monster:base"}
    minimal_npc = {"statblock_id": "clone", "base": "npc_statblock:base"}
    assert set(minimal_monster) == set(monster.variant.required_keys)
    assert set(minimal_monster) <= set(monster.variant.allowed_keys)
    assert set(minimal_npc) == set(npc.variant.required_keys)
    assert set(minimal_npc) <= set(npc.variant.allowed_keys)
    # The described minimal shape is accepted by the validator.
    assert monster.validate(
        copy.deepcopy(minimal_monster), owner_source="module:test-module",
    )["profile_id"] == "clone"
    assert npc.validate(
        copy.deepcopy(minimal_npc), owner_source="module:test-module",
    )["statblock_id"] == "clone"
    # A field outside the variant's allowed keys is rejected (stat-block fields
    # belong under overrides, not on the variant top level).
    with pytest.raises(CatalogContractError, match="unknown field"):
        monster.validate(
            {**minimal_monster, "hp": 12}, owner_source="module:test-module",
        )
    # Override keys are the derived stat-block override whitelist.
    assert "hp" in monster.variant.override_keys
    assert "profile_id" not in monster.variant.override_keys
    assert "name" not in monster.variant.override_keys


def test_variant_schema_shape_is_fail_closed() -> None:
    base = {
        "allowed_keys": ("item_id", "base", "overrides"),
        "required_keys": ("item_id", "base"),
        "override_keys": ("name",),
    }
    valid = VariantSchema(**base)
    assert valid.base_key == "base"
    for overrides in (
        {"base_key": ""},
        {"overrides_key": ""},
        {"allowed_keys": ("base", "overrides")},  # missing item_id required below?
        {"allowed_keys": ("item_id", "base")},  # overrides_key missing
        {"allowed_keys": ("item_id", "base", "overrides", "base")},
        {"required_keys": ("item_id",)},  # base_key not required
        {"required_keys": ("item_id", "base", "missing")},
        {"override_keys": ()},
        {"override_keys": ("name", "name")},
        {"override_keys": ("name", 3)},
    ):
        with pytest.raises(ValueError):
            VariantSchema(**{**base, **overrides})


def test_kind_contract_variant_schema_consistency_is_fail_closed() -> None:
    valid_variant = VariantSchema(
        allowed_keys=("item_id", "base", "overrides"),
        required_keys=("item_id", "base"),
        override_keys=("name",),
    )
    valid_fields: dict[str, Any] = {
        "kind": "item",
        "owner_runtime": "core:test",
        "record_id_field": "item_id",
        "keys": ("item_id", "name", "base", "overrides"),
        "required_keys": ("item_id", "name"),
        "base_allowed": True,
        "variant": valid_variant,
        "validator": lambda record: record,
    }
    assert KindContract(**valid_fields).variant == valid_variant
    for overrides in (
        {"base_allowed": True, "variant": None},
        {"base_allowed": False, "variant": valid_variant},
        {"variant": "not a schema"},
        {"variant": VariantSchema(
            allowed_keys=("item_id", "base", "overrides"),
            required_keys=("item_id", "base"),
            override_keys=("not_in_keys",),
        )},
        {"keys": ("item_id", "name")},  # variant keys outside contract keys
    ):
        with pytest.raises(ValueError):
            KindContract(**{**valid_fields, **overrides})
    with pytest.raises(ValueError):
        KindContract(
            kind="spell", owner_runtime="core:test", support_level="declared_only",
            variant=valid_variant,
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "not_a_kind"},
        {"kind": ""},
        {"owner_runtime": ""},
        {"support_level": "supported_ish"},
        {"schema_version": 0},
        {"schema_version": True},
        {"validator": None},
        {"validator": "not callable"},
        {"record_id_field": ""},
        {"record_id_field": "missing_id"},
        {"required_keys": ("nope",)},
        {"required_keys": ("item_id", "item_id")},
        {"keys": ("item_id", "name", "name")},
        {"enums": (("category", ("a", "b")),)},
        {"enums": (("category", ()),)},
        {"enums": (("category", ("a", "a")),)},
        {"base_allowed": "yes"},
    ],
)
def test_supported_contract_shape_is_fail_closed(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        _valid_supported(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"validator": lambda record: record},
        {"keys": ("item_id",)},
        {"required_keys": ("item_id",)},
        {"enums": (("category", ("equipment",)),)},
        {"record_id_field": "item_id"},
        {"base_allowed": True},
    ],
)
def test_declared_only_contract_shape_is_fail_closed(overrides: dict[str, Any]) -> None:
    fields: dict[str, Any] = {
        "kind": "spell",
        "owner_runtime": "core:test",
        "support_level": "declared_only",
    }
    fields.update(overrides)
    with pytest.raises(ValueError):
        KindContract(**fields)


def test_registry_rejects_duplicate_registration_and_unknown_kind() -> None:
    registry = KindContractRegistry()
    contract = _valid_supported()
    registry.register(contract)
    with pytest.raises(ValueError):
        registry.register(_valid_supported())
    with pytest.raises(ValueError):
        registry.register(_valid_supported(kind="not_a_kind"))
    with pytest.raises(ValueError):
        registry.register("not a contract")  # type: ignore[arg-type]


def test_same_kind_different_owner_runtime_coexist() -> None:
    registry = KindContractRegistry()
    first = _valid_supported(owner_runtime="core:first", keys=("item_id",), required_keys=())
    second = _valid_supported(
        owner_runtime="core:second",
        keys=("item_id", "name", "category"),
        required_keys=("item_id", "category"),
    )
    registry.register(first)
    registry.register(second)
    assert registry.lookup("item", owner_runtime="core:first") == first
    assert registry.lookup("item", owner_runtime="core:second") == second
    assert registry.contracts("core:first") == (first,)
    assert registry.contracts() == (first, second)
    with pytest.raises(ValueError):
        registry.register(_valid_supported(owner_runtime="core:first"))


def test_global_registry_rejects_direct_duplicate_via_helper() -> None:
    duplicate = _dnd_contracts()["item"]
    with pytest.raises(ValueError):
        register_kind_contract(duplicate)


def test_register_is_idempotent_for_the_same_table_and_detects_conflict() -> None:
    assert register() == DND2024_KIND_CONTRACTS
    fresh = KindContractRegistry()
    assert register(fresh) == DND2024_KIND_CONTRACTS
    assert fresh.contracts(DND2024_OWNER_RUNTIME) == DND2024_KIND_CONTRACTS

    conflicting = KindContractRegistry()
    conflicting.register(
        _valid_supported(kind="item", owner_runtime=DND2024_OWNER_RUNTIME, keys=("item_id",), required_keys=())
    )
    with pytest.raises(ValueError):
        register(conflicting)


def test_neutral_module_imports_only_stdlib_and_content_modules() -> None:
    source = (ROOT / "src" / "content_modules" / "kind_contracts.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for module in imported:
        assert not module.startswith("src.rulesets"), module
        assert not module.startswith("src.webui"), module
        assert module.startswith("src.content_modules.") or module.split(".")[0] in (
            sys.stdlib_module_names
        ), module


def test_content_contracts_do_not_import_kind_contracts() -> None:
    for relative in (
        "src/rulesets/dnd2024/content/contracts.py",
        "src/rulesets/dnd2024/content/catalog.py",
    ):
        source = (ROOT / relative).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
            elif isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            for name in names:
                assert "kind_contracts" not in name, (relative, name)


def test_a_fresh_registry_starts_empty_and_registration_is_explicit() -> None:
    # Registration belongs to the ruleset package (``dnd2024/__init__.py``);
    # the neutral module only defines the registry API.  A fresh registry has
    # no contracts until ``register`` is called on it explicitly.
    fresh = KindContractRegistry()
    assert fresh.contracts() == ()
    with pytest.raises(KeyError):
        fresh.lookup("item", owner_runtime=DND2024_OWNER_RUNTIME)


def test_module_contracts_table_is_stable() -> None:
    kinds = [contract.kind for contract in DND2024_KIND_CONTRACTS]
    assert kinds == sorted(kinds)
    assert len(kinds) == len(SUPPORTED_KINDS | DECLARED_ONLY_KINDS)
    assert set(kinds) == SUPPORTED_KINDS | DECLARED_ONLY_KINDS
    assert neutral.SUPPORT_LEVELS == ("supported", "declared_only")
