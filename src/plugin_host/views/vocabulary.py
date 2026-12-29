"""Declarative view vocabulary (L4, ADR-0019 §3.9).

Single source of truth for the eleven v1 components, the eight standard
surfaces, the closed binding/action shapes and the per-component field sets.
Generic layer only: no ruleset or webui imports.
"""

from __future__ import annotations

import re

from src.content_modules.refs import CONTENT_KINDS

VIEW_COMPONENTS = (
    "text",
    "rich_text",
    "number",
    "meter",
    "list",
    "table",
    "card",
    "badge",
    "button",
    "select",
    "dice_roll",
)
VIEW_COMPONENT_SET = frozenset(VIEW_COMPONENTS)

VIEW_NODE_COMMON_FIELDS = frozenset({"component", "id", "visibility"})

#: Per-component closed fields, excluding the common node fields above.
VIEW_COMPONENT_FIELDS: dict[str, frozenset[str]] = {
    "text": frozenset({"text", "variant"}),
    "rich_text": frozenset({"text"}),
    "number": frozenset({"value", "label", "signed"}),
    "meter": frozenset({"value", "min", "max", "label"}),
    "list": frozenset({"items", "ordered", "label"}),
    "table": frozenset({"columns", "rows", "label"}),
    "card": frozenset({"title", "badge", "children", "footer"}),
    "badge": frozenset({"label", "tone"}),
    "button": frozenset({"label", "action", "disabled"}),
    "select": frozenset({"label", "options", "action"}),
    "dice_roll": frozenset({"label", "value", "notation"}),
}

VIEW_SURFACES = (
    "character_sheet_block",
    "item_card",
    "spell_card",
    "monster_card",
    "action_bar",
    "ledger_card",
    "choice_dialog",
    "compendium_entry",
)
VIEW_SURFACE_SET = frozenset(VIEW_SURFACES)

#: Visibility ranks: a viewer sees nodes at or below its own rank.
VIEW_VISIBILITIES = ("player", "gm", "owner")
VIEW_VISIBILITY_RANK: dict[str, int] = {
    "player": 0,
    "gm": 1,
    "owner": 2,
}

VIEW_TEXT_VARIANTS = frozenset({"body", "caption", "label"})
VIEW_BADGE_TONES = frozenset({"neutral", "info", "success", "warning", "danger"})
VIEW_REF_SOURCES = frozenset({"record", "derived", "state", "actor", "i18n"})
VIEW_ACTION_TYPES = frozenset({"mechanics.action", "intent"})
VIEW_TARGET_BUILTIN_KINDS = frozenset(CONTENT_KINDS)
PACK_TARGET_KIND_PREFIX = "pack:"

VIEW_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
TEMPLATE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
NODE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
I18N_KEY_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
#: Path segments must start with an alphanumeric so private ``_`` keys are unreachable.
REF_PATH_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9][a-zA-Z0-9_]*){0,3}$")
#: Reserved envelope keys an ordinary intent binding may never smuggle via ``arguments``.
INTENT_RESERVED_ARGUMENT_KEYS = frozenset({
    "type", "intent_id", "action_id", "expected_version", "submitted_by",
    "preview", "entropy", "entropy_source",
})
#: rich_text may not carry markup/template/script punctuation (literal or via $ref).
RICH_TEXT_FORBIDDEN_PATTERN = re.compile(r"[<>]|\{\{|\}\}|javascript:", re.IGNORECASE)


def has_forbidden_rich_text(value: str) -> bool:
    """Whether ``value`` violates rich_text punctuation or control-char rules."""

    return bool(
        RICH_TEXT_FORBIDDEN_PATTERN.search(value)
        or any(ord(ch) < 32 and ch not in "\n\t" for ch in value)
    )
DICE_NOTATION_RE = re.compile(r"^\d{1,2}d\d{1,3}$")
OPTION_VALUE_RE = re.compile(r"^[a-zA-Z0-9_.:-]{1,64}$")
INTENT_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
#: Same shape as ``plugin_host.mechanics.hooks.PACK_ACTION_RE``; a guard test
#: pins the two patterns together so the views vocabulary cannot drift.
VIEW_ACTION_RE = re.compile(
    r"module:([a-z0-9]+(?:-[a-z0-9]+)*):([a-z][a-z0-9_-]{1,63})\.([a-z][a-z0-9_]{1,63})"
)
LOCALE_TAG_RE = re.compile(r"^[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*$")


def surface_rank(visibility: str) -> int:
    """Rank for one declared visibility value (unknown values fail closed)."""

    return VIEW_VISIBILITY_RANK.get(str(visibility or ""), -1)


__all__ = [
    "DICE_NOTATION_RE",
    "I18N_KEY_RE",
    "INTENT_NAME_RE",
    "LOCALE_TAG_RE",
    "NODE_ID_RE",
    "OPTION_VALUE_RE",
    "PACK_TARGET_KIND_PREFIX",
    "INTENT_RESERVED_ARGUMENT_KEYS",
    "REF_PATH_RE",
    "RICH_TEXT_FORBIDDEN_PATTERN",
    "has_forbidden_rich_text",
    "TEMPLATE_ID_RE",
    "VIEW_ACTION_RE",
    "VIEW_ACTION_TYPES",
    "VIEW_BADGE_TONES",
    "VIEW_COMPONENTS",
    "VIEW_COMPONENT_FIELDS",
    "VIEW_COMPONENT_SET",
    "VIEW_ID_RE",
    "VIEW_NODE_COMMON_FIELDS",
    "VIEW_REF_SOURCES",
    "VIEW_SURFACES",
    "VIEW_SURFACE_SET",
    "VIEW_TARGET_BUILTIN_KINDS",
    "VIEW_TEXT_VARIANTS",
    "VIEW_VISIBILITIES",
    "VIEW_VISIBILITY_RANK",
    "surface_rank",
]
