"""Read-only, explainable package acquisition planner (F02).

Strictly read-only planning layer:
- Never downloads package archives, writes disk state, or mutates PluginHost.
- Never silently switches sources across stores when candidates conflict or
  when a dependency lives in a different source than any of its parents.
- Resolves dependency graphs deterministically in two phases so diamond
  constraints, cross-source edges, and confirmations are order-independent.
- Marks remote index metadata as unverified declarations until real local ZIP
  packages pass ``PluginHost.plan_install_group`` AND match candidate metadata
  (version, plugin_type, permissions, normalized requires, and optional sha256).
- Fails closed on ``impact_preview`` errors, invalid versions, downgrades,
  ``unsupported-runtime``, and unsatisfied ``requires.rulesets`` bounds.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from src.plugin_host.manifest_validation import valid_plugin_id
from src.plugin_host.package_limits import MAX_PLUGIN_PACKAGE_BYTES
from src.plugin_host.policy import (
    effective_plugin_permissions,
    plugin_risk_level,
    plugin_update_policy,
)
from src.plugin_host.requirements import (
    compare_plugin_versions,
    find_dependency_cycles,
    parse_plugin_requirements,
    parse_ruleset_requirements,
    plugin_version_satisfies,
    ruleset_version_satisfies,
    topological_order,
)

MAX_PLAN_NODES = 64
MAX_PLAN_DEPTH = 16
MAX_LOCAL_PAYLOADS = 32
MAX_FIELD_LEN = 128

_HIGH_RISK_PERMISSIONS = frozenset({
    "process.spawn",
    "network.client",
    "mechanics.execute",
    "ruleset.execute",
    "plugin.secrets",
    "ai.providers",
    "theme.style",
    "tool.execute",
    "tunnel.publish",
    "bot.extend",
})
_STATIC_STORE_ALLOWED_PERMISSIONS = frozenset({
    "content.read",
    "content.import",
    "map.assets",
    "plugin.config",
})


@dataclass(frozen=True)
class AcquisitionPlanRequest:
    """Explicit user intent for a read-only acquisition plan."""

    package_id: str
    preferred_source_id: str = ""
    source_choices: Mapping[str, str] = field(default_factory=dict)
    local_payloads: Sequence[bytes] = ()
    overwrite: bool = False


def validate_acquisition_plan_body(body: Mapping[str, Any]) -> tuple[AcquisitionPlanRequest | None, str]:
    """Strictly validate HTTP/service request fields without lossy coercion."""

    package_id = body.get("package_id")
    if not isinstance(package_id, str) or not valid_plugin_id(package_id.strip()):
        return None, "invalid_package_id"
    package_id = package_id.strip()

    raw_pref = body.get("preferred_source_id", "")
    if not isinstance(raw_pref, str) or len(raw_pref.strip()) > MAX_FIELD_LEN:
        return None, "invalid_preferred_source_id"
    preferred_source_id = raw_pref.strip()

    raw_choices = body.get("source_choices", {})
    if not isinstance(raw_choices, Mapping):
        return None, "invalid_source_choices"
    source_choices: dict[str, str] = {}
    for key, value in raw_choices.items():
        if (
            not isinstance(key, str)
            or not isinstance(value, str)
            or not key.strip()
            or not value.strip()
            or len(key.strip()) > MAX_FIELD_LEN
            or len(value.strip()) > MAX_FIELD_LEN
        ):
            return None, "invalid_source_choices"
        source_choices[key.strip()] = value.strip()

    raw_overwrite = body.get("overwrite", False)
    if not isinstance(raw_overwrite, bool):
        return None, "invalid_overwrite"

    return (
        AcquisitionPlanRequest(
            package_id=package_id,
            preferred_source_id=preferred_source_id,
            source_choices=source_choices,
            overwrite=raw_overwrite,
        ),
        "",
    )


def _candidate_source_id(entry: Mapping[str, Any], *, default_source: str = "marketplace") -> str:
    """Resolve source identity strictly independently of ``trust_level``."""

    explicit = entry.get("source_id")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    return default_source.strip() or "marketplace"


def _candidate_sha256(entry: Mapping[str, Any]) -> str:
    return str(
        entry.get("approved_artifact_sha256")
        or entry.get("archive_sha256")
        or entry.get("sha256")
        or ""
    ).strip().lower()


def _candidate_manifest(entry: Mapping[str, Any], plugin_id: str) -> dict[str, Any]:
    raw_manifest = entry.get("manifest")
    manifest: dict[str, Any] = dict(raw_manifest) if isinstance(raw_manifest, Mapping) else {}
    manifest.setdefault("id", plugin_id)
    if "version" not in manifest and entry.get("version") is not None:
        manifest["version"] = str(entry.get("version") or "")
    if "plugin_type" not in manifest and entry.get("plugin_type") is not None:
        manifest["plugin_type"] = str(entry.get("plugin_type") or "")
    if "permissions" not in manifest and isinstance(entry.get("permissions"), list):
        manifest["permissions"] = [str(p) for p in entry["permissions"] if str(p).strip()]
    if "requires" not in manifest and isinstance(entry.get("requires"), dict):
        manifest["requires"] = dict(entry["requires"])
    if "contributes" not in manifest and isinstance(entry.get("contributes"), dict):
        manifest["contributes"] = dict(entry["contributes"])
    if "entrypoint" not in manifest and "entrypoint" in entry:
        manifest["entrypoint"] = entry["entrypoint"]
    if "prebuilt_ui" not in manifest and "prebuilt_ui" in entry:
        manifest["prebuilt_ui"] = entry["prebuilt_ui"]
    return manifest


def _group_candidates(
    candidates: Sequence[Mapping[str, Any]],
    *,
    default_source: str = "marketplace",
) -> dict[str, dict[str, dict[str, Any]]]:
    """Index candidates as {package_id: {source_id: entry}} without cross-source merging."""

    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for entry in candidates:
        if not isinstance(entry, Mapping):
            continue
        manifest = entry.get("manifest") if isinstance(entry.get("manifest"), Mapping) else {}
        plugin_id = str(manifest.get("id") or entry.get("id") or "").strip()
        if not plugin_id:
            continue
        source_id = _candidate_source_id(entry, default_source=default_source)
        grouped.setdefault(plugin_id, {})
        grouped[plugin_id].setdefault(source_id, dict(entry))
    return grouped


def _candidate_summary(source_id: str, entry: Mapping[str, Any], plugin_id: str) -> dict[str, Any]:
    manifest = _candidate_manifest(entry, plugin_id)
    raw_size = entry.get("size_bytes")
    size_bytes = raw_size if type(raw_size) is int and raw_size >= 0 else None
    return {
        "package_id": plugin_id,
        "source_id": source_id,
        "source_key": f"{source_id}:{plugin_id}",
        "version": str(manifest.get("version") or ""),
        "plugin_type": str(manifest.get("plugin_type") or ""),
        "trust_level": str(entry.get("trust_level") or ""),
        "risk_level": str(entry.get("risk_level") or plugin_risk_level(manifest)),
        "permissions": effective_plugin_permissions(manifest),
        "installable": bool(entry.get("installable", True)),
        "verification_error": str(entry.get("verification_error") or ""),
        "sha256": _candidate_sha256(entry),
        "size_bytes": size_bytes,
    }


def _select_candidate(
    plugin_id: str,
    by_source: dict[str, dict[str, Any]],
    *,
    explicit_source: str,
    parent_sources: set[str],
    is_root: bool,
) -> tuple[str | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Resolve one package source strictly without silent cross-source switching."""

    if explicit_source:
        if explicit_source in by_source:
            return explicit_source, by_source[explicit_source], None
        return None, None, None
    if not by_source:
        return None, None, None
    sorted_parents = sorted(s for s in parent_sources if s)
    if len(by_source) > 1:
        return None, None, {
            "package_id": plugin_id,
            "reason": "ambiguous_sources",
            "parent_sources": sorted_parents,
            "candidates": [
                _candidate_summary(src, row, plugin_id)
                for src, row in sorted(by_source.items())
            ],
        }
    only_source, only_entry = next(iter(by_source.items()))
    if not is_root and any(ps != only_source for ps in sorted_parents):
        return None, None, {
            "package_id": plugin_id,
            "reason": "cross_source_dependency",
            "parent_sources": sorted_parents,
            "candidates": [_candidate_summary(only_source, only_entry, plugin_id)],
        }
    return only_source, only_entry, None


