"""Field settlement and branch validation for Wish casts.

Bridges the field engine's own pipelines (revive / adjudication / ``_spell_events``)
without duplicating their rules; ``pay_cost=False`` and ``waive_requirements=True``
let a duplicated spell run its own checks and effects while Wish alone pays its
9th-level slot and casting time.  No GM request and no stress on duplication.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..combat.spell_shapes import Window, shape_of
from ..spells.adjudications import adjudication_entry, has_branch
from ..spells.casting import spell_caster, spell_cost_events
from ..spells.wish import (
    GM_TEXT_ROUTE,
    WISH_SPELL_REF,
    WishCast,
    WishRefusal,
    normalize_wish_cast,
    replicate_spell_ref,
    replicated_cast_intent,
    wish_locked_in,
)
from .adjudications import (
    AdjudicationRefusal,
    adjudication_cast_events,
    adjudication_id_for,
    adjudication_target_ids,
    validate_adjudication_cast,
)
from .communications import CommRefusal
from .revive import revive_definition


def _resolve_self_targets(dup_intent: dict[str, Any], actor_id: str) -> dict[str, Any]:
    out = dict(dup_intent)
    if out.get("target_id") == "self":
        out["target_id"] = actor_id
    raw_ids = out.get("target_ids")
    if isinstance(raw_ids, list):
        out["target_ids"] = [actor_id if str(item) == "self" else item for item in raw_ids]
    return out


def build_wish_duplicate_intent(
    wish_cast: WishCast, actor_id: str, dup_spell: Mapping[str, Any],
) -> dict[str, Any]:
    base_level = int(dup_spell.get("level") or 0)
    return _resolve_self_targets(
        replicated_cast_intent(wish_cast, actor_id=actor_id, slot_level=base_level),
        actor_id,
    )


def validate_wish_field_cast(
    engine: Any, instance: Any, state: Mapping[str, Any], combat: dict[str, Any],
    intent: dict[str, Any], actor: dict[str, Any], canonical: Mapping[str, Any],
    entry: Mapping[str, Any],
) -> tuple[WishCast, dict[str, Any] | None]:
    """Validate Wish's branch and (for duplication) the inner cast without cost gates."""

    if (
        wish_locked_in(canonical.get("conditions"))
        or wish_locked_in(actor.get("conditions"))
    ):
        raise WishRefusal("wish_locked", "you can never cast Wish again")
    wish_cast = normalize_wish_cast(intent, entry=entry, spells=engine.spells)
    actor_id = str(actor["actor_id"])
    if wish_cast.option.get("route") == GM_TEXT_ROUTE:
        try:
            validate_adjudication_cast(state, entry, intent, gm_request=True)
        except (AdjudicationRefusal, CommRefusal) as exc:
            raise WishRefusal(exc.code, exc.message) from None
        return wish_cast, None

    dup_ref = replicate_spell_ref(wish_cast)
    dup_entry = adjudication_entry(engine.bundle, dup_ref)
    if has_branch(dup_entry):
        raise WishRefusal("wish_branch_not_allowed", "a branch spell cannot be duplicated")
    dup_effect = engine.catalog.spell_effects.get(dup_ref.removeprefix("spell:"))
    if dup_effect is None and dup_entry is None:
        raise WishRefusal("wish_replicate_unsupported", "this spell cannot be duplicated")
    if dup_effect is not None and shape_of(dup_effect).window is not Window.CAST:
        raise WishRefusal(
            "wish_replicate_unsupported", "triggered spells cannot be cast directly"
        )
    dup_spell = engine.spells.get(dup_ref)
    if not isinstance(dup_spell, dict):
        raise WishRefusal("wish_replicate_invalid", "replicated spell is missing")
    dup_intent = build_wish_duplicate_intent(wish_cast, actor_id, dup_spell)
    dup_decision = engine._field_decision(instance, dup_intent)
    if dup_decision is None or not dup_decision.allowed:
        code = str(getattr(dup_decision, "code", "") or "field_action_unsupported")
        raise WishRefusal(code, "replicated spell is not available out of combat")
    engine._validate_field_cast(
        instance, state, combat, dup_intent, actor, canonical, dup_decision,
        waive_requirements=True,
    )
    return wish_cast, dup_intent


