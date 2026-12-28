"""Node-tree validation for declarative view templates (L4).

Validates one template against the closed component vocabulary: field
closure per component, value types, binding shapes, action bindings, node
budget, depth, text/table/list limits and serialized byte budget.  Every
failure is a stable ``view_*`` diagnostic token (see ``diagnostics.py``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from .diagnostics import view_code
from .limits import (
    MAX_SAFE_INTEGER,
    MAX_VIEW_ACTION_PARAM_DEPTH,
    MAX_VIEW_BYTES,
    MAX_VIEW_DEPTH,
    MAX_VIEW_LIST_ITEMS,
    MAX_VIEW_NODES,
    MAX_VIEW_SELECT_OPTIONS,
    MAX_VIEW_TABLE_COLS,
    MAX_VIEW_TABLE_ROWS,
    MAX_VIEW_TEXT_CHARS,
)
from .vocabulary import (
    DICE_NOTATION_RE,
    INTENT_RESERVED_ARGUMENT_KEYS,
    RICH_TEXT_FORBIDDEN_PATTERN,
    I18N_KEY_RE,
    INTENT_NAME_RE,
    NODE_ID_RE,
    OPTION_VALUE_RE,
    REF_PATH_RE,
    VIEW_ACTION_RE,
    VIEW_ACTION_TYPES,
    VIEW_BADGE_TONES,
    VIEW_COMPONENT_FIELDS,
    VIEW_COMPONENT_SET,
    VIEW_NODE_COMMON_FIELDS,
    VIEW_REF_SOURCES,
    VIEW_TEXT_VARIANTS,
    VIEW_VISIBILITIES,
)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass
class _State:
    plugin_id: str = ""
    mechanics_contribution_ids: Collection[str] | None = None
    blockers: list[str] = field(default_factory=list)
    nodes: int = 0

    def add(self, code: str, detail: str = "") -> None:
        self.blockers.append(view_code(code, detail))


def _json_safe(value: Any, depth: int = 0) -> bool:
    if depth > MAX_VIEW_ACTION_PARAM_DEPTH:
        return False
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, int):
        return -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER
    if isinstance(value, float):
        return False
    if isinstance(value, str):
        return len(value) <= MAX_VIEW_TEXT_CHARS
    if isinstance(value, (list, tuple)):
        return len(value) <= MAX_VIEW_LIST_ITEMS and all(
            _json_safe(item, depth + 1) for item in value
        )
    if isinstance(value, Mapping):
        return len(value) <= 64 and all(
            isinstance(key, str) and _json_safe(item, depth + 1)
            for key, item in value.items()
        )
    return False


def _validate_binding(state: _State, value: Mapping[str, Any], label: str) -> None:
    keys = set(value)
    if keys == {"$t"}:
        key = value["$t"]
        if not isinstance(key, str) or I18N_KEY_RE.fullmatch(key) is None:
            state.add("view_i18n_invalid", label)
        return
    if keys == {"$ref"}:
        raw = value["$ref"]
        if not isinstance(raw, str) or "." not in raw:
            state.add("view_binding_invalid", label)
            return
        source, _, rest = raw.partition(".")
        if source not in VIEW_REF_SOURCES or not rest:
            state.add("view_binding_invalid", label)
            return
        if source == "i18n":
            if I18N_KEY_RE.fullmatch(rest) is None:
                state.add("view_i18n_invalid", label)
            return
        if REF_PATH_RE.fullmatch(rest) is None:
            state.add("view_binding_invalid", label)
        return
    state.add("view_binding_invalid", label)


def _validate_text(state: _State, value: Any, label: str) -> None:
    if isinstance(value, str):
        if len(value) > MAX_VIEW_TEXT_CHARS:
            state.add("view_text_too_long", label)
        return
    if isinstance(value, Mapping):
        _validate_binding(state, value, label)
        return
    state.add("view_node_invalid", label)


_RICH_TEXT_FORBIDDEN = RICH_TEXT_FORBIDDEN_PATTERN


def _validate_rich_text(state: _State, value: Any, label: str) -> None:
    if isinstance(value, str):
        if len(value) > MAX_VIEW_TEXT_CHARS:
            state.add("view_text_too_long", label)
        if _RICH_TEXT_FORBIDDEN.search(value) or any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
            state.add("view_text_forbidden", label)
        return
    if isinstance(value, Mapping):
        _validate_binding(state, value, label)
        return
    state.add("view_node_invalid", label)


def _validate_int_value(state: _State, value: Any, label: str) -> bool:
    """Validate an int literal or a binding; return whether it is an int literal."""

    if _is_int(value):
        if value > MAX_SAFE_INTEGER or value < -MAX_SAFE_INTEGER:
            state.add("view_node_invalid", label)
        return True
    if isinstance(value, Mapping):
        _validate_binding(state, value, label)
        return False
    state.add("view_node_invalid", label)
    return False


def _validate_action(
    state: _State, action: Any, label: str,
) -> None:
    if not isinstance(action, Mapping):
        state.add("view_action_invalid", label)
        return
    kind = action.get("type")
    if not isinstance(kind, str) or kind not in VIEW_ACTION_TYPES:
        state.add("view_action_invalid", label)
        return
    if kind == "mechanics.action":
        if set(action) - {"type", "action", "params"}:
            state.add("view_action_invalid", label)
            return
        raw = action.get("action")
        match = VIEW_ACTION_RE.fullmatch(raw) if isinstance(raw, str) else None
        if match is None:
            state.add("view_action_invalid", label)
            return
        package_id, contribution_id = match.group(1), match.group(2)
        if state.plugin_id and package_id != state.plugin_id:
            state.add("view_action_invalid", label)
            return
        if state.mechanics_contribution_ids is not None and state.plugin_id:
            if contribution_id not in state.mechanics_contribution_ids:
                state.add("view_action_invalid", label)
                return
        params = action.get("params")
        if params is not None and (not isinstance(params, Mapping) or not _json_safe(params)):
            state.add("view_action_invalid", label)
        return
    # Ordinary intent binding: shape only; the owning runtime decides legality.
    if set(action) - {"type", "name", "arguments"}:
        state.add("view_action_invalid", label)
        return
    name = action.get("name")
    if not isinstance(name, str) or INTENT_NAME_RE.fullmatch(name) is None:
        state.add("view_action_invalid", label)
        return
    arguments = action.get("arguments")
    if arguments is not None:
        if not isinstance(arguments, Mapping) or not _json_safe(arguments):
            state.add("view_action_invalid", label)
        elif set(arguments) & INTENT_RESERVED_ARGUMENT_KEYS:
            state.add("view_action_invalid", label)


def _looks_like_binding(value: Any) -> bool:
    return isinstance(value, Mapping) and set(value) in ({"$t"}, {"$ref"})


def _validate_node(state: _State, node: Any, depth: int, path: str) -> None:
    if not isinstance(node, Mapping):
        state.add("view_node_invalid", path)
        return
    state.nodes += 1
    if state.nodes > MAX_VIEW_NODES:
        state.add("view_nodes_exceeded", "")
        return
    if depth > MAX_VIEW_DEPTH:
        state.add("view_depth_exceeded", path)
        return
    component = node.get("component")
    if not isinstance(component, str) or component not in VIEW_COMPONENT_SET:
        state.add("view_component_unknown", str(component if component is not None else "missing"))
        return
    allowed = VIEW_NODE_COMMON_FIELDS | VIEW_COMPONENT_FIELDS[component]
    for field_name in sorted(set(node) - allowed, key=str):
        state.add("view_field_unknown", str(field_name))
    if "visibility" in node:
        visibility = node["visibility"]
        if not isinstance(visibility, str) or visibility not in VIEW_VISIBILITIES:
            state.add("view_visibility_invalid", str(visibility))
    if "id" in node:
        node_id = node["id"]
        if not isinstance(node_id, str) or NODE_ID_RE.fullmatch(node_id) is None:
            state.add("view_node_invalid", f"{component}.id")
    _validate_component(state, component, node, depth, path)


def _validate_component(
    state: _State, component: str, node: Mapping[str, Any], depth: int, path: str,
) -> None:
    if component == "text":
        if "text" not in node:
            state.add("view_node_invalid", f"{component}.text")
        else:
            _validate_text(state, node["text"], f"{component}.text")
        variant = node.get("variant")
        if variant is not None and (
            not isinstance(variant, str) or variant not in VIEW_TEXT_VARIANTS
        ):
            state.add("view_node_invalid", f"{component}.variant")
        return

    if component == "rich_text":
        if "text" not in node:
            state.add("view_node_invalid", f"{component}.text")
        else:
            _validate_rich_text(state, node["text"], f"{component}.text")
        return

    if component == "number":
        if "value" not in node:
            state.add("view_node_invalid", f"{component}.value")
        else:
            _validate_int_value(state, node["value"], f"{component}.value")
        if "label" in node:
            _validate_text(state, node["label"], f"{component}.label")
        if "signed" in node and not isinstance(node["signed"], bool):
            state.add("view_node_invalid", f"{component}.signed")
        return

    if component == "meter":
        if "value" not in node:
            state.add("view_node_invalid", f"{component}.value")
        else:
            _validate_int_value(state, node["value"], f"{component}.value")
        bounds: dict[str, Any] = {}
        for bound in ("min", "max"):
            if bound in node:
                is_literal = _validate_int_value(state, node[bound], f"{component}.{bound}")
                if is_literal:
                    bounds[bound] = node[bound]
        min_effective = bounds.get("min") if "min" in bounds else (
            None if isinstance(node.get("min"), Mapping) else 0
        )
        max_effective = bounds.get("max") if "max" in bounds else (
            None if isinstance(node.get("max"), Mapping) else 100
        )
        if min_effective is not None and max_effective is not None and min_effective >= max_effective:
            state.add("view_node_invalid", f"{component}.range")
        if "label" in node:
            _validate_text(state, node["label"], f"{component}.label")
        return

    if component == "list":
        items = node.get("items")
        if not isinstance(items, list):
            state.add("view_node_invalid", f"{component}.items")
        elif len(items) > MAX_VIEW_LIST_ITEMS:
            state.add("view_list_too_large", component)
        else:
            for index, item in enumerate(items):
                label = f"{component}.items[{index}]"
                if isinstance(item, str) or _looks_like_binding(item):
                    _validate_text(state, item, label)
                else:
                    _validate_node(state, item, depth + 1, label)
        if "ordered" in node and not isinstance(node["ordered"], bool):
            state.add("view_node_invalid", f"{component}.ordered")
        if "label" in node:
            _validate_text(state, node["label"], f"{component}.label")
        return

    if component == "table":
        columns = node.get("columns")
        column_count = 0
        if not isinstance(columns, list) or not columns:
            state.add("view_node_invalid", f"{component}.columns")
        elif len(columns) > MAX_VIEW_TABLE_COLS:
            state.add("view_table_too_large", f"{component}.columns")
        else:
            column_count = len(columns)
            for index, column in enumerate(columns):
                if not isinstance(column, str) or not column:
                    state.add("view_node_invalid", f"{component}.columns[{index}]")
                elif len(column) > MAX_VIEW_TEXT_CHARS:
                    state.add("view_text_too_long", f"{component}.columns[{index}]")
        rows = node.get("rows")
        if not isinstance(rows, list):
            state.add("view_node_invalid", f"{component}.rows")
        elif len(rows) > MAX_VIEW_TABLE_ROWS:
            state.add("view_table_too_large", f"{component}.rows")
        else:
            for row_index, row in enumerate(rows):
                if not isinstance(row, list):
                    state.add("view_node_invalid", f"{component}.rows[{row_index}]")
                    continue
                if column_count and len(row) != column_count:
                    state.add("view_node_invalid", f"{component}.rows[{row_index}]")
                for cell_index, cell in enumerate(row):
                    label = f"{component}.rows[{row_index}][{cell_index}]"
                    if isinstance(cell, str):
                        if len(cell) > MAX_VIEW_TEXT_CHARS:
                            state.add("view_text_too_long", label)
                    elif _is_int(cell):
                        if abs(cell) > MAX_SAFE_INTEGER:
                            state.add("view_node_invalid", label)
                    elif isinstance(cell, Mapping):
                        _validate_binding(state, cell, label)
                    else:
                        state.add("view_node_invalid", label)
        if "label" in node:
            _validate_text(state, node["label"], f"{component}.label")
        return

    if component == "card":
        children = node.get("children")
        if not isinstance(children, list) or not children:
            state.add("view_node_invalid", f"{component}.children")
        else:
            for index, child in enumerate(children):
                _validate_node(state, child, depth + 1, f"{component}.children[{index}]")
        for field_name in ("title", "badge", "footer"):
            if field_name in node:
                _validate_text(state, node[field_name], f"{component}.{field_name}")
        return

    if component == "badge":
        if "label" not in node:
            state.add("view_node_invalid", f"{component}.label")
        else:
            _validate_text(state, node["label"], f"{component}.label")
        tone = node.get("tone")
        if tone is not None and (not isinstance(tone, str) or tone not in VIEW_BADGE_TONES):
            state.add("view_node_invalid", f"{component}.tone")
        return

    if component == "button":
        if "label" not in node:
            state.add("view_node_invalid", f"{component}.label")
        else:
            _validate_text(state, node["label"], f"{component}.label")
        if "action" not in node:
            state.add("view_node_invalid", f"{component}.action")
        else:
            _validate_action(state, node["action"], f"{component}.action")
        if "disabled" in node and not isinstance(node["disabled"], bool):
            state.add("view_node_invalid", f"{component}.disabled")
        return

    if component == "select":
        if "label" in node:
            _validate_text(state, node["label"], f"{component}.label")
        options = node.get("options")
        if not isinstance(options, list) or not options:
            state.add("view_node_invalid", f"{component}.options")
        elif len(options) > MAX_VIEW_SELECT_OPTIONS:
            state.add("view_list_too_large", f"{component}.options")
        else:
            for index, option in enumerate(options):
                label = f"{component}.options[{index}]"
                if not isinstance(option, Mapping) or set(option) != {"value", "label"}:
                    state.add("view_node_invalid", label)
                    continue
                value = option.get("value")
                if not isinstance(value, str) or OPTION_VALUE_RE.fullmatch(value) is None:
                    state.add("view_node_invalid", label)
                _validate_text(state, option.get("label"), f"{label}.label")
        if "action" not in node:
            state.add("view_node_invalid", f"{component}.action")
        else:
            _validate_action(state, node["action"], f"{component}.action")
        return

    if component == "dice_roll":
        if "label" in node:
            _validate_text(state, node["label"], f"{component}.label")
        if "value" in node:
            _validate_int_value(state, node["value"], f"{component}.value")
        notation = node.get("notation")
        if notation is not None and (
            not isinstance(notation, str) or DICE_NOTATION_RE.fullmatch(notation) is None
        ):
            state.add("view_node_invalid", f"{component}.notation")


def validate_view_template(
    root: Any,
    *,
    plugin_id: str = "",
    mechanics_contribution_ids: Collection[str] | None = None,
) -> tuple[str, ...]:
    """Return stable ``view_*`` blockers for one template root (deduped, ordered)."""

    state = _State(
        plugin_id=str(plugin_id or ""),
        mechanics_contribution_ids=mechanics_contribution_ids,
    )
    _validate_node(state, root, 1, "root")
    if not state.blockers:
        try:
            payload = json.dumps(
                root, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError):
            state.add("view_node_invalid", "root")
        else:
            if len(payload) > MAX_VIEW_BYTES:
                state.add("view_bytes_exceeded", str(len(payload)))
    return tuple(dict.fromkeys(state.blockers))


__all__ = ["validate_view_template"]
