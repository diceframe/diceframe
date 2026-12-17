"""What a *bound* invocation does at resolution time.

Every question here is the same shape -- "does this character own that option,
and is it bound to *this* spell" -- so the answers live together instead of
being spelled out again at each call site.  Nothing in this module writes state
or rolls dice: it returns numbers the resolution path puts into events, which is
what keeps replay deterministic.

The one exception is Repelling Blast, whose distance is the player's choice; the
caller passes the declared value and this module answers whether it is legal.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.combat.primitives import size_at_most
from src.rulesets.dnd2024.combat.spell_shapes import Window, shape_of
from src.rulesets.dnd2024.spells.casting import free_cast_resource


def exploration_spell_available(effect: Mapping[str, Any] | None) -> bool:
    """Only cast-window spells belong in the exploration offer list.

    A hit trigger (Eldritch Smite) or a reaction (Shield) has no window on the
    travel screen -- the submit side would refuse it anyway.  The answer comes
    from the shape table's window cell, never a second mode-name comparison.
    A row with no effect entry is left to the caller's own handling.
    """
    return effect is None or shape_of(effect).window is Window.CAST


def _class_level(
    features: Any, character: Mapping[str, Any] | None, owner_class_ref: str,
) -> int:
    """The Warlock level, or 0 when this is not a Warlock character.

    ``class_state`` deliberately answers ``None`` for a multiclass card, and a
    level-scaled bonus that guessed would be worse than not applying: a
    Ranger/Warlock would get the Warlock's whole class level attached to the
    wrong number.
    """

    state = features.class_state(character)
    if state is None:
        return 0
    class_id, level = state
    return int(level) if f"class:{class_id}" == owner_class_ref else 0


def _carrier(
    features: Any, character: Mapping[str, Any] | None, key: str,
) -> Any:
    """The owned feature that declares ``key``, or ``None``.

    Found from the declaration, never by name: combat must not know that "the
    option adding Charisma to a cantrip" is called Agonizing Blast, or the next
    option of that shape needs an engine edit -- the coupling guard (GAP-43)
    exists exactly to stop that.
    """

    for definition in features.features_for(character):
        if key in definition.parameters:
            return definition
    return None


def _bound_to(
    features: Any, character: Mapping[str, Any] | None, definition: Any,
    spell_ref: str,
) -> bool:
    return bool(features.owns_binding(character, definition.id, spell_ref))


def _paid_free_cast_feature(
    features: Any, character: Mapping[str, Any] | None,
    free_cast_rows: list[Mapping[str, Any]], slot_level: int, spell_ref: str,
    paid_slot_id: str,
) -> str:
    """The owned feature behind the free slot this cast actually pays with.

    A row matching the spell is not enough: a character can own two sources of
    the same spell, and "owns it" cannot answer "this cast used it".  The paid
    slot id is the one fact that can, so every per-slot answer starts here.
    """

    if int(slot_level or 0) != 0 or not paid_slot_id:
        return ""
    for row in free_cast_rows:
        if str(row.get("spell_ref") or "") != spell_ref:
            continue
        if str(row.get("slot_id") or "") != paid_slot_id:
            continue
        feature_id = str(row.get("feature_id") or "")
        if not feature_id or not features.has_feature(character, feature_id):
            continue
        return feature_id
    return ""


def agonizing_bonus(
    features: Any, character: Mapping[str, Any] | None,
    actor: Mapping[str, Any], spell: Mapping[str, Any], spell_ref: str,
) -> int:
    """The modifier added to every damage roll of the bound cantrip.

    Per roll, not per casting: a three-beam Eldritch Blast adds it three times,
    which falls out of adding it to the damage node before each beam rolls.
    """

    if int(spell.get("level", 0) or 0) != 0:
        return 0
    definition = _carrier(features, character, "invocation_damage_bonus_ability")
    if definition is None or not _bound_to(features, character, definition, spell_ref):
        return 0
    ability = str(definition.parameters.get("invocation_damage_bonus_ability") or "")
    if not ability:
        return 0
    return ability_modifier((actor.get("abilities") or {}).get(ability, 10))


def spear_range_bonus(
    features: Any, character: Mapping[str, Any] | None,
    spell_ref: str, base_range: int,
) -> int:
    """``30 x class level`` feet on the bound cantrip, 0 when it does not apply.

    ``invocation_cantrip_min_range_ft`` is re-checked here: eligibility was
    proved when the pick was made, but a cantrip's own range can change (a spell
    edit, a legacy card), and an option bound to something that no longer
    qualifies must not silently extend a Touch spell.
    """

    definition = _carrier(features, character, "invocation_range_bonus_per_level_ft")
    if definition is None or not _bound_to(features, character, definition, spell_ref):
        return 0
    minimum = int(definition.parameters.get("invocation_cantrip_min_range_ft", 0) or 0)
    if minimum and int(base_range) < minimum:
        return 0
    per_level = int(
        definition.parameters.get("invocation_range_bonus_per_level_ft") or 0
    )
    if not per_level:
        return 0
    return per_level * _class_level(features, character, definition.owner)


def concentration_advantage(
    features: Any, character: Mapping[str, Any] | None,
) -> str:
    """The option granting Advantage on the concentration save, or ``""``.

    Returns the id rather than a bool so the event records *which* option did
    it: the source label belongs to the declaration, and a second such option
    must not be reported as the first one.
    """

    definition = _carrier(features, character, "invocation_concentration_advantage")
    if definition is None:
        return ""
    return definition.id if definition.parameters.get(
        "invocation_concentration_advantage",
    ) else ""


def repelling_push_ft(
    features: Any, character: Mapping[str, Any] | None,
    spell_ref: str, declared_ft: Any, target_size: str,
) -> tuple[str, int]:
    """``(option id, legal distance)``; ``("", 0)`` when the choice is illegal.

    ``declared_ft`` is the player's 0-10; anything else (missing, negative, over
    the cap, or present when the option is not bound to this cantrip) is refused
    rather than clamped -- clamping would move a creature the player never asked
    to move.
    """

    if declared_ft is None:
        return "", 0
    if isinstance(declared_ft, bool) or not isinstance(declared_ft, int):
        return "", 0
    definition = _carrier(features, character, "invocation_push_distance_ft")
    if definition is None or not _bound_to(features, character, definition, spell_ref):
        return "", 0
    cap = int(definition.parameters.get("invocation_push_distance_ft", 0) or 0)
    if declared_ft < 0 or declared_ft > cap:
        return "", 0
    limit = str(definition.parameters.get("invocation_push_size_limit") or "")
    if limit and not size_at_most(target_size, limit):
        # 逐命中判定：多目标施法里一个过大，不该把整次施法判死——规则说的是
        # "命中 Large 或更小的生物时可以推它"。
        return "", 0
    return definition.id, declared_ft


def temp_hp_maximized(
    features: Any, character: Mapping[str, Any] | None,
    free_cast_rows: list[Mapping[str, Any]], slot_level: int, spell_ref: str,
    paid_slot_id: str,
) -> bool:
    """Fiendish Vigor: the False Life cast through its own slot takes max dice.

    Identified from the free-cast row that matches this spell, not from the
    feature name: the row already says which feature granted the slot, so a
    second carrier of the same flag needs no engine change.
    """

    feature_id = _paid_free_cast_feature(
        features, character, free_cast_rows, slot_level, spell_ref, paid_slot_id,
    )
    if not feature_id:
        return False
    return bool(features.feature_value(
        character, feature_id, "invocation_free_cast_maximized", False,
    ))


def free_cast_targets_caster_only(
    features: Any, character: Mapping[str, Any] | None,
    casting: Mapping[str, Any], slot_level: int, spell_ref: str,
    paid: Mapping[str, Any] | None, targets: list[str], actor_id: str,
) -> bool:
    """Whether a free cast limited to the caster is aimed at someone else.

    Two call sites (combat and exploration) ask exactly this question, and a
    free cast aimed at the caster needs no refusal anywhere.
    """

    if int(slot_level or 0) != 0 or not targets or targets == [actor_id]:
        return False
    return free_cast_self_only(
        features, character, list(casting.get("free_cast_slots") or ()),
        slot_level, spell_ref, str((paid or {}).get("free_slot_id") or ""),
    )


def cast_route_refusal(
    features: Any, character: Mapping[str, Any] | None,
    casting: Mapping[str, Any], slot_level: int, spell_ref: str,
    paid: Mapping[str, Any] | None, targets: list[str], actor_id: str,
    *, light_tier: str | None = None,
) -> str:
    """Why this cast has no legal route or target, or "" when it is legal.

    Shared by combat and exploration so the two entry points cannot drift: a
    slot cast needs a real slot route (a free-cast row is not one), a free
    cast limited to the caster may not name anyone else, and a free cast whose
    paying feature requires Dim Light or Darkness needs ``light_tier`` to say
    the caster is in one.  ``light_tier=None`` is the framework's "no light
    fact here" and fails closed.
    """

    if int(slot_level or 0) != 0:
        return "" if spell_slot_route(casting, spell_ref) else (
            "this spell has no spell-slot route"
        )
    if free_cast_targets_caster_only(
        features, character, casting, slot_level, spell_ref, paid,
        targets, actor_id,
    ):
        return "this free cast can only target the caster"
    requirement = _paid_free_cast_light(
        features, character, list(casting.get("free_cast_slots") or ()),
        slot_level, spell_ref, str((paid or {}).get("free_slot_id") or ""),
    )
    if requirement:
        if light_tier is None:
            return "the caster's light is unknown, so this free cast cannot be used"
        if light_tier not in ("dim", "dark"):
            return "this free cast can only be used in dim light or darkness"
    return ""


def _paid_free_cast_light(
    features: Any, character: Mapping[str, Any] | None,
    free_cast_rows: list[Mapping[str, Any]], slot_level: int, spell_ref: str,
    paid_slot_id: str,
) -> str:
    """The light requirement of the feature paying *this* free cast."""

    feature_id = _paid_free_cast_feature(
        features, character, free_cast_rows, slot_level, spell_ref, paid_slot_id,
    )
    if not feature_id:
        return ""
    return str(features.feature_value(
        character, feature_id, "invocation_free_cast_light", "",
    ) or "")


def free_cast_light_requirement(
    features: Any, character: Mapping[str, Any] | None,
    free_cast_rows: list[Mapping[str, Any]], spell_ref: str,
) -> str:
    """The light this character's free sources of the spell require, or ""."""

    for row in free_cast_rows:
        if str(row.get("spell_ref") or "") != spell_ref:
            continue
        feature_id = str(row.get("feature_id") or "")
        if not feature_id or not features.has_feature(character, feature_id):
            continue
        requirement = str(features.feature_value(
            character, feature_id, "invocation_free_cast_light", "",
        ) or "")
        if requirement:
            return requirement
    return ""


