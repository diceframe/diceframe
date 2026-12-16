"""Encounter-level rules: how hard a fight is, not how it resolves.

Turn-by-turn mechanics live in ``combat/``; this package owns the questions that
are asked *before* a fight exists (is this roster too much for this party?) and
after it ends. Keeping them apart means the budget can be computed without a
combat state, and combat never needs to know about XP tables.

There is one table type and one rollout. :mod:`events` owns the d100 row and the
scene it opens; nothing here samples a second time or offers the model a menu of
rows to pick from -- the roll already answered "which moment", and asking again
would make the answer depend on how many times the table was asked.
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
from .composition import (
    ComposedRow,
    ComposedTable,
    TableLayer,
    builtin_covers,
    builtin_environments,
    compose_journey_table,
    compose_table,
)
from .events import (
    DEFAULT_ENVIRONMENT,
    EVENT_TABLE_ID,
    EVENT_TABLE_KIND,
    MAX_EVENT_MINUTES,
    EncounterAgain,
    EncounterRow,
    EncounterScene,
    EncounterTable,
    EventTableError,
    sample_encounter,
    sample_event,
    sample_event_for,
)
from .gate import EncounterPricing, GateResult, PeerBounds, peer_bounds
from .loading import load_budget, load_event_table, monster_records
from .preview import EncounterPreview, preview_encounter_start, preview_roster
from .refs import EncounterRefError, resolve_creature_refs, uses_creature_refs
from .scene_view import open_scene, scene_card, scene_narrative_context, stage_scene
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
from .staging import EncounterStagingError, StagedEncounter, stage_encounter
from .tables import (
    EncounterTableError,
    TableEntry,
    average_of,
    roll_notation,
)

__all__ = [
    "DIFFICULTIES",
    "DEFAULT_ENVIRONMENT",
    "EVENT_TABLE_ID",
    "EVENT_TABLE_KIND",
    "LABEL_TIERS",
    "MAX_EVENT_MINUTES",
    "PROTECTED_DESTINATIONS",
    "TIERS",
    "ComposedRow",
    "ComposedTable",
    "EncounterAgain",
    "EncounterBudget",
    "EncounterBudgetError",
    "EncounterPricing",
    "EncounterPreview",
    "EncounterRefError",
    "EncounterRow",
    "EncounterScene",
    "EncounterStagingError",
    "EncounterTable",
    "EncounterTableError",
    "EncounterTrace",
    "EventTableError",
    "GateResult",
    "Guards",
    "JourneyState",
    "PartyPulse",
    "PeerBounds",
    "StagedEncounter",
    "TableEntry",
    "TableLayer",
    "TriggerDecision",
    "Verdict",
    "average_of",
    "builtin_covers",
    "builtin_environments",
    "compose_journey_table",
    "compose_table",
    "creature_xp",
    "danger_level",
    "difficulty_of",
    "encounter_trace",
    "journey_state",
    "load_budget",
    "load_event_table",
    "monster_records",
    "normalize_cr",
    "open_scene",
    "party_budget",
    "party_levels_from_instance",
    "party_pulse",
    "peer_bounds",
    "preview_encounter_start",
    "preview_roster",
    "resolve_creature_refs",
    "roll_notation",
    "roster_signature",
    "roster_xp",
    "sample_encounter",
    "sample_event",
    "sample_event_for",
    "scene_card",
    "scene_narrative_context",
    "stage_encounter",
    "stage_scene",
    "tier_for_label",
    "trigger_decision",
    "uses_creature_refs",
    "verdict_of",
]
