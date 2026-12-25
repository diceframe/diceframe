"""Pure evaluation of monster ``ability_rules`` ``when`` clauses and targets.

Pure leaf: only the standard library, no state is read or written, no dice are
rolled and no pending decision is produced.  Callers hand in the facts they
gathered from the authoritative snapshot (``when_context``); anything missing
or unknown fails closed to ``False``/``[]`` rather than being guessed.
"""

from __future__ import annotations

from typing import Any

ATTACK_KINDS = frozenset({"melee", "ranged"})

_ON_DAMAGED_WHEN_KEYS = frozenset({
    "damage_type_in", "melee_only", "source_within_ft",
})
_ON_REDUCED_TO_0_WHEN_KEYS = frozenset({
    "damage_type_not", "not_from_critical",
})


def match(rule: dict[str, Any], when_context: dict[str, Any]) -> bool:
    """Whether one rule's ``when`` clause is satisfied by ``when_context``.

    A rule without ``when`` matches unconditionally.  Every key present in
    ``when`` must be vouched for by ``when_context``; unknown triggers, unknown
    keys or missing facts return ``False``.
    """

    when = rule.get("when")
    if when is None:
        return True
    if not isinstance(when, dict) or not when:
        return False
    trigger = rule.get("trigger")
    if trigger == "passive":
        return _match_passive(when, when_context)
    if trigger == "on_hit":
        return _match_on_hit(when, when_context)
    if trigger == "on_damaged":
        return _match_on_damaged(when, when_context)
    if trigger == "on_reduced_to_0":
        return _match_on_reduced_to_0(when, when_context)
    return False


def target_ids(
    rule: dict[str, Any], *, default: str,
    target_id: str | None = None, owner_id: str | None = None,
    source_id: str | None = None,
    nearby_ids: list[str] | None = None,
) -> list[str]:
    """Targets one rule selects, relative to its trigger's ``default``.

    ``source_id`` is passed only when the damage source is an existing
    creature; a rule that asks for ``source`` then selects nothing when it is
    missing.  ``{"within_ft": N}`` distance is the caller's job (the combat
    engine computes matching ids with its own distance function); this pure
    helper only orders the precomputed ``nearby_ids`` by actor id and fails
    closed when they are not supplied.
    """

    selected = rule.get("targets", default)
    if isinstance(selected, dict):
        if set(selected) != {"within_ft"} or nearby_ids is None:
            return []
        return sorted({str(entry) for entry in nearby_ids if entry})
    if not isinstance(selected, str):
        return []
    if selected == "self":
        return [owner_id] if owner_id else []
    if selected == "target":
        return [target_id] if target_id else []
    if selected == "source":
        return [source_id] if source_id else []
    return []


def _requires_hold(when: dict[str, Any], context: dict[str, Any]) -> bool:
    requires = when.get("requires")
    known = context.get("requires")
    if not isinstance(requires, list) or not requires:
        return False
    if not isinstance(known, dict):
        return False
    return all(known.get(name) is True for name in requires)


def _match_passive(when: dict[str, Any], context: dict[str, Any]) -> bool:
    roll = when.get("roll")
    if roll == "attack":
        if set(when) - {"roll", "requires", "attack_kind"}:
            return False
        if "attack_kind" in when:
            declared = when.get("attack_kind")
            actual = context.get("attack_kind")
            if declared not in ATTACK_KINDS or actual not in ATTACK_KINDS:
                return False
            if declared != actual:
                return False
        return _requires_hold(when, context)
    if roll == "save":
        if set(when) - {"roll", "against", "requires"}:
            return False
        if not ({"against", "requires"} & set(when)):
            return False
        if "against" in when:
            if when.get("against") != "spell" or context.get("against_spell") is not True:
                return False
        if "requires" in when and not _requires_hold(when, context):
            return False
        return True
    return False


def _match_on_hit(when: dict[str, Any], context: dict[str, Any]) -> bool:
    if set(when) - {"attack_kind"}:
        return False
    declared = when.get("attack_kind", "any")
    actual = context.get("attack_kind")
    if actual not in ATTACK_KINDS:
        return False
    if declared == "any":
        return True
    return declared == actual


def _match_on_damaged(when: dict[str, Any], context: dict[str, Any]) -> bool:
    if set(when) - _ON_DAMAGED_WHEN_KEYS:
        return False
    if "damage_type_in" in when:
        types = when["damage_type_in"]
        if not isinstance(types, list):
            return False
        if context.get("damage_type") not in types:
            return False
    if "melee_only" in when:
        flag = when["melee_only"]
        if not isinstance(flag, bool):
            return False
        if flag and context.get("melee") is not True:
            return False
    if "source_within_ft" in when:
        limit = when["source_within_ft"]
        distance = context.get("source_distance_ft")
        if isinstance(limit, bool) or not isinstance(limit, int):
            return False
        if isinstance(distance, bool) or not isinstance(distance, int):
            return False
        if distance > limit:
            return False
    return True


def _match_on_reduced_to_0(when: dict[str, Any], context: dict[str, Any]) -> bool:
    if set(when) - _ON_REDUCED_TO_0_WHEN_KEYS:
        return False
    if "damage_type_not" in when:
        types = when["damage_type_not"]
        if not isinstance(types, list):
            return False
        actual = context.get("damage_type")
        if not isinstance(actual, str) or not actual:
            return False
        if actual in types:
            return False
    if "not_from_critical" in when:
        flag = when["not_from_critical"]
        if not isinstance(flag, bool):
            return False
        if flag and context.get("critical") is True:
            return False
    return True
