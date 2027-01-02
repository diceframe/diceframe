"""Shared spellcasting-intent rules for the enemy ``spellcasting`` verb (MC-S1).

Validation, settlement and projection all answer the same questions from one
place: which keys the intent may carry, which of them are forwarded to the
spell pipeline, whether a deterministic spell needs a save DC / attack bonus,
and which spell entry an action lists.  Keeping them here (a leaf module with
no engine imports) prevents the three callers from drifting apart.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .primitives import CombatIntentError, save_action_target_ids
from .spell_shapes import Resolution, Window, ZoneKind, shape_of

#: The complete key set accepted on a ``spellcasting`` intent.
SPELLCASTING_INTENT_KEYS = frozenset({
    "intent_id", "type", "expected_version", "submitted_by", "actor_id",
    "action_id", "spell_ref", "target_ids", "unaffected_ids",
    "damage_type", "resist_type", "area_origin", "direction_deg", "wall_side",
})
#: Keys forwarded verbatim from the spellcasting intent to the child cast.
SPELLCASTING_CAST_PAYLOAD_KEYS = (
    "target_ids", "unaffected_ids", "damage_type", "resist_type",
    "area_origin", "direction_deg", "wall_side",
)
#: Turn-control transport fences accepted on the wire but never forwarded into
#: the cast payload.  Attack/move/other verbs already tolerate these fields;
#: spellcasting's closed key whitelist must accept the same envelope so a
#: controlled-turn submission is not rejected for carrying its own fences.
SPELLCASTING_TRANSPORT_KEYS = frozenset({
    "session_id", "combat_revision", "controller_epoch",
    "idempotency_key", "timeline_id", "choice_id", "intent_digest",
})


def spell_choice_payload(effect: Mapping[str, Any] | None) -> dict[str, str]:
    """Default cast-time choice fields for a spell that declares one.

    The probes and automatic turn builders must name a concrete choice or
    the shared validation rejects the candidate before it is even tried;
    the first printed option is the deterministic default.
    """

    if not isinstance(effect, Mapping):
        return {}
    payload: dict[str, str] = {}
    for key, field in (
        ("damage_type_choice", "damage_type"),
        ("resist_choice", "resist_type"),
    ):
        choices = effect.get(key)
        if isinstance(choices, (list, tuple)) and choices:
            payload[field] = str(choices[0])
    return payload


def spellcasting_cast_payload(intent: Mapping[str, Any]) -> dict[str, Any]:
    """The geometry/choice subset the spell pipeline reads, copied once."""

    return {
        key: intent[key] for key in SPELLCASTING_CAST_PAYLOAD_KEYS
        if key in intent
    }


def spellcasting_target_ids(intent: Mapping[str, Any]) -> list[str]:
    raw = save_action_target_ids(intent)
    return [str(item) for item in raw if str(item)]


def eligible_spell_targets(
    spell: Mapping[str, Any], actor_id: str, side: str,
    targets: Sequence[Mapping[str, Any]],
) -> list[str]:
    """Living targets a spell row's side scope allows, independent of knowledge."""

    if str(spell.get("target_scope") or "") == "self":
        return []
    target_side = str(spell.get("target_side") or "")
    if target_side == "self":
        return []
    eligible: list[str] = []
    for target in targets:
        actor_ref = str(target.get("actor_id") or "")
        if not actor_ref or actor_ref == actor_id:
            continue
        if bool(target.get("is_dead")) or int(target.get("hp") or 0) <= 0:
            continue
        target_actor_side = str(target.get("side") or "")
        if target_side == "ally" and target_actor_side != side:
            continue
        if target_side == "enemy" and target_actor_side == side:
            continue
        eligible.append(actor_ref)
    return sorted(eligible)


def spellcasting_entry(
    action: Mapping[str, Any], spell_id: str,
) -> dict[str, Any] | None:
    for row in action.get("spells") or []:
        if isinstance(row, dict) and str(row.get("spell") or "") == spell_id:
            return row
    return None


def spellcasting_requires_save(effect: Mapping[str, Any], shape: Any) -> bool:
    if shape.resolution is Resolution.SAVE:
        return True
    if shape.zone is not ZoneKind.SETTLED:
        return False
    for rule in effect.get("settlements") or ():
        if isinstance(rule, Mapping) and rule.get("save"):
            return True
    return False


def spellcasting_spell_id(spell_ref: str) -> str:
    if not isinstance(spell_ref, str) or not spell_ref.startswith("spell:"):
        raise CombatIntentError("this spellcasting action does not list that spell")
    return spell_ref.removeprefix("spell:")


def spellcasting_resolved_effect(
    effect: Mapping[str, Any], entry: Mapping[str, Any],
) -> dict[str, Any]:
    """The entry-level ``target_scope: "self"`` override folded into the effect."""

    if str(entry.get("target_scope") or "") == "self":
        return {**effect, "target_scope": "self"}
    return dict(effect)


def spellcasting_shape_for(effect: Mapping[str, Any]) -> Any:
    return shape_of(effect)


def spellcasting_slot_level(
    entry: Mapping[str, Any], spell: Mapping[str, Any],
) -> int | None:
    slot_level = entry.get("slot_level", spell.get("level"))
    if isinstance(slot_level, bool) or not isinstance(slot_level, int):
        return None
    if slot_level < int(spell.get("level") or 0) or slot_level > 9:
        return None
    return slot_level


def spellcasting_numeric_blocker(
    action: Mapping[str, Any], effect: Mapping[str, Any], shape: Any,
) -> str:
    if spellcasting_requires_save(effect, shape) and action.get("save_dc") is None:
        return "missing_save_dc"
    if shape.resolution is Resolution.ATTACK and action.get("attack_bonus") is None:
        return "missing_attack_bonus"
    return ""


def spellcasting_spell_blocker(
    *, action: Mapping[str, Any], entry: Mapping[str, Any],
    spell: Mapping[str, Any] | None, effect: Mapping[str, Any] | None,
    usage_available: bool = True, cost_available: bool = True,
) -> str:
    """One projection reason code, matching validation's predicates."""

    if not isinstance(spell, Mapping) or not isinstance(effect, Mapping):
        return "not_automated"
    shape = shape_of(effect)
    if shape.window is not Window.CAST:
        return "not_automated"
    if not usage_available:
        return "usage_spent"
    if spellcasting_slot_level(entry, spell) is None:
        return "invalid_slot_level"
    numeric = spellcasting_numeric_blocker(action, effect, shape)
    if numeric:
        return numeric
    if (
        not cost_available
        and str(action.get("cost") or "action") == "bonus_action"
    ):
        return "bonus_action_spent"
    return ""
