"""Scenario factories for per-game module selection semantics (offline).

Self-made synthetic fixtures only (harbor/lost-beacon/coast/tide/loop families,
no third-party content).  This file lives purely in the test layer:

- Package manifests are validated through the REAL production normalizers
  (``normalize_plugin_requirements`` / ``normalize_ruleset_requirements``), so
  every scenario package is an actually legal manifest shape.
- Closure / ordering / missing / version / disabled / cycle verdicts come from
  the REAL production resolver ``composition_graph.topological_packages`` and
  ``plugin_version_satisfies`` / ``ruleset_version_satisfies``.
- Selection-level semantics that have NO production resolver yet (grant,
  trust, source ambiguity, kind support, cross-scope refs, input validation)
  are recorded as explicit gaps: they are classified in ``UNDECIDABLE_CASES``
  and never asserted with invented results.
"""
from __future__ import annotations

from typing import Any

import pytest

from src.content_modules.composition_graph import topological_packages
from src.content_modules.composition_types import CompositionPackage
from src.content_modules.version_requirements import (
    normalize_plugin_requirements,
    normalize_ruleset_requirements,
    plugin_version_satisfies,
    ruleset_version_satisfies,
)

DND_RT = "core:dnd2024"


def _manifest(
    pid: str,
    *,
    version: str = "1.0.0",
    deps: dict[str, str] | None = None,
    runtime: str | None = DND_RT,
    runtime_range: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """A legal plugin.json manifest fragment for one scenario package."""
    requires: dict[str, Any] = {}
    if runtime is not None and runtime_range is not None:
        requires["rulesets"] = [{
            "id": runtime,
            "minimum_version": runtime_range[0],
            "maximum_version": runtime_range[1],
        }]
    elif runtime is not None:
        requires["rulesets"] = [{"id": runtime, "minimum_version": 1}]
    if deps:
        requires["plugins"] = [
            {"id": dep_id, "minimum_version": minimum} for dep_id, minimum in sorted(deps.items())
        ]
    manifest: dict[str, Any] = {"id": pid, "version": version, "plugin_type": "content-pack"}
    if requires:
        manifest["requires"] = requires
    return manifest


def _package(pid: str, *, enabled: bool = True, **kw: Any) -> CompositionPackage:
    manifest = _manifest(pid, **kw)
    return CompositionPackage(
        package_id=str(manifest["id"]),
        package_version=str(manifest["version"]),
        requires_plugins=tuple(normalize_plugin_requirements(manifest)),
        requires_rulesets=tuple(normalize_ruleset_requirements(manifest)),
        enabled=enabled,
    )


def _base_inventory() -> dict[str, CompositionPackage]:
    return {
        pkg.package_id: pkg
        for pkg in (
            _package("harbor-heroes", version="1.2.0"),
            _package("lost-beacon", deps={"harbor-heroes": "1.1.0"}),
            _package("harbor-fix", deps={"harbor-heroes": "1.2.0"}),
            _package("harbor-extra", deps={"harbor-heroes": "1.1.0"}),
            _package("harbor-suite", deps={"harbor-fix": "1.0.0", "harbor-extra": "1.0.0"}),
            _package("coast-art", runtime=None),
            _package("tide-manual", runtime="community:tide"),
            _package("lantern-hook"),
            _package("future-boats", runtime_range=(2, 2)),
            _package("loop-left", deps={"loop-right": "1.0.0"}),
            _package("loop-right", deps={"loop-left": "1.0.0"}),
            _package("loop-self", deps={"loop-self": "1.0.0"}),
        )
    }


def _resolve_case(
    inventory: dict[str, CompositionPackage],
    roots: list[str],
) -> list[str]:
    """Run the REAL production closure resolver for one scenario."""
    ordered, _closure = topological_packages(inventory, set(roots))
    return ordered


def _assert_selection_shape(selected: list[str], expected: set[str]) -> None:
    # Set equality, no duplicates, and every dependency precedes its users.
    assert len(selected) == len(set(selected)), selected
    assert set(selected) == expected, selected
    inventory = _base_inventory()
    seen: set[str] = set()
    for pid in selected:
        for req in inventory[pid].requires_plugins:
            dep_id = str(req.get("id") or "")
            if dep_id in expected:
                assert dep_id in seen, f"{dep_id} must precede {pid}"
        seen.add(pid)


def test_explicit_roots_and_owner_closure_decided_by_real_resolver() -> None:
    inventory = _base_inventory()

    # P01: no extra selection -> empty closure.
    assert _resolve_case(inventory, []) == []

    # P02: base content package is selected directly, no self-dependency.
    _assert_selection_shape(_resolve_case(inventory, ["harbor-heroes"]), {"harbor-heroes"})

    # P03: adventure owner pulls its dependency; recommended coast-art NOT auto-selected.
    _assert_selection_shape(_resolve_case(inventory, ["lost-beacon"]), {"harbor-heroes", "lost-beacon"})

    # P04: explicitly requested recommended asset joins the closure.
    _assert_selection_shape(
        _resolve_case(inventory, ["coast-art", "lost-beacon"]),
        {"coast-art", "harbor-heroes", "lost-beacon"},
    )

    # P05: duplicate roots normalize; the shared dependency installs once.
    _assert_selection_shape(
        _resolve_case(inventory, ["harbor-heroes", "lost-beacon", "harbor-heroes"]),
        {"harbor-heroes", "lost-beacon"},
    )

    # P06: diamond dependency shares harbor-heroes.
    _assert_selection_shape(
        _resolve_case(inventory, ["harbor-suite"]),
        {"harbor-extra", "harbor-fix", "harbor-heroes", "harbor-suite"},
    )


def test_blockers_reported_by_real_resolver(tmp_path: Any) -> None:  # noqa: ARG001
    from src.content_modules.composition_types import CompositionFailure

    inventory = _base_inventory()

    # P07: missing transitive dependency.
    broken = {k: v for k, v in inventory.items() if k != "harbor-heroes"}
    with pytest.raises(CompositionFailure) as missing:
        _resolve_case(broken, ["harbor-suite"])
    assert missing.value.code == "definition_package_dependency_missing"
    assert "harbor-heroes" in missing.value.detail

    # P08: installed but disabled dependency.
    disabled = dict(inventory)
    disabled["harbor-heroes"] = _package("harbor-heroes", version="1.2.0", enabled=False)
    with pytest.raises(CompositionFailure) as dis:
        _resolve_case(disabled, ["lost-beacon"])
    assert dis.value.code == "definition_target_package_disabled"

    # P09: dependency version too low (1.0.9 < 1.1.0).
    low = dict(inventory)
    low["harbor-heroes"] = _package("harbor-heroes", version="1.0.9")
    with pytest.raises(CompositionFailure) as ver:
        _resolve_case(low, ["lost-beacon"])
    assert ver.value.code == "definition_package_dependency_version"

    # P31 status: a disabled ROOT is NOT rejected by the current graph layer —
    # recorded gap for the future selection resolver (see UNDECIDABLE_CASES).
    roots_disabled = dict(inventory)
    roots_disabled["harbor-heroes"] = _package("harbor-heroes", version="1.2.0", enabled=False)
    assert _resolve_case(roots_disabled, ["harbor-heroes"]) == ["harbor-heroes"]


def test_cycles_and_semver_decided_by_real_resolver() -> None:
    from src.content_modules.composition_types import CompositionFailure

    inventory = _base_inventory()

    # P10: semantic comparison — 1.10.0 satisfies >= 1.2.0.
    higher = dict(inventory)
    higher["harbor-heroes"] = _package("harbor-heroes", version="1.10.0")
    _assert_selection_shape(_resolve_case(higher, ["harbor-fix"]), {"harbor-fix", "harbor-heroes"})

    # P11/P12: two-package cycle and self-cycle.
    for roots in (["loop-left"], ["loop-self"]):
        with pytest.raises(CompositionFailure) as cyc:
            _resolve_case(inventory, roots)
        assert cyc.value.code == "composition_dependency_cycle"


def test_runtime_range_uses_real_inclusive_bounds() -> None:
    # P18/P19/P20: [2, 2] closed interval against real normalize + satisfies.
    manifest = _manifest("future-boats", runtime=DND_RT, runtime_range=(2, 2))
    normalized = normalize_ruleset_requirements(manifest)
    assert len(normalized) == 1
    requirement = normalized[0]
    assert ruleset_version_satisfies(requirement, 1) is False
    assert ruleset_version_satisfies(requirement, 2) is True
    assert ruleset_version_satisfies(requirement, 3) is False

    # Malformed bounds are rejected by the real normalizer (never guessed).
    with pytest.raises(ValueError):
        normalize_ruleset_requirements({
            "requires": {"rulesets": [{"id": DND_RT, "minimum_version": 3, "maximum_version": 2}]},
        })
    with pytest.raises(ValueError):
        normalize_ruleset_requirements({
            "requires": {"rulesets": [{"id": DND_RT, "minimum_version": 0}]},
        })


def test_external_sample_manifest_is_legal_but_not_consumable_yet() -> None:
    # P14 fixture: an independent external-ruleset package has a legal manifest
    # (real normalizer accepts it), but nothing in production can consume a
    # community:tide kind yet — the manifest is data, never a fake runtime.
    manifest = _manifest("tide-manual", runtime="community:tide")
    assert normalize_ruleset_requirements(manifest) == [
        {"id": "community:tide", "minimum_version": 1},
    ]

    # P21: a ruleset-neutral art package carries no runtime requirement at all.
    neutral = _manifest("coast-art", runtime=None)
    assert normalize_ruleset_requirements(neutral) == []
    assert normalize_plugin_requirements(neutral) == []


# Selection-level semantics that had NO production resolver at A03 time.
# B02 later implemented the selection layer in production
# (``src/content_modules/module_selection.py``) and its suite
# (``tests/test_module_selection_resolver.py``) decides these scenarios for
# real; this historical registry is kept so the gap can never silently
# regress to "asserted without an implementation".
UNDECIDABLE_CASES: dict[str, str] = {
    "P13": "wrong_runtime: cross-ruleset rejection is a selection-layer rule",
    "P15": "unsupported_kind: external kind consumption needs the runtime",
    "P16": "runtime_missing: provider availability is host state",
    "P17": "provider_denied: trust grant is host state",
    "P22": "ambiguous_target: tag-only targeting needs explicit target rule",
    "P23": "permission: sandbox grant gating is host state",
    "P25": "mechanics_unavailable: host capability probe",
    "P26": "source_ambiguous: same-ID multi-source needs source tracking",
    "P28": "reference_outside_scope: submitted refs need the per-game scope",
    "P29": "invalid_selection: input shape validation belongs to the resolver",
    "P31": "disabled_root: graph layer accepts disabled roots (gap proven above)",
    "P33": "wrong_runtime_owner: owner-vs-runtime check is selection-layer",
    "P34": "invalid_selection: string-instead-of-list input validation",
    "P35": "invalid_selection: empty-ID filtering must not become no-selection",
}


def test_undecidable_selection_semantics_are_registered_as_gaps() -> None:
    # The gap registry must stay honest: every known selection-level scenario
    # is listed, and the decidable subset above never silently grows fakes.
    assert len(UNDECIDABLE_CASES) == 14
    assert all(reason for reason in UNDECIDABLE_CASES.values())
    # P27 (disabled/ungranted packs outside the closure do not pollute the
    # selected set) IS decidable today through the real resolver:
    inventory = {
        pid: pkg for pid, pkg in _base_inventory().items()
        if pid in {"coast-art", "harbor-heroes", "lantern-hook"}
    }
    inventory["harbor-heroes"] = _package("harbor-heroes", version="1.2.0", enabled=False)
    assert _resolve_case(inventory, ["coast-art"]) == ["coast-art"]
