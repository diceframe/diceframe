"""Generic trigger-window core (first slice: ``after_damage``).

A trigger window holds a pending event, collects offers from independent
providers (species features, spells, ...), and lets the owner pick one offer or
decline.  Every offer carries an explicit action-economy cost; only offers
with ``cost.reaction`` go through the reaction gate and payment contract.

This module owns the window shape and the ``after_damage`` opening/collection.
Validation and settlement live in ``trigger_window_flow.py`` so neither file
grows into the other's hotspot.  Active capabilities (GAP-43) keep their own
types and ``KIND_HANDLERS``; only the cost vocabulary is shared.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.dnd2024.character.species_rules import (
    SPECIES_RETALIATE_RANGE_FT,
    SpeciesTraitResolver,
)

from .action_economy import reaction_gate_reason
from .check_modes import condition_flags
from .primitives import (
    AFTER_DAMAGE_TRIGGER,
    NDM_DICE_RE,
    SPECIES_DAMAGE_REACTION_DECISION,
    SPECIES_REACTION_HANDLED_KEY,
    SPECIES_REACTION_RESOLVED_KEY,
    TRIGGER_WINDOW_DECISION,
    TRIGGER_WINDOW_RESOLVED_KEY,
    actor_kind as _actor_kind,
)
from .spatial import SpatialError, distance_between, is_grid
from .spell_shapes import Window, shape_of
from ..spells.casting import free_cast_resource, spellcasting_projection
from ..spells.species_spells import spell_label


#: Trigger registry: the engine defines when a trigger opens and what may be
#: selected; content only chooses from the closed set.  Later slices add
#: ``hit_by_attack`` / ``leave_reach`` / ``creature_casts`` here without
#: inventing new pending-decision kinds.
TRIGGER_REGISTRY: dict[str, dict[str, Any]] = {
    AFTER_DAMAGE_TRIGGER: {
        "phase": "after",
        "max_picks": 1,
        "requires_source_actor": False,
        "public_offer_fields": (
            "offer_id", "kind", "source_ref", "name", "cost",
            "slot_options", "preview",
        ),
    },
}


def combat_distance(
    combat: Mapping[str, Any], first: str, second: str,
) -> int | None:
    """The same grid/theatre distance reader the species reaction used."""

    if is_grid(dict(combat)):
        try:
            return int(distance_between(dict(combat), first, second))
        except SpatialError:
            return None
    positions = combat.get("positions") or {}
    if not isinstance(positions, Mapping):
        return None
    try:
        return abs(int(positions.get(first, 0) or 0) - int(positions.get(second, 0) or 0))
    except (TypeError, ValueError):
        return None


def combat_actor_exists(
    snapshot: Mapping[str, Any], combat: Mapping[str, Any], actor_id: str,
) -> bool:
    kind, raw_id = _actor_kind(actor_id)
    if kind == "enemy":
        enemy = (combat.get("enemies") or {}).get(raw_id)
        return isinstance(enemy, Mapping) and int(enemy.get("hp", 0) or 0) > 0
    if kind == "player":
        return raw_id in (snapshot.get("characters") or {})
    party = (snapshot.get("ruleset_state") or {}).get("party") or {}
    if kind == "companion":
        companion = (party.get("companions") or {}).get(raw_id)
        return isinstance(companion, Mapping) and isinstance(
            companion.get("ruleset_character"), Mapping,
        )
    if kind == "summon":
        return isinstance((party.get("summons") or {}).get(raw_id), Mapping)
    return False


def _condition_registry(bundle: Any) -> dict[str, Any]:
    if bundle is None:
        return {}

    def build() -> dict[str, Any]:
        raw = bundle.get("combat_catalog", "srd_combat_core") or {}
        if not isinstance(raw, Mapping):
            return {}
        return {
            **dict(raw.get("conditions") or {}),
            **dict(raw.get("condition_effects") or {}),
        }

    derived = getattr(bundle, "derived", None)
    if callable(derived):
        return derived("dnd2024.reducer.conditions", build)
    return build()


def _species_offers(
    snapshot: Mapping[str, Any], target_id: str, character: Mapping[str, Any],
    source_actor_id: str, distance: int | None, bundle: Any,
) -> list[dict[str, Any]]:
    resolver = SpeciesTraitResolver(bundle)
    labels = resolver.trait_labels(dict(character))
    resources = character.get("resources") or {}
    resources = resources if isinstance(resources, Mapping) else {}
    species_state = resources.get("species")
    species_state = species_state if isinstance(species_state, Mapping) else {}
    offers: list[dict[str, Any]] = []
    for rule in resolver.active_rules(dict(character)):
        if str(rule.get("trigger") or "") != "on_damaged_reaction":
            continue
        uses = rule.get("uses")
        resource_id = (
            str(uses.get("resource_id") or "") if isinstance(uses, Mapping) else ""
        )
        if resource_id:
            pool = species_state.get(resource_id)
            if not isinstance(pool, Mapping) or int(pool.get("current", 0) or 0) < 1:
                continue
        rule_id = str(rule.get("rule_id") or "")
        trait_id = str(rule.get("trait_id") or "")
        source_ref = str(rule.get("source_ref") or "")
        name = ""
        for key in (rule_id, trait_id):
            value = labels.get(str(key))
            if isinstance(value, str) and value:
                name = value
                break
        if not name:
            name = str(rule_id or trait_id)
        for effect in rule.get("effects") or []:
            if not isinstance(effect, Mapping):
                continue
            kind = str(effect.get("kind") or "")
            cost: dict[str, Any] = {"slot": "reaction"}
            if resource_id:
                cost["resources"] = [{"id": resource_id, "amount": 1}]
            if kind == "damage_reduction_reaction":
                dice = str(effect.get("dice") or "")
                if NDM_DICE_RE.match(dice) is None:
                    continue
                ability = str(effect.get("ability") or "con")
                payload = {
                    "feature_id": source_ref,
                    "rule_id": rule_id,
                    "trait_id": trait_id,
                    "name": name,
                    "mode": "reaction_defense",
                    "effect_kind": "damage_reduction",
                    "reduction_dice": dice,
                    "reduction_ability": ability,
                    "reduction_level_scale": 0,
                    "class_level": 0,
                    "redirect": {},
                    "resource_id": resource_id,
                    "resource_amount": 1,
                    "source_kind": "species",
                }
                offers.append({
                    "offer_id": f"feature:{source_ref}:damage_reduction",
                    "kind": "feature",
                    "source_ref": source_ref,
                    "name": name,
                    "cost": cost,
                    "preview": {
                        "effect_kind": "damage_reduction",
                        "dice": dice,
                        "ability": ability,
                    },
                    "payload": payload,
                })
            elif kind == "retaliate_damage":
                dice = str(effect.get("dice") or "")
                if NDM_DICE_RE.match(dice) is None:
                    continue
                damage_type = str(effect.get("damage_type") or "")
                if not damage_type:
                    continue
                if (
                    not source_actor_id
                    or source_actor_id == target_id
                    or distance is None
                    or distance > SPECIES_RETALIATE_RANGE_FT
                ):
                    continue
                payload = {
                    "feature_id": source_ref,
                    "rule_id": rule_id,
                    "trait_id": trait_id,
                    "name": name,
                    "mode": "reaction_defense",
                    "effect_kind": "retaliate_damage",
                    "retaliate_dice": dice,
                    "retaliate_damage_type": damage_type,
                    "retaliate_range_ft": SPECIES_RETALIATE_RANGE_FT,
                    "resource_id": resource_id,
                    "resource_amount": 1,
                    "source_kind": "species",
                }
                offers.append({
                    "offer_id": f"feature:{source_ref}:retaliate_damage",
                    "kind": "feature",
                    "source_ref": source_ref,
                    "name": name,
                    "cost": cost,
                    "preview": {
                        "effect_kind": "retaliate_damage",
                        "dice": dice,
                        "damage_type": damage_type,
                        "range_ft": SPECIES_RETALIATE_RANGE_FT,
                    },
                    "payload": payload,
                })
    return offers


def _casting_actor_view(
    character: Mapping[str, Any], bundle: Any, actor_id: str,
) -> dict[str, Any]:
    from ..projections import class_features

    features = class_features(bundle)
    feature_projection = features.actor_projection(dict(character))
    casting = spellcasting_projection(dict(character), features, feature_projection)
    class_magic = (character.get("spellcasting") or {}).get("class")
    class_magic = class_magic if isinstance(class_magic, Mapping) else {}
    resources = character.get("resources")
    resources = resources if isinstance(resources, Mapping) else {}
    return {
        "actor_id": actor_id,
        "spell_refs": list(casting["spell_refs"]),
        "class_spell_refs": list(casting["class_spell_refs"]),
        "slots": deepcopy(class_magic.get("slots_current") or {}),
        "font_slots": deepcopy(casting["font_slots"]),
        "spell_grants": deepcopy(casting["spell_grants"]),
        "free_cast_slots": deepcopy(casting["free_cast_slots"]),
        "species_resources": deepcopy(resources.get("species") or {}),
        "class_resources": deepcopy(casting["class_resources"]),
    }


def _spell_slot_options(
    actor_view: Mapping[str, Any], spell_ref: str, spell_level: int,
) -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = []
    if spell_level >= 1 and free_cast_resource(
        dict(actor_view), spell_ref, int(spell_level),
    ) is not None:
        options.append({"slot_level": 0, "free_cast": True})
    levels = {
        int(level)
        for pool in (actor_view.get("slots"), actor_view.get("font_slots"))
        if isinstance(pool, Mapping)
        for level, count in pool.items()
        if int(count or 0) > 0 and int(level) >= spell_level
    }
    options.extend({"slot_level": level, "free_cast": False} for level in sorted(levels))
    return options


def _spell_offers(
    target_id: str, character: Mapping[str, Any], source_actor_id: str,
    distance: int | None, bundle: Any,
    *, cover_level: str = "none",
) -> list[dict[str, Any]]:
    from ..projections import spell_catalog

    raw = bundle.get("combat_catalog", "srd_combat_core") or {}
    effects = raw.get("spell_effects") if isinstance(raw, Mapping) else None
    if not isinstance(effects, Mapping) or not effects:
        return []
    if cover_level == "total":
        return []
    conditions = character.get("conditions") or {}
    if (
        "blinded" in conditions
        or "rage" in conditions
        or condition_flags(_condition_registry(bundle), conditions)["blocks_spellcasting"]
    ):
        return []
    actor_view = _casting_actor_view(character, bundle, target_id)
    catalog = spell_catalog(bundle)
    offers: list[dict[str, Any]] = []
    for spell_ref in actor_view["spell_refs"]:
        spell_id = str(spell_ref).removeprefix("spell:")
        effect = effects.get(spell_id)
        if not isinstance(effect, Mapping):
            continue
        try:
            shape = shape_of(effect)
        except KeyError:
            continue
        if (
            shape.window is not Window.AFTER_DAMAGE
            or str(effect.get("trigger") or "") != AFTER_DAMAGE_TRIGGER
        ):
            continue
        range_ft = int(effect.get("range") or 0)
        if range_ft <= 0 or distance is None or distance > range_ft:
            continue
        spell = catalog.get(str(spell_ref))
        if spell is None:
            continue
        spell_level = int(spell.get("level", 0) or 0)
        slot_options = _spell_slot_options(actor_view, str(spell_ref), spell_level)
        if not slot_options:
            continue
        offers.append({
            "offer_id": f"spell:{spell_id}",
            "kind": "spell",
            "source_ref": str(spell_ref),
            "name": spell_label(bundle, str(spell_ref)) or str(
                spell.get("name") or spell_id,
            ),
            "cost": {"slot": "reaction"},
            "slot_options": slot_options,
            "preview": {
                "save": str(effect.get("save") or ""),
                "damage": str(effect.get("damage") or ""),
                "damage_type": str(effect.get("damage_type") or ""),
                "half_on_success": bool(effect.get("half_on_success")),
            },
            "payload": {
                "spell_ref": str(spell_ref),
                "spell_id": spell_id,
                "slot_levels": [row["slot_level"] for row in slot_options],
            },
        })
    return offers


def build_after_damage_offers(
    snapshot: Mapping[str, Any], target_id: str, character: Mapping[str, Any],
    event: Mapping[str, Any], bundle: Any,
) -> list[dict[str, Any]]:
    """Collect every offer for one ``after_damage`` window."""

    combat = (snapshot.get("ruleset_state") or {}).get("combat") or {}
    source_actor_id = str(event.get("source_actor_id") or "")
    has_source = (
        bool(source_actor_id) and source_actor_id != target_id
        and combat_actor_exists(snapshot, combat, source_actor_id)
    )
    distance = combat_distance(combat, target_id, source_actor_id) if has_source else None
    resources = character.get("resources") or {}
    damage = int(event.get("amount") or -int(event.get("delta", 0) or 0))
    hp_with_temporary = int(resources.get("hp", 0) or 0) + int(resources.get("temp_hp", 0) or 0)
    survives = damage < hp_with_temporary
    offers: list[dict[str, Any]] = []
    if not event.get(SPECIES_REACTION_HANDLED_KEY):
        offers.extend(_species_offers(
            snapshot, target_id, character, source_actor_id,
            distance if survives else None, bundle,
        ))
    if has_source and survives:
        raw_cover_map = combat.get("cover")
        raw_cover = (
            raw_cover_map.get(source_actor_id)
            if isinstance(raw_cover_map, Mapping)
            else None
        )
        source_cover = (
            str(raw_cover.get("level") or "none")
            if isinstance(raw_cover, Mapping)
            else str(raw_cover or "none")
        )
        spells = _spell_offers(
            target_id, character, source_actor_id, distance, bundle,
            cover_level=source_cover,
        )
        economy = combat.get("economy") or {}
        if economy.get("actor_id") == target_id:
            if economy.get("quickened_cast") or economy.get("slot_spell_cast"):
                for spell in spells:
                    spell["slot_options"] = [
                        slot for slot in spell["slot_options"]
                        if slot["slot_level"] == 0 and not economy.get("quickened_cast")
                    ]
                    spell["payload"]["slot_levels"] = [
                        slot["slot_level"] for slot in spell["slot_options"]
                    ]
        offers.extend(spell for spell in spells if spell["slot_options"])
    return offers


def maybe_open_after_damage_window(
    snapshot: dict[str, Any], target_id: str, character: Mapping[str, Any],
    event: Mapping[str, Any], bundle: Any,
) -> bool:
    """Hold a would-be damage event and open the generic trigger window."""

    if bundle is None:
        return False
    combat = snapshot["ruleset_state"]["combat"]
    if str(combat.get("status") or "") != "active":
        return False
    if event.get("healing") or int(event.get("delta", 0) or 0) >= 0:
        return False
    if event.get(TRIGGER_WINDOW_RESOLVED_KEY) or event.get(
        SPECIES_REACTION_RESOLVED_KEY,
    ):
        return False
    resources = character.get("resources") or {}
    before_hp = int(resources.get("hp", 0) or 0)
    if before_hp <= 0:
        return False
    gate_actor = {
        "actor_id": target_id,
        "hp": before_hp,
        "conditions": character.get("conditions") or {},
    }
    if reaction_gate_reason(
        combat, gate_actor, _condition_registry(bundle),
    ) is not None:
        return False
    pending = combat.setdefault("pending_decisions", [])
    for row in pending:
        if not isinstance(row, Mapping):
            continue
        if row.get("kind") in {
            TRIGGER_WINDOW_DECISION, SPECIES_DAMAGE_REACTION_DECISION,
        } and row.get("actor_id") == target_id:
            return False
    offers = build_after_damage_offers(snapshot, target_id, character, event, bundle)
    if not offers:
        return False
    kind, raw_id = _actor_kind(target_id)
    sequence = len(pending)
    summary: dict[str, Any] = {
        "source_actor_id": str(event.get("source_actor_id") or ""),
    }
    damage_type = str(event.get("damage_type") or "")
    if damage_type:
        summary["damage_type"] = damage_type
    summary["amount"] = int(event.get("amount", 0) or 0)
    decision = {
        "decision_id": (
            f"trigger-window:{AFTER_DAMAGE_TRIGGER}:{target_id}:"
            f"{int(combat.get('round', 0) or 0)}:"
            f"{int(combat.get('turn_index', 0) or 0)}:{before_hp}:{sequence}"
        ),
        "kind": TRIGGER_WINDOW_DECISION,
        "trigger": AFTER_DAMAGE_TRIGGER,
        "phase": TRIGGER_REGISTRY[AFTER_DAMAGE_TRIGGER]["phase"],
        "actor_id": target_id,
        "source_actor_id": str(event.get("source_actor_id") or ""),
        "assigned_to": raw_id if kind == "player" else "",
        "options": ["use", "decline"],
        "max_picks": TRIGGER_REGISTRY[AFTER_DAMAGE_TRIGGER]["max_picks"],
        "offers": offers,
        "trigger_summary": summary,
        "trigger_payload": {"damage_event": deepcopy(dict(event))},
    }
    pending.append(decision)
    snapshot.setdefault("emitted_events", []).append({
        "type": "dnd2024.decision.pending", **deepcopy(decision),
    })
    return True


def public_offer(offer: Any) -> dict[str, Any] | None:
    """Project one offer for a non-GM viewer; internal payload stays hidden."""

    if not isinstance(offer, Mapping):
        return None
    fields = TRIGGER_REGISTRY[AFTER_DAMAGE_TRIGGER]["public_offer_fields"]
    return {
        key: deepcopy(offer[key]) for key in fields if key in offer
    }
