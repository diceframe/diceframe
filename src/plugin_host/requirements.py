"""Versioned, minimal plugin requirement parsing.

The host supports the established ``requires.rulesets`` shape and a bounded
hard ``requires.plugins`` edge.  This is an install/activation preflight, not
a general package solver: it never downloads, upgrades, or guesses optional
features.
"""

from __future__ import annotations

from typing import Any, Mapping
import re

from src.ruleset_contract_version import (
    BASELINE_RULESET_CONTRACT_VERSION,
    reject_unsupported_contract_version,
)


_PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def parse_ruleset_requirements(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Validate and normalize the manifest's hard ruleset requirement list."""

    requires = manifest.get("requires")
    if requires is None:
        return []
    if not isinstance(requires, dict):
        raise ValueError("requires 必须是对象")
    rulesets = requires.get("rulesets")
    if rulesets is None:
        return []
    if not isinstance(rulesets, list):
        raise ValueError("requires.rulesets 必须是数组")
    if len(rulesets) > 32:
        raise ValueError("requires.rulesets 不能超过 32 项")
    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in rulesets:
        if not isinstance(entry, dict):
            raise ValueError("requires.rulesets entry 必须是对象")
        extra = sorted(set(entry) - {"id", "minimum_version", "maximum_version"})
        if extra:
            raise ValueError(f"requires.rulesets entry has unknown field: {extra[0]!r}")
        runtime_id = str(entry.get("id") or "").strip()
        if not runtime_id:
            raise ValueError("requires.rulesets entry id is required")
        if len(runtime_id) > 160:
            raise ValueError("requires.rulesets entry id is too long")
        minimum = entry.get("minimum_version", 1)
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            raise ValueError("requires.rulesets minimum_version must be a positive integer")
        if runtime_id in seen:
            raise ValueError(f"requires.rulesets contains duplicate id: {runtime_id}")
        seen.add(runtime_id)
        normalized: dict[str, Any] = {"id": runtime_id, "minimum_version": minimum}
        if "maximum_version" in entry:
            maximum = entry["maximum_version"]
            if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 1:
                raise ValueError("requires.rulesets maximum_version must be a positive integer")
            if maximum < minimum:
                raise ValueError("requires.rulesets maximum_version must be >= minimum_version")
            normalized["maximum_version"] = maximum
        parsed.append(normalized)
    return parsed


def ruleset_version_satisfies(requirement: Mapping[str, Any], current_version: int) -> bool:
    """Return True when ``current_version`` is inside the closed integer range."""
    minimum = requirement.get("minimum_version", 1)
    if isinstance(minimum, bool) or not isinstance(minimum, int):
        return False
    if current_version < minimum:
        return False
    if "maximum_version" in requirement:
        maximum = requirement["maximum_version"]
        if isinstance(maximum, bool) or not isinstance(maximum, int):
            return False
        return current_version <= maximum
    return True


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


def parse_plugin_requirements(manifest: Mapping[str, Any]) -> list[dict[str, str]]:
    """Validate hard package dependencies declared by one plugin."""

    requires = manifest.get("requires")
    if requires is None:
        return []
    if not isinstance(requires, dict):
        raise ValueError("requires 必须是对象")
    declared = requires.get("plugins")
    if declared is None:
        return []
    if not isinstance(declared, list) or len(declared) > 32:
        raise ValueError("requires.plugins 必须是最多 32 项的数组")
    parsed: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in declared:
        if not isinstance(entry, dict) or set(entry) - {"id", "minimum_version"}:
            raise ValueError("requires.plugins entry fields are invalid")
        plugin_id = str(entry.get("id") or "").strip()
        if not _PLUGIN_ID_RE.fullmatch(plugin_id):
            raise ValueError("requires.plugins entry id is invalid")
        minimum = str(entry.get("minimum_version") or "").strip()
        if not minimum or len(minimum) > 64:
            raise ValueError("requires.plugins minimum_version is invalid")
        if plugin_id in seen:
            raise ValueError(f"requires.plugins contains duplicate id: {plugin_id}")
        seen.add(plugin_id)
        parsed.append({"id": plugin_id, "minimum_version": minimum})
    return parsed


def version_tuple(value: Any) -> tuple[int, ...]:
    """Parse the bounded numeric part of a plugin version for preflight."""

    text = str(value or "").strip().lstrip("vV")
    if not text:
        raise ValueError("plugin version is empty")
    raw_parts = text.split(".")
    if not 1 <= len(raw_parts) <= 4:
        raise ValueError("plugin version is invalid")
    parts: list[int] = []
    for raw in raw_parts:
        number = raw.split("-", 1)[0]
        if not number.isdigit():
            raise ValueError("plugin version is not numeric")
        parts.append(int(number))
    if not parts:
        raise ValueError("plugin version is invalid")
    return tuple(parts)


def plugin_version_satisfies(minimum: str, current: str) -> bool:
    try:
        left, right = version_tuple(minimum), version_tuple(current)
    except ValueError:
        return False
    width = max(len(left), len(right))
    return right + (0,) * (width - len(right)) >= left + (0,) * (width - len(left))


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