def _installed_manifest(plugin_host: Any, plugin_id: str) -> dict[str, Any] | None:
    plugins = getattr(plugin_host, "plugins", None)
    if not isinstance(plugins, Mapping):
        return None
    runtime = plugins.get(plugin_id)
    if runtime is None:
        return None
    raw = getattr(runtime, "manifest", None)
    return dict(raw) if isinstance(raw, Mapping) else None


def _normalized_requires_signature(manifest: Mapping[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    plugins_req = sorted(parse_plugin_requirements(manifest), key=lambda r: (r["id"], r["minimum_version"]))
    rulesets_req = sorted(parse_ruleset_requirements(manifest), key=lambda r: (r["id"], r["minimum_version"]))
    return plugins_req, rulesets_req


def _read_local_zip_digest(payload: bytes) -> dict[str, Any] | None:
    """Read manifest facts directly from a local ZIP payload without extracting to disk."""

    if not payload or len(payload) > MAX_PLUGIN_PACKAGE_BYTES:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(payload), "r") as archive:
            manifest_names = [
                name for name in archive.namelist()
                if (name == "plugin.json" or name.count("/") == 1 and name.endswith("/plugin.json"))
                and not name.startswith("/")
                and ".." not in name.split("/")
            ]
            if len(manifest_names) != 1:
                return None
            raw = archive.read(manifest_names[0])
        manifest = json.loads(raw.decode("utf-8"))
        if not isinstance(manifest, Mapping):
            return None
        plugin_id = str(manifest.get("id") or "").strip()
        if not plugin_id:
            return None
        plugins_req, rulesets_req = _normalized_requires_signature(manifest)
        entrypoint = manifest.get("entrypoint")
        contributes = manifest.get("contributes")
        return {
            "id": plugin_id,
            "version": str(manifest.get("version") or ""),
            "plugin_type": str(manifest.get("plugin_type") or ""),
            "permissions": effective_plugin_permissions(dict(manifest)),
            "risk_level": plugin_risk_level(dict(manifest)),
            "entrypoint": list(entrypoint) if isinstance(entrypoint, list) else [],
            "contributes": dict(contributes) if isinstance(contributes, Mapping) else {},
            "requires_plugins": plugins_req,
            "requires_rulesets": rulesets_req,
            "sha256": hashlib.sha256(payload).hexdigest().lower(),
        }
    except (OSError, ValueError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError):
        return None


def _run_local_package_review(
    plugin_host: Any,
    local_payloads: Sequence[bytes],
    *,
    overwrite: bool,
) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]], list[dict[str, Any]]]:
    if not local_payloads:
        return None, {}, []
    if len(local_payloads) > MAX_LOCAL_PAYLOADS:
        return (
            {
                "ok": False,
                "atomic_commit": False,
                "plugins": [],
                "order": [],
                "blockers": [{"reason": f"too many local payloads (max {MAX_LOCAL_PAYLOADS})"}],
            },
            {},
            [{
                "code": "local_package_review_failed",
                "package_id": "",
                "detail": f"too many local payloads (max {MAX_LOCAL_PAYLOADS})",
            }],
        )
    planner = getattr(plugin_host, "plan_install_group", None)
    if not callable(planner):
        return (
            {
                "ok": False,
                "atomic_commit": False,
                "plugins": [],
                "order": [],
                "blockers": [{"reason": "plugin host does not support local group review"}],
            },
            {},
            [{
                "code": "local_package_review_unavailable",
                "package_id": "",
                "detail": "plugin host does not support local group review",
            }],
        )
    payload_bytes = [bytes(item) for item in local_payloads]
    try:
        review = dict(planner(payload_bytes, overwrite=overwrite))
    except ValueError as exc:
        return (
            {
                "ok": False,
                "atomic_commit": False,
                "plugins": [],
                "order": [],
                "blockers": [{"reason": str(exc)}],
            },
            {},
            [{
                "code": "local_package_review_failed",
                "package_id": "",
                "detail": str(exc),
            }],
        )
    verified_digests: dict[str, dict[str, Any]] = {}
    blockers: list[dict[str, Any]] = []
    if review.get("ok"):
        candidate_ids = {
            str(item["id"])
            for item in (review.get("plugins") or ())
            if isinstance(item, Mapping) and item.get("candidate") and item.get("id")
        }
        for raw in payload_bytes:
            digest = _read_local_zip_digest(raw)
            if digest is None:
                blockers.append({
                    "code": "local_package_review_failed",
                    "package_id": "",
                    "detail": "failed to read verified local package manifest digest",
                })
                continue
            pid = digest["id"]
            if pid in candidate_ids:
                verified_digests[pid] = digest
    else:
        for item in review.get("blockers") or ():
            blockers.append({
                "code": "local_package_review_failed",
                "package_id": str(item.get("plugin_id") or "") if isinstance(item, Mapping) else "",
                "detail": str(item.get("reason") or "") if isinstance(item, Mapping) else str(item),
            })
    return review, verified_digests, blockers


