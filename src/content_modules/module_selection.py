"""Per-game module selection closure (B02; plan section 02.2/02.4 semantics).

Pure, neutral resolver: it consumes NORMALIZED descriptors injected by the
service layer and never imports plugin_host, the WebUI, or any concrete
ruleset (guarded by architecture tests).  It reuses the already-verified
dependency ordering and version comparison from ``composition_graph`` /
``version_requirements`` — no second ordering implementation.

Responsibilities kept separate (02.2 "三种决定必须分开"):

- installation is NOT decided here (owner: installer / validation);
- host-level enablement is NOT decided here (owner: PluginHost runtime state,
  injected as descriptor flags);
- THIS module decides what ONE game actually uses: from explicit roots
  (user selection + adventure owner), it derives the hard-dependency closure,
  keeps every root and reverse reason, separates runtime providers from
  content packages, and returns stable machine-readable blockers.  Any
  failure yields NO executable set (``selected`` is empty when blockers exist).

Blocker codes (snake_case, stable):
  invalid_selection, selection_limit_exceeded, package_missing,
  package_disabled, package_version, dependency_cycle, source_ambiguous,
  wrong_runtime, runtime_version, runtime_missing, provider_denied,
  permission, mechanics_unavailable, unsupported_kind, ambiguous_target,
  provider_not_selectable, reference_outside_scope
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
import time
from typing import Any

from src.content_modules.composition_graph import topological_packages
from src.content_modules.composition_types import CompositionFailure, CompositionPackage
from src.content_modules.refs import CONTENT_KIND_REGISTRY

# Whole-graph budgets (02.4: the per-array 32-entry limits do NOT replace a
# whole-graph budget).  Values are first-phase policy, tested at the boundary.
MAX_ROOTS = 32
MAX_SELECTED_PACKAGES = 128
MAX_BLOCKERS = 32
MAX_WARNINGS = 16

_REASON_REQUESTED = "requested"
_REASON_OWNER = "adventure_owner"
_REASON_DEPENDENCY = "dependency"


@dataclass(frozen=True)
class SelectionPackage:
    """One normalized inventory entry (service layer normalizes manifests)."""

    package_id: str
    version: str
    requires_plugins: tuple[Mapping[str, str], ...] = ()
    # Normalized requires.rulesets entries: {"id", "minimum_version"[, "maximum_version"]}
    runtime_requirements: tuple[Mapping[str, Any], ...] = ()
    enabled: bool = True
    granted: bool = True
    requires_grant: bool = False
    is_provider: bool = False
    source_id: str = ""
    contributes_kinds: tuple[str, ...] = ()
    has_catalog_content: bool = False
    attribution_ambiguous: bool = False


@dataclass(frozen=True)
class SelectionRequest:
    """One game's selection intent (validated shapes only reach the graph)."""

    requested: tuple[str, ...] | None
    owner_package_id: str = ""
    submitted_refs: tuple[str, ...] = ()
    runtime_id: str = ""
    runtime_version: int = 1
    runtime_available: bool = True
    provider_trusted: bool = True
    mechanics_available: bool = True
    supported_kinds: frozenset[str] | None = None  # None = no full-kind restriction declared
    # Custom-kind-only restriction (D02): checks only non-builtin content kinds
    # so builtin kinds (background/lorebook/adventure/monster/...) remain allowed.
    supported_custom_kinds: frozenset[str] | None = None


@dataclass(frozen=True)
class SelectionBlocker:
    code: str
    package_id: str = ""
    detail: str = ""


