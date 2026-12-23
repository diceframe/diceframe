"""Shared persona profile contract and bounded narrator projection.

Every ruleset may store the same seven-slot persona in ``profile``:
D&D 2024 keeps it inside ``ruleset_character.profile``; classic sheets/cards
keep it at the top level ``profile``. The shape, limits and excerpt budget are
shared here so UI, storage and narrator context do not drift apart.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: Field order and per-field character budgets for narrator excerpts.  This is
#: also the display order; allocation breaks ties in this order.
FIELD_LIMITS: tuple[tuple[str, int], ...] = (
    ("pronouns", 24),
    ("personality", 120),
    ("backstory", 160),
    ("appearance", 100),
    ("ideals", 60),
    ("bonds", 60),
    ("flaws", 60),
)

#: Fields exposed by the reusable persona editor (all except private notes).
PERSONA_FIELDS: tuple[str, ...] = tuple(key for key, _limit in FIELD_LIMITS)

#: Full persisted profile keys; ``notes`` stays private and is never projected.
PROFILE_FIELDS: frozenset[str] = frozenset({*PERSONA_FIELDS, "notes"})

TOTAL_LIMIT = 400
GUARANTEED_SLOTS: tuple[str, ...] = ("personality", "ideals", "bonds", "flaws")
GUARANTEED_SLOT_FLOOR = 12
DEFAULT_MAX_PROFILE_CHARS = 8000


def _profile_texts(profile: Any) -> dict[str, str]:
    if not isinstance(profile, Mapping):
        return {}
    texts: dict[str, str] = {}
    for key, _limit in FIELD_LIMITS:
        raw = profile.get(key)
        if not isinstance(raw, str):
            continue
        text = " ".join(raw.split())
        if text:
            texts[key] = text
    return texts


def _allocate_budget(texts: dict[str, str], budget: int) -> dict[str, int]:
    """Split ``budget`` across authored fields without starving guaranteed slots."""

    limits = dict(FIELD_LIMITS)
    wanted = {key: min(limits[key], len(text)) for key, text in texts.items()}
    allocations = {key: 0 for key in texts}
    remaining = max(0, int(budget))
    guaranteed = [key for key in GUARANTEED_SLOTS if key in wanted]
    for index, key in enumerate(guaranteed):
        later_slots = len(guaranteed) - index - 1
        available = max(0, remaining - later_slots)
        floor = min(wanted[key], GUARANTEED_SLOT_FLOOR, available)
        if floor > 0:
            allocations[key] = floor
            remaining -= floor
    capacities = {key: wanted[key] - allocations[key] for key in texts}
    rank = {key: index for index, (key, _limit) in enumerate(FIELD_LIMITS)}
    while remaining > 0:
        active = {key: cap for key, cap in capacities.items() if cap > 0}
        total = sum(active.values())
        if total <= 0:
            break
        if remaining >= total:
            for key in active:
                allocations[key] += capacities[key]
                capacities[key] = 0
            remaining -= total
            break
        shares: dict[str, int] = {}
        fractional: dict[str, int] = {}
        used = 0
        for key, _limit in FIELD_LIMITS:
            if key not in active:
                continue
            share = remaining * active[key] // total
            shares[key] = share
            fractional[key] = remaining * active[key] % total
            used += share
        for key, share in shares.items():
            allocations[key] += share
            capacities[key] -= share
        remaining -= used
        for key in sorted(
            shares,
            key=lambda item: (-fractional[item], rank[item]),
        ):
            if remaining <= 0:
                break
            if capacities[key] <= 0:
                continue
            allocations[key] += 1
            capacities[key] -= 1
            remaining -= 1
    return allocations


def _excerpt_from_texts(texts: dict[str, str], budget: int) -> dict[str, str]:
    if not texts:
        return {}
    allocations = _allocate_budget(texts, budget)
    excerpt: dict[str, str] = {}
    for key, _limit in FIELD_LIMITS:
        if key not in texts:
            continue
        allowance = allocations.get(key, 0)
        if allowance <= 0:
            continue
        text = texts[key]
        if len(text) > allowance:
            if allowance <= 1:
                text = text[:allowance]
            else:
                text = text[: allowance - 1].rstrip() + "…"
        excerpt[key] = text
    return excerpt


def profile_excerpt(profile: Any, *, total_limit: int = TOTAL_LIMIT) -> dict[str, str]:
    texts = _profile_texts(profile)
    if not texts:
        return {}
    return _excerpt_from_texts(texts, max(0, int(total_limit)))


def normalize_persona_profile(raw: Any) -> dict[str, str]:
    """Tolerant read normalizer for persisted generic profiles."""

    if not isinstance(raw, Mapping):
        return {}
    result: dict[str, str] = {}
    for key in (*PERSONA_FIELDS, "notes"):
        value = raw.get(key)
        if isinstance(value, str):
            text = value.strip()
            if text:
                result[key] = text
    return result


def validate_persona_profile(
    raw: Any,
    *,
    max_chars: int = DEFAULT_MAX_PROFILE_CHARS,
) -> dict[str, str] | None:
    """Validate a stored/creation profile; omit empty fields, drop when empty."""

    if raw is None or raw == {}:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("persona profile must be an object")
    unknown = set(raw.keys()) - PROFILE_FIELDS
    if unknown:
        raise ValueError(f"unsupported persona profile fields: {sorted(unknown)}")
    result: dict[str, str] = {}
    for key in (*PERSONA_FIELDS, "notes"):
        if key not in raw or raw[key] is None:
            continue
        value = raw[key]
        if not isinstance(value, str):
            raise ValueError(f"persona profile field {key} must be text")
        text = value.strip()
        if text:
            result[key] = text
    if sum(len(text) for text in result.values()) > int(max_chars):
        raise ValueError(f"persona profile exceeds {max_chars} characters")
    return result or None


def merge_persona_profile(
    existing: Any,
    patch: Any,
    *,
    max_chars: int = DEFAULT_MAX_PROFILE_CHARS,
) -> dict[str, str] | None:
    """Merge one profile patch; present empty keys delete, omitted keys survive."""

    if not isinstance(patch, Mapping):
        raise ValueError("persona profile must be an object")
    unknown = set(patch.keys()) - PROFILE_FIELDS
    if unknown:
        raise ValueError(f"unsupported persona profile fields: {sorted(unknown)}")
    merged = normalize_persona_profile(existing)
    for key in (*PERSONA_FIELDS, "notes"):
        if key not in patch:
            continue
        value = patch[key]
        if value is None:
            merged.pop(key, None)
            continue
        if not isinstance(value, str):
            raise ValueError(f"persona profile field {key} must be text")
        text = value.strip()
        if text:
            merged[key] = text
        else:
            merged.pop(key, None)
    if sum(len(text) for text in merged.values()) > int(max_chars):
        raise ValueError(f"persona profile exceeds {max_chars} characters")
    return merged or None


def character_persona_profile(character: Any) -> Mapping[str, Any] | None:
    """Read the generic top-level profile from a card or character sheet."""

    if not isinstance(character, Mapping):
        return None
    sheet = character.get("character_sheet")
    if isinstance(sheet, Mapping) and isinstance(sheet.get("profile"), Mapping):
        return sheet["profile"]
    profile = character.get("profile")
    return profile if isinstance(profile, Mapping) else None


def persona_profile_excerpt(
    character: Any, *, total_limit: int = TOTAL_LIMIT,
) -> dict[str, str]:
    profile = character_persona_profile(character)
    if profile is None:
        return {}
    return profile_excerpt(profile, total_limit=total_limit)
