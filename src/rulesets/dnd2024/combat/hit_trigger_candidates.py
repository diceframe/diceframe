"""Candidates and effective state for the unified hit-trigger window (S0-HT1).

Option providers feed one window:

* feature triggers -- owned features whose declaration passes the pure
  hit-trigger contract (``features.hit_trigger_contract``), qualified by the
  attack's declared ``attack_kinds``;
* species triggers -- active species ``on_hit`` rules backed by their shared
  species resource pool;
* item triggers -- ``weapon_riders`` rows carrying ``charge_cost`` (IT-24);
* spell triggers -- known spells whose shape window is ``Window.ON_HIT`` and
  whose effect row's ``trigger`` predicate matches this attack.

``effective_state`` is the only implementation of "what would still be
available after these picks": offer, validation and finisher all call it, so
the panel's list, the server's refusal and the settlement can never disagree.
Nothing here mutates canonical state.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping

from src.rulesets.dnd2024.character.species_rules import (
    SpeciesTraitResolver,
    species_hit_rider_effects,
)
from src.rulesets.dnd2024.features.capability_costs import (
    ChosenSpellSlotCost,
    ResourceCost,
    SpellSlotCost,
)
from src.rulesets.dnd2024.features.hit_trigger_contract import (
    hit_trigger_damage_dice,
    hit_trigger_declaration,
)
from src.rulesets.dnd2024.spells.casting import free_cast_resource, spell_cost_events
from .invocation_effects import spell_slot_route
from .item_triggers import (
    ITEM_TRIGGER_PREFIX,
    apply_item_trigger_pick,
    item_hit_trigger_rows,
)
from .primitives import attack_kind_matches, rider_attack_kind, size_at_most, slot_available
from .check_modes import condition_flags
from .spell_shapes import Window, shape_of

HIT_DIE_ORDER = ("d6", "d8", "d10", "d12", "d20")
FEATURE_TRIGGER_PREFIX = "feature:"
SPELL_TRIGGER_PREFIX = "spell:"
SPECIES_TRIGGER_PREFIX = "species:"


def hit_dice_pool(actor: Mapping[str, Any]) -> dict[str, int]:
    """The actor's Hit Die pool; wild shape overlays replace it with a display string."""

    raw = actor.get("hit_dice")
    if not isinstance(raw, Mapping):
        return {}
    return {str(die): int(count or 0) for die, count in raw.items()}


def actor_hit_dice_pool(
    engine: Any, instance: Any, actor: Mapping[str, Any],
) -> dict[str, int]:
    """The actor's Hit Point Dice, preferring the canonical character sheet.

    Wild Shape keeps the character's Hit Point Dice, but ``_shaped_view``
    writes the form's hit-dice text (``"2d8"``) into the actor view's slot, so
    a non-mapping view value is not "no pool" while a canonical sheet exists.
    Actors without a canonical sheet (enemies) fall back to the view's mapping.
    """

    if actor.get("kind") in {"player", "companion"}:
        character = engine._canonical_for_actor(
            instance, str(actor.get("actor_id") or ""),
        )
        resources = (
            character.get("resources") if isinstance(character, Mapping) else None
        )
        raw = resources.get("hit_dice") if isinstance(resources, Mapping) else None
        if isinstance(raw, Mapping):
            return hit_dice_pool({"hit_dice": raw})
    return hit_dice_pool(actor)


def available_hit_die(hit_dice: Mapping[str, Any]) -> tuple[str, int]:
    """The first Hit Die the pool can spend, and its sides (``""``/0 if none)."""

    for die in HIT_DIE_ORDER:
        count = int(hit_dice.get(die, 0) or 0)
        if count > 0:
            return die, int(die[1:])
    return "", 0


