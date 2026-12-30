"""Versioned, minimal plugin requirement parsing.

The host supports the established ``requires.rulesets`` shape and a bounded
hard ``requires.plugins`` edge.  This is an install/activation preflight, not
a general package solver: it never downloads, upgrades, or guesses optional
features.
"""

from __future__ import annotations

from typing import Any, Mapping
from src.content_modules.version_requirements import (
    normalize_plugin_requirements,
    normalize_ruleset_requirements,
    plugin_version_satisfies,
    ruleset_version_satisfies as ruleset_version_satisfies,
    version_tuple,
)
from src.ruleset_contract_version import (
    BASELINE_RULESET_CONTRACT_VERSION,
    reject_unsupported_contract_version,
)

_REQUIREMENT_TOKEN_TEXT: dict[str, str] = {
    "requires_not_object": "requires 必须是对象",
    "rulesets_not_array": "requires.rulesets 必须是数组",
    "rulesets_over_32": "requires.rulesets 不能超过 32 项",
    "rulesets_entry_not_object": "requires.rulesets entry 必须是对象",
    "plugins_array_or_limit_invalid": "requires.plugins 必须是最多 32 项的数组",
}


def parse_ruleset_requirements(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Validate and normalize the manifest's hard ruleset requirement list."""
    try:
        return normalize_ruleset_requirements(manifest)
    except ValueError as exc:
        raise ValueError(_REQUIREMENT_TOKEN_TEXT.get(str(exc), str(exc))) from exc


def marketplace_ruleset_requirements(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Tolerant bounded read of ``requires.rulesets`` from an untrusted index."""
    if not isinstance(manifest, Mapping):
        return []
    requires = manifest.get("requires")
    if not isinstance(requires, Mapping):
        return []
    rulesets = requires.get("rulesets")
    if not isinstance(rulesets, list):
        return []
    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in rulesets[:32]:
        if not isinstance(entry, dict):
            continue
        runtime_id = str(entry.get("id") or "").strip() if isinstance(entry.get("id"), str) else ""
        if not runtime_id or len(runtime_id) > 160 or runtime_id in seen:
            continue
        minimum = entry.get("minimum_version", 1)
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            continue
        item: dict[str, Any] = {"id": runtime_id, "minimum_version": minimum}
        if "maximum_version" in entry:
            maximum = entry["maximum_version"]
            if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < minimum:
                continue
            item["maximum_version"] = maximum
        seen.add(runtime_id)
        parsed.append(item)
    return parsed


def _parse_version_parts(
    value: Any,
) -> tuple[tuple[int, ...], tuple[tuple[int, int, str], ...]] | None:
    """Parse a bounded plugin version into numeric core + optional prerelease parts."""

    text = str(value or "").strip()
    if text[:1] in {"v", "V"}:
        text = text[1:]
    if not text:
        return None
    text = text.split("+", 1)[0]
    core_text, sep, pre_text = text.partition("-")
    raw_parts = core_text.split(".")
    if not 1 <= len(raw_parts) <= 4:
        return None
    parts: list[int] = []
    for raw in raw_parts:
        if not (raw.isascii() and raw.isdigit()):
            return None
        parts.append(int(raw))
    if not parts:
        return None
    prerelease: list[tuple[int, int, str]] = []
    if sep:
        if not pre_text:
            return None
        for seg in pre_text.split("."):
            if not seg:
                return None
            if seg.isascii() and seg.isdigit():
                prerelease.append((0, int(seg), ""))
            else:
                prerelease.append((1, 0, seg.lower()))
    return tuple(parts), tuple(prerelease)


def compare_plugin_versions(left: Any, right: Any) -> int | None:
    """Compare two plugin versions, returning -1, 0, 1, or None if unparseable."""

    parsed_left = _parse_version_parts(left)
    parsed_right = _parse_version_parts(right)
    if parsed_left is None or parsed_right is None:
        return None
    left_core, left_pre = parsed_left
    right_core, right_pre = parsed_right
    width = max(len(left_core), len(right_core))
    left_padded = left_core + (0,) * (width - len(left_core))
    right_padded = right_core + (0,) * (width - len(right_core))
    if left_padded != right_padded:
        return -1 if left_padded < right_padded else 1
    if not left_pre and not right_pre:
        return 0
    if not left_pre:
        return 1
    if not right_pre:
        return -1
    if left_pre != right_pre:
        return -1 if left_pre < right_pre else 1
    return 0


def is_newer_plugin_version(candidate: Any, current: Any) -> bool:
    """Return True strictly when candidate parses as newer than current."""

    return compare_plugin_versions(candidate, current) == 1


def parse_plugin_requirements(manifest: Mapping[str, Any]) -> list[dict[str, str]]:
    """Validate hard package dependencies declared by one plugin."""
    try:
        return normalize_plugin_requirements(manifest)
    except ValueError as exc:
        raise ValueError(_REQUIREMENT_TOKEN_TEXT.get(str(exc), str(exc))) from exc


def dependency_rows(
    manifests: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Build a bounded, deterministic dependency projection for installed packages.

    This is intentionally a *plan*, not a solver: it never downloads, selects an
    alternative version, or mutates package state.  Callers can therefore show the
    exact blockers before a destructive update or uninstall.
    """

    rows: list[dict[str, Any]] = []
    for plugin_id in sorted(manifests):
        manifest = manifests[plugin_id]
        try:
            requirements = parse_plugin_requirements(manifest)
            parse_error = ""
        except ValueError as exc:
            requirements, parse_error = [], str(exc)
        dependencies: list[dict[str, Any]] = []
        blockers: list[str] = []
        if parse_error:
            blockers.append(parse_error)
        for requirement in requirements:
            dependency_id = requirement["id"]
            dependency = manifests.get(dependency_id)
            available = dependency is not None
            satisfied = bool(
                available
                and plugin_version_satisfies(
                    requirement["minimum_version"],
                    str(dependency.get("version") or ""),
                )
            )
            item = {
                "id": dependency_id,
                "minimum_version": requirement["minimum_version"],
                "available": available,
                "satisfied": satisfied,
            }
            if available:
                item["version"] = str(dependency.get("version") or "")
            dependencies.append(item)
            if not available:
                blockers.append(f"missing plugin dependency: {dependency_id}")
            elif not satisfied:
                blockers.append(f"plugin dependency version mismatch: {dependency_id}")
        rows.append({
            "id": plugin_id,
            "version": str(manifest.get("version") or ""),
            "dependencies": dependencies,
            "blockers": blockers,
        })
    return rows


# ruleset_runtime 声明的合法字段与边界（T3：外部规则运行时插件）。
_RULESET_RUNTIME_FIELDS = frozenset({
    "runtime_id",
    "runtime_version",
    "contract_version",
    "capabilities",
    "timeout_seconds",
})
_MAX_RULESET_RUNTIME_ID = 160
_MAX_RULESET_TIMEOUT_SECONDS = 30.0


def parse_ruleset_runtime_declaration(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the ``ruleset_runtime`` block of a ruleset-runtime plugin manifest.

    只做**结构**校验（fail closed）：能力键的语义合法性由
    ``RulesetCapabilities(**capabilities)`` 在构建 adapter 时裁决，未知能力键
    会抛 TypeError 而不是被静默忽略。宿主不猜测能力语义。
    """

    declared = manifest.get("ruleset_runtime")
    if not isinstance(declared, dict):
        raise ValueError("ruleset-runtime 插件必须提供 ruleset_runtime 对象声明")
    unknown = sorted(set(declared) - _RULESET_RUNTIME_FIELDS)
    if unknown:
        raise ValueError(f"ruleset_runtime has unknown field: {unknown[0]!r}")
    runtime_id = str(declared.get("runtime_id") or "").strip()
    if not runtime_id:
        raise ValueError("ruleset_runtime.runtime_id is required")
    if len(runtime_id) > _MAX_RULESET_RUNTIME_ID:
        raise ValueError("ruleset_runtime.runtime_id is too long")
    version = declared.get("runtime_version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError("ruleset_runtime.runtime_version must be a positive integer")
    capabilities = declared.get("capabilities", {})
    if capabilities is None:
        capabilities = {}
    if not isinstance(capabilities, dict) or not all(isinstance(key, str) and key.strip() for key in capabilities):
        raise ValueError("ruleset_runtime.capabilities must be a string-keyed object")
    if not all(
        isinstance(value, (bool, int, float, str, list)) or value is None
        for value in capabilities.values()
    ):
        raise ValueError("ruleset_runtime.capabilities values must be JSON primitives")
    timeout = declared.get("timeout_seconds", 5.0)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < float(timeout) <= _MAX_RULESET_TIMEOUT_SECONDS:
        raise ValueError(
            f"ruleset_runtime.timeout_seconds must be within (0, {_MAX_RULESET_TIMEOUT_SECONDS}]"
        )
    declared_contract = declared.get("contract_version")
    if declared_contract is None:
        contract_version = BASELINE_RULESET_CONTRACT_VERSION
    else:
        contract_version = reject_unsupported_contract_version(declared_contract)
    return {
        "runtime_id": runtime_id,
        "runtime_version": int(version),
        "contract_version": contract_version,
        "capabilities": dict(capabilities),
        "timeout_seconds": float(timeout),
    }


def find_dependency_cycles(graph: Mapping[str, list[str]]) -> set[str]:
    """Return every node participating in a directed dependency cycle."""

    visiting: set[str] = set()
    visited: set[str] = set()
    cyclic: set[str] = set()

    def walk(node: str, trail: tuple[str, ...] = ()) -> None:
        if node in visiting:
            cyclic.update(trail[trail.index(node):])
            return
        if node in visited:
            return
        visiting.add(node)
        for dependency in graph.get(node, []):
            if dependency in graph:
                walk(dependency, (*trail, node))
        visiting.remove(node)
        visited.add(node)

    for node in graph:
        walk(node)
    return cyclic


def topological_order(graph: Mapping[str, list[str]]) -> list[str]:
    """Return a deterministic Kahn order (dependencies first) or [] if cyclic."""

    indegree = {node: 0 for node in graph}
    for node, dependencies in graph.items():
        for dependency_id in dependencies:
            if dependency_id in indegree:
                indegree[node] += 1
    ready = sorted(node for node, degree in indegree.items() if degree == 0)
    order: list[str] = []
    while ready:
        current = ready.pop(0)
        order.append(current)
        for dependent, dependencies in graph.items():
            if current in dependencies:
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    ready.append(dependent)
                    ready.sort()
    return order if len(order) == len(graph) else []


def validate_discovered_dependencies(plugins: Mapping[str, Any]) -> None:
    """Fail closed on missing, incompatible, or cyclic hard package edges."""

    graph: dict[str, list[str]] = {}
    for plugin_id, runtime in plugins.items():
        try:
            requirements = parse_plugin_requirements(runtime.manifest)
        except ValueError as exc:
            runtime.status, runtime.error = "failed", str(exc)
            graph[plugin_id] = []
            continue
        graph[plugin_id] = [item["id"] for item in requirements]

    for plugin_id in find_dependency_cycles(graph):
        cycle_runtime = plugins.get(plugin_id)
        if cycle_runtime is not None:
            cycle_runtime.status, cycle_runtime.error = "failed", "plugin dependency cycle detected"

    for plugin_id, runtime in plugins.items():
        if runtime.status == "failed":
            continue
        try:
            requirements = parse_plugin_requirements(runtime.manifest)
        except ValueError as exc:
            runtime.status, runtime.error = "failed", str(exc)
            continue
        for requirement in requirements:
            dependency_id = requirement["id"]
            dependency = plugins.get(dependency_id)
            if dependency is None:
                runtime.status, runtime.error = "failed", f"missing plugin dependency: {dependency_id}"
                break
            if dependency.status == "failed":
                runtime.status, runtime.error = "failed", f"plugin dependency unavailable: {dependency_id}"
                break
            if not plugin_version_satisfies(
                requirement["minimum_version"], str(dependency.manifest.get("version") or ""),
            ):
                runtime.status, runtime.error = "failed", (
                    f"plugin dependency version mismatch: {dependency_id}"
                )
                break


def validate_manifest_requirements(
    manifest: Mapping[str, Any],
    plugins: Mapping[str, Any],
) -> None:
    """Preflight a candidate package before staging or directory mutation."""

    for requirement in parse_plugin_requirements(manifest):
        dependency_id = requirement["id"]
        if dependency_id == str(manifest.get("id") or ""):
            raise ValueError("plugin dependency cycle detected")
        dependency = plugins.get(dependency_id)
        if dependency is None or dependency.status == "failed":
            raise ValueError(f"missing plugin dependency: {dependency_id}")
        if not plugin_version_satisfies(
            requirement["minimum_version"], str(dependency.manifest.get("version") or ""),
        ):
            raise ValueError(f"plugin dependency version mismatch: {dependency_id}")


def dependents_requiring(
    plugin_id: str,
    plugins: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Return installed packages that would be broken by removing ``plugin_id``."""

    result: list[dict[str, Any]] = []
    for dependent_id in sorted(plugins):
        if dependent_id == plugin_id:
            continue
        runtime = plugins[dependent_id]
        try:
            requirements = parse_plugin_requirements(runtime.manifest)
        except ValueError:
            # The dependent is already invalid; it still must not make a
            # destructive operation appear safe.  Keep the reason visible.
            result.append({"id": dependent_id, "minimum_version": "", "invalid": True})
            continue
        for requirement in requirements:
            if requirement["id"] == plugin_id:
                result.append({
                    "id": dependent_id,
                    "minimum_version": requirement["minimum_version"],
                })
    return result


def validate_plugin_replacement(
    plugin_id: str,
    manifest: Mapping[str, Any],
    plugins: Mapping[str, Any],
) -> None:
    """Reject a candidate version that would invalidate installed dependents."""

    candidate_version = str(manifest.get("version") or "")
    for dependent in dependents_requiring(plugin_id, plugins):
        minimum = str(dependent.get("minimum_version") or "")
        if dependent.get("invalid") or not plugin_version_satisfies(minimum, candidate_version):
            raise ValueError(
                f"plugin update would break dependency: {dependent['id']} requires "
                f"{plugin_id}>={minimum or '?'}"
            )


def build_dependency_plan(plugins: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Expose the installed package DAG and exact unsatisfied blockers."""

    manifests = {
        plugin_id: runtime.manifest
        for plugin_id, runtime in plugins.items()
    }
    rows = dependency_rows(manifests)
    reverse: dict[str, list[str]] = {plugin_id: [] for plugin_id in manifests}
    for row in rows:
        for dependency in row["dependencies"]:
            dependency_id = dependency["id"]
            if dependency_id in reverse:
                reverse[dependency_id].append(row["id"])
    for row in rows:
        row["dependents"] = sorted(reverse.get(row["id"], []))
        row["status"] = plugins[row["id"]].status
    return rows
