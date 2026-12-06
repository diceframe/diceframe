"""The few encounters a model may choose between.

S6 turns one d100 into one encounter, and a choice of one is not a choice. So the
sampler runs until it has a few **different** encounters -- and everything this
table could not actually run is dropped before the model sees it:

* ``over_budget`` rows are not "hard", they are fights that cannot happen: even
  one creature costs more than the party can meet;
* ``blocked`` rosters would be refused by ``combat.start``'s own guards, and
  handing the model an option the door will slam is a trap, not a choice.

Sampling stops after a bounded number of attempts and returns **fewer** options
when the table is narrow. It never keeps rolling until the budget fits: "roll
until it looks right" is composition by dice, which S6 exists to forbid.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .budget import EncounterBudget, Verdict
from .sampling import sample_encounter, sample_escalation
from .tables import EncounterTable

#: How many distinct encounters to put in front of the model. Three is a guess,
#: recorded so it can be argued with: more options make "which fits the fiction"
#: wobble, fewer make the choice forced.
DEFAULT_CANDIDATES = 3
#: Sampling budget. Every attempt costs two dice and a price; a table with 18 rows
#: yields three distinct rosters long before this.
DEFAULT_ATTEMPTS = 12


class EncounterCandidateError(ValueError):
    """No encounter from this table can be offered to this party at this tier."""


@dataclass(frozen=True)
class EncounterCandidate:
    """One rolled encounter, with the identity a model is allowed to name."""

    candidate_id: str
    environment: str
    tier: str
    premise: str
    roster: tuple[dict[str, Any], ...]
    verdict: Verdict
    #: Not part of equality: trimming does not change who is in the fight, only
    #: whether the row was shaved to fit -- the same distinction S6 keeps.
    trimmed: bool = field(default=False, compare=False)
    #: Whether this is the row's authored escalation rather than its first
    #: form. Also not identity: the roster already differs.
    escalated: bool = field(default=False, compare=False)

    def describe(self, catalog: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        """What the model is told about this option: names, counts, and price.

        Ids are deliberately absent from the roster: the model picks a candidate,
        it does not get to name a creature or a count back at us.
        """

        return {
            "id": self.candidate_id,
            "premise": self.premise,
            "roster": roster_summary(self.roster, catalog),
            "difficulty": self.verdict.difficulty,
            "xp": self.verdict.xp,
            "trimmed": self.trimmed,
            "escalated": self.escalated,
        }


def roster_summary(
    roster: Sequence[Mapping[str, Any]],
    catalog: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """The same roster in the words a table would use: name, count, CR."""

    summary: list[dict[str, Any]] = []
    for entry in roster:
        creature_id = str(entry.get("creature_id") or "")
        record = catalog.get(creature_id) or {}
        summary.append({
            "name": str(record.get("name") or creature_id),
            "cr": str(record.get("cr") or ""),
            "count": int(entry.get("count", 1)),
        })
    return summary


def roster_candidates(
    table: EncounterTable,
    budget: EncounterBudget,
    levels: Sequence[int],
    catalog: Mapping[str, Mapping[str, Any]],
    environment: str,
    tier: str,
    rng: Any,
    *,
    limit: int = DEFAULT_CANDIDATES,
    attempts: int = DEFAULT_ATTEMPTS,
    avoid: Sequence[tuple[tuple[str, int], ...]] = (),
) -> tuple[EncounterCandidate, ...]:
    """Up to ``limit`` distinct, runnable encounters from one table slice.

    ``avoid`` is the rhythm gate's memory: rosters this party has met lately.
    A repeated row is offered only in its authored escalation -- "the pack has
    a leader" -- and never escalated twice; a row with no escalation is skipped.
    The alternative, meeting the same wolves a fourth time because the dice say
    so, is the exact thing the anti-grind list exists to stop.
    """

    wanted = max(1, int(limit))
    found: list[EncounterCandidate] = []
    seen: set[tuple[tuple[str, int], ...]] = set()
    avoided = {_key(signature) for signature in avoid}
    for _ in range(max(1, int(attempts))):
        if len(found) >= wanted:
            break
        sampled = sample_encounter(
            table, budget, levels, catalog, environment, tier, rng,
        )
        if sampled.over_budget or sampled.verdict.blocked:
            continue
        signature = _key(_signature(sampled.roster))
        escalated = False
        if signature in avoided:
            if sampled.row is None:
                continue
            upgraded = sample_escalation(
                sampled.row, budget, levels, catalog, environment, tier, rng,
            )
            if upgraded is None or upgraded.over_budget or upgraded.verdict.blocked:
                continue
            signature = _key(_signature(upgraded.roster))
            if signature in avoided:
                # 升级只升一级：连续命中不再套娃，否则会滚成无限生成器。
                continue
            sampled = upgraded
            escalated = True
        # 同样的人同样的只数就是同一场遭遇：前因不同也不重复给，否则模型会在
        # 三条几乎一样的选项里做一个没有意义的选择。
        if signature in seen:
            continue
        seen.add(signature)
        found.append(EncounterCandidate(
            candidate_id=f"{environment}/{tier}#{len(found) + 1}",
            environment=environment,
            tier=tier,
            premise=sampled.premise,
            roster=sampled.roster,
            verdict=sampled.verdict,
            trimmed=sampled.trimmed,
            escalated=escalated,
        ))
    if not found:
        # 这一格掷不出任何打得起来的遭遇。如实报错，而不是放宽预算再试。
        raise EncounterCandidateError(
            f"{environment}/{tier} offered no encounter this party can meet"
        )
    return tuple(found)


def _signature(
    roster: Sequence[Mapping[str, Any]],
) -> tuple[tuple[str, int], ...]:
    return tuple(sorted(
        (str(entry["creature_id"]), int(entry["count"])) for entry in roster
    ))


def _key(signature: Any) -> tuple[tuple[str, int], ...]:
    """Accept both the sampler's tuples and the JSON-shaped pairs of a save."""

    return tuple(sorted(
        (str(pair[0]), int(pair[1]))
        for pair in signature
        if isinstance(pair, (list, tuple)) and len(pair) == 2
    ))


__all__ = [
    "DEFAULT_ATTEMPTS",
    "DEFAULT_CANDIDATES",
    "EncounterCandidate",
    "EncounterCandidateError",
    "roster_candidates",
    "roster_summary",
]
