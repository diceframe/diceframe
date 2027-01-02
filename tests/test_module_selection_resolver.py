"""B02 regression: per-game selection closure decided by one pure resolver.

Every scenario below is original synthetic content (harbor/lost-beacon/coast/
tide/loop families).  The resolver under test is the production module
``src/content_modules/module_selection.py``; dependency ordering and version
comparison are still the REAL ``composition_graph`` / graph-version gates —
this suite adds the selection-layer decisions A03 registered as gaps
(P13, P16-P17, P22, P23, P25-P26, P28, P29, P31-P36; P36 shares the
source-ambiguous capability with P26).
"""
from __future__ import annotations

from typing import Any

from src.content_modules.module_selection import (
    MAX_ROOTS,
    SelectionPackage,
    SelectionRequest,
    resolve_selection,
)

DND_RT = "core:dnd2024"
TIDE_RT = "community:tide"


def _pkg(
    pid: str,
    *,
    version: str = "1.0.0",
    deps: dict[str, str] | None = None,
    requires_runtime: str | None = DND_RT,
    runtime_range: tuple[int, int] | None = None,
    enabled: bool = True,
    granted: bool = True,
    requires_grant: bool = False,
    is_provider: bool = False,
    source_id: str = "",
    contributes_kinds: tuple[str, ...] = (),
    has_catalog_content: bool = False,
    attribution_ambiguous: bool = False,
) -> SelectionPackage:
    runtime_requirements: tuple[dict[str, Any], ...] = ()
    if requires_runtime is not None and runtime_range is not None:
        runtime_requirements = ({"id": requires_runtime, "minimum_version": runtime_range[0], "maximum_version": runtime_range[1]},)
    elif requires_runtime is not None:
        runtime_requirements = ({"id": requires_runtime, "minimum_version": 1},)
    return SelectionPackage(
        package_id=pid,
        version=version,
        requires_plugins=tuple(
            {"id": dep, "minimum_version": minimum} for dep, minimum in sorted((deps or {}).items())
        ),
        runtime_requirements=runtime_requirements,
        enabled=enabled,
        granted=granted,
        requires_grant=requires_grant,
        is_provider=is_provider,
        source_id=source_id or "store",
        contributes_kinds=contributes_kinds,
        has_catalog_content=has_catalog_content,
        attribution_ambiguous=attribution_ambiguous,
    )


def _inventory() -> dict[str, list[SelectionPackage]]:
    return {
        "harbor-heroes": [_pkg("harbor-heroes", version="1.2.0", has_catalog_content=True, contributes_kinds=("background",))],
        "lost-beacon": [_pkg("lost-beacon", deps={"harbor-heroes": "1.1.0"}, has_catalog_content=True)],
        "harbor-fix": [_pkg("harbor-fix", deps={"harbor-heroes": "1.2.0"})],
        "harbor-extra": [_pkg("harbor-extra", deps={"harbor-heroes": "1.1.0"})],
        "harbor-suite": [_pkg("harbor-suite", deps={"harbor-fix": "1.0.0", "harbor-extra": "1.0.0"})],
        "coast-art": [_pkg("coast-art", requires_runtime=None)],
        "tide-manual": [_pkg("tide-manual", requires_runtime=TIDE_RT, contributes_kinds=("tide_art",))],
        "lantern-hook": [_pkg("lantern-hook", requires_grant=True, contributes_kinds=("mechanics",))],
        "future-boats": [_pkg("future-boats", runtime_range=(2, 2))],
        "tag-only": [_pkg("tag-only", requires_runtime=None, has_catalog_content=True, attribution_ambiguous=True)],
        "loop-left": [_pkg("loop-left", deps={"loop-right": "1.0.0"})],
        "loop-right": [_pkg("loop-right", deps={"loop-left": "1.0.0"})],
        "loop-self": [_pkg("loop-self", deps={"loop-self": "1.0.0"})],
        "tide-provider": [_pkg("tide-provider", is_provider=True, requires_runtime=None)],
    }


def _req(**kw: Any) -> SelectionRequest:
    defaults: dict[str, Any] = {
        "requested": (), "runtime_id": DND_RT, "runtime_version": 1,
        "runtime_available": True, "provider_trusted": True, "mechanics_available": True,
    }
    defaults.update(kw)
    return SelectionRequest(**defaults)


def _codes(result: Any) -> set[str]:
    return {b.code for b in result.blockers}


