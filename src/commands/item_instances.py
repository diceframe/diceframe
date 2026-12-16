"""Generic per-instance identity for character inventory/equipment rows.

Item definitions are addressed by ``item:<id>``; rows are addressed by the
instance id minted here.  This module owns the identity vocabulary only and
never imports a ruleset: it knows nothing about charges, attunement or any
other ruleset semantics.

Ids are material facts of a character record, not cache entries: they are
minted deterministically from a persisted per-sheet counter, travel with the
object across containers, and retire when the row is deleted.  A retired id is
never reused.
"""

from __future__ import annotations

import logging
import re
from copy import deepcopy
from typing import Any

logger = logging.getLogger("trpg")

ITEM_INSTANCE_PREFIX = "inst-"
ITEM_INSTANCE_SEQUENCE = "item_instance_sequence"

_INSTANCE_ID_RE = re.compile(r"^inst-([1-9][0-9]*)$")
_TARGET_SEGMENT_ERROR = "invalid item target"


class ItemIdentityError(ValueError):
    """Corrupt or illegal item identity data: fail closed."""


def _validate_sequence(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ItemIdentityError(
            f"{ITEM_INSTANCE_SEQUENCE} must be a non-negative integer"
        )
    return value


def is_item_instance_id(value: Any) -> bool:
    """Whether ``value`` is a canonical ``inst-<positive int>`` id."""

    return isinstance(value, str) and _INSTANCE_ID_RE.fullmatch(value) is not None


def mint_item_instance_id(container: dict[str, Any]) -> str:
    """Mint the next deterministic instance id on ``container``.

    ``container`` is the live sheet (or, for canonical-only records, the
    canonical root) carrying ``item_instance_sequence``.  No randomness,
    clock, process counter or content hash is involved: the same sequence
    always produces the same ids.
    """

    if not isinstance(container, dict):
        raise ItemIdentityError("item instance counter container must be an object")
    current = _validate_sequence(container.get(ITEM_INSTANCE_SEQUENCE, 0))
    following = current + 1
    container[ITEM_INSTANCE_SEQUENCE] = following
    return f"{ITEM_INSTANCE_PREFIX}{following}"


def instance_rows(sheet: Any) -> list[dict[str, Any]]:
    """Every inventory/equipment row (in fixed migration order), as dicts."""

    rows: list[dict[str, Any]] = []
    if not isinstance(sheet, dict):
        return rows
    for field in ("inventory", "equipment"):
        bucket = sheet.get(field)
        if not isinstance(bucket, list):
            continue
        rows.extend(row for row in bucket if isinstance(row, dict))
    return rows


def ensure_item_instance_ids(sheet: dict[str, Any]) -> bool:
    """Give every inventory/equipment row a stable ``instance_id``.

    Existing ids are never rewritten; rows missing one are numbered in
    ``inventory`` order followed by ``equipment`` order.  Duplicate or
    malformed ids raise :class:`ItemIdentityError` instead of being repaired:
    silently renumbering would detach ruleset state from its row.  Idempotent:
    returns whether anything changed.
    """

    if not isinstance(sheet, dict):
        raise ItemIdentityError("character sheet must be an object")
    sequence = _validate_sequence(sheet.get(ITEM_INSTANCE_SEQUENCE, 0))
    rows = instance_rows(sheet)
    seen: set[str] = set()
    max_suffix = 0
    for row in rows:
        raw = row.get("instance_id")
        if raw is None or raw == "":
            continue
        if not is_item_instance_id(raw):
            raise ItemIdentityError(f"invalid item instance id: {raw!r}")
        if raw in seen:
            raise ItemIdentityError(f"duplicate item instance id: {raw!r}")
        seen.add(raw)
        max_suffix = max(max_suffix, int(str(raw)[len(ITEM_INSTANCE_PREFIX):]))
    changed = False
    if sequence < max_suffix:
        # A save whose rows were written past the counter must not be allowed
        # to mint a colliding id on the next grant.
        logger.warning(
            "item_instance_sequence %d is behind existing ids (max %d); repairing",
            sequence, max_suffix,
        )
        sheet[ITEM_INSTANCE_SEQUENCE] = max_suffix + 1
        changed = True
    for row in rows:
        if row.get("instance_id"):
            continue
        row["instance_id"] = mint_item_instance_id(sheet)
        changed = True
    return changed


def parse_item_target(text: Any) -> tuple[str, str | None]:
    """Split ``item:<id>`` or ``item:<id>@inst-<n>`` into its two parts."""

    if not isinstance(text, str):
        raise ItemIdentityError(f"{_TARGET_SEGMENT_ERROR}: expected a string")
    raw = text.strip()
    if not raw:
        raise ItemIdentityError("item target must not be empty")
    if raw.count("@") > 1:
        raise ItemIdentityError(f"{_TARGET_SEGMENT_ERROR}: {raw!r}")
    if "@" in raw:
        base, instance_id = raw.split("@", 1)
        if not is_item_instance_id(instance_id):
            raise ItemIdentityError(f"invalid item instance id: {instance_id!r}")
    else:
        base, instance_id = raw, None
    if not base.startswith("item:"):
        raise ItemIdentityError(f"item target must start with 'item:': {raw!r}")
    item_id = base[len("item:"):]
    if not item_id or item_id.strip() != item_id or any(ch.isspace() for ch in item_id):
        raise ItemIdentityError(f"{_TARGET_SEGMENT_ERROR}: {raw!r}")
    return f"item:{item_id}", instance_id


def format_item_target(item_ref: str, instance_id: str | None) -> str:
    """Canonical target string: base ref alone or ``ref@instance``."""

    base, embedded = parse_item_target(item_ref)
    if embedded is not None:
        raise ItemIdentityError(
            f"item reference must not already carry an instance: {item_ref!r}"
        )
    if instance_id is None:
        return base
    if not is_item_instance_id(instance_id):
        raise ItemIdentityError(f"invalid item instance id: {instance_id!r}")
    return f"{base}@{instance_id}"


def find_instance_row(rows: Any, instance_id: str) -> tuple[int, dict[str, Any]] | None:
    """Locate one row by instance id, or ``None``."""

    if not isinstance(rows, list) or not is_item_instance_id(instance_id):
        return None
    for index, row in enumerate(rows):
        if isinstance(row, dict) and row.get("instance_id") == instance_id:
            return index, row
    return None


def split_instance_stack(
    rows: list[dict[str, Any]],
    instance_id: str,
    *,
    container: dict[str, Any],
    copies: int = 1,
) -> list[dict[str, Any]]:
    """Split ``copies`` single-item instances off a stack row.

    The original row keeps its id and remaining quantity; each split row gets
    a freshly minted id and ``qty: 1``.  A stack without enough spare copies
    is an identity error rather than a silent negative quantity.
    """

    if not isinstance(rows, list):
        raise ItemIdentityError("instance rows must be a list")
    if isinstance(copies, bool) or not isinstance(copies, int) or copies < 1:
        raise ItemIdentityError("copies must be a positive integer")
    found = find_instance_row(rows, instance_id)
    if found is None:
        raise ItemIdentityError(f"unknown item instance: {instance_id!r}")
    _, row = found
    raw_qty = row.get("qty", 1)
    if isinstance(raw_qty, bool) or not isinstance(raw_qty, int):
        raise ItemIdentityError(f"invalid item quantity for {instance_id!r}")
    if raw_qty <= copies:
        raise ItemIdentityError(
            f"stack {instance_id!r} has no spare copies to split"
        )
    created: list[dict[str, Any]] = []
    for _ in range(copies):
        piece = deepcopy(row)
        piece["qty"] = 1
        piece["instance_id"] = mint_item_instance_id(container)
        rows.append(piece)
        created.append(piece)
    row["qty"] = raw_qty - copies
    return created
