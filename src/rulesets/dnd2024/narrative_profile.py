"""Bounded projection of a player-authored narrative profile for GM context.

``ruleset_character.profile`` is the narrative bag a player edits in the
advanced character center (``src/webui/services/ruleset_characters.py`` owns the
field set and the write boundary).  Mechanics never read it, but the AI GM has
to know *who* the character is to portray them, so both the per-round LLM state
(``build_llm_view``) and the opening narration take the same budgeted excerpt.

Budgets exist because the excerpt shares the state budget with every character
sheet: an unbounded biography would push later players out of a truncated state
JSON.  ``notes`` is deliberately absent — the UI labels it "personal notes"
(仅供自己记录), so it never leaves the player's own sheet.

Budget contract:

* the four persona-card slots in ``GUARANTEED_SLOTS`` always keep a floor when
  the player filled them, so a long personality or backstory can no longer
  spend the budget first and leave ideals/bonds/flaws empty;
* ``backstory`` keeps its own per-field limit (160) and shares only the budget
  left after the slot floors — it is not part of the guaranteed four;
* remaining budget is shared proportionally to each field's remaining need,
  capped by ``FIELD_LIMITS`` (the same caps the UI counts against);
* when a whole table shares one budget, ``narrative_profile_excerpts`` splits
  it evenly across characters that actually authored a profile, so an empty
  seat takes no share and no authored seat is wiped out as a group.  The
  generic context builder still owns state-budget trimming (X3); this module
  only provides the bounded per-seat primitive.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: Field order and per-field character budgets.  Order is display order; the
#: excerpt allocation follows the same order for deterministic tie-breaking.
FIELD_LIMITS: tuple[tuple[str, int], ...] = (
    ("pronouns", 24),
    ("personality", 120),
    ("backstory", 160),
    ("appearance", 100),
    ("ideals", 60),
    ("bonds", 60),
    ("flaws", 60),
)

#: Total characters one character may contribute to the GM context.
TOTAL_LIMIT = 400

#: The four persona-card slots that must survive a tight excerpt budget.
GUARANTEED_SLOTS: tuple[str, ...] = ("personality", "ideals", "bonds", "flaws")
#: Characters reserved for each filled guaranteed slot before anything else.
GUARANTEED_SLOT_FLOOR = 12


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


def _canonical_profile(character: Any) -> Mapping[str, Any] | None:
    if not isinstance(character, Mapping):
        return None
    canonical = character.get("ruleset_character")
    if not isinstance(canonical, Mapping):
        return None
    profile = canonical.get("profile")
    return profile if isinstance(profile, Mapping) else None


def _allocate_budget(texts: dict[str, str], budget: int) -> dict[str, int]:
    """Split ``budget`` across the authored fields without starving the slots.

    Phase one reserves ``GUARANTEED_SLOT_FLOOR`` for each filled guaranteed
    slot (at least one character while budget remains for it).  Phase two
    distributes the rest proportionally to each field's remaining need
    (``min(field_limit, text length)``), capped by that need.  Ties break in
    ``FIELD_LIMITS`` order, so the result is deterministic.
    """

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


def narrative_profile_excerpt(
    character: Mapping[str, Any], *, total_limit: int = TOTAL_LIMIT,
) -> dict[str, str]:
    """The bounded narrative excerpt of one character sheet.

    Tolerant by design: a missing, malformed or partly foreign ``profile`` bag
    yields whatever fields are well-formed, never a failure.  Nothing here is
    authoritative state — it is presentation text for the narrator.
    """

    profile = _canonical_profile(character)
    if profile is None:
        return {}
    return profile_excerpt(profile, total_limit=total_limit)


def narrative_profile_excerpts(
    characters: Mapping[str, Any], *, total_budget: int = TOTAL_LIMIT,
) -> dict[str, dict[str, str]]:
    """Excerpts for a whole table sharing one narration budget by seat.

    Only characters with authored profile text take a share; empty or
    malformed seats keep an empty excerpt.  Each authored character receives
    ``min(TOTAL_LIMIT, total_budget // authored_count)``, so a tight table
    budget trims everyone by the same bounded share instead of dropping all
    narratives at once.
    """

    if not isinstance(characters, Mapping):
        return {}
    profiles: dict[str, dict[str, str]] = {}
    for uid, character in characters.items():
        profile = _canonical_profile(character)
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


def profile_excerpt(profile: Any, *, total_limit: int = TOTAL_LIMIT) -> dict[str, str]:
    """The same excerpt from a bare ``profile`` bag."""

    texts = _profile_texts(profile)
    if not texts:
        return {}
    return _excerpt_from_texts(texts, max(0, int(total_limit)))