def test_positive_roots_owner_closure_and_dedupe() -> None:
    inv = _inventory()

    # P01
    assert resolve_selection(inv, _req()).ordered == ()
    # P02
    assert resolve_selection(inv, _req(requested=("harbor-heroes",))).selected_ids == ("harbor-heroes",)
    # P03: owner pulls dependency, recommended coast-art NOT auto-selected
    r3 = resolve_selection(inv, _req(owner_package_id="lost-beacon"))
    assert r3.ok and r3.selected_ids == ("harbor-heroes", "lost-beacon")
    assert [row["reason"] for row in r3.ordered] == ["dependency", "adventure_owner"]
    assert r3.ordered[0]["required_by"] == ["lost-beacon"]
    # P04
    r4 = resolve_selection(inv, _req(requested=("coast-art",), owner_package_id="lost-beacon"))
    assert r4.selected_ids == ("coast-art", "harbor-heroes", "lost-beacon")
    # P05: duplicate roots normalize, dependency installs once
    r5 = resolve_selection(inv, _req(requested=("harbor-heroes", "lost-beacon", "harbor-heroes")))
    assert r5.selected_ids == ("harbor-heroes", "lost-beacon")
    # P06: diamond shares harbor-heroes (ordered list is deps-first, Kahn order;
    # the original scenario listings are canonical sets, not load order)
    r6 = resolve_selection(inv, _req(requested=("harbor-suite",)))
    assert r6.selected_ids == ("harbor-heroes", "harbor-extra", "harbor-fix", "harbor-suite")


def test_blockers_missing_version_disabled_and_cycle() -> None:
    inv = _inventory()

    # P07: missing transitive dependency
    broken = {k: v for k, v in inv.items() if k != "harbor-heroes"}
    r7 = resolve_selection(broken, _req(requested=("harbor-suite",)))
    assert not r7.ok and r7.selected_ids == () and "package_missing" in _codes(r7)
    assert any(b.package_id == "harbor-heroes" for b in r7.blockers)

    # P08: installed but disabled dependency
    disabled = dict(inv)
    disabled["harbor-heroes"] = [_pkg("harbor-heroes", version="1.2.0", enabled=False)]
    r8 = resolve_selection(disabled, _req(requested=("lost-beacon",)))
    assert not r8.ok and "package_disabled" in _codes(r8)

    # P09: dependency version too low
    low = dict(inv)
    low["harbor-heroes"] = [_pkg("harbor-heroes", version="1.0.9")]
    r9 = resolve_selection(low, _req(requested=("lost-beacon",)))
    assert not r9.ok and "package_version" in _codes(r9)

    # P10: semver 1.10.0 satisfies >= 1.2.0
    higher = dict(inv)
    higher["harbor-heroes"] = [_pkg("harbor-heroes", version="1.10.0")]
    r10 = resolve_selection(higher, _req(requested=("harbor-fix",)))
    assert r10.ok and r10.selected_ids == ("harbor-heroes", "harbor-fix")

    # P11/P12: two-package cycle and self-cycle; no executable set
    for roots in (("loop-left",), ("loop-self",)):
        rc = resolve_selection(inv, _req(requested=roots))
        assert not rc.ok and "dependency_cycle" in _codes(rc) and rc.selected_ids == ()


def test_runtime_provider_and_version_decisions() -> None:
    inv = _inventory()

    # P13: harbor-heroes cannot be used under community:tide
    r13 = resolve_selection(inv, _req(requested=("harbor-heroes",), runtime_id=TIDE_RT))
    assert not r13.ok and "wrong_runtime" in _codes(r13)

    # P14: external rule consumes its own type
    r14 = resolve_selection(inv, _req(requested=("tide-manual",), runtime_id=TIDE_RT))
    assert r14.ok and r14.selected_ids == ("tide-manual",)

    # P15: external runtime does not consume the declared kind
    r15 = resolve_selection(
        inv, _req(requested=("tide-manual",), runtime_id=TIDE_RT, supported_kinds=frozenset({"tide_other"})),
    )
    assert not r15.ok and "unsupported_kind" in _codes(r15)

    # P16: external runtime missing
    r16 = resolve_selection(inv, _req(requested=("tide-manual",), runtime_id=TIDE_RT, runtime_available=False))
    assert not r16.ok and "runtime_missing" in _codes(r16) and r16.selected_ids == ()

    # P17: provider present but not trusted
    r17 = resolve_selection(inv, _req(requested=("tide-manual",), runtime_id=TIDE_RT, provider_trusted=False))
    assert not r17.ok and "provider_denied" in _codes(r17)

    # P18/P19/P20: closed interval [2, 2]
    assert "runtime_version" in _codes(resolve_selection(inv, _req(requested=("future-boats",))))
    r19 = resolve_selection(inv, _req(requested=("future-boats",), runtime_version=2))
    assert r19.ok and r19.selected_ids == ("future-boats",)
    assert "runtime_version" in _codes(resolve_selection(inv, _req(requested=("future-boats",), runtime_version=3)))

    # P21: ruleset-neutral art is usable under another runtime
    r21 = resolve_selection(inv, _req(requested=("coast-art",), runtime_id=TIDE_RT))
    assert r21.ok and r21.selected_ids == ("coast-art",)

    # P22: tag-only catalog content has no unique runtime owner
    r22 = resolve_selection(inv, _req(requested=("tag-only",)))
    assert not r22.ok and "ambiguous_target" in _codes(r22)

    # P23/P24/P25: sandbox permission and host mechanics capability
    ungranted = dict(inv)
    ungranted["lantern-hook"] = [_pkg("lantern-hook", requires_grant=True, granted=False)]
    r23 = resolve_selection(ungranted, _req(requested=("lantern-hook",)))
    assert not r23.ok and "permission" in _codes(r23)
    r24 = resolve_selection(inv, _req(requested=("lantern-hook",)))
    assert r24.ok and r24.selected_ids == ("lantern-hook",)
    r25 = resolve_selection(inv, _req(requested=("lantern-hook",), mechanics_available=False))
    assert not r25.ok and "mechanics_unavailable" in _codes(r25)


