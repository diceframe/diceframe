"""S2: encounter difficulty as a number, not a label.

The SRD gives a budget **per character** per level, in three tiers. That is the
whole rule: budget = sum over characters, and a roster is "how much of that
budget does it spend". Two consequences worth stating, because both are easy to
get wrong:

* Party size is a **sum**, not a lookup dimension. A mixed-level party
  (3/3/3/5) is not "four 3rd-level characters", and the difference matters.
* Creature XP comes from the catalog when it is there, from the CR table when it
  is not (encounter presets inline their enemies and carry only ``cr``), and
  from ``zero_cr_xp`` for CR 0 -- whose printed XP is 0, which would make ten
  mastiffs look free.

Nothing here decides whether a fight may happen; that policy lives at the call
sites (S4 wires it into ``combat.start``). This module only answers questions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

#: Budget tiers, in ascending order.
TIERS = ("low", "moderate", "high")
#: ``beyond`` is not a tier: it is "more than the high budget", which the SRD
#: leaves open-ended. Naming it is what lets callers refuse instead of guessing.
DIFFICULTIES = ("low", "moderate", "high", "beyond")

#: What a designer's label is supposed to mean, in budget terms.
#:
#: Preset ``difficulty`` is a word someone typed about intent; the tier is what
#: the numbers say. Keeping the two vocabularies apart is deliberate -- a
#: preview reports both and never translates one into the other -- but an audit
#: still needs a stated convention to call a label a lie. That convention is
#: this table, and only this table: the tier words are not labels, so a preset
#: written as ``"low"`` is a vocabulary error rather than an accepted alias.
LABEL_TIERS: Mapping[str, str] = {
    "story": "low",
    "standard": "moderate",
    "challenging": "high",
    "lethal": "beyond",
}


def tier_for_label(label: str) -> str:
    """The tier a declared label stands for, or ``""`` for an unknown word."""

    return LABEL_TIERS.get(str(label or "").strip(), "")

#: CR is written as a label ("1/8"), not a number, and 0.125 compares fine.
_CR_ALIASES = {"0.0": "0", "0.125": "1/8", "0.25": "1/4", "0.5": "1/2"}


class EncounterBudgetError(ValueError):
    """The budget table or the question asked of it is unusable."""


@dataclass(frozen=True)
class Guards:
    """The thresholds that turn "hard" into "do not". Data, not code."""

    multiple_of_high: float
    cr_above_party_max: int
    enemies_per_character: float
    cr_above_party_average: int


@dataclass(frozen=True)
class EncounterBudget:
    """The SRD encounter-building table, plus the guards that use it."""

    per_character: Mapping[int, Mapping[str, int]]
    cr_to_xp: Mapping[str, int]
    zero_cr_xp: int
    guards: Guards

    @classmethod
    def from_entity(cls, payload: Mapping[str, Any]) -> "EncounterBudget":
        """Build from the content entity, failing closed on anything unexpected."""

        if str(payload.get("kind") or "") != "encounter_budget":
            raise EncounterBudgetError("entity is not an encounter budget")
        raw_rows = payload.get("per_character")
        if not isinstance(raw_rows, list) or len(raw_rows) != 20:
            raise EncounterBudgetError("encounter budget must list exactly 20 levels")
        rows: dict[int, dict[str, int]] = {}
        for raw in raw_rows:
            if not isinstance(raw, dict):
                raise EncounterBudgetError("encounter budget level must be an object")
            level = raw.get("level")
            if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 20:
                raise EncounterBudgetError(f"encounter budget level is invalid: {level!r}")
            if level in rows:
                raise EncounterBudgetError(f"encounter budget repeats level {level}")
            tier_xp: dict[str, int] = {}
            for tier in TIERS:
                value = raw.get(tier)
                if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                    raise EncounterBudgetError(
                        f"encounter budget level {level} {tier} must be a positive integer"
                    )
                tier_xp[tier] = value
            if not tier_xp["low"] < tier_xp["moderate"] < tier_xp["high"]:
                raise EncounterBudgetError(
                    f"encounter budget level {level} tiers must ascend"
                )
            rows[level] = tier_xp
        if sorted(rows) != list(range(1, 21)):
            raise EncounterBudgetError("encounter budget must cover levels 1 to 20 once each")

        raw_cr = payload.get("cr_to_xp")
        if not isinstance(raw_cr, dict) or not raw_cr:
            raise EncounterBudgetError("encounter budget has no cr_to_xp table")
        cr_to_xp: dict[str, int] = {}
        for key, value in raw_cr.items():
            cr_key = normalize_cr(key)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise EncounterBudgetError(f"cr_to_xp[{key!r}] must be a positive integer")
            cr_to_xp[cr_key] = value

        zero_cr_xp = payload.get("zero_cr_xp", 10)
        if isinstance(zero_cr_xp, bool) or not isinstance(zero_cr_xp, int) or zero_cr_xp <= 0:
            raise EncounterBudgetError("zero_cr_xp must be a positive integer")

        raw_guards = payload.get("guards")
        if not isinstance(raw_guards, dict):
            raise EncounterBudgetError("encounter budget has no guards")
        hard = raw_guards.get("hard")
        warn = raw_guards.get("warn")
        if not isinstance(hard, dict) or not isinstance(warn, dict):
            raise EncounterBudgetError("encounter budget guards are incomplete")
        guards = Guards(
            multiple_of_high=float(_positive_number(hard.get("multiple_of_high"), "multiple_of_high")),
            cr_above_party_max=int(_positive_number(hard.get("cr_above_party_max"), "cr_above_party_max")),
            enemies_per_character=float(_positive_number(warn.get("enemies_per_character"), "enemies_per_character")),
            cr_above_party_average=int(_positive_number(warn.get("cr_above_party_average"), "cr_above_party_average")),
        )
        return cls(
            per_character=rows, cr_to_xp=cr_to_xp,
            zero_cr_xp=zero_cr_xp, guards=guards,
        )

    # -- budgets -----------------------------------------------------------

    def per_character_xp(self, level: int, tier: str) -> int:
        if tier not in TIERS:
            raise EncounterBudgetError(f"unknown budget tier: {tier!r}")
        row = self.per_character.get(int(level))
        if row is None:
            raise EncounterBudgetError(f"no budget for level {level}")
        return row[tier]

    def party_budget(self, levels: Iterable[int], tier: str) -> int:
        """Sum of each character's budget. Party size is never a lookup key."""

        values = [int(level) for level in levels]
        if not values:
            raise EncounterBudgetError("party has no characters")
        return sum(self.per_character_xp(level, tier) for level in values)

    def xp_for_cr(self, cr: Any) -> int:
        key = normalize_cr(cr)
        value = self.cr_to_xp.get(key)
        if value is None:
            raise EncounterBudgetError(f"no XP value for CR {cr!r}")
        return value

    def thresholds(self, levels: Iterable[int]) -> dict[str, int]:
        return {tier: self.party_budget(levels, tier) for tier in TIERS}


