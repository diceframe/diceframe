"""RT (Rogue Trader) rule layer: d100 roll-under with margin-based degrees of success.

RT core tests mirror the ffg_d100 engine semantics verified against the RT
Core Rulebook (1.4 errata) and ported from AiChatTrpg's golden samples
(ruleset 9497d9df): roll under the target, DoS = floor(margin / 10), tier
bands by DoS/DoF counts. Codes reuse the engine's ranked verdict vocabulary —
rank comparisons never depend on the producing vocabulary (check_verdict RANK)
— while RT display labels are declared by the resolver (ADR-0015: labels never
decide mechanics; the RT vertical runs English).

Mapping (margin bands -> engine codes):
    DoS >= 3            -> CRITICAL_SUCCESS   "Critical success"
    DoS == 2            -> EXTREME_SUCCESS    "Greater success"
    DoS == 1            -> HARD_SUCCESS       "Success"
    roll <= target      -> REGULAR_SUCCESS    "Marginal success"
    DoF >= 3            -> CRITICAL_FAILURE   "Greater failure"
    else                -> FAILURE            "Failure"

An untrained ADVANCED skill (trained=0, basic=0) is a pre-check gate, not a
verdict code — the resolver refuses the attempt before rolling.

The difficulty ladder is data: the template's ``check_mechanic.rt_ladder``
declares rung -> modifier (routine +20 … very_hard −30). Fate: +10 before the
roll (``fate_bonus`` folds into the target) and/or +1 DoS after (``fate_dos``
passes through ``extra_dos``); DoS bands are checked before DoF, so fate can
convert a miss — the resolver warns when it does.

Deep mechanics (cumulative crit lookup by type × location, dosemeter
threshold chains, psychic phenomena/perils) land here or in a
ruleset-runtime plugin as the RT vertical deepens.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.engine import check_verdict
from src.engine.check_verdict import (
    CRITICAL_FAILURE,
    CRITICAL_SUCCESS,
    EXTREME_SUCCESS,
    FAILURE,
    HARD_SUCCESS,
    REGULAR_SUCCESS,
)
from src.engine.dice_rng import DiceResult, roll

#: RT display labels per code (EN-first per the RT vertical ruling).
RT_VERDICT_LABELS: dict[str, str] = {
    CRITICAL_SUCCESS: "Critical success",
    EXTREME_SUCCESS: "Greater success",
    HARD_SUCCESS: "Success",
    REGULAR_SUCCESS: "Marginal success",
    CRITICAL_FAILURE: "Greater failure",
    FAILURE: "Failure",
}


def _normalize_rung(raw: Any) -> str:
    """\"Very Hard (−30)\" -> \"very_hard\"; collapse spaces/underscores/hyphens."""
    import re

    text = re.sub(r"\(.*?\)", " ", str(raw or ""))
    text = text.strip().lower()
    return re.sub(r"[_\s]+", "_", text).strip("_")


def rt_ladder(rule: Any) -> dict[str, int]:
    """Template-declared RT difficulty ladder (rung -> modifier), or {}."""
    mechanic = getattr(rule, "check_mechanic", None) if rule is not None else None
    if not isinstance(mechanic, Mapping):
        return {}
    declared = mechanic.get("rt_ladder")
    if not isinstance(declared, Mapping):
        return {}
    out: dict[str, int] = {}
    for key, value in declared.items():
        try:
            out[_normalize_rung(key)] = int(value)
        except (TypeError, ValueError):
            continue
    return out


def rt_difficulty_modifier(rule: Any, rung: Any) -> int:
    """Ladder modifier for a difficulty rung; unknown rungs fold to +0."""
    key = _normalize_rung(rung)
    if not key:
        return 0
    return int(rt_ladder(rule).get(key, 0))


def rt_dos(roll_value: int, target: int) -> int:
    """Degrees of success: floor(margin / 10), never negative."""
    return max(int(target) - int(roll_value), 0) // 10


def rt_dof(roll_value: int, target: int) -> int:
    """Degrees of failure: floor(miss / 10), never negative."""
    return max(int(roll_value) - int(target), 0) // 10


def rt_verdict_code(roll_value: int, target: int, extra_dos: int = 0) -> str:
    """RT margin bands -> ranked verdict code.

    ``extra_dos`` carries assistance DoS (+1 per assistant on success) and
    fate DoS (+1 per spent point after the roll). DoS bands are checked
    before DoF — mirroring the compiled universal_test result axis — so fate
    can convert a missed roll into a pass.
    """
    target = max(1, min(99, int(target)))
    roll_value = max(1, min(100, int(roll_value)))
    dos = rt_dos(roll_value, target) + max(0, int(extra_dos))
    dof = rt_dof(roll_value, target)
    if dos >= 3:
        return CRITICAL_SUCCESS
    if dos >= 2:
        return EXTREME_SUCCESS
    if dos >= 1:
        return HARD_SUCCESS
    if roll_value <= target:
        return REGULAR_SUCCESS
    if dof >= 3:
        return CRITICAL_FAILURE
    return FAILURE


def rt_label(code: Any, _language: Any = None) -> str:
    """RT display label for a verdict code; unknown codes render empty."""
    return RT_VERDICT_LABELS.get(check_verdict.normalize(code), "")


def rt_check(target: int) -> tuple[DiceResult, str]:
    """One RT d100 core test — mirrors dice_rules_coc.check_coc's shape."""
    target = max(1, min(99, int(target)))
    result = roll("d100")
    verdict = rt_verdict_code(result.natural, target)
    result.is_critical = check_verdict.is_critical(verdict)
    result.is_fumble = check_verdict.is_fumble(verdict)
    return result, verdict


def rt_opposed_outcome(actor_dos: int, opponent_dos: int) -> str:
    """RT opposed tests: higher DoS wins; equal DoS is a stalemate.

    (Tie-breakers beyond stalemate — re-roll, higher characteristic — are a
    refinement once the opposed IR vocabulary is replayed against the book.)
    """
    if int(actor_dos) > int(opponent_dos):
        return "win"
    if int(actor_dos) < int(opponent_dos):
        return "loss"
    return "stalemate"
