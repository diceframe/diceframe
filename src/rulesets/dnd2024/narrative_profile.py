"""Bounded narrative profile projection for D&D 2024 GM context.

The shared persona contract and budget live in ``src.engine.persona_profile``;
D&D 2024 binds it to the canonical ``ruleset_character.profile`` bag.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.engine.persona_profile import (
    FIELD_LIMITS,
    GUARANTEED_SLOT_FLOOR,
    GUARANTEED_SLOTS,
    TOTAL_LIMIT,
    _excerpt_from_texts,
    _profile_texts,
    character_persona_profile,
    profile_excerpt,
)


def _canonical_profile(character: Any) -> Mapping[str, Any] | None:
    if not isinstance(character, Mapping):
        return None
    canonical = character.get("ruleset_character")
    if not isinstance(canonical, Mapping):
        return None
    profile = canonical.get("profile")
    return profile if isinstance(profile, Mapping) else None


def _persona_profile(character: Any) -> Mapping[str, Any] | None:
    return _canonical_profile(character) or character_persona_profile(character)


def narrative_profile_excerpt(
    character: Mapping[str, Any], *, total_limit: int = TOTAL_LIMIT,
) -> dict[str, str]:
    """The bounded narrative excerpt of one character sheet."""

    profile = _persona_profile(character)
    if profile is None:
        return {}
    return profile_excerpt(profile, total_limit=total_limit)


def narrative_profile_excerpts(
    characters: Mapping[str, Any], *, total_budget: int = TOTAL_LIMIT,
) -> dict[str, dict[str, str]]:
    """Excerpts for a whole table sharing one narration budget by seat."""

    if not isinstance(characters, Mapping):
        return {}
    profiles: dict[str, dict[str, str]] = {}
    for uid, character in characters.items():
        profile = _persona_profile(character)
        profiles[uid] = _profile_texts(profile) if profile is not None else {}
    authored = [uid for uid, texts in profiles.items() if texts]
    budget = max(0, int(total_budget))
    share = min(TOTAL_LIMIT, budget // len(authored)) if authored else 0
    return {
        uid: (
            _excerpt_from_texts(texts, share)
            if texts and share > 0
            else {}
        )
        for uid, texts in profiles.items()
    }


__all__ = [
    "FIELD_LIMITS",
    "GUARANTEED_SLOT_FLOOR",
    "GUARANTEED_SLOTS",
    "TOTAL_LIMIT",
    "narrative_profile_excerpt",
    "narrative_profile_excerpts",
    "profile_excerpt",
]