def party_budget(budget: EncounterBudget, levels: Iterable[int], tier: str) -> int:
    """Module-level form of :meth:`EncounterBudget.party_budget`.

    Kept so call sites (and tests) can pass a table around as data without
    caring whether the budget object is a dataclass or a plain mapping.
    """

    return budget.party_budget(levels, tier)


def _positive_number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise EncounterBudgetError(f"{field} must be a positive number")
    return float(value)


def normalize_cr(cr: Any) -> str:
    """CR labels arrive as ``"1/4"``, ``0.25`` or ``1``; compare them as one."""

    if isinstance(cr, bool):
        raise EncounterBudgetError("CR must not be a boolean")
    if isinstance(cr, (int, float)):
        text = f"{float(cr):g}"
    else:
        text = str(cr or "").strip()
    if not text:
        raise EncounterBudgetError("creature has no CR")
    if text in _CR_ALIASES:
        return _CR_ALIASES[text]
    if text.replace(".", "", 1).isdigit():
        # "3" and "3.0" are the same CR; drop the trailing zero.
        number = float(text)
        if number.is_integer():
            return str(int(number))
        return _CR_ALIASES.get(f"{number:g}", f"{number:g}")
    return text


def cr_value(cr: Any) -> float:
    """Numeric CR, for the guards that compare a creature against party level."""

    key = normalize_cr(cr)
    if "/" in key:
        numerator, denominator = key.split("/", 1)
        try:
            return int(numerator) / int(denominator)
        except (ValueError, ZeroDivisionError) as exc:
            raise EncounterBudgetError(f"CR is not a fraction: {cr!r}") from exc
    try:
        return float(key)
    except ValueError as exc:
        raise EncounterBudgetError(f"CR is not numeric: {cr!r}") from exc


