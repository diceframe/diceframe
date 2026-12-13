"""Flanking — the optional rule that turns "an ally is on the other side" into a
payoff on this attack roll.

Three things live here, and the split matters:

* :func:`qualifying_ally_near` is the *shared* predicate.  Sneak Attack already
  had this exact clause ("an ally of the attacker within 5 feet of the target,
  alive and able to help"); flanking needs the same clause.  It is written once
  here and Sneak Attack delegates, because the two would otherwise drift the
  moment someone tightens one of them.
* :func:`flanking_source` is the *decision*: is the rule on for this table, and
  does this particular attack qualify?  It reads the option from instance
  state — never from the intent payload, which a client could set itself.
* :func:`flanking_bonus_rolls` is the ``bonus_die`` payoff: one extra die added
  to the same per-check list Bless uses, so the event shape is unchanged.

Position is a scalar distance in theater mode and a cell position on the grid;
both answer "within 5 feet", neither can answer "on opposite sides".  That is
why ``opposite_sides`` is not a supported value rather than an unimplemented
one — the state model cannot express the predicate at all.
"""

from __future__ import annotations

from typing import Any

from src.rulesets.dnd2024.options import (
    FLANKING_DIE,
    FLANKING_MODE,
    FLANKING_PAYOFF,
    option_values,
)

from .spatial import is_grid

# 与 Sneak Attack 同一份清单：这些状态都蕴含 Incapacitated，而"能帮忙的盟友"
# 不包括倒下的、被定住的、昏迷的。少列一个就会让"麻痹的盟友还能夹击"成立。
INCAPACITATED_CODES = (
    "defeated", "dead", "incapacitated", "paralyzed", "petrified",
    "stunned", "unconscious",
)

FLANKING_ADJACENT_FEET = 5


def qualifying_ally_near(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    target: dict[str, Any], feet: int = FLANKING_ADJACENT_FEET, *,
    positions_required: bool = False,
) -> bool:
    """Whether a living, able ally of ``actor`` stands within ``feet`` of ``target``.

    Every clause is rule text: the ally must be the *attacker's* ally (same
    ``side``), alive, not Incapacitated, and the distance measured is
    ally-to-target — not ally-to-attacker.  The attacker's own distance is the
    caller's business: Sneak Attack does not care, flanking does.

    ``positions_required`` exists because a missing position reads as 0 feet in
    theater mode (``engine._position``), so an unpositioned ally would "measure"
    as adjacent to any target standing near the origin.  Flanking asks for the
    strict answer — its whole claim is a positional fact.  Sneak Attack keeps
    the permissive one on purpose: tightening it here would be a rules change
    smuggled into a refactor, and that difference belongs at the call site
    where a reader can see it.
    """

    actor_side = str(actor.get("side") or "")
    actor_id = str(actor["actor_id"])
    target_id = str(target["actor_id"])
    for row in engine._all_targets(instance, combat):
        ally_id = str(row["actor_id"])
        if ally_id == actor_id or str(row.get("side") or "") != actor_side:
            continue
        if int(row.get("hp", 0) or 0) <= 0:
            continue
        ally = engine._actor_view(instance, combat, ally_id)
        conditions = ally.get("conditions") or {}
        if any(code in conditions for code in INCAPACITATED_CODES):
            continue
        if positions_required and not _positions_known(combat, ally_id, target_id):
            continue
        if engine._distance(combat, ally_id, target_id) <= feet:
            return True
    return False


def flanking_active(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    target: dict[str, Any], *, melee: bool,
    options: dict[str, str | int] | None = None,
) -> bool:
    """Whether this attack roll is flanked right now.

    ``melee`` is answered by the caller from the weapon classification, not here:
    this module must not guess what a profile's ``range`` field means.

    ``options`` lets a caller on a hot path (the preview loop, one row per
    weapon × target) read the option slot once and pass it down; leaving it out
    costs one full state copy per call.
    """

    if not melee:
        return False
    values = options if options is not None else option_values(instance)
    if values[FLANKING_MODE] != "adjacent_ally":
        return False
    actor_id = str(actor.get("actor_id") or "")
    target_id = str(target.get("actor_id") or "")
    if not actor_id or not target_id:
        return False
    if not _positions_known(combat, actor_id, target_id):
        # 没有位置就"什么都不做"，而不是把缺失当成 0 尺：后者会让剧场模式下
        # 每一个攻击都自动夹击，而桌上没人看得出为什么。
        return False
    if engine._distance(combat, actor_id, target_id) > FLANKING_ADJACENT_FEET:
        return False
    return qualifying_ally_near(
        engine, instance, combat, actor, target, positions_required=True,
    )


def flanking_source(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    target: dict[str, Any], *, melee: bool,
    options: dict[str, str | int] | None = None,
) -> list[dict[str, Any]]:
    """The Advantage source this attack gains from flanking, if any.

    ``payoff=bonus_die`` deliberately produces **no** mode source: the die is
    the payoff, and handing out Advantage on top would pay the table twice.
    """

    values = options if options is not None else option_values(instance)
    if not flanking_active(
        engine, instance, combat, actor, target, melee=melee, options=values,
    ):
        return []
    if values[FLANKING_PAYOFF] != "advantage":
        return []
    return [{"code": "flanking", "mode": "advantage", "origin": "option"}]


def flanking_bonus_rolls(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    target: dict[str, Any], *, melee: bool, rng: Any,
    options: dict[str, str | int] | None = None,
) -> list[dict[str, Any]]:
    """The per-check bonus die for ``payoff=bonus_die``, or nothing.

    At most one die per attack roll: flanking is the fact "an ally is on the
    other side", not a count of allies.  Three companions surrounding one
    target still grant one die to each attacker, not three to one.

    The row reuses the ``condition`` key because that is what the existing dice
    trail declares (``check_bonus_rolls`` rows are asserted verbatim in tests),
    and adds ``origin`` so the UI can say where the die came from without
    pretending a table rule is a condition on the character.
    """

    values = options if options is not None else option_values(instance)
    if values[FLANKING_PAYOFF] != "bonus_die":
        return []
    if not flanking_active(
        engine, instance, combat, actor, target, melee=melee, options=values,
    ):
        return []
    # 到这里面数一定在 ``supported`` 里：``option_values`` 已按它归一，不认的
    # 值在读路径就降级成默认了。在这里再兜一次底只会写出一条永远走不到的
    # "降级路径"，让人以为还存在第二套判定。
    die = int(values[FLANKING_DIE])
    return [{
        "condition": "flanking", "die": die,
        "roll": int(rng.randint(1, die)), "origin": "option",
    }]


def _positions_known(combat: dict[str, Any], first: str, second: str) -> bool:
    """Whether both actors actually have a recorded position.

    The grid keeps cells under ``spatial_position`` and theater keeps scalar
    feet under ``positions``; reading the wrong one would "prove" adjacency
    from an empty mapping.
    """

    key = "spatial_position" if is_grid(combat) else "positions"
    positions = combat.get(key) or {}
    if not isinstance(positions, dict):
        return False
    return first in positions and second in positions