@dataclass
class EffectiveState:
    """Mutable preview of action economy and spent resources for window picks."""

    action_economy: dict[str, Any]
    slots: dict[str, int]
    font_slots: dict[str, int]
    class_resources: list[dict[str, Any]]
    free_cast_slots: list[dict[str, Any]]
    spell_grants: list[dict[str, Any]]
    hit_dice: dict[str, int]
    species_resources: dict[str, Any] = field(default_factory=dict)
    picked: set[str] = field(default_factory=set)
    #: 物品充能行的预览余额（state_key -> 剩余充能）；lazy 初值取自 canonical，
    #: 同一窗口多次 pick 从这里扣减，重算候选时余额不足的行直接消失。
    item_charges: dict[str, int] = field(default_factory=dict)

    def actor_view(self, base: Mapping[str, Any]) -> dict[str, Any]:
        return {
            **base,
            "slots": self.slots,
            "font_slots": self.font_slots,
            "class_resources": self.class_resources,
            "species_resources": self.species_resources,
            "free_cast_slots": self.free_cast_slots,
            "spell_grants": self.spell_grants,
        }


def effective_state(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor: Mapping[str, Any], picks: Any,
) -> EffectiveState:
    """The effective economy/slots/resources after applying ``picks`` in order."""

    state = EffectiveState(
        action_economy=deepcopy(dict(combat.get("economy") or {})),
        slots={
            str(level): int(count or 0)
            for level, count in (actor.get("slots") or {}).items()
        },
        font_slots={
            str(level): int(count or 0)
            for level, count in (actor.get("font_slots") or {}).items()
        },
        class_resources=[
            deepcopy(dict(row))
            for row in actor.get("class_resources") or []
            if isinstance(row, Mapping)
        ],
        free_cast_slots=[
            deepcopy(dict(row))
            for row in actor.get("free_cast_slots") or []
            if isinstance(row, Mapping)
        ],
        spell_grants=[
            deepcopy(dict(row))
            for row in actor.get("spell_grants") or []
            if isinstance(row, Mapping)
        ],
        hit_dice=actor_hit_dice_pool(engine, instance, actor),
        species_resources={
            str(resource_id): deepcopy(dict(entry))
            for resource_id, entry in (actor.get("species_resources") or {}).items()
            if isinstance(entry, Mapping)
        },
    )
    for pick in picks or []:
        if not isinstance(pick, Mapping):
            continue
        trigger_id = str(pick.get("trigger_id") or "")
        state.picked.add(trigger_id)
        if trigger_id.startswith(FEATURE_TRIGGER_PREFIX):
            _apply_feature_pick(engine, state, pick, trigger_id, actor)
        elif trigger_id.startswith(SPELL_TRIGGER_PREFIX):
            _apply_spell_pick(engine, state, pick, trigger_id, actor)
        elif trigger_id.startswith(SPECIES_TRIGGER_PREFIX):
            _apply_species_pick(engine, state, trigger_id, actor)
        elif trigger_id.startswith(ITEM_TRIGGER_PREFIX):
            apply_item_trigger_pick(engine, instance, actor, state, pick)
    return state


def _spend_economy(state: EffectiveState, slot: str) -> None:
    if slot:
        state.action_economy[slot] = max(
            0, int(state.action_economy.get(slot, 0) or 0) - 1,
        )


def _feature_contract(engine: Any, feature_id: str) -> dict[str, Any] | None:
    definition = engine.features.feature_definition(feature_id)
    if definition is None:
        return None
    return hit_trigger_declaration(definition.parameters)


def _apply_feature_pick(
    engine: Any, state: EffectiveState, pick: Mapping[str, Any],
    trigger_id: str, actor: Mapping[str, Any],
) -> None:
    feature_id = trigger_id.removeprefix(FEATURE_TRIGGER_PREFIX)
    contract = _feature_contract(engine, feature_id)
    if contract is None or contract.get("cost") is None:
        return
    cost = contract["cost"]
    _spend_economy(state, cost.slot)
    for resource in cost.resources:
        if isinstance(resource, ChosenSpellSlotCost):
            level = str(pick.get("slot_level") or "")
            state.slots[level] = max(0, int(state.slots.get(level, 0) or 0) - 1)
        elif isinstance(resource, SpellSlotCost):
            level = str(resource.level)
            state.slots[level] = max(0, int(state.slots.get(level, 0) or 0) - 1)
        elif isinstance(resource, ResourceCost):
            _spend_class_resource(state, resource.resource_id, resource.amount)


