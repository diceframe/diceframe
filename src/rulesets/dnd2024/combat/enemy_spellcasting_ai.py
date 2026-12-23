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
from .primitives import CombatIntentError, actor_kind, actor_side, slot_available
from .spatial import is_grid
from .spell_shapes import ZoneKind, shape_of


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


def automatic_enemy_spellcasting(
    engine: Any, instance: Any, combat: dict[str, Any], base: Mapping[str, Any],
    actor: dict[str, Any], geometry: Mapping[str, Any],
) -> dict[str, Any] | None:
    actor_id = str(base["actor_id"])
    economy = combat.get("economy") or {}
    if not slot_available(economy, "action"):
        return None
    hostiles = [
        target for target in engine._hostile_targets(instance, combat, actor_id)
        if int(target.get("hp", 0) or 0) > 0
    ]
    if not hostiles:
        return None
    rows = enemy_spellcasting_rows(
        engine, instance, combat, actor, economy,
        version=int(base["expected_version"]), is_current=True,
    )
    candidates: list[tuple[dict[str, Any], dict[str, Any], Mapping[str, Any]]] = []
    for row in rows:
        if str(row.get("cost") or "action") != "action":
            continue
        for spell in row.get("spells") or []:
            if not spell.get("available"):
                continue
            spell_id = str(spell.get("spell_id") or "")
            effect = engine.catalog.spell_effects.get(spell_id)
            if not isinstance(effect, Mapping):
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
                    placement_fields(chosen, effect),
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
        if shape.zone is ZoneKind.SETTLED or str(spell.get("target_side") or "") == "ally":
            continue
        for target in ordered:
            intent = _candidate_intent(
                base, row, str(spell["spell_ref"]),
                {"target_ids": [str(target["actor_id"])]},
            )
            if _try_intent(engine, instance, intent):
                return intent
    return None