def _compare_local_digest_with_candidate(
    digest: Mapping[str, Any],
    candidate_manifest: Mapping[str, Any],
    candidate_sha256: str,
) -> list[str]:
    """Return mismatch field names between a real local ZIP and an index candidate."""

    mismatches: list[str] = []
    if str(digest.get("version") or "") != str(candidate_manifest.get("version") or ""):
        mismatches.append("version")
    if str(digest.get("plugin_type") or "") != str(candidate_manifest.get("plugin_type") or ""):
        mismatches.append("plugin_type")
    if sorted(set(digest.get("permissions") or ())) != sorted(set(effective_plugin_permissions(dict(candidate_manifest)))):
        mismatches.append("permissions")
    try:
        cand_plugins, cand_rulesets = _normalized_requires_signature(candidate_manifest)
    except ValueError:
        mismatches.append("requires")
    else:
        if digest.get("requires_plugins") != cand_plugins or digest.get("requires_rulesets") != cand_rulesets:
            mismatches.append("requires")
    if str(digest.get("risk_level") or "") != plugin_risk_level(dict(candidate_manifest)):
        mismatches.append("risk_level")
    cand_entry = candidate_manifest.get("entrypoint")
    cand_entry_list = list(cand_entry) if isinstance(cand_entry, list) else []
    if list(digest.get("entrypoint") or ()) != cand_entry_list:
        mismatches.append("entrypoint")
    cand_contrib = candidate_manifest.get("contributes")
    cand_contrib_dict = dict(cand_contrib) if isinstance(cand_contrib, Mapping) else {}
    if dict(digest.get("contributes") or {}) != cand_contrib_dict:
        mismatches.append("contributes")
    if candidate_sha256 and str(digest.get("sha256") or "") != candidate_sha256:
        mismatches.append("sha256")
    return mismatches


def _resolve_installed_ruleset_versions(
    source: Mapping[str, int] | Callable[[], Mapping[str, int] | None] | None,
) -> dict[str, int] | None:
    if source is None:
        return None
    raw = source() if callable(source) else source
    if raw is None or not isinstance(raw, Mapping):
        return None
    out: dict[str, int] = {}
    for rt_id, ver in raw.items():
        key = str(rt_id or "").strip()
        if key and not isinstance(ver, bool) and isinstance(ver, int) and ver >= 1:
            out[key] = ver
    return out


def _max_minimum_version(versions: Sequence[str]) -> tuple[str, bool]:
    """Validate every version first, then return ``(strictest_version, valid)``."""

    cleaned = [str(v).strip() for v in versions if str(v).strip()]
    if not cleaned:
        return "", True
    for candidate in cleaned:
        if compare_plugin_versions(candidate, candidate) is None:
            return candidate, False
    best = cleaned[0]
    for candidate in cleaned[1:]:
        cmp = compare_plugin_versions(candidate, best)
        if cmp is None:
            return candidate, False
        if cmp > 0:
            best = candidate
    return best, True


