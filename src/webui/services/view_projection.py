"""Read-only declarative view projection for installed content modules (L4).

Combines a module's validated ``views`` contributions with its records and
locale tables, then renders the requested surfaces for one viewer role.
Visibility and action authorization are enforced here on the server: the
response never contains nodes or actions the viewer may not see.  No write
path, no browser code, no ruleset import.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from src.knowledge.visibility import entry_visible_to_viewer
from src.plugin_host.views import (
    VIEW_VISIBILITIES,
    VIEW_VISIBILITY_RANK,
    ViewRenderContext,
    manifest_declared_mechanics_ids,
    parse_views_contributions,
    render_view_root,
    validate_view_template,
    view_diagnostic,
)

logger = logging.getLogger("trpg")

MODULE_NOT_FOUND_ERROR = "installed content module not found"


def _role_rank(role: str) -> int:
    return VIEW_VISIBILITY_RANK.get(str(role or ""), -1)


def _custom_kind_records(resources: Any, module_id: str, kind: str) -> dict[str, Any]:
    try:
        custom = resources.content_kinds(module_id)
    except Exception:
        logger.debug("custom content kinds unavailable for %s", module_id, exc_info=True)
        return {}
    records = custom.records.get(kind)
    return dict(records) if isinstance(records, Mapping) else {}


def _builtin_records(
    resources: Any, module_id: str, kind: str, language: str,
) -> list[dict[str, Any]]:
    try:
        catalog = resources.catalog(module_id)
    except Exception:
        logger.debug("content catalog unavailable for %s", module_id, exc_info=True)
        return []
    if kind not in getattr(catalog, "CONTENT_KINDS", frozenset()):
        return []
    try:
        listing = catalog.list_content_resources(kind=kind, language=language)
    except Exception:
        logger.debug("content resource listing failed for %s/%s", module_id, kind, exc_info=True)
        return []
    rows = listing.get(kind) if isinstance(listing, Mapping) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _filter_lorebook_record(row: dict[str, Any], viewer_role: str) -> dict[str, Any]:
    if viewer_role != "player":
        return row
    entries = row.get("entries")
    if not isinstance(entries, list):
        return row
    visible = [entry for entry in entries if entry_visible_to_viewer(entry, "party")]
    return {
        **row,
        "entries": visible,
        "total_entries": len(entries),
        "hidden_entries": len(entries) - len(visible),
    }


def _load_record(
    resources: Any,
    module_id: str,
    *,
    target_kind: str,
    target_id: str,
    language: str,
    viewer_role: str,
) -> dict[str, Any] | None:
    if not target_kind:
        return None
    if target_kind.startswith("pack:"):
        parts = target_kind.split(":")
        if len(parts) != 3 or parts[1] != module_id:
            return None
        records = _custom_kind_records(resources, module_id, parts[2])
        if target_id:
            row = records.get(target_id)
            return dict(row) if isinstance(row, Mapping) else None
        keys = sorted(records)
        if not keys:
            return None
        row = records[keys[0]]
        return dict(row) if isinstance(row, Mapping) else None
    rows = _builtin_records(resources, module_id, target_kind, language)
    if target_id:
        row = next(
            (item for item in rows if str(item.get("id") or "") == target_id), None,
        )
    else:
        row = rows[0] if rows else None
    if row is None:
        return None
    if target_kind == "lorebook":
        return _filter_lorebook_record(dict(row), viewer_role)
    return dict(row)


def project_module_views(
    resources: Any,
    module_id: str,
    *,
    surface: str = "",
    target_kind: str = "",
    target_id: str = "",
    language: str = "",
    viewer_role: str = "player",
) -> dict[str, Any]:
    """Project one module's declared views for a viewer role (read-only)."""

    role = viewer_role if viewer_role in VIEW_VISIBILITIES else "player"
    module_id = str(module_id or "")
    try:
        runtime = resources.runtime(module_id)
    except (ValueError, KeyError, TypeError):
        return {
            "ok": False,
            "error_code": "MODULE_NOT_FOUND",
            "error": MODULE_NOT_FOUND_ERROR,
        }
    manifest = dict(getattr(runtime, "manifest", {}) or {})
    directory = getattr(runtime, "directory", None)
    plugin_id = str(manifest.get("id") or module_id)
    validation = parse_views_contributions(manifest, directory=directory)
    diagnostics: list[dict[str, Any]] = []
    if validation.blockers:
        return {
            "ok": True,
            "module_id": module_id,
            "viewer_role": role,
            "language": language,
            "surfaces": [],
            "diagnostics": [view_diagnostic(
                "view_template_invalid", "; ".join(validation.blockers[:8]),
            )],
        }
    record: dict[str, Any] | None = None
    if target_kind:
        record = _load_record(
            resources,
            module_id,
            target_kind=target_kind,
            target_id=target_id,
            language=language,
            viewer_role=role,
        )
        if target_id and record is None:
            return {
                "ok": True,
                "module_id": module_id,
                "viewer_role": role,
                "language": language,
                "surfaces": [],
                "diagnostics": [view_diagnostic(
                    "view_target_missing", f"{target_kind}:{target_id}",
                )],
            }
    mechanics_ids = manifest_declared_mechanics_ids(manifest)
    default_locale = str(manifest.get("default_locale") or "zh-CN")
    surfaces: list[dict[str, Any]] = []
    for contribution in validation.contributions:
        for binding in sorted(contribution.bindings, key=lambda item: (item.order, item.view_id)):
            if surface and binding.surface != surface:
                continue
            if target_kind and binding.target_kind != target_kind:
                continue
            if _role_rank(role) < VIEW_VISIBILITY_RANK[binding.visibility]:
                diagnostics.append(view_diagnostic(
                    "view_hidden", binding.view_id, view_id=binding.view_id,
                ))
                continue
            template = contribution.templates.get(binding.template)
            if not isinstance(template, Mapping):
                diagnostics.append(view_diagnostic(
                    "view_template_invalid", binding.template, view_id=binding.view_id,
                ))
                continue
            blockers = validate_view_template(
                template,
                plugin_id=plugin_id,
                mechanics_contribution_ids=mechanics_ids,
            )
            if blockers:
                diagnostics.append(view_diagnostic(
                    "view_template_invalid", blockers[0], view_id=binding.view_id,
                ))
                continue
            context = ViewRenderContext(
                plugin_id=plugin_id,
                viewer_role=role,
                locales=contribution.locales,
                language=language,
                default_locale=default_locale,
                record=record,
            )
            root = render_view_root(template, context)
            if root is None:
                continue
            surfaces.append({
                "surface": binding.surface,
                "view_id": binding.view_id,
                "target": {"kind": binding.target_kind},
                "root": root,
                "diagnostics": list(context.diagnostics),
            })
    return {
        "ok": True,
        "module_id": module_id,
        "viewer_role": role,
        "language": language,
        "surfaces": surfaces,
        "diagnostics": diagnostics,
    }


__all__ = ["MODULE_NOT_FOUND_ERROR", "project_module_views"]
