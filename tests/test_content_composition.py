"""Pure composition engine tests (variants, Patch graph, atomicity, isolation)."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import random
from typing import Any

import pytest

from src.content_modules.composition import (
    compose_definitions,
    compose_definitions_isolated,
)
from src.content_modules.composition_manifest import parse_composition_package
from src.content_modules.composition_types import (
    CompositionFailure,
    CompositionPackage,
    CompositionRequest,
    CompositionStrategy,
    CompositionTarget,
    DefinitionPatch,
    DefinitionSource,
    RuntimeTargetMetadata,
    SourceRecord,
)
from src.content_modules.custom_variant_records import build_custom_kind_contract
from src.content_modules.kind_contracts import (
    DEFAULT_REGISTRY,
    CompositionPolicy,
    KindContract,
    VariantSchema,
    registered_kind_contracts,
)
from src.content_modules.snapshot import snapshot_json

TARGET = CompositionTarget("ruleset", "test:runtime", 1)
HOST_TARGET = CompositionTarget("host")
RUNTIME_META = RuntimeTargetMetadata("test:runtime", 1, {"bit_on": True, "bit_off": False, "mode": "x"})


def _spec(
    *,
    kind: str = "relic_seed",
    package_id: str = "pack-alpha",
    keys: tuple[str, ...] = ("relic_id", "name", "tier", "tags"),
    required: tuple[str, ...] = ("relic_id", "tier"),
    ref_fields: tuple[str, ...] = (),
    variant: VariantSchema | None = None,
    policy: CompositionPolicy | None = None,
    target: CompositionTarget = TARGET,
) -> Any:
    from src.content_modules.composition_types import ParsedCustomKind

    return ParsedCustomKind(
        content_kind=kind,
        contribution_id=f"decl_{kind}",
        record_id_field="relic_id",
        keys=keys,
        required_keys=required,
        ref_fields=ref_fields,
        directory=f"data/{kind}",
        variant=variant,
        composition=policy,
        target=target,
        target_explicit=True,
    )


def _contract(
    spec: Any,
    package_id: str,
    extra_kinds: tuple[str, ...] = ("relic_seed", "echo_trait"),
) -> KindContract:
    return build_custom_kind_contract(spec, package_id, extra_kinds=extra_kinds)


def _ref(package_id: str, kind: str, record_id: str) -> dict[str, str]:
    return {"source_kind": "module", "source_id": package_id, "kind": kind, "id": record_id}


def _patch(
    patch_id: str,
    target_id: str,
    ops: list[dict[str, Any]],
    *,
    package_id: str = "pack-alpha",
    kind: str = "relic_seed",
    target_package: str = "pack-alpha",
    target: CompositionTarget = TARGET,
    priority: int = 0,
    after: tuple[str, ...] = (),
    expected_digest: str = "",
    expected_schema: int | None = None,
    optional: bool = False,
    contribution_id: str = "patch_c",
) -> DefinitionPatch:
    return DefinitionPatch(
        patch_id=patch_id,
        contribution_id=contribution_id,
        package_id=package_id,
        target=target,
        target_ref=_ref(target_package, kind, target_id),
        expected_schema_version=expected_schema,
        expected_digest=expected_digest,
        priority=priority,
        after=after,
        optional=optional,
        operations=tuple(ops),
    )


def _package(
    package_id: str,
    records: list[tuple[str, dict[str, Any]]],
    *,
    spec: Any = None,
    patches: tuple[DefinitionPatch, ...] = (),
    contracts: tuple[KindContract, ...] = (),
    requires_plugins: tuple[dict[str, str], ...] = (),
    enabled: bool = True,
    kind: str = "relic_seed",
    target: CompositionTarget = TARGET,
) -> CompositionPackage:
    used_spec = spec or _spec(kind=kind)
    recs = tuple(
        SourceRecord(kind=kind, record_id=rid, value=value, target=target, schema_version=1)
        for rid, value in records
    )
    source = DefinitionSource(
        label=f"module:{package_id}", package_id=package_id,
        package_version="1.2.0", package_digest=f"sha256:{package_id[-1]}",
        records=recs, kind_owners={kind: f"pack:{package_id}"},
    )
    return CompositionPackage(
        package_id=package_id,
        package_version="1.2.0",
        package_digest=f"sha256:{package_id[-1]}",
        requires_plugins=requires_plugins,
        sources=(source,) if records else (),
        contracts=contracts or (_contract(used_spec, package_id),),
        patches=patches,
        enabled=enabled,
    )


def _request(
    packages: tuple[CompositionPackage, ...],
    *,
    target: CompositionTarget = TARGET,
    base_sources: tuple[DefinitionSource, ...] = (),
    base_contracts: tuple[KindContract, ...] = (),
    strategy: CompositionStrategy | None = None,
    post_validate: Any = None,
    runtime_id: str = "test:runtime",
) -> CompositionRequest:
    return CompositionRequest(
        target=target,
        runtime=RuntimeTargetMetadata(runtime_id, 2, RUNTIME_META.capabilities),
        base_sources=base_sources,
        packages=packages,
        base_kind_contracts=base_contracts,
        strategy=strategy or CompositionStrategy(),
        post_validate=post_validate,
    )


def _record_of(result: Any, source: str, kind: str, record_id: str) -> dict[str, Any] | None:
    for item in result.resolved_sources:
        if item.label == source:
            for rec in item.records:
                if rec.kind == kind and rec.record_id == record_id:
                    return dict(rec.value)
    return None


def _tier_spec(policy: CompositionPolicy | None = None) -> Any:
    return _spec(
        policy=policy or CompositionPolicy(
            patch_fields=("tier", "tags", "name"), patch_operations=("set", "unset", "append_unique", "remove_value"),
        ),
    )


# ---- basic combination, duplicate and local registry -----------------------


def test_same_source_duplicate_rejected_and_cross_source_same_id_allowed() -> None:
    p1 = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})])
    dup_source = DefinitionSource(
        label="module:pack-alpha", package_id="pack-alpha",
        records=(SourceRecord(kind="relic_seed", record_id="ember", value={"relic_id": "ember", "tier": 2}, target=TARGET),),
        kind_owners={"relic_seed": "pack:pack-alpha"},
    )
    dup_pkg = replace(p1, sources=(*p1.sources, dup_source))
    failed = compose_definitions(_request((dup_pkg,)))
    assert not failed.ok and failed.snapshot is None
    assert failed.blockers[0].startswith("definition_duplicate_ref")

    p2 = _package("pack-beta", [("ember", {"relic_id": "ember", "tier": 7})])
    ok = compose_definitions(_request((p1, p2)))
    assert ok.ok
    assert _record_of(ok, "module:pack-alpha", "relic_seed", "ember")["tier"] == 1
    assert _record_of(ok, "module:pack-beta", "relic_seed", "ember")["tier"] == 7


def test_global_registry_not_mutated_and_inputs_not_mutated() -> None:
    before = registered_kind_contracts()
    before_default = len(DEFAULT_REGISTRY.registered()) if hasattr(DEFAULT_REGISTRY, "registered") else None
    base_value = {"relic_id": "ember", "tier": 1, "tags": ["a"]}
    pkg = _package("pack-alpha", [("ember", base_value)], spec=_tier_spec())
    snapshot_input = deepcopy(pkg.sources[0].records[0].value)
    res = compose_definitions(_request((pkg,)))
    assert res.ok
    res.snapshot["sources"][0]["records"][0]["value"]["tier"] = 999  # type: ignore[index]
    assert pkg.sources[0].records[0].value == snapshot_input
    assert registered_kind_contracts() == before
    if before_default is not None:
        assert len(DEFAULT_REGISTRY.registered()) == before_default  # type: ignore[attr-defined]


# ---- custom variants -------------------------------------------------------


def test_custom_variant_flat_merge_and_provenance() -> None:
    variant_schema = VariantSchema(
        allowed_keys=("relic_id", "name", "tier", "base", "overrides"),
        required_keys=("relic_id", "base"), override_keys=("tier", "tags"),
    )
    spec = _spec(keys=("relic_id", "name", "tier", "tags", "base", "overrides"), variant=variant_schema)
    records = [
        ("base_one", {"relic_id": "base_one", "name": "Base", "tier": 1, "tags": ["x"]}),
        ("derived", {"relic_id": "derived", "base": "relic_seed:base_one", "name": "Child", "overrides": {"tags": ["y"]}}),
    ]
    res = compose_definitions(_request((_package("pack-alpha", records, spec=spec),)))
    assert res.ok, res.blockers
    merged = _record_of(res, "module:pack-alpha", "relic_seed", "derived")
    assert merged == {"relic_id": "derived", "name": "Child", "tier": 1, "tags": ["y"]}
    prov = [row for row in res.snapshot["provenance"] if row["ref"]["id"] == "derived"][0]  # type: ignore[index]
    assert prov["base_ref"]["id"] == "base_one"
    assert prov["parents"][0]["id"] == "base_one"


def test_prototype_materialized_before_patch_not_recomputed() -> None:
    variant_schema = VariantSchema(
        allowed_keys=("relic_id", "tier", "base", "overrides"),
        required_keys=("relic_id", "base"), override_keys=("tier",),
    )
    spec = _spec(keys=("relic_id", "tier", "base", "overrides"), variant=variant_schema, policy=_tier_spec().composition)
    # Derive override_keys/tier policy cleanly from a CompositionPolicy for Patch on derived too.
    spec = replace(spec, composition=CompositionPolicy(patch_fields=("tier",), patch_operations=("set",)))
    records = [
        ("base_r", {"relic_id": "base_r", "tier": 1}),
        ("child_v", {"relic_id": "child_v", "base": "relic_seed:base_r"}),
    ]
    p_base = _patch("p_base", "base_r", [{"op": "set", "field": "tier", "value": 99}])
    pkg = _package("pack-alpha", records, spec=spec, patches=(p_base,))
    res = compose_definitions(_request((pkg,)))
    assert res.ok, res.blockers
    # Base was patched after prototype materialization; derived child keeps pre-Patch tier 1.
    assert _record_of(res, "module:pack-alpha", "relic_seed", "base_r")["tier"] == 99
    assert _record_of(res, "module:pack-alpha", "relic_seed", "child_v")["tier"] == 1


def test_variant_null_override_checked_by_full_validator() -> None:
    variant_schema = VariantSchema(
        allowed_keys=("relic_id", "tier", "base", "overrides"),
        required_keys=("relic_id", "base"), override_keys=("tier",),
    )
    # Null tier fails required/value expectations via custom validator? Tier only checks key presence,
    # so override name with enum-like required id test: override relic_id is forbidden by schema.
    spec = _spec(
        keys=("relic_id", "tier", "base", "overrides"),
        variant=variant_schema,
    )
    # Use an enum on spec to make null fail full validation.
    spec = replace(spec, enums=(("tier", ("1", "2")),))
    bad_variant = {"relic_id": "v1", "base": "relic_seed:b1", "overrides": {"tier": None}}
    res = compose_definitions(_request((_package("pack-alpha", [("b1", {"relic_id": "b1", "tier": "1"}), ("v1", bad_variant)], spec=spec),)))
    assert not res.ok and "definition_record_invalid" in res.blockers[0]


def test_variant_chain_depth_8_ok_depth_9_rejected() -> None:
    variant_schema = VariantSchema(
        allowed_keys=("relic_id", "tier", "base", "overrides"),
        required_keys=("relic_id", "base"), override_keys=("tier",),
    )
    spec = _spec(keys=("relic_id", "tier", "base", "overrides"), variant=variant_schema)

    def chain(count: int) -> list[tuple[str, dict[str, Any]]]:
        items: list[tuple[str, dict[str, Any]]] = [("n0", {"relic_id": "n0", "tier": 1})]
        for idx in range(1, count + 1):
            items.append((f"n{idx}", {"relic_id": f"n{idx}", "base": f"relic_seed:n{idx - 1}"}))
        return items

    ok = compose_definitions(_request((_package("pack-alpha", chain(8), spec=spec),)))
    assert ok.ok, ok.blockers
    too_deep = compose_definitions(_request((_package("pack-alpha", chain(9), spec=spec),)))
    assert not too_deep.ok and too_deep.blockers[0].startswith("variant_chain_too_deep")


def test_variant_cycle_self_and_unresolved_and_kind_mismatch() -> None:
    spec = _spec(keys=("relic_id", "tier", "base", "overrides"), variant=VariantSchema(
        allowed_keys=("relic_id", "tier", "base", "overrides"),
        required_keys=("relic_id", "base"), override_keys=("tier",),
    ))
    cyc = compose_definitions(_request((_package("pack-alpha", [
        ("a", {"relic_id": "a", "base": "relic_seed:b"}),
        ("b", {"relic_id": "b", "base": "relic_seed:a"}),
    ], spec=spec),)))
    assert not cyc.ok and cyc.blockers[0].startswith("variant_cycle")

    self_ref = compose_definitions(_request((_package("pack-alpha", [("a", {"relic_id": "a", "base": "relic_seed:a"})], spec=spec),)))
    assert not self_ref.ok and self_ref.blockers[0].startswith("variant_self_reference")

    missing_id = compose_definitions(_request((_package("pack-alpha", [("a", {"relic_id": "a", "base": "relic_seed:nope"})], spec=spec),)))
    assert not missing_id.ok and missing_id.blockers[0].startswith("variant_base_unresolved")

    wrong_kind = compose_definitions(_request((_package("pack-alpha", [("a", {"relic_id": "a", "base": "other_kind:b"})], spec=spec),)))
    assert not wrong_kind.ok and wrong_kind.blockers[0].startswith(("invalid_variant_base", "definition_variant_kind_mismatch"))
    assert spec.variant is not None


def test_variant_bare_base_no_fallback_explicit_only_given_source() -> None:
    variant_schema = VariantSchema(
        allowed_keys=("relic_id", "tier", "base", "overrides"),
        required_keys=("relic_id", "base"), override_keys=("tier",),
    )
    spec = _spec(keys=("relic_id", "tier", "base", "overrides"), variant=variant_schema)
    # Base exists only in core:srd or module:pack-beta; bare base in pack-alpha must NOT find it.
    core_source = DefinitionSource(
        label="core:srd",
        records=(SourceRecord(kind="relic_seed", record_id="only_core", value={"relic_id": "only_core", "tier": 1}),),
        kind_owners={"relic_seed": "pack:pack-alpha"},
    )
    bare_variant_pkg = _package("pack-alpha", [("v", {"relic_id": "v", "base": "relic_seed:only_core"})], spec=spec)
    res = compose_definitions(_request((bare_variant_pkg,), base_sources=(core_source,)))
    assert not res.ok and res.blockers[0].startswith("variant_base_unresolved")

    # Explicit cross-package base requires requires.plugins and resolves only named source.
    beta_pkg = _package("pack-beta", [("seed", {"relic_id": "seed", "tier": 4})])
    cross_variant = {
        "relic_id": "v", "base": {"source_kind": "module", "source_id": "pack-beta", "kind": "relic_seed", "id": "seed"},
    }
    alpha_no_req = _package("pack-alpha", [("v", cross_variant)], spec=spec)
    denied = compose_definitions(_request((alpha_no_req, beta_pkg)))
    assert not denied.ok and denied.blockers[0].startswith("definition_source_not_declared")

    alpha_req = _package(
        "pack-alpha", [("v", cross_variant)], spec=spec,
        requires_plugins=({"id": "pack-beta", "minimum_version": "1.0"},),
    )
    ok = compose_definitions(_request((alpha_req, beta_pkg)))
    assert ok.ok, ok.blockers
    assert _record_of(ok, "module:pack-alpha", "relic_seed", "v")["tier"] == 4

    missing_source = dict(cross_variant)
    missing_source["base"] = {"source_kind": "module", "source_id": "pack-gone", "kind": "relic_seed", "id": "seed"}
    missing_res = compose_definitions(_request((_package("pack-alpha", [("v", missing_source)], spec=spec),)))
    assert not missing_res.ok and missing_res.blockers[0].startswith("variant_base_source_missing")


# ---- Patch graph, priority, after, expected --------------------------------


def test_priority_larger_runs_later_and_override_flips_winner() -> None:
    spec = _tier_spec()
    pb = _patch("p_b", "ember", [{"op": "set", "field": "tier", "value": 20}], package_id="pack-beta", target_package="pack-alpha", priority=20)
    pc = _patch("p_c", "ember", [{"op": "set", "field": "tier", "value": 10}], package_id="pack-gamma", target_package="pack-alpha", priority=10)
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec)
    beta = replace(_package("pack-beta", [], patches=(pb,)), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},))
    gamma = replace(_package("pack-gamma", [], patches=(pc,)), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},))

    base_res = compose_definitions(_request((alpha, beta, gamma)))
    assert base_res.ok, base_res.blockers
    assert _record_of(base_res, "module:pack-alpha", "relic_seed", "ember")["tier"] == 20
    assert base_res.order["applied_patch_order"] == [pc.patch_ref, pb.patch_ref]
    assert base_res.conflicts and base_res.conflicts[-1]["winner_patch_ref"] == pb.patch_ref

    override = compose_definitions(_request(
        (gamma, alpha, beta),  # input order shuffled
        strategy=CompositionStrategy(priority_overrides={pc.patch_ref: 30}),
    ))
    assert override.ok
    assert override.order["applied_patch_order"] == [pb.patch_ref, pc.patch_ref]
    assert _record_of(override, "module:pack-alpha", "relic_seed", "ember")["tier"] == 10
    assert base_res.snapshot["snapshot_digest"] != override.snapshot["snapshot_digest"]  # type: ignore[index]


def test_after_overrides_priority_and_package_dependency_edges() -> None:
    spec = _tier_spec()
    pb = _patch("p_b", "ember", [{"op": "set", "field": "tier", "value": 20}], package_id="pack-beta", target_package="pack-alpha", priority=20, after=("pack-gamma:patch_c:p_c",))
    pc = _patch("p_c", "ember", [{"op": "set", "field": "tier", "value": 10}], package_id="pack-gamma", target_package="pack-alpha", priority=10)
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec)
    beta = replace(_package("pack-beta", [], patches=(pb,)), sources=(), requires_plugins=({"id": "pack-gamma", "minimum_version": "1.0"}, {"id": "pack-alpha", "minimum_version": "1.0"}))
    gamma = replace(_package("pack-gamma", [], patches=(pc,)), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},))

    res = compose_definitions(_request((alpha, beta, gamma)))
    assert res.ok, res.blockers
    assert res.order["applied_patch_order"] == [pc.patch_ref, pb.patch_ref]
    assert _record_of(res, "module:pack-alpha", "relic_seed", "ember")["tier"] == 20

    # Cross-package after without direct requires.plugins rejected even if transitive.
    beta_no_req = replace(beta, requires_plugins=())
    denied = compose_definitions(_request((alpha, beta_no_req, gamma)))
    assert not denied.ok and denied.blockers[0].startswith("definition_source_not_declared")


def test_after_optional_missing_self_and_cycle_rejected() -> None:
    spec = _tier_spec()
    pkg_owner = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec)

    opt_b = _patch("opt_p", "ember", [{"op": "set", "field": "tier", "value": 2}], package_id="pack-beta", optional=True)
    use_b = _patch("use_opt", "ember", [{"op": "set", "field": "tier", "value": 3}], package_id="pack-beta", after=(opt_b.patch_ref,))
    pkg_b = replace(_package("pack-beta", [], patches=(opt_b, use_b)), sources=())
    after_opt = compose_definitions(_request((pkg_owner, pkg_b)))
    assert not after_opt.ok and after_opt.blockers[0].startswith("definition_patch_after_optional")

    missing = _patch("p_m", "ember", [{"op": "set", "field": "tier", "value": 2}], after=("pack-beta:patch_c:nope",), package_id="pack-beta")
    p_missing = replace(_package("pack-beta", [], patches=(missing,)), sources=())
    after_missing = compose_definitions(_request((pkg_owner, p_missing)))
    assert not after_missing.ok and after_missing.blockers[0].startswith("definition_patch_after_missing")

    a = _patch("p_a", "ember", [{"op": "set", "field": "tier", "value": 2}], after=("pack-alpha:patch_c:p_b",))
    b = _patch("p_b", "ember", [{"op": "set", "field": "tier", "value": 3}], after=("pack-alpha:patch_c:p_a",))
    cyc = compose_definitions(_request((replace(_package("pack-alpha", [], patches=(a, b), spec=spec), sources=()),)))
    assert not cyc.ok and cyc.blockers[0].startswith("definition_patch_order_cycle")


def test_package_dependency_missing_version_disabled_and_cycle() -> None:
    spec = _tier_spec()
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec)
    b_dep_patch = _patch("b_dep_p", "ember", [{"op": "set", "field": "tier", "value": 2}], package_id="pack-beta", target_package="pack-alpha")
    beta_dep = replace(_package("pack-beta", [], patches=(b_dep_patch,), spec=spec), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "9.0"},))
    version_bad = compose_definitions(_request((alpha, beta_dep)))
    assert not version_bad.ok and version_bad.blockers[0].startswith("definition_package_dependency_version")

    beta_missing = replace(beta_dep, requires_plugins=({"id": "pack-ghost", "minimum_version": "1"},))
    missing = compose_definitions(_request((alpha, beta_missing)))
    assert not missing.ok and missing.blockers[0].startswith("definition_package_dependency_missing")

    alpha_disabled = replace(alpha, enabled=False)
    beta_ok_req = replace(beta_dep, requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},))
    disabled = compose_definitions(_request((alpha_disabled, beta_ok_req)))
    assert not disabled.ok and disabled.blockers[0].startswith("definition_target_package_disabled")

    p_a = replace(_package("pack-a1", [("ra", {"relic_id": "ra", "tier": 1})], spec=spec), requires_plugins=({"id": "pack-b1", "minimum_version": "1"},))
    p_b = replace(_package("pack-b1", [("rb", {"relic_id": "rb", "tier": 1})], spec=spec), requires_plugins=({"id": "pack-a1", "minimum_version": "1"},))
    cyc = compose_definitions(_request((p_a, p_b)))
    assert not cyc.ok and cyc.blockers[0].startswith("composition_dependency_cycle")


def test_expected_before_digest_is_current_state_not_initial_base() -> None:
    from src.content_modules.snapshot import record_digest

    spec = _tier_spec()
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1, "tags": []})], spec=spec)
    base_digest = record_digest(alpha.sources[0].records[0].value)
    p1 = _patch("first", "ember", [{"op": "set", "field": "tier", "value": 2}], priority=1, package_id="pack-beta", target_package="pack-alpha")
    # Compute expected after-p1 digest from p1-only run.
    solo = compose_definitions(_request((alpha, replace(_package("pack-beta", [], patches=(p1,)), sources=(), package_id="pack-beta", requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},)))))
    assert solo.ok
    after_p1_digest = record_digest(_record_of(solo, "module:pack-alpha", "relic_seed", "ember") or {})

    p2_stale = _patch("second", "ember", [{"op": "set", "field": "tier", "value": 3}], priority=2, package_id="pack-beta", target_package="pack-alpha", expected_digest=base_digest)
    stale = compose_definitions(_request((alpha, replace(_package("pack-beta", [], patches=(p1, p2_stale)), sources=(), package_id="pack-beta", requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},)))))
    assert not stale.ok and stale.blockers[0].startswith("definition_patch_target_digest_mismatch")

    p2_current = replace(p2_stale, expected_digest=after_p1_digest)
    good = compose_definitions(_request((alpha, replace(_package("pack-beta", [], patches=(p1, p2_current)), sources=(), package_id="pack-beta", requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},)))))
    assert good.ok, good.blockers
    prov = [row for row in good.snapshot["provenance"] if row["ref"]["id"] == "ember"][0]  # type: ignore[index]
    assert prov["applied_patches"] == [p1.patch_ref, p2_current.patch_ref]


def test_require_expected_strategy_and_missing_warning() -> None:
    spec = _tier_spec()
    pkg = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec, patches=(
        _patch("p1", "ember", [{"op": "set", "field": "tier", "value": 2}]),
    ))
    lenient = compose_definitions(_request((pkg,)))
    assert lenient.ok
    assert any(d["code"] == "definition_patch_expected_missing" for d in lenient.diagnostics)

    strict = compose_definitions(_request((pkg,), strategy=CompositionStrategy(require_expected=True)))
    assert not strict.ok and strict.blockers[0].startswith("definition_patch_expected_missing")

    # optional:true must NOT swallow require_expected failure.
    pkg_opt = replace(pkg, patches=(replace(pkg.patches[0], optional=True),))
    strict_opt = compose_definitions(_request((pkg_opt,), strategy=CompositionStrategy(require_expected=True)))
    assert not strict_opt.ok


# ---- optional whitelist, atomicity, policy & operations ---------------------


def test_optional_only_skips_whitelist_codes() -> None:
    spec = _tier_spec()
    owner = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1, "tags": ["a"]})], spec=spec)
    p_missing = _patch("opt_missing", "ghost_id", [{"op": "set", "field": "tier", "value": 2}], package_id="pack-beta", optional=True)
    p_digest = _patch("opt_digest", "ember", [{"op": "set", "field": "tier", "value": 3}], package_id="pack-beta", optional=True, expected_digest="sha256:" + "0" * 64)
    p_forbidden = _patch("opt_bad_field", "ember", [{"op": "set", "field": "relic_id", "value": "hack"}], package_id="pack-beta", optional=True)
    patches = (p_missing, p_digest, p_forbidden)
    beta = replace(_package("pack-beta", [], patches=patches), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},))

    skipped_only = compose_definitions(_request((owner, replace(beta, patches=(p_missing, p_digest)))))
    assert skipped_only.ok, skipped_only.blockers
    skipped_refs = {item["patch_ref"] for item in skipped_only.excluded_optional_patches}
    assert skipped_refs == {p_missing.patch_ref, p_digest.patch_ref}
    assert set(skipped_only.order["skipped_optional_patch_order"]) == skipped_refs
    assert _record_of(skipped_only, "module:pack-alpha", "relic_seed", "ember")["tier"] == 1

    swallowed = compose_definitions(_request((owner, beta)))
    assert not swallowed.ok and swallowed.blockers[0].startswith("definition_patch_field_forbidden")

    for bad_patch in (
        _patch("opt_unset", "ember", [{"op": "unset", "field": "tier"}], optional=True),
        _patch("opt_merge", "ember", [{"op": "append_unique", "field": "tier", "value": 2}], optional=True),
    ):
        pkg = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec, patches=(bad_patch,))
        res = compose_definitions(_request((pkg,)))
        assert not res.ok


def test_run_operations_atomic_on_failure_and_single_patch_ops() -> None:
    from src.content_modules.composition import _run_operations

    spec = _tier_spec()
    contract = _contract(spec, "pack-alpha")
    original = {"relic_id": "ember", "tier": 1, "tags": ["a"]}
    snap_before = deepcopy(original)
    patch = _patch("atomic_p", "ember", [
        {"op": "set", "field": "tier", "value": 99},
        {"op": "set", "field": "forbidden_field", "value": 1},
    ])
    with pytest.raises(CompositionFailure):
        _run_operations(original, patch, contract)
    assert original == snap_before

    pkg = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1, "tags": ["a", "b"]})], spec=spec, patches=(
        _patch("ops", "ember", [
            {"op": "append_unique", "field": "tags", "value": "b"},
            {"op": "append_unique", "field": "tags", "value": "c"},
            {"op": "remove_value", "field": "tags", "value": "a"},
        ]),
    ))
    res = compose_definitions(_request((pkg,)))
    assert res.ok
    assert _record_of(res, "module:pack-alpha", "relic_seed", "ember")["tags"] == ["b", "c"]


def test_policy_missing_and_declared_only_kind_rejected() -> None:
    no_policy_spec = _spec()  # composition=None
    pkg = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=no_policy_spec, patches=(
        _patch("p", "ember", [{"op": "set", "field": "tier", "value": 2}]),
    ))
    res = compose_definitions(_request((pkg,)))
    assert not res.ok and res.blockers[0].startswith("definition_patch_policy_missing")

    declared_only = KindContract(kind="spell", owner_runtime="test:runtime", support_level="declared_only")
    patch_spell = _patch("p_spell", "s1", [{"op": "set", "field": "level", "value": 2}], kind="spell")
    pkg_spell = CompositionPackage(package_id="pack-alpha", patches=(patch_spell,))
    res = compose_definitions(_request((pkg_spell,), base_contracts=(declared_only,)))
    assert not res.ok and res.blockers[0].startswith("definition_kind_unsupported")


def test_replace_whole_policy_and_identity_and_validation() -> None:
    policy = CompositionPolicy(patch_fields=(), patch_operations=("replace_whole",))
    spec = _spec(policy=policy)
    good = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec, patches=(
        _patch("rw", "ember", [{"op": "replace_whole", "record": {"relic_id": "ember", "tier": 8, "name": "New"}}]),
    ))
    res = compose_definitions(_request((good,)))
    assert res.ok, res.blockers
    assert _record_of(res, "module:pack-alpha", "relic_seed", "ember") == {"relic_id": "ember", "tier": 8, "name": "New"}

    wrong_id = replace(good, patches=(_patch("rw", "ember", [{"op": "replace_whole", "record": {"relic_id": "other", "tier": 8}}]),))
    res = compose_definitions(_request((wrong_id,)))
    assert not res.ok and res.blockers[0].startswith("definition_patch_operation_invalid")


def test_tombstone_rules_and_reference_integrity() -> None:
    tomb_spec = _spec(
        ref_fields=("relic_id_ref",),
        policy=CompositionPolicy(patch_fields=("tier",), patch_operations=("set",), allow_tombstone=True),
    )
    tomb_spec = replace(tomb_spec, keys=("relic_id", "name", "tier", "tags", "relic_id_ref"), required_keys=("relic_id", "tier"))
    policy_ref_spec = tomb_spec

    # Tombstone a target still referenced by another record -> fails.
    owner = _package("pack-alpha", [
        ("a", {"relic_id": "a", "tier": 1, "relic_id_ref": "relic_seed:b"}),
        ("b", {"relic_id": "b", "tier": 2}),
    ], spec=policy_ref_spec)
    tomb_op = [{"op": "tombstone"}]
    pkg = replace(owner, patches=(_patch("tomb_b", "b", tomb_op, target_package="pack-alpha"),))
    res = compose_definitions(_request((pkg,)))
    assert not res.ok and res.blockers[0].startswith("definition_patch_tombstone_referenced")

    # Patch allow_tombstone=False explicitly -> forbidden token
    no_tomb_spec = _tier_spec()
    pkg2 = _package("pack-alpha", [("b", {"relic_id": "b", "tier": 2})], spec=no_tomb_spec, patches=(
        _patch("t", "b", tomb_op),
    ))
    res2 = compose_definitions(_request((pkg2,)))
    assert not res2.ok and res2.blockers[0].startswith("definition_patch_tombstone_forbidden")

    # Allow tombstone when later patch removes the reference? Tombstone removes b; patch a to clear ref first.
    tomb_policy = CompositionPolicy(patch_fields=("relic_id_ref",), patch_operations=("set",), allow_tombstone=True)
    spec3 = replace(policy_ref_spec, composition=tomb_policy)
    owner3 = _package("pack-alpha", [
        ("a", {"relic_id": "a", "tier": 1, "relic_id_ref": "relic_seed:b"}),
        ("b", {"relic_id": "b", "tier": 2}),
    ], spec=spec3)
    pkg3 = replace(owner3, patches=(
        _patch("tomb_b", "b", tomb_op, priority=1),
        _patch("clear_a", "a", [{"op": "set", "field": "relic_id_ref", "value": "item:external"}], priority=2),
    ))
    ok3 = compose_definitions(_request((pkg3,)))
    assert ok3.ok, ok3.blockers
    assert ok3.snapshot["tombstones"][0]["ref"]["id"] == "b"  # type: ignore[index]
    assert _record_of(ok3, "module:pack-alpha", "relic_seed", "b") is None

    # Ref to tombstoned target (without clearing) fails tombstone_referenced
    bad3 = replace(owner3, patches=(_patch("tomb_b", "b", tomb_op, priority=1),))
    res_bad = compose_definitions(_request((bad3,)))
    assert not res_bad.ok and res_bad.blockers[0].startswith("definition_patch_tombstone_referenced")


def test_ref_fields_digest_mismatch_and_cross_package_requires() -> None:
    spec = replace(_spec(ref_fields=("target_ref",)), keys=("relic_id", "tier", "tags", "target_ref"))
    beta = _package("pack-beta", [("b1", {"relic_id": "b1", "tier": 2})])
    alpha_rec = {"relic_id": "a1", "tier": 1, "target_ref": {"source_kind": "module", "source_id": "pack-beta", "kind": "relic_seed", "id": "b1", "digest": "sha256:" + "0" * 64}}
    alpha = _package("pack-alpha", [("a1", alpha_rec)], spec=spec, requires_plugins=({"id": "pack-beta", "minimum_version": "1.0"},))
    mismatch = compose_definitions(_request((alpha, beta)))
    assert not mismatch.ok and mismatch.blockers[0].startswith("definition_ref_digest_mismatch")

    alpha_no_req = replace(alpha, requires_plugins=())
    denied = compose_definitions(_request((alpha_no_req, beta)))
    assert not denied.ok and denied.blockers[0].startswith("definition_source_not_declared")


# ---- package isolation & determinism ---------------------------------------


def test_isolated_removes_failing_package_and_keeps_healthy_results() -> None:
    spec = _tier_spec()
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec)
    good_b = _patch("good_patch", "ember", [{"op": "set", "field": "tier", "value": 5}], package_id="pack-beta", target_package="pack-alpha")
    bad_c = _patch("bad_patch", "ember", [{"op": "set", "field": "relic_id", "value": "bad"}], package_id="pack-gamma", target_package="pack-alpha")
    beta = replace(_package("pack-beta", [], patches=(good_b,)), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},))
    gamma = replace(_package("pack-gamma", [], patches=(bad_c,)), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},))

    strict = compose_definitions(_request((alpha, beta, gamma)))
    assert not strict.ok and strict.snapshot is None

    isolated = compose_definitions_isolated(_request((alpha, gamma, beta)))
    assert isolated.ok and isolated.fallback_to_base is False
    assert isolated.isolated_packages == ("pack-gamma",)
    assert _record_of(isolated, "module:pack-alpha", "relic_seed", "ember")["tier"] == 5
    assert isolated.snapshot["excluded_packages"][0]["package_id"] == "pack-gamma"  # type: ignore[index]


def test_isolated_dependency_cascade_and_global_budget_fallback() -> None:
    spec = _tier_spec()
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec)
    bad_b = _patch("bad_b", "missing", [{"op": "set", "field": "tier", "value": 2}], package_id="pack-beta", target_package="pack-alpha")
    beta = replace(_package("pack-beta", [], patches=(bad_b,)), sources=())
    gamma_patch = _patch("ok_c", "ember", [{"op": "set", "field": "tier", "value": 9}], package_id="pack-gamma", target_package="pack-alpha")
    gamma = replace(
        _package("pack-gamma", [], patches=(gamma_patch,)),
        sources=(), requires_plugins=({"id": "pack-beta", "minimum_version": "1.0"},),
    )
    # gamma patch also requires pack-alpha? No: target_ref to pack-alpha requires requires.plugins!
    gamma = replace(gamma, requires_plugins=(
        {"id": "pack-beta", "minimum_version": "1.0"}, {"id": "pack-alpha", "minimum_version": "1.0"},
    ))
    isolated = compose_definitions_isolated(_request((alpha, beta, gamma)))
    # gamma depends on beta -> when beta removed, gamma's dependency is missing -> gamma removed too.
    assert isolated.ok
    assert set(isolated.isolated_packages) == {"pack-beta", "pack-gamma"}
    assert _record_of(isolated, "module:pack-alpha", "relic_seed", "ember")["tier"] == 1

    budget = compose_definitions_isolated(_request(
        (alpha,), strategy=CompositionStrategy(max_total_definitions=20000, max_snapshot_bytes=1024 * 1024),
    ))
    assert budget.ok

    tiny = CompositionStrategy(max_total_definitions=20000, max_snapshot_bytes=1024)
    over = compose_definitions(_request((alpha,), strategy=tiny))
    assert not over.ok and over.blockers[0].startswith("composition_budget_exceeded")


def test_target_filtering_host_vs_ruleset_and_capability_checks() -> None:
    host_spec = _spec(kind="relic_seed", target=HOST_TARGET)
    host_pkg = _package("pack-alpha", [("h", {"relic_id": "h", "tier": 1})], spec=host_spec, target=HOST_TARGET)
    # Request host target: ruleset runtime metadata id used only for ruleset check; host check passes.
    res_host = compose_definitions(_request((host_pkg,), target=HOST_TARGET))
    assert res_host.ok, res_host.blockers
    assert len(res_host.snapshot["sources"]) == 1  # type: ignore[index]

    cap_target = CompositionTarget("ruleset", "test:runtime", 1, required_capabilities=("bit_off",))
    cap_res = compose_definitions(_request((), target=cap_target))
    assert not cap_res.ok and cap_res.blockers[0].startswith("definition_runtime_capability_unsupported")

    unknown_rt = compose_definitions(_request((), target=CompositionTarget("ruleset", "other:runtime", 1)))
    assert not unknown_rt.ok and unknown_rt.blockers[0].startswith("definition_runtime_unavailable")


def test_sixth_kind_policy_no_dnd_hardcoding() -> None:
    # A hypothetical C4 'spell' contract with its own validator, variant and policy.
    def validate_spell(record: Any, owner_source: str = "") -> dict[str, Any]:
        if not isinstance(record, dict) or not isinstance(record.get("spell_id"), str):
            raise ValueError("spell_id required")
        level = record.get("level")
        if not isinstance(level, int) or isinstance(level, bool) or not 0 <= level <= 9:
            raise ValueError("level out of range")
        out = dict(record)
        out.setdefault("tags", [])
        return out

    policy = CompositionPolicy(
        patch_fields=("level", "tags"), patch_operations=("set", "append_unique"),
        variant_builder=None,
    )
    contract = KindContract(
        kind="spell", owner_runtime="test:runtime", record_id_field="spell_id",
        keys=("spell_id", "name", "level", "tags", "base", "overrides"),
        required_keys=("spell_id", "name", "level"), validator=validate_spell,
        base_allowed=True,
        variant=VariantSchema(
            allowed_keys=("spell_id", "level", "base", "overrides"),
            required_keys=("spell_id", "base"), override_keys=("level",),
        ),
        composition=policy,
    )
    source = DefinitionSource(
        label="module:pack-spell", package_id="pack-spell",
        records=(
            SourceRecord(kind="spell", record_id="spark", value={"spell_id": "spark", "name": "Spark", "level": 1}, schema_version=1),
            SourceRecord(kind="spell", record_id="spark_up", value={"spell_id": "spark_up", "base": "spell:spark", "overrides": {"level": 2}}, schema_version=1),
        ),
        kind_owners={"spell": "test:runtime"},
    )
    patch = DefinitionPatch(
        patch_id="boost", contribution_id="c", package_id="pack-spell", target=TARGET,
        target_ref=_ref("pack-spell", "spell", "spark_up"),
        operations=({"op": "set", "field": "level", "value": 4},),
    )
    pkg = CompositionPackage(package_id="pack-spell", sources=(source,), contracts=(contract,), patches=(patch,))
    res = compose_definitions(_request((pkg,), base_contracts=(contract,)))
    assert res.ok, res.blockers
    assert _record_of(res, "module:pack-spell", "spell", "spark_up")["level"] == 4
    assert _record_of(res, "module:pack-spell", "spell", "spark")["level"] == 1  # prototype not re-materialized


def test_composition_shuffles_do_not_change_snapshot_digest() -> None:
    from src.content_modules.snapshot import record_digest

    spec = _tier_spec()
    base_a = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1, "tags": []})], spec=spec)
    p_b = _patch("pb", "ember", [{"op": "append_unique", "field": "tags", "value": "b"}], package_id="pack-beta", target_package="pack-alpha", priority=10)
    p_c = _patch("pc", "ember", [{"op": "append_unique", "field": "tags", "value": "c"}], package_id="pack-gamma", target_package="pack-alpha", priority=20)
    pkgs = [
        base_a,
        replace(_package("pack-beta", [], patches=(p_b,)), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},)),
        replace(_package("pack-gamma", [], patches=(p_c,)), sources=(), requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},)),
    ]
    reference = compose_definitions(_request(tuple(pkgs)))
    assert reference.ok
    rng = random.Random(42)
    for _ in range(12):
        shuffled = list(pkgs)
        rng.shuffle(shuffled)
        res = compose_definitions(_request(tuple(shuffled)))
        assert res.ok and res.snapshot["snapshot_digest"] == reference.snapshot["snapshot_digest"]  # type: ignore[index]
        assert snapshot_json(res.snapshot) == snapshot_json(reference.snapshot)  # type: ignore[arg-type]
    assert record_digest({"a": 1}) != record_digest({"a": True})


# ---- Maintainer review L5b1 pre-merge deltas (2026-12-29) -------------------


def test_target_bucket_groups_by_scope_and_runtime_id_not_min_version() -> None:
    target_min1 = CompositionTarget("ruleset", "test:runtime", 1)
    target_min2 = CompositionTarget("ruleset", "test:runtime", 2)
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=_tier_spec(), target=target_min1)
    p_b = _patch(
        "b_tune", "ember", [{"op": "set", "field": "tier", "value": 7}],
        package_id="pack-beta", target_package="pack-alpha", target=target_min2,
    )
    beta = replace(
        _package("pack-beta", [], patches=(p_b,), spec=_tier_spec(), target=target_min2), sources=(),
        requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},),
    )
    res = compose_definitions(_request((alpha, beta), target=target_min1))
    assert res.ok, res.blockers
    assert _record_of(res, "module:pack-alpha", "relic_seed", "ember")["tier"] == 7
    assert res.order["applied_patch_order"] == [p_b.patch_ref]


def test_target_admission_version_checked_against_runtime_metadata() -> None:
    target_min1 = CompositionTarget("ruleset", "test:runtime", 1)
    target_min2 = CompositionTarget("ruleset", "test:runtime", 2)
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], target=target_min1)
    p_b = _patch(
        "b_tune", "ember", [{"op": "set", "field": "tier", "value": 7}],
        package_id="pack-beta", target_package="pack-alpha", target=target_min2,
    )
    beta = replace(
        _package("pack-beta", [], patches=(p_b,), target=target_min2), sources=(),
        requires_plugins=({"id": "pack-alpha", "minimum_version": "1.0"},),
    )
    req_v1 = replace(
        _request((alpha, beta), target=target_min1),
        runtime=RuntimeTargetMetadata("test:runtime", 1, RUNTIME_META.capabilities),
    )
    denied = compose_definitions(req_v1)
    assert not denied.ok
    assert denied.blockers[0].startswith("definition_runtime_unavailable")

    # A record carrying an explicit target with higher minimum version is also an admission predicate.
    alpha_v2_rec = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], target=target_min2)
    denied_rec = compose_definitions(_request((alpha_v2_rec,), target=target_min1))
    # _request default runtime version is 2 (>= 2 passes); force runtime version 1 to verify rejection.
    denied_rec_v1 = compose_definitions(replace(
        _request((alpha_v2_rec,), target=target_min1),
        runtime=RuntimeTargetMetadata("test:runtime", 1, RUNTIME_META.capabilities),
    ))
    assert denied_rec.ok
    assert not denied_rec_v1.ok and denied_rec_v1.blockers[0].startswith("definition_runtime_unavailable")


def test_optional_cross_package_patch_exempts_requires_plugins() -> None:
    spec = _tier_spec()
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})], spec=spec)
    opt_patch = _patch(
        "opt_tune", "ember", [{"op": "set", "field": "tier", "value": 7}],
        package_id="pack-beta", target_package="pack-alpha", optional=True,
    )
    beta_opt = replace(_package("pack-beta", [], patches=(opt_patch,)), sources=())

    alone = compose_definitions(_request((beta_opt,)))
    assert alone.ok, alone.blockers
    assert len(alone.excluded_optional_patches) == 1
    assert alone.excluded_optional_patches[0]["patch_ref"] == opt_patch.patch_ref
    assert alone.excluded_optional_patches[0]["code"] == "definition_patch_target_missing"

    together = compose_definitions(_request((alpha, beta_opt)))
    assert together.ok, together.blockers
    assert _record_of(together, "module:pack-alpha", "relic_seed", "ember")["tier"] == 7
    assert not together.excluded_optional_patches

    # Disabled target package without requires.plugins also skips cleanly as optional.
    disabled_target = compose_definitions(_request((replace(alpha, enabled=False), beta_opt)))
    assert disabled_target.ok, disabled_target.blockers
    assert len(disabled_target.excluded_optional_patches) == 1
    assert disabled_target.excluded_optional_patches[0]["code"] in {
        "definition_patch_target_missing", "definition_target_package_disabled",
    }


def test_non_optional_cross_package_patch_still_requires_plugins() -> None:
    alpha = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})])
    hard_patch = _patch(
        "hard_tune", "ember", [{"op": "set", "field": "tier", "value": 7}],
        package_id="pack-beta", target_package="pack-alpha", optional=False,
    )
    beta_hard = replace(_package("pack-beta", [], patches=(hard_patch,)), sources=())

    together = compose_definitions(_request((alpha, beta_hard)))
    assert not together.ok
    assert together.blockers[0].startswith("definition_source_not_declared")

    alone = compose_definitions(_request((beta_hard,)))
    assert not alone.ok



@pytest.mark.parametrize(("maximum", "expected"), [(None, True), (2, True), (1, False)])
def test_composition_checks_declared_ruleset_version_bounds(maximum, expected):
    from dataclasses import replace

    from src.content_modules.version_requirements import normalize_ruleset_requirements

    entry = {"id": RUNTIME_META.id, "minimum_version": 1}
    if maximum is not None:
        entry["maximum_version"] = maximum
    requirements = normalize_ruleset_requirements({"requires": {"rulesets": [entry]}})
    pkg = _package("pack-alpha", [("ember", {"relic_id": "ember", "tier": 1})])
    result = compose_definitions(_request((replace(pkg, requires_rulesets=tuple(requirements)),)))
    assert result.ok is expected
    if not expected:
        assert any("definition_runtime_unavailable" in item for item in result.blockers)
