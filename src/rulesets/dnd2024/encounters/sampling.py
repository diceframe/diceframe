"""Turn a table row into a roster that fits the party.

The table says who is here; the budget says how much of it this party can meet.
Trimming is therefore a **cap**, never a composition rule: we never add a
creature to "balance the fight", we only take away from what the table said,
and never below one of anything the row named -- a lone bear stays a bear.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .budget import EncounterBudget, Verdict, creature_xp, verdict_of
from .tables import EncounterTable, TableRow, sample_row


@dataclass(frozen=True)
class SampledEncounter:
    """One rolled encounter: where it came from, who is in it, and its price."""

    environment: str
    tier: str
    premise: str
    roster: tuple[dict[str, Any], ...]
    verdict: Verdict
    #: Whether the budget forced a cut. Not part of equality: two encounters
    #: with the same roster are the same encounter whether or not we trimmed.
    trimmed: bool = field(default=False, compare=False)


def sample_encounter(
    table: EncounterTable,
    budget: EncounterBudget,
    levels: Sequence[int],
    catalog: Mapping[str, Mapping[str, Any]],
    environment: str,
    tier: str,
    rng: Any,
) -> SampledEncounter:
    row, roster = sample_row(table, environment, tier, rng)
    trimmed_roster, cut = _trim_to_budget(roster, budget, levels, catalog)
    verdict = verdict_of(trimmed_roster, levels, budget, catalog)
    return SampledEncounter(
        environment=environment, tier=tier, premise=row.premise,
        roster=tuple(trimmed_roster), verdict=verdict, trimmed=cut,
    )


def _trim_to_budget(
    roster: list[dict[str, Any]],
    budget: EncounterBudget,
    levels: Sequence[int],
    catalog: Mapping[str, Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """Shave counts until the high-tier budget is met; never remove the last one.

    Order matters: the row's *last* entries are its "and" clauses (goblins *and
    their wolves*), so they are the first to go when the party is small. Within
    one entry we reduce its count, which keeps the row's identity intact.
    """

    ceiling = budget.party_budget(levels, "high")
    entries = [dict(entry) for entry in roster]
    cut = False
    while entries:
        total = sum(
            creature_xp(catalog[str(entry["creature_id"])], budget) * int(entry["count"])
            for entry in entries
        )
        if total <= ceiling:
            break
        # Reducing a count keeps more of the row than dropping the entry.
        reduced = False
        for entry in sorted(entries, key=lambda e: -_xp_of(e, budget, catalog)):
            if int(entry["count"]) > 1:
                entry["count"] = int(entry["count"]) - 1
                reduced = True
                cut = True
                break
        if reduced:
            continue
        if len(entries) > 1:
            entries.pop()
            cut = True
            continue
        # One creature alone is over budget: leave it to the caller as blocked
        # rather than silently replacing the encounter with nothing.
        break
    return entries, cut


def _xp_of(
    entry: Mapping[str, Any], budget: EncounterBudget,
    catalog: Mapping[str, Mapping[str, Any]],
) -> int:
    return creature_xp(catalog[str(entry["creature_id"])], budget)
