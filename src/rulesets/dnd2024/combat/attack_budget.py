"""How many attacks one Attack action pays for, and which weapon may spend them.

Thirsting Blade is not Extra Attack.  The SRD grants it "for your pact weapon
only", so the action's allowance has two parts: a share any weapon may spend
(the class table's number) and a share only the bonded weapon may spend
(``pact_weapon_attacks`` minus that number).  Devouring Blade raises the second
share; it never adds to the first, which is why the two declarations resolve to
the largest value rather than to a sum.

Two counters carry that split through the economy: ``attacks_remaining`` keeps
its old meaning ("you may still attack") and ``pact_attacks_remaining`` records
how many of those are bonded-weapon only.  Spending the unrestricted share first
is what makes the restriction visible in both directions -- after the bonded
weapon has attacked, the attacks left in the action stay bonded-only, and an
attack made with another weapon first has already used the one attack the class
table grants.  The stricter half of that reading (a dagger first, then the pact
weapon) is a deliberate choice, not a discovery: the alternative would let a
warlock with no Extra Attack make two attacks by naming the weapons in the other
order.

This module is arithmetic only.  The engine opens the budget, the reducer books
it and validation refuses early, but all three ask the same functions here: a
second copy of this rule is how "the sheet says two, the engine allows one"
happens.
"""

from __future__ import annotations

from typing import Any, Mapping, Protocol

from ..features.attack_declarations import PACT_WEAPON_ATTACKS_KEY

#: Actor kinds whose attacks come from a character sheet.  Enemies carry stat
#: blocks, so their Multiattack total is stated by the block and never derived.
SHEET_KINDS = frozenset({"player", "companion"})


class PactAttackFeatures(Protocol):
    def max_feature_value_source(
        self, character: Mapping[str, Any] | None, key: str, default: int = 0,
    ) -> tuple[int, str]: ...


def attack_budget(
    features: PactAttackFeatures,
    character: Mapping[str, Any] | None,
    weapon: Mapping[str, Any] | None,
    class_attacks: int,
    *,
    kind: str = "player",
) -> tuple[int, int]:
    """``(total, pact_only)`` for one Attack action made with ``weapon``.

    ``class_attacks`` is what the class tables grant -- the caller's own
    ``attacks_per_action`` read, unchanged.  ``pact_only`` is the part of the
    total that only the bonded weapon may spend, so passing a weapon that is not
    bonded in returns ``(class_attacks, 0)`` and leaves every existing character
    exactly where it was.
    """

    total = max(int(class_attacks or 0), 1)
    if kind not in SHEET_KINDS or not (weapon or {}).get("pact_weapon"):
        return total, 0
    pact, _source = features.max_feature_value_source(
        character, PACT_WEAPON_ATTACKS_KEY, 0,
    )
    pact = int(pact or 0)
    if pact <= total:
        # Extra Attack from any class already covers it; RAW never stacks, so
        # the larger number wins and nothing becomes bonded-only.
        return total, 0
    return pact, pact - total


def starts_new_attack_budget(
    economy: Mapping[str, Any], resource: str,
) -> bool:
    """Whether an attack paid with this pool opens a fresh Attack action budget.

    True unless ``action`` is paying and the previous Attack action still has
    attacks left.  ``surge_action`` is a separate action (Action Surge), so it
    always opens a new budget instead of spending the old one's remainder --
    even when that remainder is still there (and bonded-weapon only).
    """

    return str(resource) != "action" or int(economy.get("attacks_remaining", 0) or 0) <= 0


def open_attack_budget(
    total: int, pact_only: int, *, pact_weapon: bool,
) -> tuple[int, int]:
    """The two counters after the attack that *opens* the Attack action.

    Opening spends one attack, and it spends the unrestricted share first for
    the same reason :func:`spend_attack_budget` does.
    """

    total = max(int(total or 0), 1)
    pact_only = min(max(int(pact_only or 0), 0), total)
    unrestricted = total - pact_only
    if pact_weapon and unrestricted <= 0:
        pact_only -= 1
    else:
        unrestricted -= 1
    return max(unrestricted, 0) + max(pact_only, 0), max(pact_only, 0)


def spend_attack_budget(
    economy: Mapping[str, Any], *, pact_weapon: bool,
) -> tuple[int, int] | None:
    """``(attacks_remaining, pact_attacks_remaining)`` after one more attack.

    ``None`` means this attack may not be paid from the action's budget: either
    nothing is left, or everything left belongs to the bonded weapon and this
    attack uses another one.  The caller owns the sentence the player reads --
    "the action is spent" and "these attacks are for your pact weapon only" are
    two different mistakes.
    """

    remaining = int(economy.get("attacks_remaining", 0) or 0)
    if remaining <= 0:
        return None
    pact_only = min(
        max(int(economy.get("pact_attacks_remaining", 0) or 0), 0), remaining,
    )
    unrestricted = remaining - pact_only
    if pact_weapon:
        if unrestricted > 0:
            unrestricted -= 1
        elif pact_only > 0:
            pact_only -= 1
        else:  # pragma: no cover - unreachable while remaining > 0
            return None
    else:
        if unrestricted <= 0:
            return None
        unrestricted -= 1
    return unrestricted + pact_only, pact_only