def _spend_class_resource(
    state: EffectiveState, resource_id: str, amount: int,
) -> None:
    for row in state.class_resources:
        if str(row.get("id") or "") == resource_id:
            row["current"] = max(
                0, int(row.get("current", 0) or 0) - int(amount),
            )
            return
    # Species spell grants also spend ``class_resource.spent`` but settle
    # against ``resources.species`` (S4), mirrored in ``species_resources``.
    entry = state.species_resources.get(resource_id)
    if isinstance(entry, dict):
        entry["current"] = max(
            0, int(entry.get("current", 0) or 0) - int(amount),
        )


def _species_active_rule(
    engine: Any, actor: Mapping[str, Any], trigger_id: str,
) -> dict[str, Any] | None:
    """The active species rule whose ``source_ref`` names this trigger row."""

    character = engine._feature_character(actor)
    for rule in SpeciesTraitResolver(engine.bundle).active_rules(character):
        if str(rule.get("source_ref") or "") == trigger_id:
            return rule
    return None


def _apply_species_pick(
    engine: Any, state: EffectiveState, trigger_id: str,
    actor: Mapping[str, Any],
) -> None:
    rule = _species_active_rule(engine, actor, trigger_id)
    if rule is None:
        return
    uses = rule.get("uses")
    if not isinstance(uses, Mapping):
        return
    resource_id = str(uses.get("resource_id") or "")
    entry = state.species_resources.get(resource_id)
    if not resource_id or not isinstance(entry, dict):
        return
    entry["current"] = max(0, int(entry.get("current", 0) or 0) - 1)


def _apply_spell_pick(
    engine: Any, state: EffectiveState, pick: Mapping[str, Any],
    trigger_id: str, actor: Mapping[str, Any],
) -> None:
    spell = engine.spells.get(trigger_id)
    if spell is None:
        return
    slot_level = int(pick.get("slot_level", spell["level"]))
    cost = (
        "bonus_action" if str(spell["casting_time"]).startswith("Bonus Action")
        else "action"
    )
    _spend_economy(state, cost)
    if int(spell["level"]) == 0:
        return
    try:
        events = spell_cost_events(state.actor_view(actor), spell, slot_level)
    except ValueError:
        return
    for event in events:
        event_type = event.get("type")
        if event_type == "dnd2024.spell.slot_spent":
            level = str(event["slot_level"])
            state.slots[level] = max(0, int(state.slots.get(level, 0) or 0) - 1)
        elif event_type == "dnd2024.spell.font_slot_spent":
            level = str(event["slot_level"])
            state.font_slots[level] = max(
                0, int(state.font_slots.get(level, 0) or 0) - 1,
            )
        elif event_type == "dnd2024.free_cast.spent":
            for row in state.free_cast_slots:
                if (
                    str(row.get("slot_id") or "") == str(event.get("free_slot_id") or "")
                    and row.get("uses_remaining") is not None
                ):
                    row["uses_remaining"] = max(
                        0, int(row["uses_remaining"]) - 1,
                    )
        elif event_type == "dnd2024.feat_spell.free_cast_spent":
            for row in state.spell_grants:
                if (
                    str(row.get("feat_ref") or "") == str(event.get("feat_ref") or "")
                    and row.get("free_cast_available")
                ):
                    row["free_cast_available"] = False
        elif event_type == "dnd2024.class_resource.spent":
            _spend_class_resource(
                state, str(event.get("resource_id") or ""),
                int(event.get("amount") or 1),
            )
    if int(spell["level"]) > 0 and slot_level > 0:
        # A spell pick is a real cast: it sets the once-per-turn slot flag.
        state.action_economy["slot_spell_cast"] = True