def creature_xp(creature: Mapping[str, Any], budget: EncounterBudget) -> int:
    """CR table first, a bare ``xp`` second, ``zero_cr_xp`` for the free ones.

    The order matters. A catalog record carries both and they agree, but an
    inline stat block's ``xp`` is written by whoever wrote the block -- the same
    caller that wrote its ``hp``. Pricing that first meant a roster could walk
    through the budget gate by declaring ``"xp": 1`` next to a real CR, which is
    exactly the "arrived by accident" case the gate exists for. CR is the field
    the rules price by, so it decides whenever it is usable.

    A creature with neither a known ``cr`` nor a positive ``xp`` is an error
    rather than a zero: pricing it at 0 would quietly make a dragon free.
    """

    cr = creature.get("cr")
    if cr is not None and str(cr).strip() != "":
        return budget.xp_for_cr(cr) or budget.zero_cr_xp
    raw_xp = creature.get("xp")
    if isinstance(raw_xp, int) and not isinstance(raw_xp, bool) and raw_xp > 0:
        return raw_xp
    raise EncounterBudgetError(
        f"creature {creature.get('id') or creature.get('name') or '?'} has no xp or cr"
    )


# ---------------------------------------------------------------------------
# Rosters
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Verdict:
    """What a roster costs this party, and whether it should be allowed.

    ``blocked`` is the hard answer ("do not run this"); ``reasons`` carries the
    human-readable wording so callers never re-derive it from numbers -- two
    copies of one sentence drift.
    """

    difficulty: str
    xp: int
    thresholds: Mapping[str, int]
    blocked: bool
    reasons: tuple[str, ...]


def _roster_creatures(
    roster: Sequence[Mapping[str, Any]],
    catalog: Mapping[str, Mapping[str, Any]] | None,
) -> list[tuple[Mapping[str, Any], int]]:
    """Resolve each roster entry to (creature record, count)."""

    resolved: list[tuple[Mapping[str, Any], int]] = []
    for entry in roster:
        if not isinstance(entry, Mapping):
            raise EncounterBudgetError("roster entry must be an object")
        count = entry.get("count", 1)
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise EncounterBudgetError(f"roster count is invalid: {count!r}")
        # 只有显式的 ``creature_id`` 才是"去图鉴查"。``id`` 在预设里是**实例 id**
        # （``goblin-warrior-1``），拿它查目录会静默查空或查错。
        creature_id = entry.get("creature_id")
        if creature_id:
            if catalog is None:
                raise EncounterBudgetError(
                    f"roster names creature {creature_id!r} but no catalog was given"
                )
            record = catalog.get(str(creature_id))
            if record is None:
                raise EncounterBudgetError(f"unknown creature: {creature_id!r}")
            resolved.append((record, count))
            continue
        # Inline stat blocks (encounter presets) carry cr but no xp.
        resolved.append((entry, count))
    return resolved