def _free_cast_light_refusal(requirement: str, light_tier: str | None) -> str:
    """Why the light precondition refuses, "" when it allows or does not apply."""

    if not requirement:
        return ""
    if light_tier is None:
        return "light_unknown"
    if light_tier in ("dim", "dark"):
        return ""
    return "requires_dim_light"


def free_cast_offered(
    features: Any, character: Mapping[str, Any] | None,
    resource_owner: Mapping[str, Any], spell_ref: str, spell_level: int,
    light_tier: str | None,
) -> bool:
    """Whether the panel should offer the free slot at all.

    Same answer as validation: ``free_cast_resource`` picks the source and the
    paying feature's light requirement is checked against the framework tier.
    ``light_tier=None`` means no light fact, so a light-gated cast is not
    offered.
    """

    paid = free_cast_resource(resource_owner, spell_ref, spell_level)
    if paid is None:
        return False
    requirement = _paid_free_cast_light(
        features, character, list(resource_owner.get("free_cast_slots") or ()),
        0, spell_ref, str(paid.get("free_slot_id") or ""),
    )
    return not _free_cast_light_refusal(requirement, light_tier)


def free_cast_blocked_reason(
    features: Any, character: Mapping[str, Any] | None,
    resource_owner: Mapping[str, Any], spell_ref: str, spell_level: int,
    light_tier: str | None,
) -> str:
    """The UI blocked reason for a free cast the light precondition stops.

    Empty when there is no free source, no light requirement, or the light is
    satisfied -- the caller keeps its ordinary fallback then.
    """

    paid = free_cast_resource(resource_owner, spell_ref, spell_level)
    if paid is None:
        return ""
    requirement = _paid_free_cast_light(
        features, character, list(resource_owner.get("free_cast_slots") or ()),
        0, spell_ref, str(paid.get("free_slot_id") or ""),
    )
    return _free_cast_light_refusal(requirement, light_tier)


