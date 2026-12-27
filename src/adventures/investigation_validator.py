"""Static authoring validator and diagnostics for rule-neutral investigation packages.

Shared by adventure package loaders and Creator Studio diagnostics (Work Order 06).
Never hardcodes any sample module IDs or specific ruleset mechanics.
"""
from __future__ import annotations

from typing import Any, Collection, Mapping

DEFAULT_SUPPORTED_CAPABILITIES: frozenset[str] = frozenset({
    "core:adventure.v2",
    "core:investigation.v1",
    "coc7:advanced.v1",
})


def _collect_facets(catalog: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Flatten ``item_id:facet_id`` -> normalized facet metadata."""
    flat: dict[str, dict[str, Any]] = {}
    for raw_iid, raw_item in catalog.items():
        if not isinstance(raw_item, Mapping):
            continue
        item_id = str(raw_item.get("item_id") or raw_iid).strip()
        if not item_id:
            continue
        visibility = str(raw_item.get("visibility") or "recipient_only")
        facets = raw_item.get("facets") if isinstance(raw_item.get("facets"), Mapping) else {}
        for raw_fid, raw_facet in facets.items():
            if not isinstance(raw_facet, Mapping):
                continue
            facet_id = str(raw_facet.get("facet_id") or raw_fid).strip()
            if not facet_id:
                continue
            key = f"{item_id}:{facet_id}"
            flat[key] = {
                "key": key,
                "item_id": item_id,
                "facet_id": facet_id,
                "visibility": visibility,
                "optional": bool(raw_facet.get("optional", False)),
                "sensitive": bool(raw_facet.get("sensitive", False)),
                "prerequisites": [str(p).strip() for p in (raw_facet.get("prerequisite_facets") or ()) if str(p).strip()],
                "supports_hypotheses": [str(h).strip() for h in (raw_facet.get("supports_hypotheses") or ()) if str(h).strip()],
                "bypasses_required_gate": str(raw_facet.get("bypasses_required_gate") or "").strip(),
            }
    return flat


def _transitive_prerequisites(
    facet_key: str,
    flat: Mapping[str, dict[str, Any]],
) -> tuple[set[str], bool]:
    """Compute all transitive prerequisites of ``facet_key`` and detect cycles."""
    visited: set[str] = set()
    stack: list[tuple[str, set[str]]] = [(facet_key, {facet_key})]
    has_cycle = False
    while stack:
        current, path = stack.pop()
        meta = flat.get(current)
        if meta is None:
            continue
        for prereq in meta["prerequisites"]:
            if prereq in path:
                has_cycle = True
                continue
            visited.add(prereq)
            if prereq in flat:
                stack.append((prereq, path | {prereq}))
    return visited, has_cycle


def validate_investigation_package(
    package: Mapping[str, Any],
    *,
    supported_capabilities: Collection[str] | None = None,
) -> dict[str, Any]:
    """Validate an investigation package and return blocking errors + locatable warnings.

    Legacy adventure packages without an ``investigation`` block pass with zero
    errors and zero warnings (R14 backwards compatibility).
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    supported = (
        frozenset(str(c) for c in supported_capabilities)
        if supported_capabilities is not None
        else DEFAULT_SUPPORTED_CAPABILITIES
    )

    # 1) Required capability admission (fail closed on unknown required capabilities).
    for cap in package.get("required_capabilities") or ():
        cap_id = str(cap or "").strip()
        if cap_id and cap_id not in supported:
            errors.append({
                "code": "UNSUPPORTED_REQUIRED_CAPABILITY",
                "severity": "error",
                "path": "required_capabilities",
                "capability": cap_id,
                "message": f"Required capability {cap_id!r} is not supported by this host.",
            })

    inv_block = package.get("investigation")
    if inv_block is None:
        return {"ok": not errors, "errors": errors, "warnings": warnings}
    if not isinstance(inv_block, Mapping):
        errors.append({
            "code": "INVALID_INVESTIGATION_BLOCK",
            "severity": "error",
            "path": "investigation",
            "message": "Investigation block must be an object.",
        })
        return {"ok": False, "errors": errors, "warnings": warnings}

    catalog = inv_block.get("catalog") if isinstance(inv_block.get("catalog"), Mapping) else {}
    flat = _collect_facets(catalog)
    required_hypotheses = [
        str(h).strip() for h in (inv_block.get("required_hypotheses") or ()) if str(h).strip()
    ]

    # 2) Missing prerequisite refs, cycles, bypass violations, and leak warnings.
    unreachable_facets: set[str] = set()
    prereq_closures: dict[str, set[str]] = {}
    for key, meta in flat.items():
        path = f"investigation.catalog.{meta['item_id']}.facets.{meta['facet_id']}"
        missing_refs = [p for p in meta["prerequisites"] if p not in flat]
        for ref in missing_refs:
            if meta["optional"]:
                warnings.append({
                    "code": "OPTIONAL_DEAD_END",
                    "severity": "warning",
                    "path": path,
                    "item_id": meta["item_id"],
                    "facet_id": meta["facet_id"],
                    "missing_ref": ref,
                    "message": f"Optional facet {key!r} references missing prerequisite {ref!r}.",
                })
            else:
                errors.append({
                    "code": "MISSING_PREREQUISITE_REF",
                    "severity": "error",
                    "path": path,
                    "item_id": meta["item_id"],
                    "facet_id": meta["facet_id"],
                    "missing_ref": ref,
                    "message": f"Facet {key!r} references missing prerequisite {ref!r}.",
                })
            unreachable_facets.add(key)

        closure, has_cycle = _transitive_prerequisites(key, flat)
        prereq_closures[key] = closure
        if has_cycle:
            errors.append({
                "code": "PREREQUISITE_CYCLE",
                "severity": "error",
                "path": path,
                "item_id": meta["item_id"],
                "facet_id": meta["facet_id"],
                "message": f"Facet {key!r} is part of a prerequisite cycle and cannot be reached.",
            })
            unreachable_facets.add(key)
        if any(p not in flat for p in closure):
            unreachable_facets.add(key)

        if meta["bypasses_required_gate"]:
            errors.append({
                "code": "DIALOGUE_BYPASSES_GATE",
                "severity": "error",
                "path": path,
                "item_id": meta["item_id"],
                "facet_id": meta["facet_id"],
                "bypassed_gate": meta["bypasses_required_gate"],
                "message": f"Facet {key!r} explicitly bypasses required gate {meta['bypasses_required_gate']!r}.",
            })

        if meta["sensitive"] and meta["visibility"] == "public":
            warnings.append({
                "code": "PUBLIC_LEAK_RISK",
                "severity": "warning",
                "path": path,
                "item_id": meta["item_id"],
                "facet_id": meta["facet_id"],
                "message": f"Sensitive facet {key!r} is placed under a public item.",
            })

    # 3) Hypothesis reachability, single-source warnings, and shared-bottleneck detection (R15).
    for hyp_id in required_hypotheses:
        supporters = [
            key for key, meta in flat.items()
            if hyp_id in meta["supports_hypotheses"] and key not in unreachable_facets
        ]
        if not supporters:
            errors.append({
                "code": "UNREACHABLE_REQUIRED_HYPOTHESIS",
                "severity": "error",
                "path": f"investigation.required_hypotheses.{hyp_id}",
                "hypothesis_id": hyp_id,
                "message": f"Required hypothesis {hyp_id!r} has no reachable supporting evidence.",
            })
            continue
        if len(supporters) == 1:
            warnings.append({
                "code": "SINGLE_SOURCE_HYPOTHESIS",
                "severity": "warning",
                "path": f"investigation.required_hypotheses.{hyp_id}",
                "hypothesis_id": hyp_id,
                "supporters": supporters,
                "message": f"Required hypothesis {hyp_id!r} depends on a single evidence source {supporters[0]!r}.",
            })
            continue
        # Multiple supporters exist: check if ALL of them share a common prerequisite gate (bottleneck).
        shared_gates = set.intersection(*(prereq_closures.get(s, set()) for s in supporters))
        if shared_gates:
            sorted_gates = sorted(shared_gates)
            warnings.append({
                "code": "SHARED_BOTTLENECK_DEPENDENCY",
                "severity": "warning",
                "path": f"investigation.required_hypotheses.{hyp_id}",
                "hypothesis_id": hyp_id,
                "supporters": sorted(supporters),
                "shared_prerequisites": sorted_gates,
                "message": (
                    f"All {len(supporters)} sources supporting {hyp_id!r} pass through shared "
                    f"prerequisite(s): {', '.join(sorted_gates)}."
                ),
            })

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
    }


__all__ = [
    "DEFAULT_SUPPORTED_CAPABILITIES",
    "validate_investigation_package",
]