def field_wish_cast_events(
    engine: Any, instance: Any, combat: dict[str, Any], normalized: Mapping[str, Any],
    rng: Any, *, entry: Mapping[str, Any], spell: Mapping[str, Any],
    slot_level: int, clock_offset_minutes: int,
) -> tuple[list[dict[str, Any]], tuple[str, Any, Any, int]]:
    """Settle a validated field Wish cast; returns events and expiry-stamp inputs."""

    payload = dict(normalized)
    wish_cast = normalize_wish_cast(payload, entry=entry, spells=engine.spells)
    actor_id = str(payload.get("actor_id") or "")
    actor_view = engine._actor_view(instance, combat, actor_id)
    intent_id = str(payload.get("intent_id") or "")

    if wish_cast.option.get("route") == GM_TEXT_ROUTE:
        cast_events = adjudication_cast_events(
            engine, instance, combat, payload, spell_ref=WISH_SPELL_REF,
            spell=dict(spell), entry=dict(entry), slot_level=int(slot_level),
            target_ids=[], clock_offset_minutes=int(clock_offset_minutes),
            actor_id=actor_id, adjudication_id=adjudication_id_for(intent_id, WISH_SPELL_REF),
            pay_cost=True, rng=rng, branch=wish_cast.branch, wish_text=wish_cast.wish_text,
        )
        return cast_events, (WISH_SPELL_REF, dict(spell), None, int(slot_level))

    dup_ref = replicate_spell_ref(wish_cast)
    dup_spell = engine.spells.get(dup_ref)
    if not isinstance(dup_spell, dict):
        raise WishRefusal("wish_replicate_invalid", "replicated spell is missing")
    dup_spell = dict(dup_spell)
    base_level = int(dup_spell.get("level") or 0)
    dup_intent = build_wish_duplicate_intent(wish_cast, actor_id, dup_spell)
    dup_intent["intent_id"] = intent_id

    events: list[dict[str, Any]] = list(spell_cost_events(
        spell_caster(actor_view, WISH_SPELL_REF), dict(spell), int(slot_level),
    ))
    events.append({
        "type": "dnd2024.spell.cast",
        "actor_id": actor_id,
        "spell_ref": WISH_SPELL_REF,
        "slot_level": int(slot_level),
        "target_ids": adjudication_target_ids(dup_intent),
        "context": "field",
        "branch": wish_cast.branch,
        "replicate_spell_ref": dup_ref,
    })

    dup_effect = engine.catalog.spell_effects.get(dup_ref.removeprefix("spell:"))
    if revive_definition(dup_ref) is not None:
        events.extend(engine._field_revive_events(
            instance, combat, dup_intent, pay_cost=False,
        ))
    elif dup_effect is not None:
        events.extend(engine._spell_events(
            instance, combat, dup_intent, rng, pay_cost=False,
        ))
    else:
        dup_entry = adjudication_entry(engine.bundle, dup_ref)
        if not isinstance(dup_entry, dict):
            raise WishRefusal("wish_replicate_unsupported", "replicated spell is unsupported")
        events.extend(adjudication_cast_events(
            engine, instance, combat, dup_intent, spell_ref=dup_ref,
            spell=dup_spell, entry=dup_entry, slot_level=base_level,
            target_ids=adjudication_target_ids(dup_intent),
            clock_offset_minutes=int(clock_offset_minutes), actor_id=actor_id,
            adjudication_id=adjudication_id_for(intent_id, dup_ref),
            pay_cost=False, rng=rng,
        ))

    return events, (dup_ref, dup_spell, dup_effect, base_level)


__all__ = [
    "build_wish_duplicate_intent",
    "field_wish_cast_events",
    "validate_wish_field_cast",
]