def candidate_rows(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor: Mapping[str, Any], state: EffectiveState, *,
    weapon: Mapping[str, Any], target_id: str,
) -> list[dict[str, Any]]:
    """Available trigger rows: features in catalog order, then spells in list order."""

    if actor.get("kind") not in {"player", "companion"}:
        return []
    character = engine._feature_character(actor)
    distance = (
        engine._distance(combat, str(actor["actor_id"]), target_id)
        if target_id else None
    )
    rows = _feature_rows(
        engine, combat, actor, character, state, weapon, distance=distance,
    )
    rows.extend(_species_rows(
        engine, instance, combat, character, state, target_id=target_id,
    ))
    rows.extend(item_hit_trigger_rows(
        engine, instance, combat, actor, state,
        weapon=weapon, target_id=target_id,
    ))
    rows.extend(_spell_rows(engine, combat, actor, state, weapon, target_id))
    return rows


def _species_rows(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    character: Mapping[str, Any],
    state: EffectiveState, *, target_id: str,
) -> list[dict[str, Any]]:
    """Species ``on_hit`` riders offered by the active ``hit_rider`` rules.

    Each row carries its shared species pool cost, so it is never "free": the
    AI's auto-pick leaves it alone and the player decides whether to spend a
    use.  The rule's effect payload (damage, condition, speed penalty) is
    settled by the species pick handler, not through the optional-condition
    or heal switches of feature contracts.
    """

    resolver = SpeciesTraitResolver(engine.bundle)
    labels = resolver.trait_labels(character)
    size_limit_checked = False
    target_size = ""
    rows: list[dict[str, Any]] = []
    for rule in resolver.active_rules(character):
        if str(rule.get("trigger") or "") != "on_hit":
            continue
        trigger_id = str(rule.get("source_ref") or "")
        if not trigger_id or trigger_id in state.picked:
            continue
        effects = species_hit_rider_effects(rule)
        if not effects:
            continue
        damage = next(
            (effect["damage"] for effect in effects
             if isinstance(effect.get("damage"), Mapping)),
            None,
        )
        condition = next(
            (effect["condition"] for effect in effects
             if isinstance(effect.get("condition"), Mapping)),
            None,
        )
        speed_penalty = next(
            (effect["speed_penalty"] for effect in effects
             if isinstance(effect.get("speed_penalty"), Mapping)),
            None,
        )
        if damage is None and condition is None and speed_penalty is None:
            continue
        uses = rule.get("uses")
        resource_id = (
            str(uses.get("resource_id") or "") if isinstance(uses, Mapping) else ""
        )
        if resource_id:
            pool = state.species_resources.get(resource_id)
            if not isinstance(pool, Mapping) or int(pool.get("current", 0) or 0) < 1:
                continue
        size_at_most_limit = ""
        if condition is not None:
            size_at_most_limit = str(condition.get("max_target_size") or "")
            if size_at_most_limit:
                if not size_limit_checked:
                    target = (
                        engine._actor_view(instance, combat, target_id)
                        if target_id else {}
                    )
                    target_size = str(target.get("size") or "")
                    size_limit_checked = True
                if not size_at_most(target_size, size_at_most_limit):
                    continue
        rule_id = str(rule.get("rule_id") or "")
        trait_id = str(rule.get("trait_id") or "")
        row: dict[str, Any] = {
            "trigger_id": trigger_id,
            "source": "species",
            "feature_id": trigger_id,
            "rule_id": rule_id,
            # Option rules (Giant Ancestry gifts) carry their own localized
            # label keyed by rule id; fall back to the trait label, never a
            # title-cased English guess.
            "name": str(
                labels.get(rule_id) or labels.get(trait_id) or rule_id or trait_id
            ),
            "owner": "species",
            "cost": {
                "slot": "",
                "resources": (
                    [{"resource_id": resource_id, "amount": 1}]
                    if resource_id else []
                ),
                "timing": "",
            },
            "damage_dice": str(damage.get("dice") or "") if damage else "",
            "damage_types": (
                [str(damage.get("type") or "")] if damage else []
            ),
            "once_per_turn": False,
        }
        if condition is not None:
            row["condition"] = {
                "code": str(condition.get("code") or ""),
                "optional": False,
                **(
                    {"size_at_most": size_at_most_limit}
                    if size_at_most_limit else {}
                ),
            }
        if speed_penalty is not None:
            row["speed_penalty"] = deepcopy(dict(speed_penalty))
        rows.append(row)
    return rows


