"""Manifest validation for explicit ``views`` contributions (L4).

A content-pack declares one or more ``kind: "views"`` entries in
``declared_contributions``: a closed ``templates`` map of view-model node
trees and a ``views`` list binding each ``view_id`` to a standard surface,
a target kind, a template and a visibility.  Validation is structural and
fail closed; it never executes anything and never touches the browser.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .diagnostics import view_code
from .limits import (
    MAX_VIEW_BINDINGS,
    MAX_VIEW_ORDER,
    MAX_VIEW_TEMPLATES,
    MIN_VIEW_ORDER,
)
from .locales import load_view_locales
from .template import validate_view_template
from .vocabulary import (
    PACK_TARGET_KIND_PREFIX,
    TEMPLATE_ID_RE,
    VIEW_ID_RE,
    VIEW_SURFACE_SET,
    VIEW_TARGET_BUILTIN_KINDS,
    VIEW_VISIBILITIES,
)

VIEWS_CONTRIBUTION_KIND = "views"
VIEWS_CONTRIBUTION_FIELDS = frozenset({"kind", "contribution_id", "templates", "views"})
VIEW_BINDING_FIELDS = frozenset({
    "view_id", "surface", "target", "template", "visibility", "order",
})
VIEW_TARGET_FIELDS = frozenset({"kind"})


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True, slots=True)
class ViewBinding:
    """One ``views`` entry: a template bound to a surface and target kind."""

    view_id: str
    surface: str
    target_kind: str
    template: str
    visibility: str = "player"
    order: int = 0

    def to_summary(self) -> dict[str, Any]:
        return {
            "view_id": self.view_id,
            "surface": self.surface,
            "target_kind": self.target_kind,
            "template": self.template,
            "visibility": self.visibility,
            "order": self.order,
        }


@dataclass(frozen=True, slots=True)
class ViewsContribution:
    """Validated views contribution (templates, bindings and locale tables)."""

    contribution_id: str
    templates: Mapping[str, Any]
    bindings: tuple[ViewBinding, ...]
    locales: Mapping[str, Mapping[str, str]] = field(default_factory=dict)

    def to_summary(self) -> dict[str, Any]:
        return {
            "contribution_id": self.contribution_id,
            "views": [binding.to_summary() for binding in self.bindings],
            "templates": sorted(self.templates),
            "locales": sorted(self.locales),
        }


@dataclass(frozen=True, slots=True)
class ViewsValidation:
    contributions: tuple[ViewsContribution, ...] = ()
    blockers: tuple[str, ...] = ()


def target_kind_valid(
    raw: Any,
    *,
    plugin_id: str,
    declared_custom_kinds: Collection[str],
) -> bool:
    if not isinstance(raw, str) or not raw:
        return False
    if raw in VIEW_TARGET_BUILTIN_KINDS:
        return True
    if raw.startswith(PACK_TARGET_KIND_PREFIX):
        parts = raw.split(":")
        return (
            len(parts) == 3
            and parts[0] == "pack"
            and bool(plugin_id)
            and parts[1] == plugin_id
            and parts[2] in declared_custom_kinds
        )
    return False


def _validate_entry(
    entry: Mapping[str, Any],
    blockers: list[str],
    *,
    plugin_id: str,
    declared_custom_kinds: Collection[str],
    mechanics_contribution_ids: Collection[str] | None,
) -> tuple[Mapping[str, Any], tuple[ViewBinding, ...]] | None:
    if not isinstance(entry.get("contribution_id"), str):
        blockers.append(view_code("contribution_id_invalid", "missing"))
        return None
    for field_name in sorted(set(entry) - VIEWS_CONTRIBUTION_FIELDS, key=str):
        blockers.append(view_code("views_field_unknown", str(field_name)))
    templates = entry.get("templates")
    valid_templates: dict[str, Any] = {}
    if not isinstance(templates, Mapping) or not templates:
        blockers.append(view_code("views_field_unknown", "templates"))
    elif len(templates) > MAX_VIEW_TEMPLATES:
        blockers.append(view_code("views_limit_exceeded", f"templates>{MAX_VIEW_TEMPLATES}"))
    else:
        for template_id in sorted(templates, key=str):
            if not isinstance(template_id, str) or TEMPLATE_ID_RE.fullmatch(template_id) is None:
                blockers.append(view_code("views_id_invalid", str(template_id)))
                continue
            template_blockers = validate_view_template(
                templates[template_id],
                plugin_id=plugin_id,
                mechanics_contribution_ids=mechanics_contribution_ids,
            )
            if template_blockers:
                blockers.extend(template_blockers)
                continue
            valid_templates[template_id] = templates[template_id]

    raw_views = entry.get("views")
    bindings: list[ViewBinding] = []
    if not isinstance(raw_views, list) or not raw_views:
        blockers.append(view_code("views_field_unknown", "views"))
        return None
    if len(raw_views) > MAX_VIEW_BINDINGS:
        blockers.append(view_code("views_limit_exceeded", f"views>{MAX_VIEW_BINDINGS}"))
        return None
    seen_ids: set[str] = set()
    for item in raw_views:
        if not isinstance(item, Mapping):
            blockers.append(view_code("views_id_invalid", "missing"))
            continue
        for field_name in sorted(set(item) - VIEW_BINDING_FIELDS, key=str):
            blockers.append(view_code("views_field_unknown", str(field_name)))
        raw_view_id = item.get("view_id")
        view_id = raw_view_id.strip() if isinstance(raw_view_id, str) else ""
        if not isinstance(raw_view_id, str) or VIEW_ID_RE.fullmatch(view_id) is None:
            blockers.append(view_code("views_id_invalid", view_id or "missing"))
            continue
        if view_id in seen_ids:
            blockers.append(view_code("views_id_duplicate", view_id))
            continue
        seen_ids.add(view_id)
        surface = item.get("surface")
        if not isinstance(surface, str) or surface not in VIEW_SURFACE_SET:
            blockers.append(view_code("views_surface_unknown", str(surface if surface is not None else "missing")))
            continue
        target = item.get("target")
        if not isinstance(target, Mapping):
            blockers.append(view_code("views_target_kind_unknown", "missing"))
            continue
        for field_name in sorted(set(target) - VIEW_TARGET_FIELDS, key=str):
            blockers.append(view_code("views_field_unknown", str(field_name)))
        raw_target_kind = target.get("kind")
        if not target_kind_valid(
            raw_target_kind,
            plugin_id=plugin_id,
            declared_custom_kinds=declared_custom_kinds,
        ):
            blockers.append(view_code(
                "views_target_kind_unknown",
                str(raw_target_kind if raw_target_kind is not None else "missing"),
            ))
            continue
        template_id = item.get("template")
        if not isinstance(template_id, str) or template_id not in (templates if isinstance(templates, Mapping) else {}):
            blockers.append(view_code("views_template_missing", str(template_id if template_id is not None else "missing")))
            continue
        visibility = item.get("visibility", "player")
        if not isinstance(visibility, str) or visibility not in VIEW_VISIBILITIES:
            blockers.append(view_code("views_visibility_invalid", str(visibility)))
            continue
        order = item.get("order", 0)
        if not _is_int(order) or not MIN_VIEW_ORDER <= order <= MAX_VIEW_ORDER:
            blockers.append(view_code("views_order_invalid", str(order)))
            continue
        bindings.append(ViewBinding(
            view_id=view_id,
            surface=surface,
            target_kind=str(raw_target_kind),
            template=template_id,
            visibility=visibility,
            order=int(order),
        ))
    return templates if isinstance(templates, Mapping) else {}, tuple(bindings)


def validate_views_contribution(
    entry: Mapping[str, Any],
    *,
    plugin_id: str = "",
    directory: Path | None = None,
    declared_custom_kinds: Collection[str] = (),
    mechanics_contribution_ids: Collection[str] | None = None,
) -> tuple[str, ...]:
    """Return stable blockers for one explicit ``views`` contribution."""

    if not isinstance(entry, Mapping):
        return ("contributions_invalid",)
    raw_kind = entry.get("kind")
    if not isinstance(raw_kind, str) or raw_kind.strip() != VIEWS_CONTRIBUTION_KIND:
        return (f"contribution_kind_incompatible:{raw_kind or 'missing'}",)
    blockers: list[str] = []
    raw_id = entry.get("contribution_id")
    contribution_id = raw_id.strip() if isinstance(raw_id, str) else ""
    if not isinstance(raw_id, str) or not contribution_id:
        blockers.append(view_code("contribution_id_invalid", "missing"))
    _validate_entry(
        entry,
        blockers,
        plugin_id=str(plugin_id or ""),
        declared_custom_kinds=declared_custom_kinds,
        mechanics_contribution_ids=mechanics_contribution_ids,
    )
    if directory is not None:
        _locales, locale_blockers = load_view_locales(Path(directory))
        blockers.extend(locale_blockers)
    return tuple(dict.fromkeys(blockers))


def _declared_contributions(manifest: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    raw = manifest.get("declared_contributions") if isinstance(manifest, Mapping) else None
    if not isinstance(raw, list):
        return []
    return [entry for entry in raw if isinstance(entry, Mapping)]


def _declared_custom_kinds(entries: list[Mapping[str, Any]]) -> tuple[str, ...]:
    kinds: list[str] = []
    for entry in entries:
        if entry.get("kind") != "content":
            continue
        raw = entry.get("content_kind")
        if isinstance(raw, str) and raw.strip() and raw.strip() not in kinds:
            kinds.append(raw.strip())
    return tuple(kinds)


def _declared_mechanics_ids(entries: list[Mapping[str, Any]]) -> tuple[str, ...]:
    ids: list[str] = []
    for entry in entries:
        if entry.get("kind") != "mechanics":
            continue
        raw = entry.get("contribution_id")
        if isinstance(raw, str) and raw.strip() and raw.strip() not in ids:
            ids.append(raw.strip())
    return tuple(ids)


def manifest_declared_mechanics_ids(manifest: Mapping[str, Any]) -> tuple[str, ...]:
    """Declared ``mechanics`` contribution ids of one manifest (for action checks)."""

    return _declared_mechanics_ids(_declared_contributions(manifest))


def parse_views_contributions(
    manifest: Mapping[str, Any],
    *,
    directory: Path | None = None,
) -> ViewsValidation:
    """Validate every explicit ``views`` contribution and return parsed rows."""

    entries = _declared_contributions(manifest)
    plugin_id = str(manifest.get("id") or "") if isinstance(manifest, Mapping) else ""
    custom_kinds = _declared_custom_kinds(entries)
    mechanics_ids = _declared_mechanics_ids(entries)
    locales: dict[str, dict[str, str]] = {}
    locale_blockers: tuple[str, ...] = ()
    if directory is not None:
        locales, locale_blockers = load_view_locales(Path(directory))
    contributions: list[ViewsContribution] = []
    blockers: list[str] = list(locale_blockers)
    for entry in entries:
        if not isinstance(entry.get("kind"), str) or str(entry.get("kind")).strip() != VIEWS_CONTRIBUTION_KIND:
            continue
        entry_blockers: list[str] = []
        parsed = _validate_entry(
            entry,
            entry_blockers,
            plugin_id=plugin_id,
            declared_custom_kinds=custom_kinds,
            mechanics_contribution_ids=mechanics_ids,
        )
        if entry_blockers or parsed is None:
            blockers.extend(entry_blockers)
            continue
        templates, bindings = parsed
        contributions.append(ViewsContribution(
            contribution_id=str(entry.get("contribution_id") or "").strip(),
            templates=dict(templates),
            bindings=bindings,
            locales=locales,
        ))
    return ViewsValidation(
        contributions=tuple(contributions),
        blockers=tuple(dict.fromkeys(blockers)),
    )


__all__ = [
    "VIEWS_CONTRIBUTION_FIELDS",
    "VIEWS_CONTRIBUTION_KIND",
    "VIEW_BINDING_FIELDS",
    "VIEW_TARGET_FIELDS",
    "ViewBinding",
    "ViewsContribution",
    "ViewsValidation",
    "manifest_declared_mechanics_ids",
    "parse_views_contributions",
    "target_kind_valid",
    "validate_views_contribution",
]