def roster_xp(
    roster: Sequence[Mapping[str, Any]],
    budget: EncounterBudget,
    catalog: Mapping[str, Mapping[str, Any]] | None = None,
) -> int:
    total = 0
    for creature, count in _roster_creatures(roster, catalog):
        total += creature_xp(creature, budget) * count
    return total


def difficulty_of(xp: int, thresholds: Mapping[str, int]) -> str:
    """Which tier the spend lands in. ``beyond`` is anything over the high tier."""

    if xp <= int(thresholds["low"]):
        return "low"
    if xp <= int(thresholds["moderate"]):
        return "moderate"
    if xp <= int(thresholds["high"]):
        return "high"
    return "beyond"


def verdict_of(
    roster: Sequence[Mapping[str, Any]],
    levels: Sequence[int],
    budget: EncounterBudget,
    catalog: Mapping[str, Mapping[str, Any]] | None = None,
) -> Verdict:
    """Price a roster against a party, and say whether it may run at all."""

    if not levels:
        raise EncounterBudgetError("party has no characters")
    creatures = _roster_creatures(roster, catalog)
    xp = sum(creature_xp(creature, budget) * count for creature, count in creatures)
    thresholds = budget.thresholds(levels)
    difficulty = difficulty_of(xp, thresholds)

    reasons: list[str] = []
    blocked = False
    if xp > thresholds["high"] * budget.guards.multiple_of_high:
        blocked = True
        reasons.append(
            f"{xp} XP is more than {budget.guards.multiple_of_high:g}x the high budget "
            f"({thresholds['high']})"
        )

    highest_level = max(int(level) for level in levels)
    average_level = sum(int(level) for level in levels) / len(levels)
    most_dangerous = max(
        (cr_value(creature.get("cr")) for creature, _count in creatures),
        default=0.0,
    )
    if most_dangerous > highest_level + budget.guards.cr_above_party_max:
        blocked = True
        reasons.append(
            f"a CR {most_dangerous:g} creature is more than "
            f"{budget.guards.cr_above_party_max} above the party's highest level "
            f"({highest_level})"
        )

    enemy_count = sum(count for _creature, count in creatures)
    if enemy_count > budget.guards.enemies_per_character * len(levels):
        reasons.append(
            f"{enemy_count} enemies against {len(levels)} characters: "
            "action economy, not damage, becomes the threat"
        )
    if most_dangerous > average_level + budget.guards.cr_above_party_average:
        reasons.append(
            f"a CR {most_dangerous:g} creature is more than "
            f"{budget.guards.cr_above_party_average} above the party's average level "
            f"({average_level:g})"
        )

    return Verdict(
        difficulty=difficulty, xp=xp, thresholds=thresholds,
        blocked=blocked, reasons=tuple(reasons),
    )


def party_levels_from_instance(instance: Any) -> tuple[int, ...]:
    """Every character's level, summed across classes.

    The builder only allows one class today, so summing and taking the first
    class agree. Summing is the correct rule and costs nothing; taking the first
    would silently be wrong the day multiclassing lands (which is exactly the
    shape of bug ``advancement_access._level`` carries).
    """

    levels: list[int] = []
    for player in (getattr(instance, "players", {}) or {}).values():
        sheet = player.get("character_sheet") if isinstance(player, dict) else None
        sheet = sheet if isinstance(sheet, dict) else {}
        canonical = sheet.get("ruleset_character")
        canonical = canonical if isinstance(canonical, dict) else sheet
        raw_build = canonical.get("build") if isinstance(canonical, dict) else None
        build: dict[str, Any] = raw_build if isinstance(raw_build, dict) else {}
        class_levels = build.get("class_levels")
        total = 0
        if isinstance(class_levels, list):
            for row in class_levels:
                if isinstance(row, dict):
                    total += _safe_level(row.get("level"))
        if total == 0:
            total = _safe_level(build.get("level") or canonical.get("level"))
        levels.append(max(1, min(20, total)))
    return tuple(levels)


def _safe_level(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
