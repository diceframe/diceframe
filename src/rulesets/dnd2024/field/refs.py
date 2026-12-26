"""Declaration references: the value shape for GM-confirmed scene references.

A declaration reference names something in a scene without creating a world
object registry: it is a plain value that intents, reservations and GM
confirmations carry.  Normalization and validation live only here so every
caller agrees on the shape and on what is refused.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

DECLARATION_KINDS = frozenset({"creature", "object", "place", "other"})
DEFAULT_SCENE_ID = "current"
MAX_LABEL = 80
MAX_ANCHOR = 80
MAX_REFS = 8
_SCENE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
_FIELDS = frozenset({"kind", "label", "scene", "anchor", "gm_confirmed", "item_instance_id"})


class DeclarationRefError(ValueError):
    """Refused declaration reference; ``code`` is the stable refusal code."""

    code = "declaration_ref_invalid"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = type(self).code


def _text(raw: Any, name: str, max_len: int) -> str:
    if not isinstance(raw, str):
        raise DeclarationRefError(f"{name} must be a string")
    value = raw.strip()
    if not value or len(value) > max_len:
        raise DeclarationRefError(f"{name} must be 1 to {max_len} characters")
    return value


def normalize_declaration_ref(raw: Any) -> dict[str, Any]:
    """Validate one reference and return its normalized value."""

    if not isinstance(raw, Mapping):
        raise DeclarationRefError("declaration reference must be an object")
    extra = sorted(str(key) for key in raw if key not in _FIELDS)
    if extra:
        raise DeclarationRefError(f"unknown fields: {', '.join(extra)}")
    kind = raw.get("kind")
    if kind not in DECLARATION_KINDS:
        raise DeclarationRefError(
            "kind must be one of creature, object, place, other"
        )
    label = _text(raw.get("label"), "label", MAX_LABEL)
    scene_raw = raw.get("scene")
    if scene_raw is None:
        scene = DEFAULT_SCENE_ID
    elif isinstance(scene_raw, str) and _SCENE_RE.fullmatch(scene_raw):
        scene = scene_raw
    else:
        raise DeclarationRefError("scene must match [a-z0-9][a-z0-9_.-]*")
    normalized: dict[str, Any] = {"kind": str(kind), "label": label, "scene": scene}
    if raw.get("anchor") is not None:
        normalized["anchor"] = _text(raw.get("anchor"), "anchor", MAX_ANCHOR)
    gm_confirmed = raw.get("gm_confirmed", False)
    if not isinstance(gm_confirmed, bool):
        raise DeclarationRefError("gm_confirmed must be a boolean")
    normalized["gm_confirmed"] = gm_confirmed
    item_instance_id = raw.get("item_instance_id")
    if item_instance_id is not None:
        if kind != "object":
            raise DeclarationRefError(
                "item_instance_id is only allowed for object references"
            )
        from src.commands.item_instances import is_item_instance_id

        if not isinstance(item_instance_id, str) or not is_item_instance_id(item_instance_id.strip()):
            raise DeclarationRefError("item_instance_id must be an instance id like inst-1")
        normalized["item_instance_id"] = item_instance_id.strip()
    return normalized


def validate_declaration_refs(raw_list: Any, *, limit: int = MAX_REFS) -> list[dict[str, Any]]:
    """Validate a list of references, deduplicating equal normalized entries."""

    if isinstance(raw_list, (str, bytes)) or not isinstance(raw_list, (list, tuple)):
        raise DeclarationRefError("declaration references must be a list")
    if len(raw_list) > limit:
        raise DeclarationRefError(f"at most {limit} declaration references are allowed")
    seen: set[tuple[Any, ...]] = set()
    normalized: list[dict[str, Any]] = []
    for item in raw_list:
        row = normalize_declaration_ref(item)
        key = (
            row["kind"], row["label"], row["scene"],
            row.get("anchor", ""), row["gm_confirmed"],
            row.get("item_instance_id", ""),
        )
        if key in seen:
            continue
        seen.add(key)
        normalized.append(row)
    return normalized


__all__ = [
    "DECLARATION_KINDS",
    "DEFAULT_SCENE_ID",
    "MAX_REFS",
    "DeclarationRefError",
    "normalize_declaration_ref",
    "validate_declaration_refs",
]
