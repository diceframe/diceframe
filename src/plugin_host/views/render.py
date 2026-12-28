"""Server-side rendering of declarative view templates (L4).

Renders one validated node tree into a projection ready for the client:
resolves ``$t``/``$ref`` bindings against the supplied record/derived/state/
actor context, drops nodes the current viewer must not see, drops actions
that are not authorized for the viewer and records stable diagnostics for
every substitution.  Pure function over plain mappings: no ruleset, webui or
browser dependency.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .diagnostics import view_diagnostic
from .limits import MAX_VIEW_DEPTH, MAX_VIEW_RENDER_TEXT_CHARS, MAX_VIEW_TEXT_CHARS
from .locales import resolve_view_string
from .vocabulary import (
    INTENT_RESERVED_ARGUMENT_KEYS,
    RICH_TEXT_FORBIDDEN_PATTERN,
    VIEW_ACTION_RE,
    VIEW_BADGE_TONES,
    VIEW_COMPONENT_SET,
    VIEW_TEXT_VARIANTS,
    VIEW_VISIBILITIES,
    VIEW_VISIBILITY_RANK,
    surface_rank,
)

ActionAuthorizer = Callable[[Mapping[str, Any]], bool]


@dataclass
class ViewRenderContext:
    """Everything one projection needs to render a template for a viewer."""

    plugin_id: str = ""
    viewer_role: str = "player"
    locales: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    language: str = ""
    default_locale: str = "zh-CN"
    record: Mapping[str, Any] | None = None
    derived: Mapping[str, Any] | None = None
    state: Mapping[str, Any] | None = None
    actor: Mapping[str, Any] | None = None
    authorize_action: ActionAuthorizer | None = None
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    rendered_text_chars: int = 0

    def add(self, code: str, detail: str = "", **extra: Any) -> None:
        row = view_diagnostic(code, detail, **extra)
        if row not in self.diagnostics:
            self.diagnostics.append(row)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _viewer_rank(role: str) -> int:
    return VIEW_VISIBILITY_RANK.get(str(role or ""), -1)


def _visible(node: Mapping[str, Any], role: str) -> bool:
    declared = node.get("visibility", "player")
    rank = surface_rank(declared if isinstance(declared, str) else "")
    return rank >= 0 and rank <= _viewer_rank(role)


def _resolve_i18n(key: str, context: ViewRenderContext) -> str:
    text, found = resolve_view_string(
        context.locales, context.language, context.default_locale, key,
    )
    if not found:
        context.add("view_i18n_missing", key)
    return text


def _source_mapping(source: str, context: ViewRenderContext) -> Mapping[str, Any] | None:
    if source == "record":
        return context.record
    if source == "derived":
        return context.derived
    if source == "state":
        return context.state
    if source == "actor":
        return context.actor
    return None


def _resolve_ref(raw: str, context: ViewRenderContext) -> Any:
    source, _, rest = raw.partition(".")
    if source == "i18n":
        return _resolve_i18n(rest, context)
    mapping = _source_mapping(source, context)
    if mapping is None:
        context.add("view_binding_invalid", raw)
        return None
    current: Any = mapping
    for segment in rest.split("."):
        if not isinstance(current, Mapping) or segment not in current:
            context.add("view_binding_invalid", raw)
            return None
        current = current[segment]
    if current is None:
        return ""
    if isinstance(current, (str, int, bool)):
        return current
    context.add("view_binding_invalid", raw)
    return None


def _resolve_binding(binding: Mapping[str, Any], context: ViewRenderContext) -> Any:
    if set(binding) == {"$t"}:
        key = binding["$t"]
        return _resolve_i18n(str(key), context)
    if set(binding) == {"$ref"}:
        return _resolve_ref(str(binding["$ref"]), context)
    context.add("view_binding_invalid", "binding")
    return None


def _is_binding(value: Any) -> bool:
    return isinstance(value, Mapping) and set(value) in ({"$t"}, {"$ref"})


def _bound_text(text: str, context: ViewRenderContext) -> str:
    """Clamp rendered text to the per-value and per-surface text budgets.

    Template validation caps literals, but ``$ref`` values come from records
    (up to 256 KiB each) and can be repeated across table cells/list items; the
    renderer re-applies both caps so one surface cannot amplify into tens of MB.
    """

    remaining = MAX_VIEW_RENDER_TEXT_CHARS - context.rendered_text_chars
    limit = min(MAX_VIEW_TEXT_CHARS, max(0, remaining))
    if len(text) > limit:
        context.add("view_text_too_long", f"limit:{limit}")
        text = text[:limit]
    context.rendered_text_chars += len(text)
    return text


def _text_value(value: Any, context: ViewRenderContext) -> str:
    if isinstance(value, str):
        return _bound_text(value, context)
    if _is_binding(value):
        resolved = _resolve_binding(value, context)
        if resolved is None:
            return ""
        if isinstance(resolved, bool):
            return _bound_text("true" if resolved else "false", context)
        return _bound_text(str(resolved), context)
    return ""


def _int_value(value: Any, context: ViewRenderContext, *, default: int | None = 0) -> int | None:
    if _is_int(value):
        return int(value)
    if _is_binding(value):
        resolved = _resolve_binding(value, context)
        if _is_int(resolved):
            return int(resolved)
        if resolved is not None:
            context.add("view_binding_invalid", "expected integer")
        return default
    return default


def _action_value(
    action: Any, context: ViewRenderContext, label: str,
) -> dict[str, Any] | None:
    if not isinstance(action, Mapping):
        context.add("view_action_invalid", label)
        return None
    kind = action.get("type")
    if kind == "mechanics.action":
        raw = action.get("action")
        match = VIEW_ACTION_RE.fullmatch(raw) if isinstance(raw, str) else None
        if match is None or (context.plugin_id and match.group(1) != context.plugin_id):
            context.add("view_action_invalid", label)
            return None
    elif kind == "intent":
        name = action.get("name")
        if not isinstance(name, str) or not name:
            context.add("view_action_invalid", label)
            return None
        arguments = action.get("arguments")
        if isinstance(arguments, Mapping) and set(arguments) & INTENT_RESERVED_ARGUMENT_KEYS:
            context.add("view_action_invalid", label)
            return None
    else:
        context.add("view_action_invalid", label)
        return None
    authorizer = context.authorize_action
    if authorizer is None:
        if context.viewer_role == "owner":
            return dict(action)
        context.add(
            "view_action_unauthorized",
            str(action.get("action") or action.get("name") or kind),
        )
        return None
    try:
        allowed = bool(authorizer(action))
    except Exception:
        allowed = False
    if not allowed:
        context.add(
            "view_action_unauthorized",
            str(action.get("action") or action.get("name") or kind),
        )
        return None
    return dict(action)


def _render_node(
    node: Any, context: ViewRenderContext, depth: int,
) -> dict[str, Any] | None:
    if not isinstance(node, Mapping):
        context.add("view_node_invalid", "node")
        return None
    if depth > MAX_VIEW_DEPTH:
        context.add("view_depth_exceeded", "")
        return None
    if not _visible(node, context.viewer_role):
        return None
    component = node.get("component")
    if not isinstance(component, str) or component not in VIEW_COMPONENT_SET:
        context.add("view_component_unknown", str(component))
        return None
    out: dict[str, Any] = {"component": component}
    if isinstance(node.get("id"), str):
        out["id"] = node["id"]
    if isinstance(node.get("visibility"), str) and node["visibility"] in VIEW_VISIBILITIES:
        out["visibility"] = node["visibility"]

    if component in ("text", "rich_text"):
        out["text"] = _text_value(node.get("text"), context)
        if component == "rich_text" and RICH_TEXT_FORBIDDEN_PATTERN.search(out["text"]):
            # ``$ref`` values bypass template literal validation; re-check after
            # resolution so every API consumer gets the same safety guarantee.
            context.add("view_text_forbidden", "rich_text")
            out["text"] = ""
        variant = node.get("variant")
        if component == "text" and isinstance(variant, str) and variant in VIEW_TEXT_VARIANTS:
            out["variant"] = variant
        return out

    if component == "number":
        out["value"] = _int_value(node.get("value"), context)
        if "label" in node:
            out["label"] = _text_value(node["label"], context)
        if isinstance(node.get("signed"), bool):
            out["signed"] = node["signed"]
        return out

    if component == "meter":
        out["value"] = _int_value(node.get("value"), context)
        if "min" in node:
            out["min"] = _int_value(node["min"], context, default=0)
        if "max" in node:
            out["max"] = _int_value(node["max"], context, default=100)
        if "label" in node:
            out["label"] = _text_value(node["label"], context)
        return out

    if component == "list":
        items: list[Any] = []
        raw_items = node.get("items")
        if isinstance(raw_items, list):
            for item in raw_items:
                if isinstance(item, Mapping) and "component" in item:
                    rendered = _render_node(item, context, depth + 1)
                    if rendered is not None:
                        items.append(rendered)
                else:
                    items.append(_text_value(item, context))
        out["items"] = items
        if isinstance(node.get("ordered"), bool):
            out["ordered"] = node["ordered"]
        if "label" in node:
            out["label"] = _text_value(node["label"], context)
        return out

    if component == "table":
        columns = node.get("columns")
        out["columns"] = [str(column) for column in columns] if isinstance(columns, list) else []
        rows: list[list[Any]] = []
        raw_rows = node.get("rows")
        if isinstance(raw_rows, list):
            for row in raw_rows:
                if not isinstance(row, list):
                    continue
                rendered_row: list[Any] = []
                for cell in row:
                    if isinstance(cell, str):
                        rendered_row.append(_bound_text(cell, context))
                    elif _is_int(cell):
                        rendered_row.append(cell)
                    elif _is_binding(cell):
                        resolved = _resolve_binding(cell, context)
                        if isinstance(resolved, str):
                            rendered_row.append(_bound_text(resolved, context))
                        elif isinstance(resolved, bool):
                            rendered_row.append("true" if resolved else "false")
                        elif _is_int(resolved):
                            rendered_row.append(resolved)
                        else:
                            rendered_row.append("")
                    else:
                        rendered_row.append("")
                rows.append(rendered_row)
        out["rows"] = rows
        if "label" in node:
            out["label"] = _text_value(node["label"], context)
        return out

    if component == "card":
        children: list[dict[str, Any]] = []
        raw_children = node.get("children")
        if isinstance(raw_children, list):
            for child in raw_children:
                rendered = _render_node(child, context, depth + 1)
                if rendered is not None:
                    children.append(rendered)
        out["children"] = children
        for field_name in ("title", "badge", "footer"):
            if field_name in node:
                out[field_name] = _text_value(node[field_name], context)
        return out

    if component == "badge":
        out["label"] = _text_value(node.get("label"), context)
        tone = node.get("tone")
        if isinstance(tone, str) and tone in VIEW_BADGE_TONES:
            out["tone"] = tone
        return out

    if component == "button":
        action = _action_value(node.get("action"), context, "button.action")
        if action is None:
            return None
        out["label"] = _text_value(node.get("label"), context)
        out["action"] = action
        if isinstance(node.get("disabled"), bool):
            out["disabled"] = node["disabled"]
        return out

    if component == "select":
        action = _action_value(node.get("action"), context, "select.action")
        if action is None:
            return None
        options: list[dict[str, Any]] = []
        raw_options = node.get("options")
        if isinstance(raw_options, list):
            for option in raw_options:
                if not isinstance(option, Mapping):
                    continue
                options.append({
                    "value": str(option.get("value") or ""),
                    "label": _text_value(option.get("label"), context),
                })
        if not options:
            return None
        out["options"] = options
        out["action"] = action
        if "label" in node:
            out["label"] = _text_value(node["label"], context)
        return out

    if component == "dice_roll":
        if "label" in node:
            out["label"] = _text_value(node["label"], context)
        if "value" in node:
            out["value"] = _int_value(node["value"], context)
        notation = node.get("notation")
        if isinstance(notation, str) and notation:
            out["notation"] = notation
        return out

    context.add("view_component_unknown", component)
    return None


def render_view_root(
    root: Any, context: ViewRenderContext,
) -> dict[str, Any] | None:
    """Render one template root; ``None`` when the root itself is hidden/invalid."""

    return _render_node(root, context, 1)


__all__ = ["ActionAuthorizer", "ViewRenderContext", "render_view_root"]