def _feature_rows(
    engine: Any, combat: Mapping[str, Any], actor: Mapping[str, Any],
    character: Mapping[str, Any], state: EffectiveState,
    weapon: Mapping[str, Any], *, distance: int | None = None,
) -> list[dict[str, Any]]:
    actor_id = str(actor["actor_id"])
    kind = rider_attack_kind(dict(weapon), distance)
    pact_weapon = bool(weapon.get("pact_weapon"))
    hit_dice = state.hit_dice
    die, _sides = available_hit_die(hit_dice)
    hit_dice_available = sum(int(count or 0) for count in hit_dice.values())
    rows: list[dict[str, Any]] = []
    for definition in engine.features.features_for(character):
        contract = hit_trigger_declaration(definition.parameters)
        if contract is None:
            continue
        trigger_id = f"{FEATURE_TRIGGER_PREFIX}{definition.id}"
        if trigger_id in state.picked:
            continue
        if contract["once_per_turn"] and engine._feature_used_this_turn(
            combat, actor_id, definition.id,
        ):
            continue
        if not attack_kind_matches(
            contract["attack_kinds"], kind, pact_weapon=pact_weapon,
        ):
            continue
        cost = contract.get("cost")
        slot = cost.slot if cost is not None else ""
        if slot and not slot_available(state.action_economy, slot):
            continue
        resources_public: list[dict[str, Any]] = []
        available_levels: list[int] = []
        usable = True
        if cost is not None:
            for resource in cost.resources:
                if isinstance(resource, ChosenSpellSlotCost):
                    levels = sorted(
                        int(level) for level, count in state.slots.items()
                        if int(count or 0) > 0 and 1 <= int(level) <= 9
                    )
                    if not levels:
                        usable = False
                        break
                    available_levels = sorted(set([*available_levels, *levels]))
                    resources_public.append({
                        "spell_slot": "choice", "available_levels": levels,
                    })
                elif isinstance(resource, SpellSlotCost):
                    if int(state.slots.get(str(resource.level), 0) or 0) < 1:
                        usable = False
                        break
                    available_levels = sorted(
                        set([*available_levels, int(resource.level)]),
                    )
                    resources_public.append({
                        "spell_slot": int(resource.level), "amount": 1,
                    })
                elif isinstance(resource, ResourceCost):
                    pool = next(
                        (
                            item for item in state.class_resources
                            if str(item.get("id") or "") == resource.resource_id
                        ),
                        None,
                    )
                    if pool is None or int(pool.get("current", 0) or 0) < resource.amount:
                        usable = False
                        break
                    resources_public.append({
                        "resource_id": resource.resource_id,
                        "amount": resource.amount,
                    })
        if not usable:
            continue
        row: dict[str, Any] = {
            "trigger_id": trigger_id,
            "source": "feature",
            "feature_id": definition.id,
            "owner": str(getattr(definition, "owner", "") or ""),
            "cost": {
                "slot": slot,
                "resources": resources_public,
                "timing": cost.timing if cost is not None else "",
            },
            "damage_dice": hit_trigger_damage_dice(contract, engine.features, character),
            "damage_types": list(contract["damage_types"]),
            "once_per_turn": bool(contract["once_per_turn"]),
        }
        if contract.get("damage_dice_per_slot_level"):
            row["damage_dice_per_slot_level"] = contract["damage_dice_per_slot_level"]
        if available_levels:
            row["available_slot_levels"] = available_levels
            row["default_slot_level"] = available_levels[0]
        condition = contract.get("condition")
        if condition is not None:
            row["condition"] = {
                "code": condition["condition"],
                "optional": bool(condition.get("optional")),
                **(
                    {"size_at_most": condition["size_at_most"]}
                    if condition.get("size_at_most") else {}
                ),
            }
            row["condition_spec"] = dict(condition)
        heal = contract.get("heal")
        if heal is not None:
            row["heal"] = dict(heal)
            row["hit_die"] = die
            row["hit_dice_available"] = hit_dice_available
        rows.append(row)
    return rows