@dataclass(frozen=True)
class SelectionResult:
    ok: bool
    ordered: tuple[dict[str, Any], ...] = ()
    blockers: tuple[SelectionBlocker, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def selected_ids(self) -> tuple[str, ...]:
        return tuple(item["id"] for item in self.ordered)


def _entry(pid: str, reason: str, required_by: tuple[str, ...]) -> dict[str, Any]:
    row: dict[str, Any] = {"id": pid, "reason": reason}
    if required_by:
        row["required_by"] = list(required_by)
    return row


def _block(code: str, pid: str = "", detail: str = "") -> SelectionBlocker:
    return SelectionBlocker(code=code, package_id=pid, detail=detail)


def _validate_requested(requested: Any) -> tuple[str, ...] | SelectionBlocker:
    if requested is None:
        return _block("invalid_selection", detail="requested is missing")
    if isinstance(requested, str):
        return _block("invalid_selection", detail="requested must be a list, not a string")
    if not isinstance(requested, Sequence) or isinstance(requested, (str, bytes)):
        return _block("invalid_selection", detail="requested must be a list of ids")
    ids: list[str] = []
    for item in requested:
        if not isinstance(item, str) or not item.strip():
            return _block("invalid_selection", detail="requested entries must be non-empty strings")
        ids.append(item)
    if len(set(ids)) != len(ids):
        ids = list(dict.fromkeys(ids))
    if len(ids) > MAX_ROOTS:
        return _block("selection_limit_exceeded", detail=f"roots>{MAX_ROOTS}")
    return tuple(sorted(ids))


def _resolve_selection(
    inventory: Mapping[str, Sequence[SelectionPackage]],
    request: SelectionRequest,
) -> SelectionResult:
    blockers: list[SelectionBlocker] = []

    # Game-level provider prerequisites (providers are never content members).
    if not request.runtime_available:
        blockers.append(_block("runtime_missing", detail=f"provider for {request.runtime_id} unavailable"))
    elif not request.provider_trusted:
        blockers.append(_block("provider_denied", detail=f"provider for {request.runtime_id} is not trusted"))

    roots = _validate_requested(request.requested)
    if isinstance(roots, SelectionBlocker):
        return SelectionResult(ok=False, blockers=(roots,))
    root_reasons: dict[str, str] = {pid: _REASON_REQUESTED for pid in roots}

    if request.owner_package_id:
        if request.owner_package_id in root_reasons:
            return SelectionResult(ok=False, blockers=(_block(
                "invalid_selection", request.owner_package_id,
                detail="owner id must not also be user-requested",
            ),))
        root_reasons[request.owner_package_id] = _REASON_OWNER
    if len(root_reasons) > MAX_ROOTS:
        return SelectionResult(ok=False, blockers=(_block("selection_limit_exceeded", detail=f"roots>{MAX_ROOTS}"),))

    reachable_roots = sorted(root_reasons)

    resolved: dict[str, CompositionPackage] = {}
    multi_source: dict[str, list[str]] = {}
    for pid in reachable_roots + list(inventory.keys()):
        if pid in resolved or pid not in inventory:
            continue
        sources = list(inventory.get(pid) or [])
        if not sources:
            continue
        if len({s.source_id for s in sources}) > 1:
            multi_source[pid] = sorted({s.source_id for s in sources})
            continue
        desc = sources[0]
        if desc.is_provider:
            if pid in root_reasons:
                blockers.append(_block("provider_not_selectable", pid, detail="runtime providers are not content"))
            continue
        resolved[pid] = CompositionPackage(
            package_id=pid,
            package_version=desc.version,
            requires_plugins=desc.requires_plugins,
            enabled=desc.enabled,
        )

    # Roots must exist and be content.
    for pid in reachable_roots:
        if pid not in inventory:
            blockers.append(_block("package_missing", pid, detail="no installed package with this id"))
        elif pid in multi_source:
            blockers.append(_block("source_ambiguous", pid, detail="same id from multiple sources: " + ",".join(multi_source[pid])))
        elif pid in resolved:
            desc = next(s for s in inventory[pid] if not s.is_provider)
            if not desc.enabled:
                blockers.append(_block("package_disabled", pid, detail="selected root is disabled"))

    # Deterministic closure from the reachable roots (reused graph logic).
    # The graph view must contain every single-source content package (deps
    # are looked up by id); multi-source and missing ids are pre-blocked so
    # the graph never sees them.
    ordered_ids: list[str] = []
    if any(b.code == "selection_limit_exceeded" for b in blockers):
        pass
    else:
        ambiguous_dependency = False
        for pid in resolved:
            for req in resolved[pid].requires_plugins:
                dep = str(req.get("id") or "")
                if dep in multi_source:
                    blockers.append(_block(
                        "source_ambiguous", dep,
                        detail="same id from multiple sources: " + ",".join(multi_source[dep]),
                    ))
                    ambiguous_dependency = True
        if not ambiguous_dependency:
            graph_view = dict(resolved)
            selected_set = {pid for pid in reachable_roots if pid in resolved}
            try:
                ordered_ids, _closure = topological_packages(graph_view, selected_set)
            except CompositionFailure as failure:
                code_map = {
                    "definition_package_dependency_missing": "package_missing",
                    "definition_package_dependency_version": "package_version",
                    "definition_target_package_disabled": "package_disabled",
                    "composition_dependency_cycle": "dependency_cycle",
                }
                code = code_map.get(failure.code, failure.code)
                # The graph attributes failures to the requiring package and
                # carries the "requirer->dep" chain in detail; the stable
                # selection diagnostic points at the offending dependency.
                chain = str(failure.detail or "")
                dep_id = chain.rsplit("->", 1)[-1] if "->" in chain else str(failure.package_id or "")
                blockers.append(_block(
                    code,
                    "" if code == "dependency_cycle" else dep_id,
                    detail=chain,
                ))

    # Per-package checks across the whole closure (roots AND pulled deps).
    checks: list[tuple[str, SelectionPackage]] = []
    seen: set[str] = set()
    for pid in ordered_ids:
        sources = list(inventory.get(pid) or [])
        if not sources:
            continue
        desc = sources[0]
        checks.append((pid, desc))
        seen.add(pid)
    for pid, desc in checks:
        if desc.attribution_ambiguous:
            blockers.append(_block("ambiguous_target", pid, detail="catalog content without a unique runtime owner"))
        if desc.requires_grant and not desc.granted:
            blockers.append(_block("permission", pid, detail="sandbox execution not granted"))
        if desc.requires_grant and not request.mechanics_available:
            blockers.append(_block("mechanics_unavailable", pid, detail="host mechanics capability unavailable"))
        if request.supported_kinds is not None:
            unsupported = [k for k in desc.contributes_kinds if k not in request.supported_kinds]
            if unsupported:
                blockers.append(_block("unsupported_kind", pid, detail="runtime does not consume: " + ",".join(unsupported)))
        if request.supported_custom_kinds is not None:
            unsupported_custom = [
                k for k in desc.contributes_kinds
                if not CONTENT_KIND_REGISTRY.supports(k) and k not in request.supported_custom_kinds
            ]
            if unsupported_custom:
                blockers.append(_block(
                    "unsupported_kind", pid,
                    detail="runtime does not consume: " + ",".join(unsupported_custom),
                ))
        for requirement in desc.runtime_requirements:
            rid = str(requirement.get("id") or "")
            if rid != request.runtime_id:
                blockers.append(_block("wrong_runtime", pid, detail=f"requires {rid}, game runs {request.runtime_id}"))
                continue
            minimum = int(requirement.get("minimum_version", 1) or 1)
            if request.runtime_version < minimum:
                blockers.append(_block("runtime_version", pid, detail=f"needs {rid}>={minimum}, game has {request.runtime_version}"))
            maximum = requirement.get("maximum_version")
            if maximum is not None and request.runtime_version > int(maximum):
                blockers.append(_block("runtime_version", pid, detail=f"needs {rid}<={int(maximum)}, game has {request.runtime_version}"))

    # Same-id multi-source contamination discovered during closure traversal.
    for pid in sorted(multi_source):
        if pid in ordered_ids or pid in root_reasons:
            blockers.append(_block("source_ambiguous", pid, detail="same id from multiple sources: " + ",".join(multi_source[pid])))

    # Submitted character-sheet refs must land inside the selected scope.
    if not blockers:
        for ref in request.submitted_refs:
            if ref not in seen:
                blockers.append(_block("reference_outside_scope", ref, detail="ref not in this game's selected packages"))

    # Reverse reasons for every closure member.
    required_by: dict[str, set[str]] = {}
    for pid in ordered_ids:
        for req in resolved[pid].requires_plugins:
            dep = str(req.get("id") or "")
            if dep in ordered_ids and dep != pid:
                required_by.setdefault(dep, set()).add(pid)

    if len(ordered_ids) > MAX_SELECTED_PACKAGES:
        blockers.append(_block("selection_limit_exceeded", detail=f"closure>{MAX_SELECTED_PACKAGES}"))
        ordered_ids = []

    if blockers:
        # Stable, deduplicated diagnostics; a root that is also a pulled
        # dependency must not yield the same blocker twice.
        unique: dict[tuple[str, str], SelectionBlocker] = {}
        for item in blockers[:MAX_BLOCKERS]:
            unique.setdefault((item.code, item.package_id or item.detail), item)
        return SelectionResult(ok=False, blockers=tuple(unique.values()), warnings=())

    ordered = tuple(
        _entry(pid, root_reasons.get(pid, _REASON_DEPENDENCY), tuple(sorted(required_by.get(pid, set()))))
        for pid in ordered_ids
    )
    # Recommendation warnings are a preview concern (B04), not a closure fact.
    return SelectionResult(ok=True, ordered=ordered, warnings=())


def resolve_selection(
    inventory: Mapping[str, Sequence[SelectionPackage]],
    request: SelectionRequest,
) -> SelectionResult:
    """Resolve one game's selection. Never raises; failures carry blockers."""
    try:
        return _resolve_selection(inventory, request)
    except Exception as exc:  # noqa: BLE001 - resolver must fail closed, never crash the caller
        return SelectionResult(ok=False, blockers=(_block("invalid_selection", detail=f"resolver_error:{exc}"),))


class SelectionRevisionStore:
    """Bounded, TTL-scoped server memory of issued selection revision payloads.

    Lets a formal commit diff a replayed ``selection_revision`` against the
    current recomputation without trusting anything from the client payload.
    Missing/expired entries simply yield ``None`` (the caller fails closed and
    asks for re-confirmation).  Pure stdlib, thread-free single-loop use.
    """

    def __init__(self, *, max_entries: int = 256, ttl_seconds: float = 1800.0) -> None:
        self._max = max(1, int(max_entries))
        self._ttl = max(1.0, float(ttl_seconds))
        self._rows: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()

    def _prune(self, now: float) -> None:
        for key in [k for k, (ts, _p) in self._rows.items() if now - ts > self._ttl]:
            self._rows.pop(key, None)

    def record(self, revision: str, payload: Mapping[str, Any]) -> None:
        rev = str(revision or "")
        if not rev or not isinstance(payload, Mapping):
            return
        now = time.monotonic()
        self._prune(now)
        while len(self._rows) >= self._max and rev not in self._rows:
            self._rows.popitem(last=False)
        self._rows[rev] = (now, deepcopy(dict(payload)))
        self._rows.move_to_end(rev)

    def get(self, revision: str) -> dict[str, Any] | None:
        rev = str(revision or "")
        if not rev:
            return None
        now = time.monotonic()
        self._prune(now)
        entry = self._rows.get(rev)
        return deepcopy(entry[1]) if entry is not None else None


__all__ = [
    "MAX_BLOCKERS",
    "MAX_ROOTS",
    "MAX_SELECTED_PACKAGES",
    "SelectionBlocker",
    "SelectionPackage",
    "SelectionRequest",
    "SelectionResult",
    "SelectionRevisionStore",
    "resolve_selection",
]
