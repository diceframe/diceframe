"""Deterministic automatic spellcasting for enemy turns (MC-S2).

Enemies are server-owned and never pick through an LLM.  The ladder mirrors
``_automatic_area_spell``: try a safe area placement first, then a single
hostile target, and fall through to the existing attack ladder when nothing
validates.  Every candidate is trial-validated before it is returned so an
automatic turn never rolls back a refused intent.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .enemy_spellcasting_view import enemy_spellcasting_rows
from .primitives import CombatIntentError, actor_kind, actor_side
from .spatial import is_grid
from .spell_shapes import Side, ZoneKind, shape_of
from .spellcasting_intent import spell_choice_payload


def _candidate_intent(base: Mapping[str, Any], row: Mapping[str, Any],
                      spell_ref: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    spell_id = spell_ref.removeprefix("spell:")
    return {
        **base,
        "intent_id": f"{base['intent_id']}:spell:{spell_id}",
        "type": "spellcasting",
        "action_id": str(row["action_id"]),
        "spell_ref": spell_ref,
        **payload,
    }


def _try_intent(engine: Any, instance: Any, intent: dict[str, Any]) -> bool:
    try:
        engine._validate(instance, intent)
    except CombatIntentError:
        return False
    return True


def _condition_code(raw: Any) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, Mapping):
        code = raw.get("code")
        return str(code) if isinstance(code, str) else ""
    return ""


def spell_conditions(effect: Mapping[str, Any]) -> set[str]:
    codes: set[str] = set()
    declared = effect.get("condition")
    choices = declared.get("choices") if isinstance(declared, Mapping) else None
    if isinstance(choices, list):
        picked = declared.get("picked") if isinstance(declared, Mapping) else 0
        if (
            isinstance(picked, int) and not isinstance(picked, bool)
            and 0 <= picked < len(choices)
        ):
            code = _condition_code(choices[picked])
            if code:
                codes.add(code)
        else:
            for choice in choices:
                code = _condition_code(choice)
                if code:
                    codes.add(code)
    else:
        code = _condition_code(declared)
        if code:
            codes.add(code)
    success = effect.get("condition_on_success")
    if isinstance(success, Mapping):
        code = _condition_code(success.get("condition"))
        if code:
            codes.add(code)
    for rule in effect.get("settlements") or ():
        if not isinstance(rule, Mapping):
            continue
        for item in rule.get("effect_items") or ():
            if isinstance(item, Mapping):
                code = _condition_code(item.get("condition"))
                if code:
                    codes.add(code)
    return codes


def spell_deals_damage(effect: Mapping[str, Any]) -> bool:
    if effect.get("damage"):
        return True
    for rule in effect.get("settlements") or ():
        if not isinstance(rule, Mapping):
            continue
        for item in rule.get("effect_items") or ():
            if not isinstance(item, Mapping):
                continue
            damage = item.get("damage")
            if isinstance(damage, Mapping) and damage.get("dice"):
                return True
    return False


def spell_has_hostile_output(effect: Mapping[str, Any]) -> bool:
    """Whether the spell can actually do something to a hostile creature.

    Utility and pure-obscurement spells (darkness, fog cloud, dispel magic)
    have a hostile-shaped target row but no damage, condition, mark or hostile
    settlement; auto-cast must skip them rather than spend every turn on a
    no-op.  Side is read from the shared shape table, never a spell name.
    """

    shape = shape_of(effect)
    if shape.side is not Side.ENEMY:
        return False
    if shape.zone is ZoneKind.OBSCURING:
        return False
    if (
        effect.get("damage") or effect.get("condition")
        or effect.get("condition_on_success") or effect.get("marks_target")
    ):
        return True
    for rule in effect.get("settlements") or ():
        if not isinstance(rule, Mapping):
            continue
        for item in rule.get("effect_items") or ():
            if isinstance(item, Mapping) and any(
                key in item for key in ("damage", "condition", "push")
            ):
                return True
    return False


def _active_concentration_spell(actor: Mapping[str, Any]) -> str:
    concentration = actor.get("concentration")
    if isinstance(concentration, Mapping):
        return str(concentration.get("spell_ref") or "")
    return ""


def automatic_enemy_spellcasting(
    engine: Any, instance: Any, combat: dict[str, Any], base: Mapping[str, Any],
    actor: dict[str, Any], geometry: Mapping[str, Any],
) -> dict[str, Any] | None:
    actor_id = str(base["actor_id"])
    economy = combat.get("economy") or {}
    hostiles = [
        target for target in engine._hostile_targets(instance, combat, actor_id)
        if int(target.get("hp", 0) or 0) > 0
    ]
    if not hostiles:
        return None
    rows = enemy_spellcasting_rows(
        engine, instance, combat, actor, economy,
        version=int(base["expected_version"]),
    )
    active_concentration = _active_concentration_spell(actor)
    candidates: list[tuple[dict[str, Any], dict[str, Any], Mapping[str, Any]]] = []
    for row in rows:
        for spell in row.get("spells") or []:
            if not spell.get("available"):
                continue
            spell_id = str(spell.get("spell_id") or "")
            spell_ref = str(spell.get("spell_ref") or f"spell:{spell_id}")
            effect = engine.catalog.spell_effects.get(spell_id)
            if not isinstance(effect, Mapping):
                continue
            if not spell_has_hostile_output(effect):
                continue
            if effect.get("concentration") and spell_ref == active_concentration:
                continue
            candidates.append((row, spell, effect))

    # 1) Safe settled areas (chosen-subject spells need named targets and are
    # left to the manual panel in v1).
    if is_grid(combat):
        area_sides = geometry["area_sides"]
        safe_area_candidates = geometry["safe_area_candidates"]
        ranked_area_candidates = geometry["ranked_area_candidates"]
        placement_fields = geometry["placement_fields"]
        hostiles_side, allies_side = area_sides(
            engine._all_targets(instance, combat),
            actor_side(actor_kind(actor_id)[0]),
            actor_id,
        )
        for row, spell, effect in candidates:
            shape = shape_of(effect)
            if shape.zone is not ZoneKind.SETTLED or str(spell.get("target_side") or "") == "ally":
                continue
            if bool(spell.get("chosen_subject")):
                continue
            for chosen in ranked_area_candidates(
                safe_area_candidates(
                    combat, actor_id, effect, hostiles_side, allies_side,
                ),
                min_hostiles=1,
            ):
                intent = _candidate_intent(
                    base, row, str(spell["spell_ref"]),
                    {**spell_choice_payload(effect), **placement_fields(chosen, effect)},
                )
                if _try_intent(engine, instance, intent):
                    return intent

    # 2) Single hostile target: nearest, then lowest HP, then actor id.
    ordered = sorted(
        hostiles,
        key=lambda target: (
            engine._distance(combat, actor_id, str(target["actor_id"])),
            int(target.get("hp", 0) or 0),
            str(target["actor_id"]),
        ),
    )
    for row, spell, effect in candidates:
        shape = shape_of(effect)
        if shape.zone is not None or str(spell.get("target_side") or "") == "ally":
            continue
        conditions = set() if spell_deals_damage(effect) else spell_conditions(effect)
        for target in ordered:
            target_id = str(target["actor_id"])
            if conditions:
                target_conditions = engine._actor_view(
                    instance, combat, target_id,
                ).get("conditions") or {}
                if conditions & set(target_conditions):
                    continue
            intent = _candidate_intent(
                base, row, str(spell["spell_ref"]),
                {"target_ids": [target_id], **spell_choice_payload(effect)},
            )
            if _try_intent(engine, instance, intent):
                return intent
    return None