def _melee_hit_matches(
    engine: Any, combat: Mapping[str, Any], weapon: Mapping[str, Any],
    actor_id: str, target_id: str, effect: Mapping[str, Any],
) -> bool:
    """The effect row's ``trigger`` predicate; unknown values fail closed."""

    trigger = str(effect.get("trigger") or "")
    if trigger != "melee_hit":
        return False
    if weapon.get("ranged"):
        return False
    return engine._distance(combat, actor_id, target_id) <= int(
        weapon.get("range", 5),
    )


def _spell_rows(
    engine: Any, combat: Mapping[str, Any], actor: Mapping[str, Any],
    state: EffectiveState, weapon: Mapping[str, Any], target_id: str,
) -> list[dict[str, Any]]:
    if "rage" in (actor.get("conditions") or {}):
        return []
    if condition_flags(
        engine.catalog.conditions, actor.get("conditions") or {},
    )["blocks_spellcasting"]:
        return []
    actor_id = str(actor["actor_id"])
    effective_actor = state.actor_view(actor)
    rows: list[dict[str, Any]] = []
    from ..spells.sources import actor_spell_source

    for ref in actor.get("spell_refs") or []:
        ref = str(ref)
        if ref in state.picked:
            continue
        source = actor_spell_source(actor, ref)
        spell = engine.spells.get(ref, source=source)
        effect = engine.catalog.spell_effect(ref, source=source)
        if spell is None or effect is None:
            continue
        if shape_of(effect).window is not Window.ON_HIT:
            continue
        if not _melee_hit_matches(
            engine, combat, weapon, actor_id, target_id, effect,
        ):
            continue
        cost_slot = (
            "bonus_action" if str(spell["casting_time"]).startswith("Bonus Action")
            else "action"
        )
        if not slot_available(state.action_economy, cost_slot):
            continue
        spell_level = int(spell["level"])
        slot_cast_blocked = bool(state.action_economy.get("slot_spell_cast"))
        if spell_level > 0:
            levels = [
                int(level) for level, count in state.slots.items()
                if int(count or 0) > 0 and int(level) >= spell_level
                and not slot_cast_blocked
            ]
        else:
            levels = [0]
        route = spell_slot_route(effective_actor, ref)
        if spell_level > 0 and not route:
            levels = []
        if spell_level > 0 and route and not slot_cast_blocked:
            for level, count in state.font_slots.items():
                if int(count or 0) > 0 and int(level) >= spell_level:
                    levels.append(int(level))
        if spell_level > 0 and free_cast_resource(
            effective_actor, ref, spell_level,
        ) is not None:
            levels.append(0)
        levels = sorted(set(levels))
        if not levels:
            continue
        row: dict[str, Any] = {
            "trigger_id": ref,
            "source": "spell",
            "spell_ref": ref,
            "name": str(spell.get("name") or ""),
            "cost": {
                "slot": cost_slot,
                "resources": (
                    [{"spell_slot": "choice", "available_levels": levels}]
                    if spell_level > 0 else []
                ),
                "timing": "",
            },
            "casting_time": str(spell["casting_time"]),
            "level": spell_level,
            "damage_type": str(effect.get("damage_type") or ""),
            "available_slot_levels": levels,
            "default_slot_level": levels[0],
        }
        condition = str(effect.get("condition") or "")
        if condition:
            row["condition"] = {"code": condition}
        rows.append(row)
    return rows
