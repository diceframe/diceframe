"""Static authoring validator and diagnostics for rule-neutral investigation packages.

Shared by adventure package loaders and Creator Studio diagnostics (Work Order 06).
Never hardcodes any sample module IDs or specific ruleset mechanics.
"""
from __future__ import annotations

from typing import Any, Collection, Mapping

# Pure rule-neutral host capabilities; ruleset-specific capabilities are supplied
# dynamically by the host from its RulesetRuntimeRegistry.
DEFAULT_SUPPORTED_CAPABILITIES: frozenset[str] = frozenset({
    "core:adventure.v2",
    "core:investigation.v1",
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
                "requires_action": bool(raw_facet.get("requires_action", False)),
                "requires_check": bool(raw_facet.get("requires_check", False)),
                "blocked_after_minute": raw_facet.get("blocked_after_minute"),
                "prerequisites": [
                    str(p).strip() for p in (raw_facet.get("prerequisite_facets") or ()) if str(p).strip()
                ],
                "supports_hypotheses": [
                    str(h).strip() for h in (raw_facet.get("supports_hypotheses") or ()) if str(h).strip()
                ],
                "bypasses_required_gate": str(raw_facet.get("bypasses_required_gate") or "").strip(),
            }
    return flat


def _is_ungated_public_node(meta: Mapping[str, Any]) -> bool:
    """Passive public notices without checks, actions, or deadlines are not choke points."""
    return (
        meta.get("visibility") == "public"
        and not meta.get("requires_action")
        and not meta.get("requires_check")
        and meta.get("blocked_after_minute") is None
        and not meta.get("prerequisites")
    )


def _analyze_graph_linear(
    flat: Mapping[str, dict[str, Any]],
) -> tuple[dict[str, set[str]], set[str]]:
    """O(V * (V + E)) memoized DFS cycle detection & transitive prerequisite closures.

    Avoids exponential blowup on diamond DAGs while accurately marking every node
    participating in or depending on a cycle.
    """
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    cycle_nodes: set[str] = set()
    closures: dict[str, set[str]] = {}

    def dfs(node: str, stack_order: list[str]) -> set[str]:
        cur_state = state.get(node, 0)
        if cur_state == 2:
            return closures[node]
        if cur_state == 1:
            # Mark all nodes on the current cycle segment.
            idx = stack_order.index(node)
            cycle_nodes.update(stack_order[idx:])
            return set()
        state[node] = 1
        stack_order.append(node)
        closure: set[str] = set()
        meta = flat.get(node)
        if meta is not None:
            for prereq in meta["prerequisites"]:
                closure.add(prereq)
                if prereq in flat:
                    sub = dfs(prereq, stack_order)
                    closure.update(sub)
                    if prereq in cycle_nodes:
                        cycle_nodes.add(node)
        stack_order.pop()
        state[node] = 2
        closures[node] = closure
        return closure

    for key in flat:
        if state.get(key, 0) == 0:
            dfs(key, [])

    return closures, cycle_nodes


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

    prereq_closures, cycle_nodes = _analyze_graph_linear(flat)

    # 2) Missing prerequisite refs, cycles, bypass violations, and leak warnings.
    unreachable_facets: set[str] = set(cycle_nodes)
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

        if key in cycle_nodes:
            errors.append({
                "code": "PREREQUISITE_CYCLE",
                "severity": "error",
                "path": path,
                "item_id": meta["item_id"],
                "facet_id": meta["facet_id"],
                "message": f"Facet {key!r} is part of a prerequisite cycle and cannot be reached.",
            })
        if any(p not in flat for p in prereq_closures.get(key, set())):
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
        # Include each supporter itself so chained dependencies (A -> B both supporting H)
        # correctly detect A as a single shared bottleneck, while ignoring ungated public notices.
        shared_gates = {
            gate
            for gate in set.intersection(*(prereq_closures.get(s, set()) | {s} for s in supporters))
            if gate in flat and not _is_ungated_public_node(flat[gate])
        }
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