def test_source_ambiguity_and_scope_refs() -> None:
    inv = _inventory()

    # P26: same id from two sources, directly requested
    ambiguous = dict(inv)
    ambiguous["harbor-heroes"] = [
        _pkg("harbor-heroes", version="1.2.0", source_id="store-a"),
        _pkg("harbor-heroes", version="1.2.0", source_id="store-b"),
    ]
    r26 = resolve_selection(ambiguous, _req(requested=("harbor-heroes",)))
    assert not r26.ok and "source_ambiguous" in _codes(r26) and r26.selected_ids == ()

    # P27: unrelated broken/ungranted packages do not pollute a valid preview
    polluted = dict(inv)
    polluted["harbor-heroes"] = [_pkg("harbor-heroes", version="1.2.0", enabled=False)]
    polluted["lantern-hook"] = [_pkg("lantern-hook", requires_grant=True, granted=False)]
    r27 = resolve_selection(polluted, _req(requested=("coast-art",)))
    assert r27.ok and r27.selected_ids == ("coast-art",)

    # P28: submitted ref outside the selected scope
    r28 = resolve_selection(inv, _req(requested=(), submitted_refs=("harbor-heroes",)))
    assert not r28.ok and "reference_outside_scope" in _codes(r28)

    # P30: adventure's dependency is available for character selection
    r30 = resolve_selection(inv, _req(requested=("lost-beacon",), submitted_refs=("harbor-heroes",)))
    assert r30.ok and set(r30.selected_ids) == {"harbor-heroes", "lost-beacon"}


def test_invalid_shapes_disabled_root_and_owner_edges() -> None:
    inv = _inventory()

    # P29: missing requested list is invalid, never "no selection"
    r29 = resolve_selection(inv, _req(requested=None))
    assert not r29.ok and "invalid_selection" in _codes(r29)

    # P31: disabled root must be rejected, not silently accepted
    disabled_root = dict(inv)
    disabled_root["harbor-heroes"] = [_pkg("harbor-heroes", version="1.2.0", enabled=False)]
    r31 = resolve_selection(disabled_root, _req(requested=("harbor-heroes",)))
    assert not r31.ok and "package_disabled" in _codes(r31) and r31.selected_ids == ()

    # P32: absent owner falls back to nothing (no same-name substitution)
    missing_owner = {k: v for k, v in inv.items() if k != "lost-beacon"}
    r32 = resolve_selection(missing_owner, _req(owner_package_id="lost-beacon"))
    assert not r32.ok and "package_missing" in _codes(r32)

    # P33: selected adventure cannot bypass its owner package's runtime
    r33 = resolve_selection(inv, _req(owner_package_id="lost-beacon", runtime_id=TIDE_RT))
    assert not r33.ok and "wrong_runtime" in _codes(r33)

    # P34/P35: string-instead-of-list and empty-ID filtering
    assert "invalid_selection" in _codes(resolve_selection(inv, _req(requested="coast-art")))
    r35 = resolve_selection(inv, _req(requested=("coast-art", "")))
    assert not r35.ok and "invalid_selection" in _codes(r35)

    # P36: ambiguity discovered on a transitive dependency
    ambiguous_dep = dict(inv)
    ambiguous_dep["harbor-heroes"] = [
        _pkg("harbor-heroes", version="1.2.0", source_id="store-a"),
        _pkg("harbor-heroes", version="1.2.0", source_id="store-b"),
    ]
    r36 = resolve_selection(ambiguous_dep, _req(requested=("harbor-suite",)))
    assert not r36.ok and "source_ambiguous" in _codes(r36)
    assert any(b.package_id == "harbor-heroes" for b in r36.blockers)


def test_providers_are_not_content_and_limits_hold() -> None:
    inv = _inventory()

    # A runtime provider is never a content selection member.
    rp = resolve_selection(inv, _req(requested=("tide-provider",), runtime_id=TIDE_RT))
    assert not rp.ok and "provider_not_selectable" in _codes(rp)

    # Graph budget: more roots than MAX_ROOTS -> stable limit diagnostic.
    many = tuple(f"coast-art-{i}" for i in range(MAX_ROOTS + 1))
    huge = dict(inv)
    for i in range(MAX_ROOTS + 1):
        huge[f"coast-art-{i}"] = [_pkg(f"coast-art-{i}", requires_runtime=None)]
    rl = resolve_selection(huge, _req(requested=many))
    assert not rl.ok and "selection_limit_exceeded" in _codes(rl)
    assert len(rl.blockers) <= 32

    # Resolver never raises on garbage inventory entries.
    garbage = {"x": [_pkg("x")]}
    assert resolve_selection(garbage, _req(requested=("x",))).ok
