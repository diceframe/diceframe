"""Package graph, dependency proofs and deterministic Patch ordering for L5b."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import heapq
from typing import Any

from src.content_modules.composition_types import (
    CompositionFailure,
    CompositionPackage,
    CompositionRequest,
    CompositionTarget,
    DefinitionPatch,
    DefinitionSource,
    SourceRecord,
    SpecError,
    parse_patch_ref,
    ref_source,
)
from src.content_modules.version_requirements import plugin_version_satisfies


def target_bucket(target: CompositionTarget) -> tuple[str, str]:
    """Composition bucket key: ``(scope, runtime_id)`` (``("host", "")`` for host)."""
    return ("host", "") if target.scope == "host" else (target.scope, target.runtime_id)


def targets_same_domain(left: CompositionTarget, right: CompositionTarget) -> bool:
    return target_bucket(left) == target_bucket(right)


def target_ref_string(ref: Mapping[str, str]) -> str:
    return f"{ref_source(ref)}|{ref['kind']}|{ref['id']}"


def ref_dict_from_label(label: str, kind: str, record_id: str) -> dict[str, str]:
    source_kind, _, source_id = label.partition(":")
    return {"source_kind": source_kind, "source_id": source_id, "kind": kind, "id": record_id}


def check_target_runtime(target: CompositionTarget, request: CompositionRequest) -> None:
    if target.scope == "host":
        return
    runtime = request.runtime
    if runtime.id != target.runtime_id or runtime.version < target.minimum_runtime_version:
        raise CompositionFailure(
            "definition_runtime_unavailable",
            f"{target.runtime_id}>={target.minimum_runtime_version}",
        )
    for name in target.required_capabilities:
        if not isinstance(runtime.capabilities.get(name), bool):
            raise CompositionFailure("definition_target_capability_invalid", name)
        if runtime.capabilities.get(name) is not True:
            raise CompositionFailure("definition_runtime_capability_unsupported", name)
    for name in target.incompatible_capabilities:
        if not isinstance(runtime.capabilities.get(name), bool):
            raise CompositionFailure("definition_target_capability_invalid", name)
        if runtime.capabilities.get(name) is not False:
            raise CompositionFailure("definition_runtime_capability_unsupported", name)


def _requirement_for(
    package: CompositionPackage | None, dependency_id: str,
) -> Mapping[str, str] | None:
    if package is None:
        return None
    for item in package.requires_plugins:
        if str(item.get("id") or "") == dependency_id:
            return item
    return None


def check_package_dependency(
    owner_package: CompositionPackage | None,
    target_package: CompositionPackage | None,
    *,
    source_label: str,
    package_id: str = "",
) -> None:
    owner_id = package_id or (owner_package.package_id if owner_package else "")
    if target_package is None or not target_package.package_id:
        return
    if owner_id and owner_id == target_package.package_id:
        return
    req = _requirement_for(owner_package, target_package.package_id)
    if req is None:
        raise CompositionFailure(
            "definition_source_not_declared", source_label, package_id=owner_id,
        )
    if not plugin_version_satisfies(
        str(req.get("minimum_version", "0")), target_package.package_version,
    ):
        raise CompositionFailure(
            "definition_package_dependency_version",
            f"{owner_id}->{target_package.package_id}",
            package_id=owner_id,
        )


def merge_sources(sources: Iterable[DefinitionSource]) -> tuple[DefinitionSource, ...]:
    grouped: dict[str, list[DefinitionSource]] = {}
    for source in sources:
        grouped.setdefault(source.label, []).append(source)
    merged: list[DefinitionSource] = []
    for label in sorted(grouped):
        items = sorted(
            grouped[label],
            key=lambda item: (
                item.package_id,
                item.package_version,
                tuple((record.kind, record.record_id) for record in item.records),
            ),
        )
        records: dict[tuple[str, str], SourceRecord] = {}
        owners: dict[str, str] = {}
        package_ids = {item.package_id for item in items if item.package_id}
        if len(package_ids) > 1:
            raise CompositionFailure("definition_duplicate_ref", f"source_owner:{label}")
        package_id = sorted(package_ids)[0] if package_ids else ""
        package_version = next((item.package_version for item in items if item.package_version), "")
        package_digest = next((item.package_digest for item in items if item.package_digest), "")
        artifact_digest = next((item.artifact_digest for item in items if item.artifact_digest), "")
        for item in items:
            for kind, owner in sorted(item.kind_owners.items()):
                if kind in owners and owners[kind] != owner:
                    raise CompositionFailure(
                        "definition_kind_unsupported", f"kind_owner:{kind}", package_id=package_id,
                    )
                owners[kind] = owner
            for record in item.records:
                key = (record.kind, record.record_id)
                if key in records:
                    raise CompositionFailure(
                        "definition_duplicate_ref",
                        f"{label}|{record.kind}|{record.record_id}",
                        package_id=item.package_id or package_id,
                    )
                records[key] = record
        merged.append(DefinitionSource(
            label=label,
            records=tuple(records.values()),
            package_id=package_id,
            package_version=package_version,
            package_digest=package_digest,
            artifact_digest=artifact_digest,
            kind_owners=owners,
        ))
    return tuple(merged)


def topological_packages(
    packages: Mapping[str, CompositionPackage],
    selected: set[str],
) -> tuple[list[str], dict[str, set[str]]]:
    selected_set = set(selected)
    queue = list(sorted(selected_set))
    while queue:
        package_id = queue.pop(0)
        package = packages[package_id]
        for req in package.requires_plugins:
            dep_id = str(req.get("id") or "")
            if dep_id not in packages:
                raise CompositionFailure(
                    "definition_package_dependency_missing",
                    f"{package_id}->{dep_id}",
                    package_id=package_id,
                )
            dep_package = packages[dep_id]
            if not plugin_version_satisfies(
                str(req.get("minimum_version", "0")), dep_package.package_version,
            ):
                raise CompositionFailure(
                    "definition_package_dependency_version",
                    f"{package_id}->{dep_id}",
                    package_id=package_id,
                )
            if not dep_package.enabled:
                raise CompositionFailure(
                    "definition_target_package_disabled", dep_id, package_id=package_id,
                )
            if dep_id not in selected_set:
                selected_set.add(dep_id)
                queue.append(dep_id)

    direct = {
        package_id: {
            str(req.get("id") or "")
            for req in packages[package_id].requires_plugins
            if str(req.get("id") or "") in selected_set
        }
        for package_id in selected_set
    }
    closure: dict[str, set[str]] = {}

    def collect(package_id: str, visiting: tuple[str, ...]) -> set[str]:
        if package_id in visiting:
            raise CompositionFailure(
                "composition_dependency_cycle",
                " -> ".join((*visiting, package_id)),
                package_id=package_id,
            )
        if package_id in closure:
            return closure[package_id]
        found: set[str] = set()
        for dep in sorted(direct.get(package_id, ())):
            found.add(dep)
            found.update(collect(dep, (*visiting, package_id)))
        closure[package_id] = found
        return found

    for package_id in sorted(selected_set):
        collect(package_id, ())

    indegree = {package_id: len(direct[package_id]) for package_id in selected_set}
    ready = sorted(package_id for package_id, degree in indegree.items() if degree == 0)
    order: list[str] = []
    while ready:
        current = ready.pop(0)
        order.append(current)
        for dependent in sorted(selected_set):
            if current in direct[dependent]:
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    ready.append(dependent)
                    ready.sort()
    if len(order) != len(selected_set):
        raise CompositionFailure("composition_dependency_cycle", "package_graph")
    return order, closure


def topological_patches(
    patches: list[DefinitionPatch],
    domain_patches: list[DefinitionPatch],
    package_order: list[str],
    packages: Mapping[str, CompositionPackage],
    priority_overrides: Mapping[str, int],
) -> list[DefinitionPatch]:
    by_ref = {patch.patch_ref: patch for patch in patches}
    domain_by_ref = {patch.patch_ref: patch for patch in domain_patches}
    outgoing: dict[str, set[str]] = {ref: set() for ref in by_ref}
    indegree = {ref: 0 for ref in by_ref}
    package_rank = {package_id: index for index, package_id in enumerate(package_order)}
    package_closure_deps: dict[str, set[str]] = {}
    for package_id in package_order:
        found: set[str] = set()
        stack = [str(req["id"]) for req in packages[package_id].requires_plugins]
        while stack:
            dep = stack.pop()
            if dep in found or dep not in packages:
                continue
            found.add(dep)
            stack.extend(str(req["id"]) for req in packages[dep].requires_plugins)
        package_closure_deps[package_id] = found

    def add_edge(before: str, after: str) -> None:
        if after not in outgoing[before]:
            outgoing[before].add(after)
            indegree[after] += 1

    for patch in patches:
        for after_ref in patch.after:
            try:
                after_pkg, _, _ = parse_patch_ref(after_ref)
            except SpecError as exc:
                raise CompositionFailure(
                    "definition_patch_after_invalid", after_ref, package_id=patch.package_id,
                ) from exc
            referenced = by_ref.get(after_ref) or domain_by_ref.get(after_ref)
            if referenced is not None and referenced.optional:
                raise CompositionFailure(
                    "definition_patch_after_optional", after_ref, package_id=patch.package_id,
                )
            if after_ref not in by_ref:
                raise CompositionFailure(
                    "definition_patch_after_missing", after_ref, package_id=patch.package_id,
                )
            if after_pkg != patch.package_id:
                check_package_dependency(
                    packages.get(patch.package_id),
                    packages.get(after_pkg),
                    source_label=after_ref,
                    package_id=patch.package_id,
                )
            add_edge(after_ref, patch.patch_ref)

    for before in patches:
        for after in patches:
            if (
                before.package_id != after.package_id
                and before.package_id in package_closure_deps.get(after.package_id, set())
            ):
                add_edge(before.patch_ref, after.patch_ref)

    ready: list[tuple[int, int, str, str, str, str]] = []

    def push(ref: str) -> None:
        patch = by_ref[ref]
        priority = priority_overrides.get(patch.patch_ref, patch.priority)
        heapq.heappush(ready, (
            priority,
            package_rank.get(patch.package_id, 0),
            patch.package_id,
            patch.contribution_id,
            patch.patch_id,
            ref,
        ))

    for ref, degree in indegree.items():
        if degree == 0:
            push(ref)
    ordered: list[DefinitionPatch] = []
    while ready:
        *_, ref = heapq.heappop(ready)
        ordered.append(by_ref[ref])
        for dependent in sorted(outgoing[ref]):
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                push(dependent)
    if len(ordered) != len(patches):
        raise CompositionFailure("definition_patch_order_cycle", "patch_graph")
    return ordered


__all__ = [
    "check_package_dependency",
    "check_target_runtime",
    "merge_sources",
    "ref_dict_from_label",
    "target_bucket",
    "target_ref_string",
    "targets_same_domain",
    "topological_packages",
    "topological_patches",
]
