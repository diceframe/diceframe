"""Where a price becomes a decision.

Pricing (``budget.verdict_of``) answers "what does this roster cost". Deciding
is a separate question, and the only two things a call site needs are:

* **may it start at all** -- the two hard guards, never the tier;
* **can it be priced** -- and "no" is not the same answer as "cheap".

That second point is the reason this module exists. A roster holding one
creature nobody can price is not a roster of the rest plus a discount: skipping
the unknown one would quietly make a dragon free. So an incompletely priced
roster yields **no verdict** and names what it could not price, and each caller
decides what to do with that -- ``combat.start`` refuses it for AI-authored
encounters (we own that path, so we can demand a CR) and allows it for
hand-written sandbox stat blocks, where the GM is the price.

Nothing here re-implements a rule. ``verdict_of`` still computes every number;
this module only resolves creatures and refuses to guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .budget import (
    EncounterBudget,
    EncounterBudgetError,
    Verdict,
    normalize_cr,
    party_levels_from_instance,
    verdict_of,
)
from .loading import load_budget, monster_records
from .tables import attack_mean_damage


@dataclass(frozen=True)
class GateResult:
    """A roster's verdict, or the reason there is no verdict.

    ``verdict is None`` means "not priced", which is a different answer from
    "priced and cheap": callers must not read it as a pass.
    """

    verdict: Verdict | None
    unpriced: tuple[str, ...] = ()

    @property
    def blocked(self) -> bool:
        return bool(self.verdict is not None and self.verdict.blocked)

    @property
    def reasons(self) -> tuple[str, ...]:
        return () if self.verdict is None else tuple(self.verdict.reasons)


@dataclass(frozen=True)
class PeerBounds:
    """The widest shape the catalog already ships at one CR.

    This is **not** a difficulty rule and deliberately not a CR table. It is a
    consistency check: a stat block that declares CR 1/8 while carrying 300 hit
    points is not a creature this game would ever price at 25 XP, and a model
    can produce exactly that. Bounds come from our own CC-BY catalog, so no
    third-party table is reproduced and the bounds move as the catalog grows.
    """

    max_hp: int
    max_armor_class: int
    max_attack_bonus: int
    max_average_damage: float


def peer_bounds(
    catalog: Mapping[str, Mapping[str, Any]], cr: Any,
) -> PeerBounds | None:
    """Widest catalog creature at this CR, or ``None`` when we have no sample.

    No sample means no bound. Inventing one for CR 12 from a catalog that stops
    at CR 5 would reject legitimate creatures, so the check simply abstains.
    """

    key = normalize_cr(cr)
    found = False
    max_hp = 0
    max_armor_class = 0
    max_attack_bonus = 0
    max_average_damage = 0.0
    for record in catalog.values():
        if not isinstance(record, Mapping):
            continue
        try:
            if normalize_cr(record.get("cr")) != key:
                continue
        except EncounterBudgetError:
            continue
        found = True
        max_hp = max(max_hp, _positive_int(record.get("hp")))
        max_armor_class = max(max_armor_class, _positive_int(record.get("armor_class")))
        for attack in record.get("attacks") or []:
            if not isinstance(attack, Mapping):
                continue
            max_attack_bonus = max(
                max_attack_bonus, _positive_int(attack.get("attack_bonus")),
            )
            max_average_damage = max(
                max_average_damage, _damage_average(attack.get("damage")),
            )
    if not found:
        return None
    return PeerBounds(
        max_hp=max_hp, max_armor_class=max_armor_class,
        max_attack_bonus=max_attack_bonus, max_average_damage=max_average_damage,
    )


@dataclass(frozen=True)
class EncounterPricing:
    """Everything needed to price a roster, resolved once per request."""

    budget: EncounterBudget
    levels: tuple[int, ...]
    catalog: Mapping[str, Mapping[str, Any]]

    @classmethod
    def for_instance(cls, instance: Any, bundle: Any) -> "EncounterPricing":
        return cls(
            budget=load_budget(bundle),
            levels=party_levels_from_instance(instance),
            catalog=monster_records(bundle),
        )

    def price(self, roster: Sequence[Mapping[str, Any]]) -> GateResult:
        priced: list[dict[str, Any]] = []
        unpriced: list[str] = []
        for entry in roster:
            if not isinstance(entry, Mapping):
                raise EncounterBudgetError("roster entry must be an object")
            count = entry.get("count", 1)
            if isinstance(count, bool) or not isinstance(count, int) or count < 1:
                raise EncounterBudgetError(f"roster count is invalid: {count!r}")
            record = self._record(entry)
            if record is None:
                unpriced.append(str(
                    entry.get("creature_id") or entry.get("id")
                    or entry.get("name") or "?"
                ))
                continue
            item = dict(record)
            item["count"] = count
            priced.append(item)
        if unpriced:
            # 部分定价会低估整份 roster，所以"有算不出的"就等于"没有结论"。
            return GateResult(verdict=None, unpriced=tuple(unpriced))
        return GateResult(verdict=verdict_of(priced, self.levels, self.budget))

    def _record(self, entry: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """The record to price, or ``None`` when it cannot be priced.

        "Cannot be priced" covers three shapes that all look alike from here: a
        catalog id we do not have, a creature with no CR at all, and a CR the XP
        table does not know (``2.5``). All three must be reported, never skipped
        -- and none of them may raise, because a malformed CR is a content
        problem, not a reason to fail the whole request with a stack trace.
        """

        creature_id = entry.get("creature_id")
        record = self.catalog.get(str(creature_id)) if creature_id else entry
        if record is None:
            return None
        try:
            self.budget.xp_for_cr(record.get("cr"))
            return record
        except EncounterBudgetError:
            pass
        # 没有可用的 CR 才看 ``xp``。内联 stat block 的 ``xp`` 是写档案的人自己填
        # 的，和它填的 ``hp`` 一样不可信：两者同时在场时按 CR 定价，否则一只怪
        # 只要写 ``xp: 1`` 就能绕开整道预算门（实测 12 只 CR 1/4 因此放行）。
        raw_xp = record.get("xp")
        if isinstance(raw_xp, int) and not isinstance(raw_xp, bool) and raw_xp > 0:
            return record
        return None


def _positive_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _damage_average(damage: Any) -> float:
    """Mean damage of one attack; catalog parts are dicts, AI drafts are strings.

    An unreadable part contributes nothing here: the bounds describe the
    catalog, and a catalog line nobody can read widens nothing. Whether an
    unreadable part may *pass* is the stat block's question, answered by
    ``require_statblock_matches_cr`` with the strict form of the same reading.
    """

    mean = attack_mean_damage(damage)
    return 0.0 if mean is None else mean
