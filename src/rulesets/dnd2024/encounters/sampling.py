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
from .tables import EncounterTable, EncounterTableError, TableRow, roll_entries, sample_row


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
    #: Which row this came from. Not part of equality: the roster is the
    #: encounter, the row is provenance -- but S9 needs it to ask whether the
    #: row can escalate.
    row: TableRow | None = field(default=None, compare=False, repr=False)
    #: Whether the roster came from the row's ``escalates_to`` instead of its
    #: first form. Also not identity: "the pack has a leader" is a different
    #: roster and already differs in ``roster``.
    escalated: bool = field(default=False, compare=False)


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
    return _priced(
        row, roster, budget, levels, catalog,
        environment=environment, tier=tier,
    )


def sample_escalation(
    row: TableRow,
    budget: EncounterBudget,
    levels: Sequence[int],
    catalog: Mapping[str, Mapping[str, Any]],
    environment: str,
    tier: str,
    rng: Any,
) -> SampledEncounter | None:
    """Roll the row's ``escalates_to``; ``None`` when the row does not grow.

    Same trimming and pricing as a first meeting -- an escalated row is not
    exempt from the budget. The premise falls back to the row's own sentence
    when the variant does not write one: "the pack is bigger" does not need a
    second author to say why it is here.
    """

    variant = row.escalates_to
    if variant is None:
        return None
    roster = roll_entries(variant.entries, rng)
    if not roster:
        return None
    sampled = _priced(
        row, roster, budget, levels, catalog,
        environment=environment, tier=tier,
    )
    return SampledEncounter(
        environment=sampled.environment, tier=sampled.tier,
        premise=variant.premise or sampled.premise,
        roster=sampled.roster, verdict=sampled.verdict,
        trimmed=sampled.trimmed, over_budget=sampled.over_budget,
        row=row, escalated=True,
    )


def _priced(
    row: TableRow,
    roster: list[dict[str, Any]],
    budget: EncounterBudget,
    levels: Sequence[int],
    catalog: Mapping[str, Mapping[str, Any]],
    *,
    environment: str,
    tier: str,
) -> SampledEncounter:
    trimmed_roster, cut, over_budget = _trim_to_budget(roster, budget, levels, catalog)
    verdict = verdict_of(trimmed_roster, levels, budget, catalog)
    return SampledEncounter(
        environment=environment, tier=tier, premise=row.premise,
        roster=tuple(trimmed_roster), verdict=verdict, trimmed=cut,
        over_budget=over_budget, row=row,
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
            creature_xp(_record(entry, catalog), budget) * int(entry["count"])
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


def _record(
    entry: Mapping[str, Any], catalog: Mapping[str, Mapping[str, Any]],
) -> Mapping[str, Any]:
    creature_id = str(entry["creature_id"])
    record = catalog.get(creature_id)
    if record is None:
        # 装载口（`loading.load_table`）已经拒过一次；走到这里说明这张表没经过它
        # （直接构造的表、测试夹具）。报"表写错了"，不要让一个裸 KeyError 把它
        # 说成"引擎崩了"。
        raise EncounterTableError(f"unknown creature: {creature_id!r}")
    return record
