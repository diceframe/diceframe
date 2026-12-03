"""Encounter-level rules: how hard a fight is, not how it resolves.

Turn-by-turn mechanics live in ``combat/``; this package owns the questions that
are asked *before* a fight exists (is this roster too much for this party?) and
after it ends. Keeping them apart means the budget can be computed without a
combat state, and combat never needs to know about XP tables.
"""

from .budget import (
    DIFFICULTIES,
    TIERS,
    EncounterBudget,
    EncounterBudgetError,
    Guards,
    Verdict,
    creature_xp,
    difficulty_of,
    party_budget,
    party_levels_from_instance,
    roster_xp,
    verdict_of,
)
from .loading import load_budget

__all__ = [
    "DIFFICULTIES",
    "TIERS",
    "EncounterBudget",
    "EncounterBudgetError",
    "Guards",
    "Verdict",
    "creature_xp",
    "difficulty_of",
    "party_budget",
    "party_levels_from_instance",
    "load_budget",
    "roster_xp",
    "verdict_of",
]
