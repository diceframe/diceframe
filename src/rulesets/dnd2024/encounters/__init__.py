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
    normalize_cr,
    party_budget,
    LABEL_TIERS,
    party_levels_from_instance,
    roster_xp,
    tier_for_label,
    verdict_of,
)
from .candidates import (
    DEFAULT_CANDIDATES,
    EncounterCandidate,
    EncounterCandidateError,
    roster_candidates,
    roster_summary,
)
from .gate import EncounterPricing, GateResult, PeerBounds, peer_bounds
from .loading import load_budget, load_table, monster_records
from .preview import EncounterPreview, preview_encounter_start, preview_roster
from .refs import EncounterRefError, resolve_creature_refs, uses_creature_refs
from .rhythm import (
    PROTECTED_DESTINATIONS,
    EncounterTrace,
    JourneyState,
    PartyPulse,
    TriggerDecision,
    danger_level,
    encounter_trace,
    journey_state,
    party_pulse,
    roster_signature,
    trigger_decision,
)
from .sampling import SampledEncounter, sample_encounter, sample_escalation
from .staging import EncounterStagingError, StagedEncounter, stage_encounter
from .tables import (
    EncounterTable,
    EncounterTableError,
    TableEntry,
    TableRow,
    TableVariant,
    average_of,
    roll_entries,
    roll_notation,
    sample_row,
)

__all__ = [
    "DEFAULT_CANDIDATES",
    "DIFFICULTIES",
    "LABEL_TIERS",
    "TIERS",
    "EncounterBudget",
    "EncounterBudgetError",
    "EncounterCandidate",
    "EncounterCandidateError",
    "EncounterPricing",
    "EncounterPreview",
    "EncounterRefError",
    "EncounterStagingError",
    "EncounterTrace",
    "GateResult",
    "Guards",
    "JourneyState",
    "PartyPulse",
    "PeerBounds",
    "PROTECTED_DESTINATIONS",
    "StagedEncounter",
    "TriggerDecision",
    "Verdict",
    "average_of",
    "creature_xp",
    "danger_level",
    "difficulty_of",
    "encounter_trace",
    "normalize_cr",
    "party_budget",
    "party_levels_from_instance",
    "party_pulse",
    "roster_signature",
    "journey_state",
    "trigger_decision",
    "EncounterTable",
    "EncounterTableError",
    "SampledEncounter",
    "TableEntry",
    "TableRow",
    "TableVariant",
    "load_budget",
    "load_table",
    "monster_records",
    "peer_bounds",
    "preview_encounter_start",
    "preview_roster",
    "resolve_creature_refs",
    "roll_entries",
    "roll_notation",
    "roster_candidates",
    "roster_summary",
    "roster_xp",
    "sample_encounter",
    "sample_escalation",
    "sample_row",
    "stage_encounter",
    "tier_for_label",
    "uses_creature_refs",
    "verdict_of",
]
