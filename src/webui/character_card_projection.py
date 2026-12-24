"""Pure identity and deduplication helpers for reusable character cards."""

from __future__ import annotations

import math
import time

from typing import Any

from src.engine.world.contracts import canonical_id, validate_source_ref

#: Card key holding the server-recorded import provenance of a library card.
#: Only server-side import code writes it; client saves never may.
CARD_PROVENANCE_KEY = "provenance"

#: ``tracked``: the card is the one library copy a source pushes updates into.
#: ``detached``: the card came from that source but no longer follows it.
CARD_PROVENANCE_LINKS = frozenset({"tracked", "detached"})

_PROVENANCE_TEXT_FIELDS = (
    "source_version", "source_digest", "imported_state_digest", "imported_at",
    "pushed_by_device", "book_id",
)


def card_now_ms() -> int:
    return int(time.time() * 1000)


def valid_card_timestamp(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    stamp = int(value)
    if stamp <= 0:
        return None
    return stamp * 1000 if stamp < 10_000_000_000 else stamp


def stamp_card_activity(
    card: dict[str, Any],
    *,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stamp server-owned created/updated timestamps on a card write."""
    now = card_now_ms()
    prev = previous if isinstance(previous, dict) else {}
    created = valid_card_timestamp(prev.get("created_at")) or valid_card_timestamp(prev.get("updated_at"))
    if created is None and previous is None:
        created = valid_card_timestamp(card.get("created_at")) or now
    card["created_at"] = created or now
    card["updated_at"] = now
    return card


def normalize_card_provenance(value: Any) -> dict[str, str] | None:
    """Return a well-formed provenance object, or ``None`` (fail closed).

    The identity triple must be canonical and the link explicit; a malformed
    object is dropped rather than repaired, so it can never make a card look
    tracked by a source it does not belong to.
    """

    if not isinstance(value, dict):
        return None
    source_kind = value.get("source_kind")
    source_id = value.get("source_id")
    external_id = value.get("external_id")
    link = value.get("link")
    if not all(isinstance(item, str) for item in (source_kind, source_id, external_id, link)):
        return None
    if link not in CARD_PROVENANCE_LINKS:
        return None
    try:
        validate_source_ref(f"{source_kind}:{source_id}")
        canonical_id(source_id, field="source id")
        canonical_id(external_id, field="external id")
    except ValueError:
        return None
    normalized = {
        "source_kind": str(source_kind),
        "source_id": str(source_id),
        "external_id": str(external_id),
        "link": str(link),
    }
    for key in _PROVENANCE_TEXT_FIELDS:
        text = value.get(key)
        if isinstance(text, str) and text:
            normalized[key] = text
    return normalized


def card_provenance(card: dict[str, Any]) -> dict[str, str] | None:
    return normalize_card_provenance(card.get(CARD_PROVENANCE_KEY))


def has_card_provenance(card: dict[str, Any]) -> bool:
    """The card was imported from a tracked source (tracked or detached)."""

    return card_provenance(card) is not None


def is_tracked_card(card: dict[str, Any]) -> bool:
    provenance = card_provenance(card)
    return provenance is not None and provenance["link"] == "tracked"


def is_plugin_card(card: dict[str, Any]) -> bool:
    """Content shipped by an installed plugin (it owns the card)."""

    return bool(str(card.get("source_plugin") or "").strip())


def card_signature(card: dict[str, Any]) -> tuple[str, str, str, str, str]:
    return (
        str(card.get("character_name") or "").strip().lower(),
        str(card.get("race") or "").strip().lower(),
        str(card.get("class") or "").strip().lower(),
        str(card.get("background") or "").strip().lower(),
        str(card.get("rule_id") or "").strip().lower(),
    )


def dedupe_cards(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one card per character; plugin content never merges with a
    table-saved card of the same character (it keeps its provenance).

    A card with import provenance is identified by its own id and never
    merged by signature: two devices' copies of the same character, or a kept
    copy next to its duplicate, are distinct cards.
    """
    seen: dict[tuple[str, ...], dict[str, Any]] = {}
    order: list[tuple[str, ...]] = []
    for card in cards:
        if not isinstance(card, dict):
            continue
        signature: tuple[str, ...]
        if has_card_provenance(card):
            signature = ("provenance", str(card.get("id") or f"anon_{len(order)}"))
        else:
            signature = card_signature(card)
            if not signature[0]:
                signature = (
                    str(card.get("id") or f"anon_{len(order)}"),
                    "",
                    "",
                    "",
                    "",
                )
            signature = (
                *signature,
                str(card.get("source_plugin") or "").strip(),
                str(card.get("owner_scope") or "").strip(),
            )
        if signature not in seen:
            order.append(signature)
        seen[signature] = card
    return [seen[signature] for signature in order]


_MAX_DISPLAY_NUMBER = 1_000_000


def _display_number(value: Any) -> float | None:
    """Finite, non-bool, reasonably sized number for display; else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or abs(number) > _MAX_DISPLAY_NUMBER:
        return None
    return number


def _display_int(value: Any) -> int | None:
    number = _display_number(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


#: A character level is a small ordinal rendered next to a name. Anything above
#: this bound is corrupt save data (``1e30``, a bad import), not a level the UI
#: should print, so it is treated as unset instead of shown.
MAX_DISPLAY_LEVEL = 100


def display_level(value: Any) -> int | None:
    """Validated positive character level for display; ``None`` when unusable.

    Rejects booleans, NaN/±Inf, fractions, strings and out-of-range numbers so
    no projection can ever print ``true``/``nan``/``1e30`` as a level.
    """
    level = _display_int(value)
    if level is None or not 0 < level <= MAX_DISPLAY_LEVEL:
        return None
    return level


def project_card_preview(card: dict[str, Any]) -> dict[str, Any]:
    """Build a lightweight read-only display summary for card gallery views.

    Strictly derives from fields already present on the card without hardcoding
    any specific ruleset name or inventing missing mechanical values.
    """
    if not isinstance(card, dict):
        return {"level": None, "subtitle": "", "highlights": [], "tagline": ""}

    level: int | None = None
    ruleset_char = card.get("ruleset_character")
    if isinstance(ruleset_char, dict):
        prog = ruleset_char.get("progression")
        if isinstance(prog, dict):
            level = display_level(prog.get("level"))
    if level is None:
        level = display_level(card.get("level"))

    identity = card.get("identity") if isinstance(card.get("identity"), dict) else {}
    parts: list[str] = []
    for raw in (card.get("race"), card.get("class")):
        text = str(raw or "").strip()
        if text and text not in parts:
            parts.append(text)
    if not parts and identity:
        for key, val in identity.items():
            if key == "background":
                continue
            text = str(val or "").strip()
            if text and text not in parts:
                parts.append(text)
            if len(parts) >= 2:
                break
    subtitle = " · ".join(parts)

    highlights: list[dict[str, Any]] = []
    if isinstance(ruleset_char, dict):
        derived = ruleset_char.get("derived")
        if isinstance(derived, dict):
            armor_class = _display_int(derived.get("armor_class"))
            if armor_class is not None:
                highlights.append({"key": "ac", "value": armor_class})
    raw_attrs = card.get("attributes")
    if isinstance(raw_attrs, dict):
        numeric_attrs: list[tuple[str, int | float]] = []
        for attr_key, attr_val in raw_attrs.items():
            number = _display_number(attr_val)
            if number is None:
                continue
            numeric_attrs.append((str(attr_key), int(number) if number.is_integer() else round(number, 1)))
        numeric_attrs.sort(key=lambda item: item[1], reverse=True)
        for attr_key, attr_val in numeric_attrs[: max(0, 3 - len(highlights))]:
            highlights.append({"key": attr_key, "value": attr_val})

    raw_bg = str(card.get("background") or identity.get("background") or "").strip()
    collapsed_bg = " ".join(raw_bg.split())
    tagline = collapsed_bg if len(collapsed_bg) <= 84 else f"{collapsed_bg[:83].rstrip()}…"

    return {
        "level": level,
        "subtitle": subtitle,
        "highlights": highlights,
        "tagline": tagline,
    }
