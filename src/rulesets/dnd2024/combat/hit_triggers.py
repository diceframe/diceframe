"""Unified post-hit trigger window (S0-HT1).

One window, one decision kind (``hit_trigger``), several option providers:
declarative feature triggers, species on-hit rules, item charge riders (IT-24)
and genuinely-spell hit triggers.  All share the window lifecycle, candidate
recomputation, cost preview, atomic single commit and public projection rules;
each settles through its own real path (feature trigger -> hit riders / Hit
Die / condition; item charge rider -> charge spend events + scaled hit rider;
spell -> casting frame, spell slot, upcast dice, concentration, condition).

The window sits at the end of the hit chain: hit reaction (may turn the hit
into a miss) -> damage reduction window -> Savage Attacker -> hit_trigger
(loop until ``done``) -> commit.  It carries no ``next_decision``.  A hit with
no candidate builds no window and commits through the existing path.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import TYPE_CHECKING, Any, Mapping

from src.engine.player_control import is_ai_controlled
from src.rulesets.dnd2024.character.builder import ability_modifier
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
from .check_modes import apply_damage_roll_penalty
from .action_adapter import (
    double_dice_counts,
    formula_node_from_dice_formula,
    roll_damage_node,
)
from .cast_frame import cast_frame_events
from .effect_items import (
    ORDER_HIT_TRIGGER,
    EffectSource,
    damage_item,
    extra_damage_item,
    normalize_spell_effect,
    render_effect,
)
from .hit_trigger_candidates import (
    FEATURE_TRIGGER_PREFIX,
    SPECIES_TRIGGER_PREFIX,
    SPELL_TRIGGER_PREFIX,
    actor_hit_dice_pool,
    available_hit_die,
    candidate_rows,
    effective_state,
)
from .item_triggers import (
    ITEM_TRIGGER_PREFIX,
    item_charge_state_key,
    item_trigger_pick_settlement,
)
from ..items.charges import destroy_check_events
from .primitives import (
    SPECIES_REACTION_HANDLED_KEY,
    SPECIES_RETALIATION_KEY,
    CombatIntentError,
    actor_kind,
    size_at_most,
    weapon_attack_is_ranged,
)
from .species_effects import carry_species_retaliation
from .spell_damage import damage_node_for

HIT_TRIGGER_DECISION = "hit_trigger"
_PICK_KEYS = frozenset({
    "trigger_id", "damage_type", "slot_level", "heal", "condition", "charges",
})
_DICE_PARTS_RE = re.compile(r"^(\d+)d(\d+)$")


def hit_trigger_decision(combat: dict[str, Any], actor_id: str) -> dict[str, Any] | None:
    return next(
        (
            row
            for row in combat.get("pending_decisions", [])
            if row.get("kind") == HIT_TRIGGER_DECISION
            and row.get("actor_id") == actor_id
        ),
        None,
    )


def _scale_by_slot(base: str, per_slot: str, level: int) -> str:
    """``base`` + ``level`` copies of ``per_slot`` as one dice formula."""

    base_match = _DICE_PARTS_RE.match(base)
    slot_match = _DICE_PARTS_RE.match(per_slot)
    if base_match is None or slot_match is None:
        raise CombatIntentError("hit trigger dice are not an NdM formula")
    base_count, base_sides = int(base_match.group(1)), int(base_match.group(2))
    slot_count, slot_sides = int(slot_match.group(1)), int(slot_match.group(2))
    if base_sides != slot_sides:
        raise CombatIntentError(
            "hit trigger per-slot dice must use the same die as its base dice",
        )
    return f"{base_count + level * slot_count}d{base_sides}"


def _normalize_hit_trigger_pick(
    row: Mapping[str, Any], trigger: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate one ``trigger`` object against its row; return the stored pick.

    Every check runs before any event; the caller never spends a resource or
    mutates state on failure.  The normalised pick resolves defaults (single
    damage type, default slot level), so the finisher never re-guesses them.
    """

    if "charges" in trigger and str(row.get("source") or "") != "item":
        raise CombatIntentError("this hit trigger has no charge cost")
    damage_types = list(row.get("damage_types") or [])
    if not damage_types and row.get("damage_type"):
        damage_types = [str(row["damage_type"])]
    has_heal = "heal" in row
    if "damage_type" in trigger:
        if len(damage_types) <= 1:
            raise CombatIntentError("this hit trigger has a fixed damage type")
        damage_type = trigger.get("damage_type")
        if not isinstance(damage_type, str) or damage_type not in damage_types:
            raise CombatIntentError("the declared damage type is not available")
    else:
        damage_type = None
    heal_raw = trigger.get("heal", False)
    if not isinstance(heal_raw, bool):
        raise CombatIntentError("trigger.heal must be a boolean")
    if "heal" in trigger and not has_heal:
        raise CombatIntentError("this hit trigger cannot heal")
    if heal_raw and int(row.get("hit_dice_available", 0) or 0) <= 0:
        raise CombatIntentError("no Hit Point Dice left")
    condition_spec = row.get("condition_spec")
    condition_raw = trigger.get("condition", False)
    if not isinstance(condition_raw, bool):
        raise CombatIntentError("trigger.condition must be a boolean")
    if "condition" in trigger and not (
        isinstance(condition_spec, Mapping) and condition_spec.get("optional")
    ):
        raise CombatIntentError("this hit trigger has no optional condition")
    condition = bool(condition_raw) and isinstance(condition_spec, Mapping)
    if damage_type is None:
        if len(damage_types) > 1:
            if not heal_raw:
                raise CombatIntentError("a hit trigger must choose a damage type")
            selected = None
        elif damage_types:
            selected = str(damage_types[0])
        else:
            selected = None
    else:
        selected = damage_type
    if selected is None and not heal_raw and str(row.get("source") or "") != "species":
        raise CombatIntentError("a hit trigger must choose a damage type")
    pick: dict[str, Any] = {"trigger_id": str(row["trigger_id"])}
    if selected is not None:
        pick["damage_type"] = selected
    if "available_slot_levels" in row:
        levels = list(row.get("available_slot_levels") or [])
        if "slot_level" in trigger:
            level = trigger.get("slot_level")
            if isinstance(level, bool) or not isinstance(level, int) or level not in levels:
                raise CombatIntentError("the selected spell slot is not available")
        else:
            level = int(row.get("default_slot_level", levels[0]))
        pick["slot_level"] = level
    elif "slot_level" in trigger:
        raise CombatIntentError("this hit trigger has no spell slot cost")
    if str(row.get("source") or "") == "item":
        charge_cost = row.get("charge_cost")
        if not isinstance(charge_cost, Mapping):
            raise CombatIntentError("this hit trigger has no charge cost")
        low = int(charge_cost.get("min") or 0)
        high = min(
            int(charge_cost.get("max") or 0),
            int(charge_cost.get("available") or 0),
        )
        if "charges" in trigger:
            charges_value = trigger.get("charges")
            if isinstance(charges_value, bool) or not isinstance(charges_value, int):
                raise CombatIntentError("the selected charge count is not available")
            charges = charges_value
        else:
            charges = low
        if not low <= charges <= high:
            raise CombatIntentError("the selected charge count is not available")
        pick["charges"] = charges
    if heal_raw:
        pick["heal"] = True
    if condition:
        pick["condition"] = True
    return pick


class CombatHitTriggersMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]: ...
        def _all_targets(self, instance: Any, combat: dict[str, Any]) -> list[dict[str, Any]]: ...
        def _current_actor(self, combat: dict[str, Any]) -> str: ...
        def _canonical_for_actor(
            self, instance: Any, actor_id: str,
        ) -> dict[str, Any]: ...
        def _distance(self, combat: dict[str, Any], first: str, second: str) -> int: ...
        @staticmethod
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        @staticmethod
        def _feature_used_this_turn(
            combat: dict[str, Any], actor_id: str, feature_id: str,
        ) -> bool: ...
        def _commit_hit_damage(
            self, instance: Any, combat: dict[str, Any], damage_event: dict[str, Any],
            rng: Any, *, attacker_id: str = "",
        ) -> list[dict[str, Any]]: ...
        def _multiattack_mark_events(
            self, actor: dict[str, Any], target: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _hit_tail_events(
            self, instance: Any, combat: dict[str, Any], attacker_id: str,
            target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
            *, multiplier: float = 1.0,
        ) -> tuple[list[dict[str, Any]], int]: ...
        def _concentration_events(
            self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
            damage: int, rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _hit_condition_events(
            self, instance: Any, combat: dict[str, Any], attacker_id: str,
            target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _committed_punch_and_grab_events(
            self, instance: Any, combat: dict[str, Any], attacker_id: str,
            target: dict[str, Any], damage_event: dict[str, Any],
            total_damage: int, rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _held_attack_hit_events(
            self, instance: Any, combat: dict[str, Any], attacker_id: str,
            target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _enemy_zero_hp_feature_events(
            self, instance: Any, combat: dict[str, Any], source_actor_id: str,
            target: dict[str, Any], damage_taken: int,
        ) -> list[dict[str, Any]]: ...
        def _deferred_species_retaliation_events(
            self, instance: Any, combat: dict[str, Any], defender: dict[str, Any],
            total_damage: int, payload: Any, rng: Any,
        ) -> list[dict[str, Any]]: ...
        @staticmethod
        def _last_hostile_defeated(
            combat: dict[str, Any], target: dict[str, Any], damage: int,
        ) -> bool: ...
        def _condition_immunity_blocker(
            self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
            condition_id: str,
        ) -> dict[str, str] | None: ...
        def _resist_damage(
            self, target: dict[str, Any], amount: int, damage_type: str,
        ) -> tuple[int, str]: ...
        def _spell_source(
            self, effect: Any, spell: Any, spell_ref: str, actor: Any,
            slot_level: int, plan: Any, intent: Any,
        ) -> Any: ...
        def _stamp_persistent_effect(
            self, instance: Any, applied: Any, entry: Any, target: Any,
            duration_code: str, slot_level: int, spell_level: int, *,
            caster: dict[str, Any] | None = None,
        ) -> None: ...
        def _smite_of_protection_events(
            self, actor: dict[str, Any], spell_ref: str,
        ) -> list[dict[str, Any]]: ...
        features: Any
        spells: Any
        catalog: Any
        bundle: Any

    # ---------------------------------------------------------------- offer

    def _hit_trigger_offer(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        weapon: dict[str, Any], target_id: str, damage_event: dict[str, Any],
        request: dict[str, Any],
    ) -> dict[str, Any] | None:
        if (
            actor["kind"] not in {"player", "companion"}
            or not str(request.get("intent_id") or "")
            or self._current_actor(combat) != actor["actor_id"]
        ):
            return None
        state = effective_state(self, instance, combat, actor, [])
        rows = candidate_rows(
            self, instance, combat, actor, state,
            weapon=weapon, target_id=target_id,
        )
        if not rows:
            return None
        return {
            "decision_id": f"hit-trigger:{request['intent_id']}:0",
            "kind": HIT_TRIGGER_DECISION,
            "actor_id": actor["actor_id"],
            "target_id": target_id,
            "assigned_to": (
                actor["id"] if actor["kind"] == "player" else str(instance.gm_uid)
            ),
            "options": ["choice", "done"],
            "critical": bool(damage_event.get("critical")),
            "damage_event": deepcopy(damage_event),
            "picks": [],
            "triggers": rows,
            "intent_id": str(request.get("intent_id") or ""),
            # 私有续接参数：命中时的攻击档案（武器与射程），窗口重算候选时
            # 合法性与建窗当刻同源；永不出公开投影。
            "attack": {"weapon": deepcopy(weapon)},
        }

    def _hit_trigger_rows(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        picks: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        actor = self._actor_view(instance, combat, str(decision["actor_id"]))
        weapon = dict((decision.get("attack") or {}).get("weapon") or {})
        state = effective_state(self, instance, combat, actor, picks)
        rows = candidate_rows(
            self, instance, combat, actor, state,
            weapon=weapon, target_id=str(decision["target_id"]),
        )
        return actor, rows

    # -------------------------------------------------------------- validate

    def _validate_hit_trigger(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        request: dict[str, Any],
    ) -> None:
        option = str(request.get("option") or "")
        if option == "done":
            if "trigger" in request:
                raise CombatIntentError("done takes no trigger")
            return
        if option != "choice":
            raise CombatIntentError("hit trigger option is invalid")
        trigger = request.get("trigger")
        if not isinstance(trigger, Mapping) or not trigger:
            raise CombatIntentError("a hit trigger must be an object")
        unknown = sorted(set(trigger) - _PICK_KEYS)
        if unknown:
            raise CombatIntentError(f"unknown trigger key: {unknown[0]}")
        trigger_id = trigger.get("trigger_id")
        if not isinstance(trigger_id, str) or not trigger_id:
            raise CombatIntentError("a hit trigger must name a trigger_id")
        picks = [
            dict(item) for item in decision.get("picks") or []
            if isinstance(item, Mapping)
        ]
        _actor, rows = self._hit_trigger_rows(instance, combat, decision, picks)
        row = next(
            (item for item in rows if item["trigger_id"] == trigger_id), None,
        )
        if row is None:
            raise CombatIntentError("this hit trigger is not available")
        _normalize_hit_trigger_pick(row, trigger)

    # ----------------------------------------------------------------- finish

    def _finish_hit_trigger(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        request: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        option = str(request.get("option") or "")
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared",
            "decision_id": decision["decision_id"],
            "option": option,
        }]
        picks = [
            dict(item) for item in decision.get("picks") or []
            if isinstance(item, Mapping)
        ]
        if option == "choice":
            trigger = request.get("trigger")
            if not isinstance(trigger, Mapping):
                raise CombatIntentError("a hit trigger must be an object")
            _actor, rows = self._hit_trigger_rows(
                instance, combat, decision, picks,
            )
            row = next(
                (
                    item for item in rows
                    if item["trigger_id"] == str(trigger.get("trigger_id") or "")
                ),
                None,
            )
            if row is None:
                raise CombatIntentError("this hit trigger is not available")
            picks.append(_normalize_hit_trigger_pick(row, trigger))
            _actor, remaining = self._hit_trigger_rows(
                instance, combat, decision, picks,
            )
            if remaining:
                step = len(picks)
                next_decision = {
                    "decision_id": (
                        f"hit-trigger:{decision.get('intent_id', '')}:{step}"
                    ),
                    "kind": HIT_TRIGGER_DECISION,
                    "actor_id": decision["actor_id"],
                    "target_id": decision["target_id"],
                    "assigned_to": decision["assigned_to"],
                    "options": ["choice", "done"],
                    "critical": bool(decision.get("critical")),
                    "damage_event": deepcopy(decision.get("damage_event") or {}),
                    "picks": picks,
                    "triggers": remaining,
                    "intent_id": str(decision.get("intent_id") or ""),
                    "attack": deepcopy(decision.get("attack") or {}),
                }
                carry_species_retaliation(decision, next_decision)
                events.append({"type": "dnd2024.decision.pending", **next_decision})
                return events
        return events + self._commit_hit_trigger(
            instance, combat, decision, picks, rng,
        )

    def _commit_hit_trigger(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        picks: list[dict[str, Any]], rng: Any,
    ) -> list[dict[str, Any]]:
        actor_id = str(decision["actor_id"])
        target_id = str(decision["target_id"])
        actor = self._actor_view(instance, combat, actor_id)
        target = self._actor_view(instance, combat, target_id)
        character = self._feature_character(actor)
        events: list[dict[str, Any]] = []
        damage_event = deepcopy(decision.get("damage_event") or {})
        critical = bool(damage_event.get("critical"))
        rider_rows: list[dict[str, Any]] = []
        feature_uses: list[dict[str, Any]] = []
        spell_picks: list[dict[str, Any]] = []
        condition_picks: list[dict[str, Any]] = []
        speed_picks: list[dict[str, Any]] = []
        heal_picks: list[dict[str, Any]] = []
        destroy_pending: list[dict[str, Any]] = []
        charge_budget: dict[str, int] = {}
        weapon = (decision.get("attack") or {}).get("weapon") or {}
        # 2. Costs and casting frames in pick order.  Spell cost events read
        # the actor view as it stands after the earlier picks, so two picks
        # can never both spend the same font slot or free cast.
        applied: list[dict[str, Any]] = []
        for pick in picks:
            state = effective_state(self, instance, combat, actor, applied)
            current_actor = state.actor_view(actor)
            trigger_id = str(pick.get("trigger_id") or "")
            if trigger_id.startswith(FEATURE_TRIGGER_PREFIX):
                self._hit_trigger_feature_pick(
                    combat, actor_id, character, critical, pick, trigger_id,
                    events, rider_rows, feature_uses, condition_picks, heal_picks,
                )
            elif trigger_id.startswith(SPECIES_TRIGGER_PREFIX):
                self._hit_trigger_species_pick(
                    actor_id, character, pick, trigger_id, events, rider_rows,
                    condition_picks, speed_picks,
                )
            elif trigger_id.startswith(SPELL_TRIGGER_PREFIX):
                from ..spells.sources import actor_spell_source

                source = actor_spell_source(current_actor, trigger_id)
                spell = self.spells.get(trigger_id, source=source)
                effect = self.catalog.spell_effect(trigger_id, source=source)
                if spell is None or effect is None:
                    raise CombatIntentError(
                        "this hit trigger spell is no longer available",
                    )
                slot = int(pick.get("slot_level", spell["level"]))
                from ..spells.wish import wish_stress_tail_events

                events.extend(cast_frame_events(
                    self, current_actor, spell, trigger_id, slot, effect,
                    [target_id], prior_events=events,
                ))
                events.extend(
                    self._smite_of_protection_events(current_actor, trigger_id),
                )
                events.extend(wish_stress_tail_events(
                    self, instance, combat, current_actor, list(events),
                    slot_level=slot, base_level=int(spell.get("level") or 0), rng=rng,
                ))
                spell_picks.append({
                    "spell_ref": trigger_id, "spell": spell,
                    "effect": effect, "slot": slot,
                })
                if str(effect.get("condition") or ""):
                    condition_picks.append({
                        "source": "spell", "spell_ref": trigger_id,
                        "spell": spell, "effect": effect, "slot": slot,
                    })
            elif trigger_id.startswith(ITEM_TRIGGER_PREFIX):
                state_key = item_charge_state_key(trigger_id)
                charge_events, rider, pending, remaining_charges = (
                    item_trigger_pick_settlement(
                        self, instance, actor, weapon, pick, rng=rng,
                        budget=charge_budget.get(state_key),
                    )
                )
                charge_budget[state_key] = remaining_charges
                events.extend(charge_events)
                rider_rows.append(rider)
                if pending is not None:
                    destroy_pending.append(pending)
            else:
                raise CombatIntentError("unknown hit trigger")
            applied.append(pick)
        # 3. Main damage commit, then the once-per-turn marks in pick order.
        if feature_uses:
            marks = damage_event.setdefault("feature_uses", [])
            marks.extend(feature_uses)
        existing = damage_event.get("hit_riders")
        existing = list(existing) if isinstance(existing, list) else []
        if rider_rows:
            damage_event["hit_riders"] = [*existing, *rider_rows]
        events.extend(self._commit_hit_damage(
            instance, combat, damage_event, rng, attacker_id=actor_id,
        ))
        events.extend(self._multiattack_mark_events(actor, target))
        # 4. Hit tail: extra damage parts, riders, stat-block riders.
        tail_events, tail_damage = self._hit_tail_events(
            instance, combat, actor_id, target, damage_event, rng,
        )
        events.extend(tail_events)
        total = int(damage_event.get("amount", 0) or 0) + tail_damage
        # 5. Spell extra damage in pick order; one total for what follows.
        for pick in spell_picks:
            extra_event, damage = self._hit_trigger_spell_damage(
                instance, combat, target, pick, critical, actor, rng,
            )
            events.append(extra_event)
            total += damage
        events.extend(self._concentration_events(instance, combat, target, total, rng))
        for item in condition_picks:
            if item["source"] == "spell":
                events.extend(self._hit_trigger_spell_condition(
                    instance, combat, actor, target, item, total,
                ))
            else:
                events.extend(self._hit_trigger_feature_condition(
                    instance, combat, actor, target, item, total,
                ))
        # 6. Species speed penalties in pick order; same survival rule as the
        # companion condition: a target brought to 0 HP is not slowed.
        for item in speed_picks:
            events.extend(self._hit_trigger_species_speed_penalty(
                instance, combat, actor_id, target, item, total,
            ))
        # 6. Hit Die heals in pick order.
        for item in heal_picks:
            heal = item["heal"]
            events.extend(self._spend_hit_die_heal_events(
                instance, combat, actor_id,
                {
                    "feature_id": item["feature_id"],
                    "die": heal["die"],
                    "add_ability": heal["add_ability"],
                    "minimum": heal["minimum"],
                },
                rng,
            ))
        # 7. Final hit consequences.
        events.extend(self._hit_condition_events(
            instance, combat, actor_id, target, damage_event, rng,
        ))
        events.extend(self._committed_punch_and_grab_events(
            instance, combat, actor_id, target, damage_event, total, rng,
        ))
        events.extend(self._held_attack_hit_events(
            instance, combat, actor_id, target, damage_event, rng,
        ))
        if damage_event.get(SPECIES_REACTION_HANDLED_KEY):
            for event in events:
                if (
                    event.get("type") == "resource.changed"
                    and event.get("resource") == "hp"
                    and str(event.get("target_id") or "") == target_id
                ):
                    event[SPECIES_REACTION_HANDLED_KEY] = True
        ctx = self._ability_rule_context(None)
        weapon = (decision.get("attack") or {}).get("weapon") or {}
        events.extend(self._ability_settled_hit_rule_events(
            instance, combat, events, rng,
            attacker_id=actor_id, target_id=target_id,
            melee=not weapon_attack_is_ranged(
                weapon, self._distance(combat, actor_id, target_id),
            ),
            ctx=ctx,
        ))
        if ctx.hp.get(target_id, int(target.get("hp", 0) or 0)) <= 0:
            events.extend(self._enemy_zero_hp_feature_events(
                instance, combat, actor_id, target, total,
            ))
        events.extend(self._deferred_species_retaliation_events(
            instance, combat, target, total,
            decision.get(SPECIES_RETALIATION_KEY), rng,
        ))
        # 耗尽销毁判定排在本次命中全部效果之后、胜负结算之前：致命一击
        # 烧完最后一点充能时，销毁检定事件不能落到 combat.ended 后面。
        for pending in destroy_pending:
            events.extend(destroy_check_events(
                pending["item"],
                actor_id=actor_id,
                item_ref=str(pending["item_ref"]),
                instance_id=str(pending["instance_id"]),
                remaining_charges=int(pending["remaining"]),
                rng=rng,
            ))
        events.extend(self._ability_victory_events(instance, combat, ctx, target=target))
        return events

    def _hit_trigger_feature_pick(
        self, combat: dict[str, Any], actor_id: str, character: dict[str, Any],
        critical: bool, pick: Mapping[str, Any], trigger_id: str,
        events: list[dict[str, Any]], rider_rows: list[dict[str, Any]],
        feature_uses: list[dict[str, Any]], condition_picks: list[dict[str, Any]],
        heal_picks: list[dict[str, Any]],
    ) -> None:
        feature_id = trigger_id.removeprefix(FEATURE_TRIGGER_PREFIX)
        definition = self.features.feature_definition(feature_id)
        contract = (
            hit_trigger_declaration(definition.parameters)
            if definition is not None else None
        )
        if contract is None:
            raise CombatIntentError("this hit trigger is no longer declared")
        cost = contract.get("cost")
        if cost is not None:
            if cost.slot:
                events.append({
                    "type": "dnd2024.action.spent", "actor_id": actor_id,
                    "resource": cost.slot, "amount": 1,
                })
            for resource in cost.resources:
                if isinstance(resource, ChosenSpellSlotCost):
                    events.append({
                        "type": "dnd2024.spell.slot_spent",
                        "actor_id": actor_id,
                        "slot_level": int(pick.get("slot_level") or 0),
                        "amount": 1, "exchange": True,
                    })
                elif isinstance(resource, SpellSlotCost):
                    events.append({
                        "type": "dnd2024.spell.slot_spent",
                        "actor_id": actor_id,
                        "slot_level": int(resource.level),
                        "amount": 1, "exchange": True,
                    })
                elif isinstance(resource, ResourceCost):
                    events.append({
                        "type": "dnd2024.class_resource.spent",
                        "actor_id": actor_id,
                        "resource_id": resource.resource_id,
                        "amount": resource.amount,
                    })
        damage_type = pick.get("damage_type")
        if damage_type:
            dice = hit_trigger_damage_dice(contract, self.features, character)
            per_slot = contract.get("damage_dice_per_slot_level")
            if per_slot and "slot_level" in pick:
                dice = _scale_by_slot(dice, per_slot, int(pick["slot_level"]))
            rider_rows.append({
                "feature_id": feature_id,
                "owner": str(getattr(definition, "owner", "") or ""),
                "source_actor_id": actor_id,
                "dice": dice,
                "damage_type": str(damage_type),
                # 每回合记账由 feature_uses 统一发，rider 行自己不再发第二次。
                "once_per_turn": False,
            })
        if contract.get("once_per_turn"):
            feature_uses.append({
                "actor_id": actor_id,
                "feature_id": feature_id,
                "round": int(combat.get("round", 0)),
                "turn_index": int(combat.get("turn_index", 0)),
            })
        if pick.get("condition") and contract.get("condition"):
            condition_picks.append({
                "source": "feature", "feature_id": feature_id,
                "condition": dict(contract["condition"]),
            })
        if pick.get("heal") and contract.get("heal"):
            heal_picks.append({
                "feature_id": feature_id, "heal": dict(contract["heal"]),
            })

    def _hit_trigger_species_pick(
        self, actor_id: str, character: Mapping[str, Any],
        pick: Mapping[str, Any], trigger_id: str,
        events: list[dict[str, Any]], rider_rows: list[dict[str, Any]],
        condition_picks: list[dict[str, Any]], speed_picks: list[dict[str, Any]],
    ) -> None:
        """Spend the shared species pool and queue the declared rider parts."""

        rule = next(
            (
                item for item in SpeciesTraitResolver(self.bundle).active_rules(character)
                if str(item.get("source_ref") or "") == trigger_id
            ),
            None,
        )
        if rule is None:
            raise CombatIntentError("this hit trigger is no longer declared")
        uses = rule.get("uses")
        resource_id = (
            str(uses.get("resource_id") or "") if isinstance(uses, Mapping) else ""
        )
        if resource_id:
            events.append({
                "type": "dnd2024.class_resource.spent", "actor_id": actor_id,
                "resource_id": resource_id, "amount": 1,
            })
        selected_type = str(pick.get("damage_type") or "")
        for effect in species_hit_rider_effects(rule):
            damage = effect.get("damage")
            if isinstance(damage, Mapping):
                if selected_type and str(damage.get("type") or "") != selected_type:
                    raise CombatIntentError("the declared damage type is not available")
                rider_rows.append({
                    "feature_id": trigger_id,
                    "owner": "species",
                    "source_actor_id": actor_id,
                    "dice": str(damage.get("dice") or ""),
                    "damage_type": str(damage.get("type") or ""),
                    "once_per_turn": False,
                })
            condition = effect.get("condition")
            if isinstance(condition, Mapping):
                code = str(condition.get("code") or "")
                if not code:
                    raise CombatIntentError("this hit rider has no condition code")
                entry = self.catalog.conditions.get(code) or {}
                spec: dict[str, Any] = {
                    "condition": code,
                    "optional": False,
                    "duration": "until_stand" if entry.get("stand_up") else "",
                }
                size_limit = str(condition.get("max_target_size") or "")
                if size_limit:
                    spec["size_at_most"] = size_limit
                condition_picks.append({
                    "source": "species", "feature_id": trigger_id,
                    "condition": spec,
                })
            speed = effect.get("speed_penalty")
            if isinstance(speed, Mapping):
                speed_picks.append({
                    "source": "species", "feature_id": trigger_id,
                    "speed_penalty": dict(speed),
                })

    def _species_speed_penalty_condition(self, feature_id: str, feet: int) -> str:
        """The declared condition effect for this penalty, or fail closed."""

        for code, entry in (self.catalog.conditions or {}).items():
            if not isinstance(entry, Mapping):
                continue
            if str(entry.get("source_ref") or "") != feature_id:
                continue
            if int(entry.get("speed_modifier", 0) or 0) == -feet:
                return str(code)
        raise CombatIntentError(
            "this speed penalty has no declared condition effect",
        )

    def _hit_trigger_species_speed_penalty(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], item: Mapping[str, Any], total_damage: int,
    ) -> list[dict[str, Any]]:
        penalty = item.get("speed_penalty") or {}
        duration = {
            "start_of_your_next_turn": "attacker_next_turn_start",
        }.get(str(penalty.get("until") or ""))
        if not duration:
            raise CombatIntentError("this speed penalty duration is not supported")
        feet = penalty.get("feet")
        if isinstance(feet, bool) or not isinstance(feet, int) or feet <= 0:
            raise CombatIntentError("this speed penalty needs positive feet")
        code = self._species_speed_penalty_condition(
            str(item.get("feature_id") or ""), feet,
        )
        if int(target.get("hp", 0) or 0) - int(total_damage) <= 0:
            return []
        blocker = self._condition_immunity_blocker(instance, combat, target, code)
        if blocker is not None:
            return [self._condition_blocked_event(target, code, blocker)]
        return render_effect(
            {"condition": {"code": code}, "lifetime": {"duration": duration}},
            target_id=str(target["actor_id"]),
            source_actor_id=attacker_id,
            source=EffectSource(
                feature_id=str(item["feature_id"]), order=ORDER_HIT_TRIGGER,
            ),
        )

    def _hit_trigger_spell_damage(
        self, instance: Any, combat: dict[str, Any],
        target: dict[str, Any], pick: Mapping[str, Any], critical: bool,
        actor: dict[str, Any], rng: Any,
    ) -> tuple[dict[str, Any], int]:
        ref = str(pick["spell_ref"])
        effect = pick["effect"]
        spell = pick["spell"]
        slot = int(pick["slot"])
        _, payload_items = normalize_spell_effect(effect)
        node = damage_node_for(
            damage_item(payload_items, ref),
            upcast_damage=effect.get("upcast_damage"),
            spell=spell, slot_level=slot, actor=actor,
        )
        extra = extra_damage_item(payload_items, ref)
        if extra is not None and str(target.get("creature_type") or "") in (
            extra["extra_damage"].get("vs_creature_types") or ()
        ):
            node = {
                "op": "add",
                "args": [
                    node,
                    formula_node_from_dice_formula(extra["extra_damage"]["dice"]),
                ],
            }
        if critical:
            node = double_dice_counts(node)
        damage, rolls = roll_damage_node(node, rng)
        damage, damage_penalty = apply_damage_roll_penalty(
            self.catalog.conditions,
            self._effective_conditions(instance, combat, actor),
            max(0, int(damage)), rng,
        )
        damage_type = str(effect.get("damage_type") or "")
        damage, resistance = self._resist_damage(
            target, max(0, int(damage)), damage_type,
        )
        event: dict[str, Any] = {
            "type": "resource.changed",
            "resource": "hp",
            "target_id": str(target["actor_id"]),
            "delta": -damage,
            "amount": damage,
            "damage_type": damage_type,
            "critical": critical,
            "rolls": rolls,
            # 命中触发的法术伤害也是这位攻击者打出的：`ends_on_damage` 的
            # 阵营判据要读它。
            "source_actor_id": str(actor["actor_id"]),
        }
        if damage_penalty:
            event["damage_roll_penalty"] = damage_penalty
        if resistance:
            event["resisted"] = True
            event["resistance"] = resistance
        return event, damage

    def _condition_blocked_event(
        self, target: dict[str, Any], condition: str,
        blocker: Mapping[str, Any],
    ) -> dict[str, Any]:
        scope = str(blocker.get("scope") or "")
        return {
            "type": "dnd2024.combat.message",
            "target_id": str(target["actor_id"]),
            "text": f"{condition} has no effect on this creature",
            "condition": condition,
            "blocked_condition": condition,
            ("blocked_by_aura" if scope == "aura" else "blocked_by_feature"): {
                key: value for key, value in blocker.items() if key != "scope"
            },
        }

    def _hit_trigger_feature_condition(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], item: Mapping[str, Any], total_damage: int,
    ) -> list[dict[str, Any]]:
        spec = item["condition"]
        code = str(spec.get("condition") or "")
        if not code or int(target.get("hp", 0) or 0) - int(total_damage) <= 0:
            return []
        size_limit = str(spec.get("size_at_most") or "")
        if size_limit and not size_at_most(
            str(target.get("size") or ""), size_limit,
        ):
            return []
        blocker = self._condition_immunity_blocker(instance, combat, target, code)
        if blocker is not None:
            return [self._condition_blocked_event(target, code, blocker)]
        payload: dict[str, Any] = {"condition": {"code": code}}
        duration = str(spec.get("duration") or "")
        if duration:
            payload["lifetime"] = {"duration": duration}
        return render_effect(
            payload,
            target_id=str(target["actor_id"]),
            source_actor_id=str(actor["actor_id"]),
            source=EffectSource(
                feature_id=str(item["feature_id"]), order=ORDER_HIT_TRIGGER,
            ),
        )

    def _hit_trigger_spell_condition(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], item: Mapping[str, Any], total_damage: int,
    ) -> list[dict[str, Any]]:
        effect = item["effect"]
        spell = item["spell"]
        ref = str(item["spell_ref"])
        slot = int(item["slot"])
        condition = str(effect.get("condition") or "")
        if not condition or int(target.get("hp", 0) or 0) - int(total_damage) <= 0:
            return []
        blocker = self._condition_immunity_blocker(
            instance, combat, target, condition,
        )
        if blocker is not None:
            return [self._condition_blocked_event(target, condition, blocker)]
        source = self._spell_source(
            effect, spell, ref, actor, slot, None,
            {
                "spell_ref": ref,
                "target_id": str(target["actor_id"]),
                "slot_level": slot,
            },
        )
        events: list[dict[str, Any]] = []
        for sub_item in normalize_spell_effect(effect)[1]:
            if "condition" not in sub_item:
                continue
            rendered_from = len(events)
            events.extend(render_effect(
                sub_item,
                target_id=str(target["actor_id"]),
                source_actor_id=str(actor["actor_id"]),
                source=source,
                present_conditions=target.get("conditions") or (),
            ))
            for rendered in events[rendered_from:]:
                if (
                    isinstance(rendered, dict)
                    and rendered.get("type") == "condition.applied"
                ):
                    self._stamp_persistent_effect(
                        instance, rendered,
                        self.catalog.effects.get(str(rendered["condition"])) or {},
                        target, str(rendered.get("duration") or ""), slot,
                        int(spell["level"]), caster=actor,
                    )
        return events

    def _spend_hit_die_heal_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        meta: Mapping[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Spend one Hit Point Die, roll it, and heal ``roll + ability`` (min)."""

        actor = self._actor_view(instance, combat, attacker_id)
        hit_dice = actor_hit_dice_pool(self, instance, actor)
        die = str(meta.get("die") or "hit_die")
        if die == "hit_die":
            die, sides = available_hit_die(hit_dice)
        else:
            sides = (
                int(die[1:]) if die.startswith("d") and die[1:].isdigit() else 0
            )
        if not die or sides <= 0 or int(hit_dice.get(die, 0) or 0) < 1:
            raise CombatIntentError("no Hit Point Dice left")
        before_count = int(hit_dice.get(die, 0) or 0)
        ability = str(meta.get("add_ability") or "con")
        minimum = int(meta.get("minimum", 1) or 1)
        bonus = ability_modifier(
            int((actor.get("abilities") or {}).get(ability, 10) or 10),
        )
        roll = int(rng.randint(1, sides))
        healed = max(minimum, roll + bonus)
        blocked = "cannot_regain_hp" in (actor.get("conditions") or {})
        hp_before = int(actor.get("hp", 0) or 0)
        max_hp = int(actor.get("max_hp", 0) or 0)
        hp_after = min(max_hp, hp_before + (0 if blocked else healed))
        actual = max(0, hp_after - hp_before)
        feature_id = str(meta.get("feature_id") or "")
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.hit_die.spent",
            "actor_id": attacker_id,
            "die": die,
            "before_count": before_count,
            "after_count": before_count - 1,
            "roll": roll,
            "feature_id": feature_id,
        }]
        heal_event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp",
            "target_id": attacker_id,
            "delta": actual, "amount": actual,
            "healing": True, "rolls": [roll, bonus],
            "feature_id": feature_id,
            "heal_die": die, "heal_bonus": bonus, "ability": ability,
            "roll": roll, "actual_heal": actual,
        }
        if blocked:
            heal_event["blocked_by"] = "cannot_regain_hp"
        events.append(heal_event)
        return events

    # ------------------------------------------------------------------- AI

    def _automatic_hit_trigger(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        version: int,
    ) -> dict[str, Any] | None:
        kind, raw_id = actor_kind(str(decision["actor_id"]))
        if kind == "player" and not is_ai_controlled(instance, raw_id):
            return None
        base = {
            "intent_id": f"auto:hit-trigger:{version}:{decision['decision_id']}",
            "expected_version": version,
            "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
            "actor_id": decision["actor_id"],
        }
        rows = [
            row for row in decision.get("triggers") or [] if isinstance(row, dict)
        ]
        row = next((item for item in rows if _row_is_free(item)), None)
        if row is None:
            return {
                **base,
                "type": "decision.resolve",
                "decision_id": decision["decision_id"],
                "option": "done",
            }
        trigger: dict[str, Any] = {"trigger_id": str(row["trigger_id"])}
        damage_types = row.get("damage_types") or []
        if len(damage_types) > 1:
            trigger["damage_type"] = str(damage_types[0])
        return {
            **base,
            "type": "decision.resolve",
            "decision_id": decision["decision_id"],
            "option": "choice",
            "trigger": trigger,
        }


def _row_is_free(row: Mapping[str, Any]) -> bool:
    """Zero action, zero resource cost: the only rows AI-hosted seats pick."""

    if row.get("charge_cost"):
        return False
    cost = row.get("cost")
    cost = cost if isinstance(cost, Mapping) else {}
    return not str(cost.get("slot") or "") and not (cost.get("resources") or [])


def validate_hit_trigger(
    host: Any, instance: Any, combat: dict[str, Any],
    decision: dict[str, Any], request: dict[str, Any],
) -> None:
    """Validation-side entry for the hit-trigger window (used by ``validation``)."""

    host._validate_hit_trigger(instance, combat, decision, request)