def _confirmation_entries_for_step(
    step: dict[str, Any],
    *,
    cross_source_selected: bool,
    plugin_type_changed: bool,
    impact: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    pid = step["id"]
    action = step["action"]
    if action not in {"install", "upgrade", "reinstall"}:
        return entries

    perms = set(step.get("permissions") or ())
    added = list(step.get("added_permissions") or ())
    risk_level = str(step.get("risk_level") or "")

    if action in {"upgrade", "reinstall"} and added:
        entries.append({
            "code": "permission_escalation",
            "package_id": pid,
            "source_id": step["source_id"],
            "added_permissions": added,
            "high_risk_added": sorted(p for p in added if p in _HIGH_RISK_PERMISSIONS),
        })
    if plugin_type_changed:
        entries.append({
            "code": "confirm_plugin_type_change",
            "package_id": pid,
            "source_id": step["source_id"],
            "from_type": step.get("installed_plugin_type", ""),
            "to_type": step.get("plugin_type", ""),
        })
    if risk_level == "unrestricted-process" or "process.spawn" in perms or "ruleset.execute" in perms:
        entries.append({
            "code": "confirm_high_trust_runtime",
            "package_id": pid,
            "source_id": step["source_id"],
            "risk_level": risk_level,
        })
    if risk_level == "sandbox" or "mechanics.execute" in perms:
        entries.append({
            "code": "confirm_sandbox_mechanics",
            "package_id": pid,
            "source_id": step["source_id"],
            "risk_level": risk_level,
        })
    if cross_source_selected:
        entries.append({
            "code": "confirm_cross_source_selection",
            "package_id": pid,
            "source_id": step["source_id"],
        })
    if impact is not None and (
        impact.get("total_exact_games")
        or impact.get("total_conservative_games")
        or impact.get("total_lock_only_games")
    ):
        entries.append({
            "code": "confirm_save_impact",
            "package_id": pid,
            "source_id": step["source_id"],
            "blocked": not bool(impact.get("allowed", True)),
            "impact_fingerprint": str(impact.get("impact_fingerprint") or ""),
            "total_exact_games": int(impact.get("total_exact_games") or 0),
            "total_conservative_games": int(impact.get("total_conservative_games") or 0),
            "total_lock_only_games": int(impact.get("total_lock_only_games") or 0),
        })
    if step.get("verification_status") == "unverified_index_declaration":
        entries.append({
            "code": "pending_package_verification",
            "package_id": pid,
            "source_id": step["source_id"],
        })
    return entries


def _empty_error_plan(code: str, package_id: str = "", preferred_source: str = "") -> dict[str, Any]:
    return {
        "ok": False,
        "can_proceed": False,
        "error_code": code,
        "read_only": True,
        "network_used": False,
        "downloads_performed": False,
        "mutations_performed": False,
        "target_package_id": package_id,
        "requested_source_id": preferred_source,
        "install_order": [],
        "steps": [],
        "blockers": [{"code": code, "package_id": package_id, "detail": code}],
        "confirmations_required": [],
        "manual_choice_required": [],
        "reverse_dependents": {},
        "local_package_review": None,
        "summary": {},
    }


def build_acquisition_plan(
    request: AcquisitionPlanRequest,
    *,
    plugin_host: Any,
    candidates: Sequence[Mapping[str, Any]],
    impact_preview: Callable[[str], dict[str, Any]] | None = None,
    installed_ruleset_versions: Mapping[str, int] | Callable[[], Mapping[str, int] | None] | None = None,
    default_source: str = "marketplace",
) -> dict[str, Any]:
    """Build a deterministic, order-independent, strictly read-only acquisition plan."""

    target_id = str(request.package_id or "").strip() if isinstance(request.package_id, str) else ""
    if not target_id or not valid_plugin_id(target_id):
        return _empty_error_plan("invalid_package_id")

    preferred_source = str(request.preferred_source_id or "").strip()
    source_choices = {
        str(k).strip(): str(v).strip()
        for k, v in (request.source_choices or {}).items()
        if str(k).strip() and str(v).strip()
    }
    grouped = _group_candidates(candidates, default_source=default_source)
    rt_versions = _resolve_installed_ruleset_versions(installed_ruleset_versions)

    local_review, verified_digests, review_blockers = _run_local_package_review(
        plugin_host, request.local_payloads, overwrite=request.overwrite,
    )

    # ── Phase 1: Collect full reachable graph & aggregate all incoming constraints ──
    graph: dict[str, list[str]] = {}
    reverse_dependents: dict[str, set[str]] = {}
    incoming_min_versions: dict[str, list[str]] = {}
    incoming_parent_sources: dict[str, set[str]] = {}
    discovered: set[str] = set()
    expanded: set[str] = set()
    expanded_satisfied_only: set[str] = set()
    blockers: list[dict[str, Any]] = list(review_blockers)
    invalid_req_seen: set[str] = set()

    def discover_node(
        plugin_id: str,
        *,
        minimum_version: str,
        required_by: str,
        parent_source: str,
        depth: int,
    ) -> None:
        if required_by:
            reverse_dependents.setdefault(plugin_id, set()).add(required_by)
        if minimum_version:
            incoming_min_versions.setdefault(plugin_id, []).append(minimum_version)
        if parent_source:
            incoming_parent_sources.setdefault(plugin_id, set()).add(parent_source)

        if plugin_id not in discovered:
            if len(discovered) >= MAX_PLAN_NODES:
                blockers.append({
                    "code": "plan_node_limit_exceeded",
                    "package_id": plugin_id,
                    "required_by": required_by,
                    "detail": f"dependency graph exceeds {MAX_PLAN_NODES} nodes",
                })
                return
            if depth > MAX_PLAN_DEPTH:
                blockers.append({
                    "code": "plan_depth_limit_exceeded",
                    "package_id": plugin_id,
                    "required_by": required_by,
                    "detail": f"dependency depth exceeds {MAX_PLAN_DEPTH}",
                })
                return
            discovered.add(plugin_id)
            graph.setdefault(plugin_id, [])

        is_root = plugin_id == target_id and depth == 0
        installed = _installed_manifest(plugin_host, plugin_id)
        if plugin_id in expanded:
            if plugin_id not in expanded_satisfied_only or is_root or installed is None:
                return
            cur_reqs = incoming_min_versions.get(plugin_id, [])
            strictest, valid_min = _max_minimum_version(cur_reqs)
            if valid_min and strictest and plugin_version_satisfies(strictest, str(installed.get("version") or "")):
                return
            expanded_satisfied_only.discard(plugin_id)
        else:
            expanded.add(plugin_id)

        explicit_source = source_choices.get(plugin_id) or (preferred_source if is_root else "")
        by_source = grouped.get(plugin_id, {})

        # Peek candidate for traversal only when uniquely identified (or explicitly chosen).
        traversal_source: str | None = None
        traversal_entry: dict[str, Any] | None = None
        if explicit_source:
            if explicit_source in by_source:
                traversal_source, traversal_entry = explicit_source, by_source[explicit_source]
        elif len(by_source) == 1:
            traversal_source, traversal_entry = next(iter(by_source.items()))

        if traversal_entry is not None and traversal_source is not None:
            manifest = _candidate_manifest(traversal_entry, plugin_id)
            try:
                requirements = sorted(parse_plugin_requirements(manifest), key=lambda r: r["id"])
            except ValueError as exc:
                if plugin_id not in invalid_req_seen:
                    invalid_req_seen.add(plugin_id)
                    blockers.append({
                        "code": "invalid_requirement_declaration",
                        "package_id": plugin_id,
                        "source_id": traversal_source,
                        "detail": str(exc),
                    })
                return
            if not is_root and installed is not None:
                cur_reqs = incoming_min_versions.get(plugin_id, [])
                strictest, valid_min = _max_minimum_version(cur_reqs)
                if valid_min and strictest and plugin_version_satisfies(strictest, str(installed.get("version") or "")):
                    expanded_satisfied_only.add(plugin_id)
                    graph[plugin_id] = []
                    return
            graph[plugin_id] = [req["id"] for req in requirements]
            for req in requirements:
                discover_node(
                    req["id"],
                    minimum_version=req["minimum_version"],
                    required_by=plugin_id,
                    parent_source=traversal_source,
                    depth=depth + 1,
                )

    discover_node(
        target_id,
        minimum_version="",
        required_by="",
        parent_source=preferred_source,
        depth=0,
    )

    # ── Phase 2: One deterministic decision per discovered node ──
    steps_by_id: dict[str, dict[str, Any]] = {}
    manual_choices: list[dict[str, Any]] = []
    confirmations_by_key: dict[tuple[str, str], dict[str, Any]] = {}

    for plugin_id in sorted(discovered):
        is_root = plugin_id == target_id
        rev_list = sorted(reverse_dependents.get(plugin_id) or ())
        parent_sources = set(incoming_parent_sources.get(plugin_id) or ())
        min_ver, min_ver_valid = _max_minimum_version(incoming_min_versions.get(plugin_id) or ())
        installed = _installed_manifest(plugin_host, plugin_id)
        installed_version = str(installed.get("version") or "") if installed is not None else ""
        installed_type = str(installed.get("plugin_type") or "") if installed is not None else ""
        prev_perms = effective_plugin_permissions(installed) if installed is not None else []

        if not min_ver_valid:
            blockers.append({
                "code": "invalid_version",
                "package_id": plugin_id,
                "minimum_version": min_ver,
                "detail": f"invalid minimum_version requirement for {plugin_id}: {min_ver}",
            })
            steps_by_id[plugin_id] = {
                "id": plugin_id,
                "action": "invalid",
                "source_id": "",
                "source_key": "",
                "plugin_type": "",
                "installed_plugin_type": installed_type,
                "installed_version": installed_version,
                "target_version": "",
                "minimum_version": min_ver,
                "required_by": rev_list,
                "verification_status": "invalid",
                "package_verification": "invalid",
                "permissions": [],
                "previous_permissions": prev_perms,
                "added_permissions": [],
                "removed_permissions": [],
                "risk_level": "",
                "update_policy": "",
                "blocked_by_saves": False,
                "impact_preview": None,
            }
            continue

        # Non-root dependency already satisfied locally (unless overwrite forces reinstall? No, keep satisfied).
        if (
            not is_root
            and installed is not None
            and min_ver
            and plugin_version_satisfies(min_ver, installed_version)
        ):
            steps_by_id[plugin_id] = {
                "id": plugin_id,
                "action": "already_satisfied",
                "source_id": "installed",
                "source_key": f"installed:{plugin_id}",
                "plugin_type": installed_type,
                "installed_plugin_type": installed_type,
                "installed_version": installed_version,
                "target_version": installed_version,
                "minimum_version": min_ver,
                "required_by": rev_list,
                "verification_status": "installed_local_package",
                "package_verification": "verified_installed",
                "permissions": prev_perms,
                "previous_permissions": prev_perms,
                "added_permissions": [],
                "removed_permissions": [],
                "risk_level": plugin_risk_level(installed),
                "update_policy": plugin_update_policy(installed),
                "blocked_by_saves": False,
                "impact_preview": None,
            }
            continue

        explicit_source = source_choices.get(plugin_id) or (preferred_source if is_root else "")
        by_source = grouped.get(plugin_id, {})
        chosen_source, entry, choice = _select_candidate(
            plugin_id,
            by_source,
            explicit_source=explicit_source,
            parent_sources=parent_sources,
            is_root=is_root,
        )
        if choice is not None:
            manual_choices.append(choice)
            blockers.append({
                "code": "manual_choice_required",
                "package_id": plugin_id,
                "reason": str(choice.get("reason") or "ambiguous_sources"),
                "detail": f"explicit source selection required for {plugin_id}",
            })
            steps_by_id[plugin_id] = {
                "id": plugin_id,
                "action": "manual_choice",
                "source_id": "",
                "source_key": "",
                "plugin_type": "",
                "installed_plugin_type": installed_type,
                "installed_version": installed_version,
                "target_version": "",
                "minimum_version": min_ver,
                "required_by": rev_list,
                "verification_status": "unverified_index_declaration",
                "package_verification": "pending_package_verification",
                "permissions": [],
                "previous_permissions": prev_perms,
                "added_permissions": [],
                "removed_permissions": [],
                "risk_level": "",
                "update_policy": "",
                "blocked_by_saves": False,
                "impact_preview": None,
            }
            continue

        if entry is None or chosen_source is None:
            blocker_code = (
                "version_conflict"
                if (installed is not None and min_ver)
                else ("missing_package" if is_root else "missing_dependency")
            )
            blockers.append({
                "code": blocker_code,
                "package_id": plugin_id,
                "required_by": rev_list,
                "requested_source_id": explicit_source,
                "minimum_version": min_ver,
                "installed_version": installed_version,
                "detail": f"no trusted candidate found for {plugin_id}",
            })
            steps_by_id[plugin_id] = {
                "id": plugin_id,
                "action": "missing",
                "source_id": explicit_source,
                "source_key": f"{explicit_source}:{plugin_id}" if explicit_source else "",
                "plugin_type": "",
                "installed_plugin_type": installed_type,
                "installed_version": installed_version,
                "target_version": "",
                "minimum_version": min_ver,
                "required_by": rev_list,
                "verification_status": "missing",
                "package_verification": "missing",
                "permissions": [],
                "previous_permissions": prev_perms,
                "added_permissions": [],
                "removed_permissions": [],
                "risk_level": "",
                "update_policy": "",
                "blocked_by_saves": False,
                "impact_preview": None,
            }
            continue

        manifest = _candidate_manifest(entry, plugin_id)
        target_version = str(manifest.get("version") or "")
        plugin_type = str(manifest.get("plugin_type") or "")
        cand_sha256 = _candidate_sha256(entry)
        candidate_permissions = effective_plugin_permissions(manifest)
        added_permissions = sorted(set(candidate_permissions) - set(prev_perms))
        removed_permissions = sorted(set(prev_perms) - set(candidate_permissions))
        risk_level = str(entry.get("risk_level") or plugin_risk_level(manifest))
        update_policy = str(entry.get("update_policy") or plugin_update_policy(manifest))

        # Check ruleset runtime requirements (B6)
        try:
            ruleset_reqs = parse_ruleset_requirements(manifest)
        except ValueError as exc:
            ruleset_reqs = []
            blockers.append({
                "code": "invalid_requirement_declaration",
                "package_id": plugin_id,
                "source_id": chosen_source,
                "detail": str(exc),
            })
        if rt_versions is not None and ruleset_reqs:
            for req in ruleset_reqs:
                rt_id = req["id"]
                if rt_id not in rt_versions:
                    blockers.append({
                        "code": "missing_ruleset_runtime",
                        "package_id": plugin_id,
                        "source_id": chosen_source,
                        "runtime_id": rt_id,
                        "minimum_version": req.get("minimum_version", 1),
                        "detail": f"missing required ruleset runtime: {rt_id}",
                    })
                elif not ruleset_version_satisfies(req, rt_versions[rt_id]):
                    blockers.append({
                        "code": "incompatible_ruleset_runtime",
                        "package_id": plugin_id,
                        "source_id": chosen_source,
                        "runtime_id": rt_id,
                        "installed_version": rt_versions[rt_id],
                        "minimum_version": req.get("minimum_version", 1),
                        **({"maximum_version": req["maximum_version"]} if "maximum_version" in req else {}),
                        "detail": f"installed runtime {rt_id} v{rt_versions[rt_id]} does not satisfy requirement",
                    })

        # Determine exact version action (B5)
        if installed is None:
            action = "install"
        else:
            cmp = compare_plugin_versions(target_version, installed_version)
            if cmp is None:
                action = "invalid"
                blockers.append({
                    "code": "invalid_version",
                    "package_id": plugin_id,
                    "source_id": chosen_source,
                    "installed_version": installed_version,
                    "available_version": target_version,
                    "detail": f"unparseable version comparison for {plugin_id}",
                })
            elif cmp < 0:
                action = "downgrade"
                blockers.append({
                    "code": "downgrade_blocked",
                    "package_id": plugin_id,
                    "source_id": chosen_source,
                    "installed_version": installed_version,
                    "available_version": target_version,
                    "detail": f"downgrading {plugin_id} from {installed_version} to {target_version} is blocked",
                })
            elif cmp == 0:
                action = "reinstall" if request.overwrite else "already_satisfied"
            else:
                action = "upgrade"

        if min_ver and not plugin_version_satisfies(min_ver, target_version):
            blockers.append({
                "code": "version_conflict",
                "package_id": plugin_id,
                "required_by": rev_list,
                "source_id": chosen_source,
                "minimum_version": min_ver,
                "available_version": target_version,
                "installed_version": installed_version,
                "detail": f"{plugin_id} candidate {target_version} does not satisfy >= {min_ver}",
            })

        if action != "already_satisfied" and entry.get("installable") is False:
            blockers.append({
                "code": "candidate_not_installable",
                "package_id": plugin_id,
                "source_id": chosen_source,
                "detail": str(entry.get("verification_error") or "candidate is not installable"),
            })

        if action != "already_satisfied" and risk_level == "unsupported-runtime":
            blockers.append({
                "code": "unsupported_runtime",
                "package_id": plugin_id,
                "source_id": chosen_source,
                "plugin_type": plugin_type,
                "detail": f"unsupported runtime type for {plugin_id}",
            })

        # F04: Self-hosted static content stores never admit external runtimes or executable payloads.
        channel_kind = str(entry.get("channel_kind") or "").strip().lower()
        if action != "already_satisfied" and channel_kind == "static_store":
            has_entry = manifest.get("entrypoint") is not None
            has_prebuilt_ui = bool(manifest.get("prebuilt_ui"))
            disallowed_perms = sorted(set(candidate_permissions) - _STATIC_STORE_ALLOWED_PERMISSIONS)
            if (
                plugin_type != "content-pack"
                or has_entry
                or has_prebuilt_ui
                or risk_level in {"unrestricted-process", "sandbox"}
                or disallowed_perms
            ):
                blockers.append({
                    "code": "static_store_external_runtime_forbidden",
                    "package_id": plugin_id,
                    "source_id": chosen_source,
                    "plugin_type": plugin_type,
                    "disallowed_permissions": disallowed_perms,
                    "detail": f"static store cannot serve external runtime or privileged package: {plugin_id}",
                })

        # Fail-closed C07 save impact preview for upgrade & reinstall (B1)
        impact: dict[str, Any] | None = None
        blocked_by_saves = False
        if action in {"upgrade", "reinstall"} and callable(impact_preview):
            try:
                raw_impact = impact_preview(plugin_id)
            except Exception as exc:  # noqa: BLE001 - fail closed on impact preview errors
                blocked_by_saves = True
                blockers.append({
                    "code": "save_impact_unavailable",
                    "package_id": plugin_id,
                    "source_id": chosen_source,
                    "detail": f"save impact preview failed for {plugin_id}: {exc}",
                })
            else:
                if not isinstance(raw_impact, Mapping) or raw_impact.get("ok") is not True:
                    blocked_by_saves = True
                    reason = (
                        str(raw_impact.get("error_code") or "impact_preview_unavailable")
                        if isinstance(raw_impact, Mapping)
                        else "invalid_impact_preview_response"
                    )
                    blockers.append({
                        "code": "save_impact_unavailable",
                        "package_id": plugin_id,
                        "source_id": chosen_source,
                        "detail": reason,
                    })
                else:
                    impact = dict(raw_impact)
                    if not raw_impact.get("allowed", True):
                        blocked_by_saves = True
                        blockers.append({
                            "code": "save_impact_blocked",
                            "package_id": plugin_id,
                            "source_id": chosen_source,
                            "impact_fingerprint": str(raw_impact.get("impact_fingerprint") or ""),
                            "total_exact_games": int(raw_impact.get("total_exact_games") or 0),
                            "total_conservative_games": int(raw_impact.get("total_conservative_games") or 0),
                            "detail": f"updating {plugin_id} is blocked by protected or active saves",
                        })

        # Strict local ZIP vs candidate verification (B2)
        verification_status = (
            "installed_local_package" if action == "already_satisfied" else "unverified_index_declaration"
        )
        package_verification = (
            "verified_installed" if action == "already_satisfied" else "pending_package_verification"
        )
        if plugin_id in verified_digests and action in {"install", "upgrade", "reinstall"}:
            mismatches = _compare_local_digest_with_candidate(
                verified_digests[plugin_id], manifest, cand_sha256,
            )
            if mismatches:
                blockers.append({
                    "code": "local_candidate_mismatch",
                    "package_id": plugin_id,
                    "source_id": chosen_source,
                    "mismatches": mismatches,
                    "detail": f"local package for {plugin_id} differs from candidate: {', '.join(mismatches)}",
                })
            else:
                verification_status = "verified_local_package"
                package_verification = "verified_local_package"

        step: dict[str, Any] = {
            "id": plugin_id,
            "action": action,
            "source_id": chosen_source,
            "source_key": f"{chosen_source}:{plugin_id}",
            "channel_kind": channel_kind,
            "plugin_type": plugin_type,
            "installed_plugin_type": installed_type,
            "installed_version": installed_version,
            "target_version": target_version,
            "minimum_version": min_ver,
            "required_by": rev_list,
            "verification_status": verification_status,
            "package_verification": package_verification,
            "trust_level": str(entry.get("trust_level") or ""),
            "permissions": candidate_permissions,
            "previous_permissions": prev_perms,
            "added_permissions": added_permissions,
            "removed_permissions": removed_permissions,
            "risk_level": risk_level,
            "update_policy": update_policy,
            "size_bytes": entry.get("size_bytes") if type(entry.get("size_bytes")) is int else None,
            "sha256": cand_sha256,
            "blocked_by_saves": blocked_by_saves,
            "impact_preview": impact,
        }
        steps_by_id[plugin_id] = step

        cross_source_selected = bool(
            not is_root
            and plugin_id in source_choices
            and any(ps and ps != chosen_source for ps in parent_sources)
        )
        plugin_type_changed = bool(
            installed is not None
            and installed_type
            and plugin_type
            and installed_type != plugin_type
            and action in {"upgrade", "reinstall"}
        )
        for conf in _confirmation_entries_for_step(
            step,
            cross_source_selected=cross_source_selected,
            plugin_type_changed=plugin_type_changed,
            impact=impact,
        ):
            confirmations_by_key.setdefault((conf["package_id"], conf["code"]), conf)

    # Reject unexpected extra local packages not belonging to the planned graph (BL-2)
    for extra_id in sorted(set(verified_digests) - discovered):
        blockers.append({
            "code": "unexpected_local_package",
            "package_id": extra_id,
            "detail": f"local package {extra_id} is not part of the planned dependency graph",
        })

    cycles = sorted(find_dependency_cycles(graph))
    if cycles:
        blockers.append({
            "code": "dependency_cycle",
            "package_id": target_id,
            "cycle_nodes": cycles,
            "detail": f"dependency cycle detected: {', '.join(cycles)}",
        })
        install_order: list[str] = []
    else:
        install_order = topological_order(graph)

    confirmations = [confirmations_by_key[key] for key in sorted(confirmations_by_key)]
    ordered_ids = install_order if install_order else sorted(steps_by_id)
    steps = [steps_by_id[pid] for pid in ordered_ids if pid in steps_by_id]
    can_proceed = not blockers
    return {
        "ok": True,
        "can_proceed": can_proceed,
        "read_only": True,
        "network_used": False,
        "downloads_performed": False,
        "mutations_performed": False,
        "target_package_id": target_id,
        "requested_source_id": preferred_source,
        "install_order": install_order,
        "steps": steps,
        "blockers": blockers,
        "confirmations_required": confirmations,
        "manual_choice_required": manual_choices,
        "reverse_dependents": {pid: sorted(deps) for pid, deps in sorted(reverse_dependents.items())},
        "local_package_review": local_review,
        "summary": {
            "total_steps": len(steps),
            "install_count": sum(1 for s in steps if s["action"] == "install"),
            "upgrade_count": sum(1 for s in steps if s["action"] == "upgrade"),
            "reinstall_count": sum(1 for s in steps if s["action"] == "reinstall"),
            "downgrade_count": sum(1 for s in steps if s["action"] == "downgrade"),
            "already_satisfied_count": sum(1 for s in steps if s["action"] == "already_satisfied"),
            "missing_count": sum(1 for s in steps if s["action"] == "missing"),
            "manual_choice_count": sum(1 for s in steps if s["action"] == "manual_choice"),
            "blocker_count": len(blockers),
            "confirmation_count": len(confirmations),
        },
    }


async def plan_marketplace_acquisition(
    *,
    plugin_host: Any,
    list_marketplace_plugins: Callable[[], Awaitable[dict[str, Any]]] | None,
    list_store_candidates: Callable[[], Awaitable[tuple[list[dict[str, Any]], list[dict[str, str]]]]] | None = None,
    impact_preview: Callable[[str], dict[str, Any]] | None = None,
    installed_ruleset_versions: Mapping[str, int] | Callable[[], Mapping[str, int] | None] | None = None,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    """Read-only HTTP service adapter over configured marketplace & subscribed stores."""

    if not isinstance(body, Mapping):
        return _empty_error_plan("invalid_module_request")
    request, err = validate_acquisition_plan_body(body)
    if request is None:
        return _empty_error_plan(err)

    if not callable(list_marketplace_plugins):
        res = _empty_error_plan("MODULE_MARKETPLACE_UNAVAILABLE", request.package_id, request.preferred_source_id)
        res.pop("network_used", None)
        res["index_refresh_may_use_network"] = True
        return res

    listing = await list_marketplace_plugins()
    if not isinstance(listing, Mapping) or not listing.get("ok"):
        res = _empty_error_plan("MODULE_MARKETPLACE_UNAVAILABLE", request.package_id, request.preferred_source_id)
        res.pop("network_used", None)
        res["index_refresh_may_use_network"] = True
        return res

    raw_items = listing.get("plugins") if isinstance(listing.get("plugins"), list) else []
    source_meta = listing.get("source") if isinstance(listing.get("source"), Mapping) else {}
    default_source = str(source_meta.get("id") or "marketplace").strip() or "marketplace"
    candidates: list[dict[str, Any]] = [
        dict(item) for item in raw_items if isinstance(item, Mapping)
    ]

    store_errors: list[dict[str, str]] = []
    if callable(list_store_candidates):
        extra_items, extra_errors = await list_store_candidates()
        candidates.extend(dict(item) for item in extra_items if isinstance(item, Mapping))
        store_errors.extend(extra_errors)

    plan = build_acquisition_plan(
        request,
        plugin_host=plugin_host,
        candidates=candidates,
        impact_preview=impact_preview,
        installed_ruleset_versions=installed_ruleset_versions,
        default_source=default_source,
    )
    # Index listing may touch network/cache; be honest instead of claiming network_used=False.
    plan.pop("network_used", None)
    plan["index_refresh_may_use_network"] = True
    plan["downloads_performed"] = False
    plan["mutations_performed"] = False
    if store_errors:
        plan["store_errors"] = store_errors
    return plan


__all__ = [
    "AcquisitionPlanRequest",
    "MAX_LOCAL_PAYLOADS",
    "MAX_PLAN_DEPTH",
    "MAX_PLAN_NODES",
    "build_acquisition_plan",
    "plan_marketplace_acquisition",
    "validate_acquisition_plan_body",
]
