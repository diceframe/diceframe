"""Stat block → engine facts, derived once at load instead of in every reader.

A catalog record states what the creature *is* (``speeds``, abilities, traits).
The engine reads what it *spends* (one movement number, one initiative
modifier). Those are not the same shape, and the gap has to be closed somewhere
with an explicit rule — closing it silently, with a default, is how a wolf's 40
feet became 30.

Kept in its own module because ``resolution.py`` is a size hotspot: the
derivation is a small, testable surface that should not compete with combat
resolution for room.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.dnd2024.character.builder import ability_modifier
from .primitives import trait_ids

__all__ = [
    "action_is_kind", "actions_of_kind", "attack_label", "initiative_modifier",
    "movement_budget", "movement_mode", "with_climb_speed",
]


def movement_budget(speeds: Any) -> int:
    """One number for "how far can this creature go in a turn".

    Flight counts as another kind of walking: the map has no vertical axis and
    no per-tile medium, so flying produces no third kind of movement — it just
    means faster legs. ``max(walk, fly)`` therefore keeps a fast flier fast
    (bat: 30, not the 5 it would get if it were pinned to the ground) while a
    slow flier is not penalised for having one (budget is a ceiling, not an
    average).

    **Climb, swim and burrow deliberately do not participate.** They describe
    "this terrain is cheap for me", and the map does not yet know which tile is
    a wall, water or earth. Feeding them into ``max`` would let a snake with
    climb 30 run 30 feet across a flat floor — not a compensation, an invented
    speed. Water-dwellers read slow until the map can express medium; that is
    the honest failure.
    """

    speeds = speeds if isinstance(speeds, Mapping) else {}
    walk = int(speeds.get("walk", 0) or 0)
    fly = int(speeds.get("fly", 0) or 0)
    return max(walk, fly)


def movement_mode(speeds: Any) -> str:
    """Which speed actually funds the budget above.

    ``movement_budget`` returns ``max(walk, fly)``, so exactly one of the two
    pays for a turn's movement: flight when it is at least as fast as walking
    (a creature with no fly speed flies nowhere), walking otherwise.  Ties go
    to flight because a creature that *can* fly does not walk through mud.  This
    is the missing half of that decision — and it is a function of the same two
    numbers, not a new field, because the battle map still has no vertical axis
    (see ``movement_budget``).

    Difficult terrain charges the walk, and the charge has to be billed against
    the speed that paid the budget: a creature cannot spend fly-speed movement
    and be priced at the walking rate.  That is why this lives here, next to the
    budget, and not in the terrain module.
    """

    speeds = speeds if isinstance(speeds, Mapping) else {}
    fly = int(speeds.get("fly", 0) or 0)
    walk = int(speeds.get("walk", 0) or 0)
    return "fly" if fly > 0 and fly >= walk else "walk"


def initiative_modifier(raw: Mapping[str, Any]) -> int:
    """Explicit value wins; otherwise it is the Dexterity modifier.

    Catalog records carry abilities but no ``initiative_modifier``, and the old
    default of 0 quietly flattened three monsters' initiative to +0. Deriving it
    is right rather than demanding a new content field: Dexterity is the fact,
    the modifier is a function of it, and two copies of a function eventually
    disagree. An explicit value still wins, so non-Dexterity bonuses (Alert and
    friends) need no rule change.
    """

    explicit = raw.get("initiative_modifier")
    if explicit is not None:
        return int(explicit or 0)
    dex = (raw.get("abilities") or {}).get("dex")
    return ability_modifier(int(dex)) if isinstance(dex, int) else 0


def with_climb_speed(
    speeds: dict[str, Any], traits: Any,
) -> dict[str, Any]:
    """S0-MM3d: Spider Climb means climbing costs no extra movement.

    The engine's only expression of that fact is a climb speed equal to the
    walking speed, so it is derived here — once, at load — instead of in every
    reader.  A stat block that prints its own climb speed keeps it.

    Note this is currently carried, not spent: the engine charges nothing extra
    for climbing, so the derived value changes no number. It exists so the
    fact survives to the day terrain starts costing something.
    """

    if "spider_climb" not in trait_ids(traits):
        return speeds
    if not int(speeds.get("climb", 0) or 0):
        speeds["climb"] = int(speeds.get("walk", 30) or 30)
    return speeds


def attack_label(labels: Mapping[str, Any], attack_id: str) -> str:
    """The label for an attack, indexed the way the catalog names it.

    The catalog suffixes the id with the instance (``scimitar-0``) to tell two
    identical weapons on one creature apart; the suffix is not part of the name,
    so one ``scimitar`` label has to serve ``-0`` and ``-1``. An exact hit wins,
    so two real labels would not be shadowed by the base name.
    """

    exact = labels.get(attack_id)
    if exact:
        return str(exact)
    base, _, suffix = attack_id.rpartition("-")
    if base and suffix.isdigit():
        return str(labels.get(base) or "")
    return ""


def action_is_kind(action: Any, kind: str) -> bool:
    """Whether one stat-block action record declares ``kind``."""

    return isinstance(action, dict) and action.get("kind") == str(kind or "")


def actions_of_kind(actor: Mapping[str, Any], kind: str) -> list[dict[str, Any]]:
    """Return declared stat-block action records matching ``kind``."""

    return [
        action for action in (actor.get("actions") or ())
        if action_is_kind(action, kind)
    ]

