"""DND 2024 composition policies, V1 equivalence and catalog cross-validation."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from src.content_modules.composition import compose_definitions
from src.content_modules.composition_types import (
    CompositionPackage,
    CompositionRequest,
    CompositionStrategy,
    CompositionTarget,
    DefinitionPatch,
    DefinitionSource,
    RuntimeTargetMetadata,
    SourceRecord,
)
from src.rulesets.dnd2024 import Dnd2024Runtime  # noqa: F401 - register kind/catalog contracts
from src.rulesets.dnd2024.content.catalog import (
    CatalogSource,
    core_catalog_sources,
    validate_composed_catalog_records,
)
from src.rulesets.dnd2024.content.contracts import CATALOG_KINDS
from src.rulesets.dnd2024.content.kind_contracts import DND2024_KIND_CONTRACTS
from src.rulesets.dnd2024.content import contracts as dnd_contracts
from src.rulesets.dnd2024.statblock_schema import STATBLOCK_OVERRIDE_KEYS

TARGET = CompositionTarget("ruleset", "core:dnd2024", 1)
RUNTIME = RuntimeTargetMetadata("core:dnd2024", 1, {})
SUPPORTED = tuple(c for c in DND2024_KIND_CONTRACTS if c.support_level == "supported")
DECLARED_ONLY = tuple(c for c in DND2024_KIND_CONTRACTS if c.support_level == "declared_only")


def _monster(profile_id: str = "m1", **overrides: Any) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "profile_id": profile_id,
        "name": "Test Monster",
        "source_ref": "module:pack-alpha",
        "creature_type": "humanoid",
        "size": "medium",
        "cr": "1",
        "xp": 50,
        "hp": 7,
        "armor_class": 13,
        "speed": 30,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "attacks": [{"id": "slash", "name": "Slash", "damage": "1d6+2", "attack_bonus": 4, "range": 5}],
    }
    rec.update(overrides)
    return rec


def _item(item_id: str = "i1", **overrides: Any) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "item_id": item_id, "name": "Test Blade", "category": "equipment",
        "source_ref": "module:pack-alpha", "description": "Plain blade",
    }
    rec.update(overrides)
    return rec


def _pkg_sources(
    label: str, package_id: str, mapping: dict[str, dict[str, Any]],
) -> DefinitionSource:
    records = tuple(
        SourceRecord(kind=kind, record_id=str(rid), value=rec, target=TARGET, schema_version=1)
        for kind, items in sorted(mapping.items())
        for rid, rec in sorted(items.items())
    )
    return DefinitionSource(
        label=label, package_id=package_id, package_version="1.0.0", package_digest="sha256:test",
        records=records, kind_owners={kind: "core:dnd2024" for kind in mapping},
    )


def _patch(
    patch_id: str, kind: str, source_id: str, rec_id: str, ops: list[dict[str, Any]],
    *, package_id: str = "pack-alpha", target_package: str = "pack-alpha",
) -> DefinitionPatch:
    return DefinitionPatch(
        patch_id=patch_id, contribution_id="pc", package_id=package_id, target=TARGET,
        target_ref={"source_kind": "module" if target_package != "core" else "core", "source_id": target_package, "kind": kind, "id": rec_id},
        operations=tuple(ops),
    )


def _compose(
    module_sources: list[DefinitionSource],
    *,
    patches: tuple[DefinitionPatch, ...] = (),
    base_sources: tuple[DefinitionSource, ...] = (),
    with_post_validate: bool = True,
    package_id: str = "pack-alpha",
):
    # Group module sources into owning packages by package_id.
    by_pkg: dict[str, list[DefinitionSource]] = {}
    for src in module_sources:
        by_pkg.setdefault(src.package_id or package_id, []).append(src)
    pkg_ids = set(by_pkg) | {p.package_id for p in patches}
    packages = []
    for pid in sorted(pkg_ids):
        patches_for = tuple(p for p in patches if p.package_id == pid)
        requires = tuple(
            {"id": other, "minimum_version": "1.0"}
            for other in sorted(by_pkg)
            if other != pid and (
                other in {p.target_ref["source_id"] for p in patches_for}
            )
        )
        packages.append(CompositionPackage(
            package_id=pid, package_version="1.0.0", sources=tuple(by_pkg.get(pid, ())), patches=patches_for,
            requires_plugins=requires,
        ))
    return compose_definitions(CompositionRequest(
        target=TARGET,
        runtime=RUNTIME,
        base_sources=base_sources,
        packages=tuple(packages),
        base_kind_contracts=DND2024_KIND_CONTRACTS,
        strategy=CompositionStrategy(),
        post_validate=validate_composed_catalog_records if with_post_validate else None,
    ))


def _legacy_resolved(label: str, mapping: dict[str, dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    from src.rulesets.dnd2024.content.catalog import catalog_from_sources

    catalog = catalog_from_sources([*core_catalog_sources(), (label, {k: dict(v) for k, v in mapping.items()})])
    for source in catalog.sources():
        if source.label == label:
            return dict(source.records)
    return {}


def test_dnd_policies_match_approved_whitelists() -> None:
    by_kind = {c.kind: c for c in SUPPORTED}
    assert set(by_kind) == {
        "monster", "npc_statblock", "item", "encounter_profile", "event_table", "spell",
        "class", "subclass", "class_feature", "feat", "species", "background",
    }
    assert set(by_kind["spell"].composition.patch_fields) == set(by_kind["spell"].keys) - {"id", "source_ref"}
    assert by_kind["monster"].composition.patch_fields == tuple(sorted(set(STATBLOCK_OVERRIDE_KEYS) | {"name", "description"}))  # type: ignore[union-attr]
    assert by_kind["npc_statblock"].composition.patch_fields == by_kind["monster"].composition.patch_fields  # type: ignore[union-attr]
    assert set(by_kind["item"].composition.patch_fields) == set(dnd_contracts.ITEM_RECORD_KEYS) - {"item_id", "source_ref"}  # type: ignore[union-attr]
    assert set(by_kind["encounter_profile"].composition.patch_fields) == set(dnd_contracts.ENCOUNTER_PROFILE_KEYS) - {"encounter_id", "source_ref"}  # type: ignore[union-attr]
    assert set(by_kind["event_table"].composition.patch_fields) == set(dnd_contracts.EVENT_TABLE_RECORD_KEYS) - {"event_id", "source_ref"}  # type: ignore[union-attr]
    for contract in SUPPORTED:
        policy = contract.composition
        assert policy is not None
        assert policy.patch_operations == ("set", "unset")
        assert policy.allow_tombstone is False


@pytest.mark.parametrize("kind", sorted(c.kind for c in DECLARED_ONLY))
def test_declared_only_kinds_rejected_for_patch(kind: str) -> None:
    patch = _patch("p", kind, "pack-alpha", "some_id", [{"op": "set", "field": "x", "value": 1}])
    res = _compose([], patches=(patch,))
    assert not res.ok and res.blockers[0].startswith("definition_kind_unsupported")


def _core_base_sources() -> tuple[DefinitionSource, ...]:
    result = []
    for src in core_catalog_sources():
        kinds = sorted({kind for kind, _ in src.records})
        result.append(DefinitionSource(
            label=src.label,
            records=tuple(
                SourceRecord(kind=kind, record_id=str(rid), value=src.records[(kind, rid)], target=None, schema_version=1)
                for kind in kinds for (k, rid) in sorted(src.records) if k == kind
            ),
            kind_owners={kind: "core:dnd2024" for kind in kinds},
        ))
    return tuple(result)


@pytest.mark.parametrize("variant_mode", ["bare_own", "explicit_core", "explicit_own", "chain"])
def test_v1_monster_variants_match_old_catalog_resolver(variant_mode: str) -> None:
    label = "module:pack-alpha"
    base = _monster("base_m")
    second_base = _monster("base_second", hp=11, name="Second Base", source_ref=label)
    mapping: dict[str, dict[str, Any]] = {"monster": {"base_m": base, "base_second": second_base}}
    if variant_mode == "bare_own":
        mapping["monster"]["v1"] = {"profile_id": "v1", "base": "monster:base_m", "name": "V1 Name", "overrides": {"hp": 15}}
    elif variant_mode == "explicit_core":
        core_monster_id = next(
            rid for src in core_catalog_sources() for (kind, rid) in src.records if kind == "monster"
        )
        mapping["monster"]["v1"] = {
            "profile_id": "v1",
            "base": {"source": "core:srd", "kind": "monster", "id": core_monster_id},
            "overrides": {"hp": 19},
        }
    elif variant_mode == "explicit_own":
        mapping["monster"]["v1"] = {
            "profile_id": "v1", "base": {"source": label, "kind": "monster", "id": "base_second"},
            "description": "Own explicit base", "overrides": {"armor_class": 16},
        }
    else:
        mapping["monster"]["mid"] = {"profile_id": "mid", "base": "monster:base_m", "overrides": {"hp": 9}}
        mapping["monster"]["v1"] = {"profile_id": "v1", "base": "monster:mid", "overrides": {"hp": 21}}

    legacy = _legacy_resolved(label, mapping)
    base_sources = _core_base_sources()
    module_src = _pkg_sources(label, "pack-alpha", mapping)
    res = _compose([module_src], base_sources=base_sources, with_post_validate=False)
    assert res.ok, res.blockers

    for (kind, rid), expected_rec in legacy.items():
        found = [
            rec.value for s in res.resolved_sources if s.label == label
            for rec in s.records if rec.kind == kind and rec.record_id == rid
        ]
        assert found and found[0] == expected_rec, f"mismatch for {variant_mode} {rid}: {found} != {expected_rec}"


def test_variant_source_ref_not_inherited_from_base() -> None:
    label = "module:pack-alpha"
    base = _monster("b1", source_ref="adventure:origin")
    var = {"profile_id": "v_no_ref", "base": "monster:b1", "overrides": {"hp": 10}}
    var_with_ref = {"profile_id": "v_own_ref", "base": "monster:b1", "source_ref": "module:custom-ref", "overrides": {}}
    mapping = {"monster": {"b1": base, "v_no_ref": var, "v_own_ref": var_with_ref}}
    legacy = _legacy_resolved(label, mapping)
    res = _compose([_pkg_sources(label, "pack-alpha", mapping)], with_post_validate=False)
    assert res.ok, res.blockers
    for rid in ("v_no_ref", "v_own_ref"):
        got = _record_of(res, label, "monster", rid)
        assert got == legacy[("monster", rid)]
        assert got.get("source_ref") != "adventure:origin"


def _record_of(result: Any, label: str, kind: str, rid: str) -> dict[str, Any]:
    for s in result.resolved_sources:
        if s.label == label:
            for rec in s.records:
                if rec.kind == kind and rec.record_id == rid:
                    return dict(rec.value)
    raise AssertionError(f"record not found: {label} {kind} {rid}")


def test_item_and_monster_patch_run_full_validators_and_core_not_mutated() -> None:
    core_before = [
        (s.label, {k: deepcopy(v) for k, v in s.records.items()}) for s in core_catalog_sources()
    ]
    core_item_label, core_item_id = next(
        (label, rid) for label, records in core_before for (kind, rid) in records if kind == "monster"
    )
    base_sources = _core_base_sources()
    p_core_item = DefinitionPatch(
        patch_id="core_monster_tune", contribution_id="pc", package_id="pack-alpha", target=TARGET,
        target_ref={"source_kind": "core", "source_id": "srd", "kind": "monster", "id": core_item_id},
        operations=({"op": "set", "field": "name", "value": "Patched SRD Monster Name"},),
    )
    mod_src = _pkg_sources("module:pack-alpha", "pack-alpha", {"item": {"mitem": _item("mitem")}})
    p_mod_item = _patch("mod_item_tune", "item", "pack-alpha", "mitem", [{"op": "set", "field": "category", "value": "tool"}])

    res = _compose([mod_src], patches=(p_core_item, p_mod_item), base_sources=base_sources)
    assert res.ok, res.blockers
    assert _record_of(res, core_item_label, "monster", core_item_id)["name"] == "Patched SRD Monster Name"
    assert _record_of(res, "module:pack-alpha", "item", "mitem")["category"] == "tool"

    after_core = [(s.label, dict(s.records)) for s in core_catalog_sources()]
    assert after_core == core_before  # fresh core sources and disk unchanged

    bad_item = _patch("bad_item", "item", "pack-alpha", "mitem", [{"op": "set", "field": "category", "value": "not_a_category"}])
    bad = _compose([mod_src], patches=(bad_item,), base_sources=base_sources)
    assert not bad.ok and bad.blockers[0].startswith("definition_patch_record_invalid")

    bad_monster = _patch("bad_m", "monster", "pack-alpha", "m1", [{"op": "set", "field": "abilities", "value": {"str": 10}}])
    m_src = _pkg_sources("module:pack-alpha", "pack-alpha", {"monster": {"m1": _monster("m1")}})
    bad_m = _compose([m_src], patches=(bad_monster,))
    assert not bad_m.ok and bad_m.blockers[0].startswith("definition_patch_record_invalid")


def test_encounter_post_validate_cross_checks_patched_enemies_overrides() -> None:
    label = "module:pack-alpha"
    mapping = {
        "monster": {"m1": _monster("m1")},
        "encounter_profile": {
            "e1": {
                "encounter_id": "e1", "name": "Ambush", "difficulty": "standard", "source_ref": label,
                "enemies": [{"ref": "monster:m1", "count": 1, "overrides": {"hp": 12}}],
            },
        },
    }
    ok = _compose([_pkg_sources(label, "pack-alpha", mapping)])
    assert ok.ok, ok.blockers

    # Override abilities with partial dict fails merged monster validation in cross check.
    bad_patch = _patch("bad_enc", "encounter_profile", "pack-alpha", "e1", [
        {"op": "set", "field": "enemies", "value": [{"ref": "monster:m1", "count": 1, "overrides": {"abilities": {"str": 12}}}]},
    ])
    bad = _compose([_pkg_sources(label, "pack-alpha", mapping)], patches=(bad_patch,))
    assert not bad.ok and bad.blockers[0].startswith("composition_post_validate_failed")

    # Without post_validate callback strict patch itself passes top-level validator (callback is explicit seam).
    no_post = _compose([_pkg_sources(label, "pack-alpha", mapping)], patches=(bad_patch,), with_post_validate=False)
    assert no_post.ok


def test_custom_kind_records_stay_out_of_dnd_catalog_projection() -> None:
    custom_src = DefinitionSource(
        label="module:pack-alpha", package_id="pack-alpha",
        records=(
            SourceRecord(kind="item", record_id="i1", value=_item("i1"), target=TARGET, schema_version=1),
            SourceRecord(kind="relic_seed", record_id="r1", value={"relic_id": "r1", "tier": 1}, target=TARGET, schema_version=1),
        ),
        kind_owners={"item": "core:dnd2024", "relic_seed": "pack:pack-alpha"},
    )
    # Supply custom contract via a tiny supported contract for relic_seed.
    from src.content_modules.kind_contracts import KindContract
    custom_contract = KindContract(
        kind="relic_seed", owner_runtime="pack:pack-alpha", record_id_field="relic_id",
        keys=("relic_id", "tier"), required_keys=("relic_id", "tier"),
        validator=lambda rec: dict(rec),
    )
    pkg = CompositionPackage(
        package_id="pack-alpha", sources=(custom_src,), contracts=(custom_contract,),
    )
    res = compose_definitions(CompositionRequest(
        target=TARGET, runtime=RUNTIME, packages=(pkg,),
        base_kind_contracts=DND2024_KIND_CONTRACTS,
        post_validate=validate_composed_catalog_records,
    ))
    assert res.ok, res.blockers
    dnd_records: dict[str, dict[str, Any]] = {kind: {} for kind in CATALOG_KINDS}
    for s in res.resolved_sources:
        for rec in s.records:
            if rec.kind in dnd_records:
                dnd_records[rec.kind][rec.record_id] = dict(rec.value)
    assert set(dnd_records["item"]) == {"i1"}
    assert all("r1" not in group for group in dnd_records.values())
