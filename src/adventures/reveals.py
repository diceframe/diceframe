"""Per-run reveal bookkeeping and viewer-safe handout projection (pure layer).

This module is deliberately rule-neutral and IO-free: it never touches
``GameInstance`` writes, world authority or web services.  It only computes
pure data transforms over the ``progress["reveals"]`` mapping stored inside the
owning ``adventure_runtime`` progress snapshot.

Why ``progress["reveals"]``: progress already rides the round-entry snapshot,
round abort/rollback recovery, swipe rewind restore, node-completion
before-image and GM-command save-failure rollback.  Storing reveals inside it
keeps every replay path consistent without a second snapshot format, and the
key is created lazily only when a reveal actually happens.

Visibility contract:
- a handout entity in the bundle is GM-only until a reveal record exists;
- GM sees every reveal record; a seat/viewer sees only ``party=True`` records or
  records whose ``uids`` contain their non-empty canonical ``uid``;
- viewer-facing cards never expose other seats' ``uids``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
_MAX_IMAGE_PATH_CHARS = 240


def reveal_record_key(kind: str, ref: str) -> str:
    """Collision-free key for one reveal target inside ``progress["reveals"]``."""

    return ref if kind == "handout" else f"{kind}:{ref}"


def stored_reveals(instance: Any) -> dict[str, Any]:
    """Read the stored reveal map without repairing or materializing state."""

    modules = getattr(instance, "modules", None)
    slot = modules.get("adventure_runtime") if isinstance(modules, Mapping) else None
    progress = slot.get("progress") if isinstance(slot, Mapping) else None
    reveals = progress.get("reveals") if isinstance(progress, Mapping) else None
    return reveals if isinstance(reveals, dict) else {}


def record_reveal(
    reveals: dict[str, Any],
    intent: Mapping[str, Any],
    *,
    round_number: int,
    node_id: str,
    source_ref: str,
) -> bool:
    """Record or merge one validated reveal intent into ``reveals`` in place.

    Idempotent: repeating the same target never creates a duplicate card and
    never moves ``revealed_round`` backwards; audiences merge monotonically
    (``party`` absorbs individual uids).  Returns whether the slot changed.
    """

    kind = str(intent.get("kind") or "")
    ref = str(intent.get("ref") or "")
    audience = intent.get("audience", "party")
    key = reveal_record_key(kind, ref)
    incoming_party = audience == "party"
    incoming_uids = (
        [] if incoming_party else sorted({str(uid) for uid in audience if str(uid)})
    )

    existing = reveals.get(key)
    if isinstance(existing, dict) and existing.get("ref") == ref:
        before_party = existing.get("party") is True
        before_uids = sorted({
            str(uid) for uid in (existing.get("uids") or [])
            if isinstance(uid, str)
        }) if isinstance(existing.get("uids"), list) else []
        party = before_party or incoming_party
        uids = [] if party else sorted(set(before_uids) | set(incoming_uids))
        if before_party == party and before_uids == uids:
            return False
        updated = dict(existing)
        updated["party"] = party
        updated["uids"] = uids
        reveals[key] = updated
        return True

    reveals[key] = {
        "kind": kind,
        "ref": ref,
        "party": incoming_party,
        "uids": incoming_uids,
        "revealed_round": int(round_number),
        "source_node_id": str(node_id or ""),
        "source_ref": str(source_ref or ""),
    }
    return True


def reveal_visible_to(record: Any, *, is_gm: bool, uid: str) -> bool:
    """Single visibility predicate for reveal records (fail closed)."""

    if not isinstance(record, Mapping):
        return False
    if is_gm:
        return True
    uid = str(uid or "")
    if not uid:
        return False
    if record.get("party") is True:
        return True
    uids = record.get("uids")
    if not isinstance(uids, list):
        return False
    return uid in {item for item in uids if isinstance(item, str)}


def validate_handout_image_path(value: Any) -> str:
    """Validate a bundle-relative handout image path; raise ``ValueError``."""

    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("handout image path is invalid")
    if len(value) > _MAX_IMAGE_PATH_CHARS:
        raise ValueError("handout image path is too long")
    if "\\" in value or value.startswith("/") or ":" in value:
        raise ValueError("handout image path must be a relative bundle path")
    segments = value.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        raise ValueError("handout image path traversal is forbidden")
    dot = value.rfind(".")
    suffix = value[dot:].lower() if dot >= 0 else ""
    if suffix not in _IMAGE_SUFFIXES:
        raise ValueError("handout image extension is not supported")
    return value


def handout_entity_id(ref: str) -> str:
    """Extract the bundle handout id from ``handout:<id>``."""

    return str(ref).partition(":")[2]


def _card_image_url(game_key: str, ref: str) -> str:
    return (
        f"/api/games/{game_key}/adventure-reveals/image"
        f"?ref={quote(ref, safe='')}"
    )


def project_handout_reveals(
    reveals_map: Any,
    handout_entities: Mapping[str, Any] | None,
    *,
    viewer_is_gm: bool,
    viewer_uid: str,
    game_key: str,
) -> list[dict[str, Any]]:
    """Project viewer-visible revealed handouts from immutable bundle entities."""

    if not isinstance(reveals_map, Mapping) or not isinstance(handout_entities, Mapping):
        return []
    cards: list[dict[str, Any]] = []
    for key in sorted(reveals_map, key=str):
        record = reveals_map.get(key)
        if not isinstance(record, Mapping) or record.get("kind") != "handout":
            continue
        if not reveal_visible_to(record, is_gm=viewer_is_gm, uid=viewer_uid):
            continue
        ref = str(record.get("ref") or "")
        entity_id = handout_entity_id(ref)
        entity = handout_entities.get(entity_id)
        if not isinstance(entity, Mapping):
            continue
        raw_image = entity.get("image")
        image_url = ""
        if isinstance(raw_image, str) and raw_image.strip():
            try:
                validate_handout_image_path(raw_image)
            except ValueError:
                continue
            image_url = _card_image_url(game_key, ref)
        card: dict[str, Any] = {
            "kind": "handout",
            "ref": ref,
            "name": str(entity.get("name") or ""),
            "description": str(entity.get("description") or ""),
            "image_url": image_url,
            "revealed_round": int(record.get("revealed_round") or 0),
        }
        if viewer_is_gm:
            card["audience"] = (
                "party"
                if record.get("party") is True
                else [str(uid) for uid in (record.get("uids") or [])]
            )
        cards.append(card)
    return cards


__all__ = [
    "handout_entity_id",
    "project_handout_reveals",
    "record_reveal",
    "reveal_record_key",
    "reveal_visible_to",
    "stored_reveals",
    "validate_handout_image_path",
]
