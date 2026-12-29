"""Stable diagnostic codes for declarative views (L4).

Two families share this table, mirroring the mechanics diagnostics layout:

* ``views_*`` -- manifest / locale validation blockers reported by
  ``validate_manifest_contributions`` (install gate, preview, CLI);
* ``view_*`` -- node-tree, projection and render diagnostics.

The table is append-only; ``view_code`` / ``view_diagnostic`` refuse to emit
an unregistered code, and a test guards every literal code in the package.
"""

from __future__ import annotations

from typing import Any

VIEW_DIAGNOSTICS: dict[str, str] = {
    "views_field_unknown": "A views declaration or binding uses an unknown field.",
    "views_template_missing": "A view binding references an undeclared template id.",
    "views_surface_unknown": "A view binding targets a surface outside the closed v1 set.",
    "views_target_kind_unknown": "A view binding targets an unknown or undeclared kind.",
    "views_visibility_invalid": "A view binding declares a visibility outside owner|gm|player.",
    "views_id_invalid": "A view_id or template id does not match the required syntax.",
    "views_id_duplicate": "Two view bindings share the same view_id.",
    "views_order_invalid": "A view binding order is not an integer in the allowed range.",
    "views_limit_exceeded": "A views contribution exceeds the template or binding budget.",
    "views_locale_invalid": "A locales/views file is malformed or exceeds its budget.",
    "view_component_unknown": "A node names a component outside the closed v1 vocabulary.",
    "view_field_unknown": "A node uses a field outside its component's closed field set.",
    "view_node_invalid": "A node is missing a required field or uses the wrong type.",
    "view_depth_exceeded": "A template nests nodes deeper than the depth limit.",
    "view_nodes_exceeded": "A template contains more nodes than the node budget.",
    "view_text_too_long": "A text value exceeds the per-value character limit.",
    "view_text_forbidden": "A rich_text value contains markup or forbidden characters.",
    "view_table_too_large": "A table exceeds the row or column budget.",
    "view_list_too_large": "A list or select exceeds the item budget.",
    "view_bytes_exceeded": "A template exceeds the serialized byte budget.",
    "view_visibility_invalid": "A node declares a visibility outside owner|gm|player.",
    "view_binding_invalid": "A $t or $ref binding is malformed or cannot be resolved.",
    "view_action_invalid": "An action binding is malformed or targets another package.",
    "view_action_unauthorized": "An action binding is not authorized for the current viewer.",
    "view_i18n_invalid": "An i18n key or locale string is malformed.",
    "view_i18n_missing": "An i18n key is missing from the requested locale fallback chain.",
    "view_hidden": "A view or node is not visible to the current viewer.",
    "view_target_missing": "The requested target record does not exist.",
    "view_template_invalid": "The template referenced by a binding is missing or invalid.",
    "view_render_fallback": "The renderer replaced an unknown component with a text fallback.",
}
VIEW_DIAGNOSTIC_CODES = tuple(VIEW_DIAGNOSTICS)


def view_code(code: str, detail: str = "") -> str:
    """Return ``code`` or ``code:detail``; refuse unregistered base codes."""

    if code not in VIEW_DIAGNOSTICS:
        raise ValueError(f"unregistered view diagnostic code: {code}")
    text = str(detail or "")
    return f"{code}:{text}" if text else code


def view_diagnostic(code: str, detail: str = "", **extra: Any) -> dict[str, Any]:
    """Return one structured projection/render diagnostic dictionary."""

    if code not in VIEW_DIAGNOSTICS:
        raise ValueError(f"unregistered view diagnostic code: {code}")
    row: dict[str, Any] = {"code": code, "detail": str(detail or "")}
    for key, value in extra.items():
        if value is not None and value != "":
            row[key] = value
    return row


__all__ = [
    "VIEW_DIAGNOSTICS",
    "VIEW_DIAGNOSTIC_CODES",
    "view_code",
    "view_diagnostic",
]