def spell_slot_route(casting: Mapping[str, Any], spell_ref: str) -> bool:
    """Whether a spell slot is a legal way to cast ``spell_ref``.

    A free-cast row puts the spell in ``spell_refs`` so the free cast can be
    offered at all; it does not make the spell known or prepared, so a paid
    cast of it has no route.  A sheet with no ``class_spell_refs`` is not
    judged here: monsters cast from their own statblock lists, and inventing
    a refusal for them would break casts this rule never covered.
    """

    if "class_spell_refs" not in casting:
        return True
    return spell_ref in (casting.get("class_spell_refs") or ()) or any(
        row.get("spell_ref") == spell_ref
        for row in casting.get("spell_grants") or ()
    )


def free_cast_self_only(
    features: Any, character: Mapping[str, Any] | None,
    free_cast_rows: list[Mapping[str, Any]], slot_level: int, spell_ref: str,
    paid_slot_id: str,
) -> bool:
    """Armor of Shadows: the free cast may target nobody but the caster.

    The restriction cannot live on the spell effect: the same Mage Armor cast
    from a slot still reaches a willing ally, and the effect row is shared by
    both casts.  It lives on the feature that pays for *this* cast, so a
    character with a second, unrestricted source of the same spell keeps it.
    """

    feature_id = _paid_free_cast_feature(
        features, character, free_cast_rows, slot_level, spell_ref, paid_slot_id,
    )
    if not feature_id:
        return False
    return bool(features.feature_value(
        character, feature_id, "invocation_free_cast_self_only", False,
    ))


def free_cast_scope(
    features: Any, character: Mapping[str, Any] | None,
    free_cast_rows: list[Mapping[str, Any]], spell_ref: str,
) -> str:
    """``"self"`` when *every* free source of this spell limits the target.

    The panel asks a different question than validation: there is no cast yet,
    so it cannot be "which slot paid".  It asks "can this spell ever reach
    another creature", and the honest answer is yes unless every owned source
    is limited.  One unrestricted source is enough to keep the allies listed --
    the panel cannot choose a slot for the player.
    """

    rows = [
        row for row in free_cast_rows
        if str(row.get("spell_ref") or "") == spell_ref
    ]
    if not rows:
        return ""
    for row in rows:
        feature_id = str(row.get("feature_id") or "")
        if not feature_id or not features.has_feature(character, feature_id):
            return ""
        if not features.feature_value(
            character, feature_id, "invocation_free_cast_self_only", False,
        ):
            return ""
    return "self"
