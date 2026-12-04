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
    #: The row could not be trimmed into the budget at all -- a single creature
    #: that already costs more than the party can meet. Callers must refuse
    #: these rather than run them; ``verdict.blocked`` answers a different
    #: question (the hard guards) and is False for a merely expensive bear.
    over_budget: bool = field(default=False, compare=False)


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
    trimmed_roster, cut, over_budget = _trim_to_budget(roster, budget, levels, catalog)
    verdict = verdict_of(trimmed_roster, levels, budget, catalog)
    return SampledEncounter(
        environment=environment, tier=tier, premise=row.premise,
        roster=tuple(trimmed_roster), verdict=verdict, trimmed=cut,
        over_budget=over_budget,
    )


def _trim_to_budget(
    roster: list[dict[str, Any]],
    budget: EncounterBudget,
    levels: Sequence[int],
    catalog: Mapping[str, Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], bool, bool]:
    """Shave the row's tail until the high-tier budget is met; never end with none.

    Order matters, and it is about the row's own grammar: the *last* entry is
    the "and" clause ("goblins **and their wolves**"), so it shrinks first and
    the creature the row is about survives longest. Choosing by XP instead
    looked fair and produced "one goblin leading three wolves" whenever the two
    tied, which is a different encounter, not a smaller one.

    Nothing is ever removed below one: a lone bear stays a bear, and when even
    that is over budget the row is reported as ``over_budget`` rather than
    silently turned into no encounter at all.
    """

    ceiling = budget.party_budget(levels, "high")
    entries = [dict(entry) for entry in roster]
    cut = False

    def total_xp() -> int:
        return sum(
            creature_xp(catalog[str(entry["creature_id"])], budget) * int(entry["count"])
            for entry in entries
        )

    while entries and total_xp() > ceiling:
        last = entries[-1]
        if int(last["count"]) > 1:
            last["count"] = int(last["count"]) - 1
            cut = True
            continue
        if len(entries) > 1:
            entries.pop()
            cut = True
            continue
        break
    return entries, cut, bool(entries) and total_xp() > ceiling
