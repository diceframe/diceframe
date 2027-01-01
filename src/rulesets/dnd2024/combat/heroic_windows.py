"""S2-HI Heroic Inspiration consumption, post-roll reroll windows and transfer.

Heroic Inspiration is a character-scoped flag.  Spending it rerolls one d20 of
an already-rolled group and *must use the new face*.  The window is an ordinary
``check_window`` pending decision (window codes ``heroic_inspiration`` and
``halfling_luck``) offered after a failed D20 Test (or a natural 1 for Luck)
and before any consequence lands; declining is byte-identical to the original
straight-through path (the pending/cleared pair aside).

The overflow transfer is the optional ``heroic_inspiration_transfer`` pending
decision: it never blocks a rest or turn, and an AI-controlled holder declines
it deterministically.

This module is a leaf mixin: it holds the window lifecycle, the dice
recomputation helpers and the per-surface finishers.  Roll sites only call the surface wrappers
around ``_d20_reroll_offer``; they never hand-write spend events or bypass the
shared grant helper.  Only D20 Tests qualify: damage, healing, charge and hit
dice are deliberately out of scope.
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from src.engine.dice_identity import dice_for
from src.engine.player_control import is_ai_controlled
from src.localization.messages import t
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.item_targets import item_definition_id
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver
from src.rulesets.dnd2024.features.attack_declarations import unarmed_option

from .spatial import POSITION_MODE_GRID, start_input
from .summon_presence import insert_linked_slots, place_grid_summons, start_initiative
from .action_adapter import double_dice_counts, formula_node_from_dice_formula
from .activation_effects import activation_effect_events
from .attack_crit import attack_hit_and_critical
from ..items.worn import worn_critical_defense
from .effect_items import (
    ORDER_APPLICATION,
    normalize_outcome_row,
    render_effect,
    stamp_turn_duration_events,
)
from .item_cast import item_cast_events
from .primitives import (
    HEROIC_TRANSFER_DECISION,
    CombatIntentError,
    actor_kind as _actor_kind,
    canonical as _canonical,
    player_actor as _player_actor,
    save_action_target_ids,
    world_minutes,
)
from .check_windows import CHECK_WINDOW_DECISION
from .check_modes import damage_roll_penalty
from .initiative import initiative_choices
from .reaction_spells import attack_is_ranged
from .visibility import public_pending_decisions
from ..surprise import surprise_event

#: Pending-decision kind written by releases before Heroic Inspiration was
#: narrowed to D20 Tests.  Old saves can still carry one.
LEGACY_HEROIC_REROLL_DECISION = "heroic_inspiration_reroll"

_LEGACY_D20_SURFACES = frozenset({
    "attack_check", "ability_check", "save_action", "death_save",
    "initiative_check",
})
_LEGACY_RETIRED_SURFACES = frozenset({"hit_damage", "spell_heal", "item_charge"})


def legacy_reroll_surface(decision: Any) -> str:
    """Classify a legacy reroll decision as ``d20``, ``retired``, ``unsupported`` or ``""``.

    ``d20``: the old window was a plain D20 Test and survives unchanged as a
    current check window.  ``retired``: the old window rerolled damage,
    healing or item-charge dice; those windows are gone and can only be
    finished with the original roll.
    """

    if not isinstance(decision, dict):
        return ""
    if str(decision.get("kind") or "") != LEGACY_HEROIC_REROLL_DECISION:
        return ""
    surface = str(decision.get("surface") or "")
    if surface in _LEGACY_D20_SURFACES:
        return "d20"
    if surface in _LEGACY_RETIRED_SURFACES:
        return "retired"
    return "unsupported"


def legacy_check_window_decision(decision: dict[str, Any]) -> dict[str, Any]:
    """View an old D20 reroll decision as its current check-window shape."""

    adapted = deepcopy(decision)
    adapted["window_code"] = "heroic_inspiration"
    return adapted


def _intent_field(intent: dict[str, Any], key: str, default: Any = None) -> Any:
    """Read one field off a submitted intent without duplicating key literals."""

    return intent.get(key, default)


class CombatHeroicInspirationMixin:
    """Heroic Inspiration post-roll windows and overflow transfer."""

    __slots__ = ()

    if TYPE_CHECKING:
        _active_summons: Any
        _actor_view: Any
        _actor_view_from_data: Any
        _apply_effect_items: Any
        catalog: Any
        _effective_conditions: Any
        _attack_check_window_offer: Any
        _condition_realignment_events: Any
        _consume_attack_conditions: Any
        _consume_save_markers: Any
        _damage_instance_event: Any
        _damage_window_offer: Any
        _death_save_check_window: Any
        _death_save_outcome_events: Any
        _destroy_check_events: Any
        _distance: Any
        _failed_attack_window_offer: Any
        _logical_minutes: Any
        _fresh_economy: Any
        _heroic_superior_inspiration_refills: Any
        _ability_damage_events: Any
        _ability_rule_context: Any
        _heroic_finish_skill_check: Any
        _heroic_finish_concentration: Any
        _heroic_finish_repeat_save: Any
        _finish_deferred_reroll_window: Any
        _hit_reaction_offer: Any
        _hit_settlement_events: Any
        _hit_trigger_offer: Any
        _initiative_opening_events: Any
        _miss_mastery_events: Any
        _punch_and_grab_marker: Any
        _punch_and_grab_ready: Any
        _resist_damage: Any
        _resolve_committed_hit: Any
        _savage_attacker_offer: Any
        _settle_save_action_for_target: Any
        _strength_total_replacement: Any
        _studied_mark_events: Any
        _turn_slots: Any
        _turn_start_events: Any
        _unarmed_option_events: Any
        bundle: Any

        def _blessed_healer_events(
            self, actor: dict[str, Any], actor_id: str, slot_level: int,
            spell: dict[str, Any],
        ) -> list[dict[str, Any]]: ...

        def _healing_rider_events(
            self, actor: dict[str, Any], target_id: str, target: dict[str, Any],
            slot_level: int, spell: dict[str, Any], actor_id: str,
        ) -> list[dict[str, Any]]: ...

        def read_state(self, instance: Any) -> dict[str, Any]: ...

    # ------------------------------------------------------------- public API

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        actions = super().available_intents(instance, actor_id)  # type: ignore[misc]
        transfer = self._heroic_transfer_action(instance, actor_id, actions)
        return [*actions, *transfer]

    def next_automatic_intent(self, instance: Any) -> dict[str, Any] | None:
        automatic = self._heroic_automatic_transfer_intent(instance)
        if automatic is not None:
            return automatic
        return super().next_automatic_intent(instance)  # type: ignore[misc]

    # --------------------------------------------------------------- ownership

    @staticmethod
    def _is_heroic_transfer_decision(item: Any) -> bool:
        return isinstance(item, dict) and item.get("kind") == HEROIC_TRANSFER_DECISION

    def _heroic_holder_source(self, instance: Any, actor_id: Any) -> str | None:
        """The holder's Heroic Inspiration source, or ``None`` when not held.

        Only a human-controlled player character can hold and spend it.  The
        canonical character sheet is the authority; combat views only mirror
        it once an event batch commits.
        """

        kind, raw_id = _actor_kind(str(actor_id or ""))
        if kind != "player" or raw_id not in getattr(instance, "players", {}):
            return None
        if is_ai_controlled(instance, raw_id):
            return None
        sheet = instance.get_character_sheet(raw_id)
        canonical = (sheet or {}).get("ruleset_character")
        if not isinstance(canonical, dict):
            return None
        flag = canonical.get("heroic_inspiration")
        if isinstance(flag, dict) and flag.get("granted") is True:
            return str(flag.get("source") or "")
        return None

    # ------------------------------------------------------------ offer / finish

    def _d20_reroll_offer(
        self,
        instance: Any,
        owner_actor_id: str,
        *,
        rolls: list[int],
        roll_id: str,
        surface: str,
        settlement: dict[str, Any],
        check: dict[str, Any] | None = None,
        target_id: str = "",
        allow_inspiration: bool = True,
        natural: int | None = None,
    ) -> dict[str, Any] | None:
        """The single post-roll d20 reroll window for one rolled group.

        Only a human-controlled player character rolling their own d20 group
        qualifies.  The window is a ``check_window`` decision in the same
        family as the class-feature post-roll windows.  Halfling Luck wins over
        Heroic Inspiration when both could apply to the same natural 1: it
        rerolls the same die for free, so the inspiration is not offered for
        that roll.  Heroic Inspiration itself only opens when
        ``allow_inspiration`` says the outcome is a failure (rerolling a
        success with a must-use-new face is strictly worse).
        """

        if not rolls or not roll_id:
            return None
        owner = str(owner_actor_id or "")
        kind_value, raw_uid = _actor_kind(owner)
        if kind_value != "player" or not raw_uid:
            return None
        # A Halfling's Luck looks at the natural die of the D20 Test: the kept
        # face under advantage/disadvantage (and the raw d20 before a floor).
        effective = natural
        if effective is None and isinstance(check, dict):
            value = check.get("natural")
            if isinstance(value, int) and not isinstance(value, bool):
                effective = value
        if effective is None:
            effective = self._heroic_natural(check or {}, rolls)
        natural_ones = [
            index for index, value in enumerate(rolls) if int(value) == 1
        ]
        code = ""
        source = ""
        selectable: list[int] = []
        if effective == 1:
            source = self._luck_reroll_source(instance, owner) or ""
            if source:
                code = "halfling_luck"
                selectable = natural_ones or [0]
        if not code and allow_inspiration:
            source = self._heroic_holder_source(instance, owner) or ""
            if source:
                code = "heroic_inspiration"
                selectable = list(range(len(rolls)))
        if not code:
            return None
        # ``roll_id`` restarts inside each intent batch, so the state version
        # makes the window id unique per roll instance; the spent ledger keys
        # on it.
        state_version = int((self.read_state(instance) or {}).get("version", 0) or 0)
        decision_id = f"check-window:{code}:{state_version}:{roll_id}:{raw_uid}"
        decision: dict[str, Any] = {
            "decision_id": decision_id,
            "kind": CHECK_WINDOW_DECISION,
            "surface": surface,
            "window_code": code,
            "roll_id": roll_id,
            "window_id": decision_id,
            "window_owner_id": owner,
            "actor_id": owner,
            "attacker_id": owner,
            "assigned_to": raw_uid,
            "options": ["spend", "decline"],
            "rolls": [int(value) for value in rolls],
            "die_sides": [20] * len(rolls),
            "selectable_indexes": selectable,
            "source": source,
            "settlement": deepcopy(settlement),
        }
        if target_id:
            decision["target_id"] = str(target_id)
        if check is not None:
            decision["check"] = deepcopy(check)
        return decision

    def _reroll_offers(
        self,
        instance: Any,
        owner_actor_id: str,
        *,
        rolls: list[int],
        die_sides: list[int],
        roll_id: str,
        surface: str,
        settlement: dict[str, Any],
        check: dict[str, Any] | None = None,
        damage_event: dict[str, Any] | None = None,
        target_id: str = "",
        natural: int | None = None,
    ) -> list[dict[str, Any]]:
        """Surface wrappers funnel here: at most one reroll window per roll."""

        del die_sides, damage_event
        if surface == "initiative_check":
            allow_inspiration = True
        else:
            allow_inspiration = not bool((check or {}).get("success", False))
        window = self._d20_reroll_offer(
            instance,
            owner_actor_id,
            rolls=rolls,
            roll_id=roll_id,
            surface=surface,
            settlement=settlement,
            check=check,
            target_id=target_id,
            allow_inspiration=allow_inspiration,
            natural=natural,
        )
        return [window] if window is not None else []

    def _luck_reroll_source(self, instance: Any, actor_id: Any) -> str | None:
        """The species ``d20_test`` natural-1 reroll source for a human player."""

        kind, raw_id = _actor_kind(str(actor_id or ""))
        if kind != "player" or raw_id not in getattr(instance, "players", {}):
            return None
        if is_ai_controlled(instance, raw_id):
            return None
        sheet = instance.get_character_sheet(raw_id)
        canonical = (sheet or {}).get("ruleset_character")
        if not isinstance(canonical, dict):
            return None
        source = SpeciesTraitResolver(self.bundle).luck_reroll_source(canonical)
        return source or None

    @staticmethod
    def _default_reroll_index(decision: dict[str, Any]) -> int:
        """The die the window preselects.

        A natural-1 face is the only legal Luck target; otherwise replacing
        the lowest d20 is weakly dominant under advantage and disadvantage
        alike (the higher kept die is never discarded, and the lower needs
        more help).
        """

        rolls = [int(value) for value in decision.get("rolls") or []]
        selectable = [int(item) for item in decision.get("selectable_indexes") or []]
        if not rolls:
            return 0
        if str(decision.get("window_code") or "") == "halfling_luck":
            return selectable[0] if selectable else 0
        lowest = min(rolls)
        return rolls.index(lowest)

    def _validate_reroll_window(
        self, instance: Any, decision: dict[str, Any], intent: dict[str, Any],
    ) -> None:
        option = str(_intent_field(intent, "option") or "")
        if option != "spend":
            return
        owner = str(decision.get("window_owner_id") or "")
        code = str(decision.get("window_code") or "")
        if code == "halfling_luck":
            if self._luck_reroll_source(instance, owner) is None:
                raise CombatIntentError(
                    t("rulesets.dnd2024.combat.engine.species_trait_reroll_unavailable")
                )
        elif self._heroic_holder_source(instance, owner) is None:
            raise CombatIntentError(t("rulesets.dnd2024.combat.engine.heroic_inspiration_unavailable"))
        rolls = [int(value) for value in decision.get("rolls") or []]
        index = _intent_field(intent, "die_index", self._default_reroll_index(decision))
        message = t("rulesets.dnd2024.combat.engine.heroic_inspiration_die_index_invalid")
        if code == "halfling_luck":
            selectable = [
                int(item) for item in (decision.get("selectable_indexes") or [])
            ]
            if (
                isinstance(index, bool)
                or not isinstance(index, int)
                or index not in selectable
            ):
                raise CombatIntentError(message)
            return
        if (
            isinstance(index, bool)
            or not isinstance(index, int)
            or not 0 <= index < len(rolls)
        ):
            raise CombatIntentError(message)

    def _validate_heroic_transfer(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any],
    ) -> None:
        del instance, combat
        submitted_by = str(_intent_field(intent, "submitted_by") or "")
        expected = str(decision.get("assigned_to") or "")
        if submitted_by != expected:
            raise CombatIntentError(
                t("rulesets.dnd2024.combat.engine.heroic_inspiration_transfer_owner_only")
            )
        option = str(_intent_field(intent, "option") or "")
        if option == "decline":
            return
        eligible = {str(item) for item in decision.get("eligible_target_ids") or []}
        if not option or option not in eligible:
            raise CombatIntentError(
                t("rulesets.dnd2024.combat.engine.heroic_inspiration_transfer_target_invalid")
            )

    def _heroic_transfer_action(
        self, instance: Any, actor_id: str, actions: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        try:
            state = self.read_state(instance)
        except Exception:  # noqa: BLE001 - availability stays fail-closed
            return []
        combat = state.get("combat") or {}
        pending = [
            item for item in combat.get("pending_decisions", []) or []
            if item.get("kind") == HEROIC_TRANSFER_DECISION
            and item.get("assigned_to") == actor_id
        ]
        if not pending:
            return []
        shown = {
            str(decision.get("decision_id") or "")
            for item in actions if isinstance(item, dict)
            and item.get("type") == "decision.resolve"
            for decision in item.get("decisions") or []
            if isinstance(decision, dict)
        }
        pending = [item for item in pending if str(item.get("decision_id") or "") not in shown]
        if not pending:
            return []
        viewer_is_gm = actor_id == str(getattr(instance, "gm_uid", "") or "")
        return [{
            "type": "decision.resolve",
            "label": t("rulesets.dnd2024.combat.engine.heroic_inspiration_transfer_label"),
            "expected_version": int(state.get("version", 0) or 0),
            "decisions": public_pending_decisions(
                pending, viewer_id=actor_id, viewer_is_gm=viewer_is_gm,
            ),
        }]

    def _heroic_automatic_transfer_intent(self, instance: Any) -> dict[str, Any] | None:
        try:
            state = self.read_state(instance)
        except Exception:  # noqa: BLE001 - automation stays fail-closed
            return None
        combat = state.get("combat") or {}
        version = int(state.get("version", 0) or 0)
        for decision in combat.get("pending_decisions", []) or []:
            if decision.get("kind") != HEROIC_TRANSFER_DECISION:
                continue
            owner = str(decision.get("owner_id") or "")
            human_owner = (
                owner in getattr(instance, "players", {})
                and not is_ai_controlled(instance, owner)
            )
            if human_owner:
                continue
            return {
                "intent_id": (
                    f"auto:heroic-transfer:{version}:{decision.get('decision_id', '')}"
                ),
                "type": "decision.resolve",
                "expected_version": version,
                "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
                "decision_id": str(decision.get("decision_id") or ""),
                "option": "decline",
            }
        return None

    def _finish_reroll_window(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        root_rng = rng
        option = str(_intent_field(intent, "option") or "")
        is_luck = str(decision.get("window_code") or "") == "halfling_luck"
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared",
            "decision_id": decision["decision_id"],
            "option": option,
        }]
        owner = str(decision.get("window_owner_id") or decision.get("actor_id") or "")
        source = (
            self._luck_reroll_source(instance, owner)
            if is_luck
            else self._heroic_holder_source(instance, owner)
        )
        if option == "spend" and source is None:
            raise CombatIntentError(
                t(
                    "rulesets.dnd2024.combat.engine.species_trait_reroll_unavailable"
                    if is_luck
                    else "rulesets.dnd2024.combat.engine.heroic_inspiration_unavailable"
                )
            )
        old_rolls = [int(value) for value in decision.get("rolls") or []]
        die_sides = [int(value) for value in decision.get("die_sides") or []]
        rolls = list(old_rolls)
        spent = option == "spend"
        default_index = self._default_reroll_index(decision)
        raw_index = (
            _intent_field(intent, "die_index", default_index)
            if spent else default_index
        )
        message = t(
            "rulesets.dnd2024.combat.engine.heroic_inspiration_die_index_invalid"
        )
        if isinstance(raw_index, bool) or not isinstance(raw_index, int):
            raise CombatIntentError(message)
        die_index = raw_index
        if spent:
            if is_luck:
                selectable = [
                    int(item) for item in (decision.get("selectable_indexes") or [])
                ]
                if die_index not in selectable:
                    raise CombatIntentError(message)
            elif not 0 <= die_index < len(rolls):
                raise CombatIntentError(message)
            if die_index >= len(die_sides):
                raise CombatIntentError(message)
            rng = dice_for(instance, rng, owner)
            rolls[die_index] = int(rng.randint(1, die_sides[die_index]))
            if not is_luck:
                events.append({
                    "type": "dnd2024.heroic_inspiration.spent",
                    "actor_id": owner,
                    "source": str(source or ""),
                    "window_id": str(decision.get("window_id") or decision["decision_id"]),
                })
        reroll = {
            "spent": spent,
            "old_rolls": old_rolls,
            "rolls": rolls,
            "die_index": die_index,
            "window_id": str(decision.get("window_id") or decision["decision_id"]),
            "source": str(source or ""),
            "owner": owner,
            "luck": is_luck,
            "stamp_suffix": "lk" if is_luck else "hi",
        }
        surface = str(decision.get("surface") or "")
        if surface == "attack_check":
            return self._heroic_finish_attack_check(
                instance, combat, decision, intent, events, reroll, rng,
            )
        if surface == "ability_check":
            return self._heroic_finish_ability_check(
                instance, combat, decision, events, reroll,
            )
        if surface == "skill_check":
            return self._heroic_finish_skill_check(
                instance, combat, decision, events, reroll,
            )
        if surface == "save_action":
            return self._heroic_finish_save_action(
                instance, combat, decision, events, reroll, rng,
            )
        if surface == "death_save":
            return self._heroic_finish_death_save(
                instance, combat, decision, events, reroll, rng,
            )
        if surface == "initiative_check":
            return self._heroic_finish_initiative(
                instance, combat, decision, events, reroll, rng,
            )
        if surface == "concentration":
            return self._heroic_finish_concentration(
                instance, combat, decision, events, reroll,
            )
        if surface == "repeat_save":
            return self._heroic_finish_repeat_save(
                instance, combat, decision, events, reroll, rng,
            )
        if surface in {"saving_throw", "spell_attack"}:
            return self._finish_deferred_reroll_window(
                instance, combat, decision, intent, events, reroll, root_rng,
            )
        raise CombatIntentError(
            t(
                "rulesets.dnd2024.combat.engine.heroic_inspiration_window_unsupported"
            )
        )

    def _finish_legacy_reroll(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Finish a pending decision carried over from an older save."""

        classification = legacy_reroll_surface(decision)
        if classification == "d20":
            # The old D20 window and the current one differ only in kind and
            # the derived window_code; keep every pending fact (rolls,
            # settlement, check, window id) untouched.
            return self._finish_reroll_window(
                instance, combat, legacy_check_window_decision(decision), intent, rng,
            )
        if classification != "retired":
            raise CombatIntentError(
                t("rulesets.dnd2024.combat.engine.heroic_inspiration_window_unsupported")
            )
        option = str(_intent_field(intent, "option") or "")
        if option == "spend":
            # Removed windows are never reinterpreted as D20 windows and the
            # pending decision stays intact when someone asks to reroll it.
            raise CombatIntentError(
                t("rulesets.dnd2024.combat.engine.heroic_inspiration_window_retired")
            )
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared",
            "decision_id": decision["decision_id"],
            "option": option,
        }]
        surface = str(decision.get("surface") or "")
        if surface == "hit_damage":
            events.extend(self._legacy_finish_hit_damage(instance, combat, decision, rng))
        elif surface == "spell_heal":
            events.extend(self._legacy_finish_spell_heal(instance, combat, decision))
        elif surface == "item_charge":
            events.extend(self._legacy_finish_item_charge(instance, combat, decision, rng))
        return events

    def _legacy_finish_hit_damage(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
        damage_event = deepcopy(decision.get("damage_event") or {})
        actor = self._actor_view(instance, combat, str(settlement.get("actor_id") or ""))
        target = self._actor_view(instance, combat, str(settlement.get("target_id") or ""))
        return self._hit_settlement_tail(
            instance, combat, actor, target,
            deepcopy(settlement.get("weapon") or {}),
            deepcopy(settlement.get("check") or {}),
            deepcopy(settlement.get("intent") or {}),
            rng, damage_event, int(damage_event.get("amount", 0) or 0),
            deepcopy(settlement.get("tail") or {}),
        )

    def _legacy_finish_spell_heal(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
        rolls = [int(value) for value in decision.get("rolls") or []]
        amount = max(1, int(settlement.get("raw_amount") or 0))
        blocked = bool(settlement.get("blocked"))
        delta = 0 if blocked else amount
        target_id = str(settlement.get("target_id") or "")
        actor_id = str(settlement.get("actor_id") or "")
        event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp", "target_id": target_id,
            "delta": delta, "amount": delta, "healing": True, "rolls": rolls,
        }
        if settlement.get("maximized"):
            event["maximized"] = True
        if blocked:
            event["blocked_by"] = "cannot_regain_hp"
        events: list[dict[str, Any]] = [event]
        target = self._actor_view(instance, combat, target_id)
        conditions = target.get("conditions") or {}
        effect = settlement.get("effect") or {}
        if not blocked and delta > 0:
            spell = settlement.get("spell") or {}
            slot_level = int(settlement.get("slot_level") or 0)
            actor = self._actor_view(instance, combat, actor_id)
            events.extend(self._healing_rider_events(
                actor, target_id, target, slot_level, spell, actor_id,
            ))
            if slot_level > 0 and target_id != actor_id:
                events.extend(self._blessed_healer_events(
                    actor, actor_id, slot_level, spell,
                ))
        for item in settlement.get("effect_items") or []:
            if "remove_condition" not in item:
                continue
            events.extend(render_effect(
                item, target_id=target_id, source_actor_id=actor_id,
                present_conditions=conditions,
            ))
        if effect.get("prone_reaction_stand") and "prone" in conditions:
            from .spell_healing import _prone_reaction_stand_events
            events.extend(_prone_reaction_stand_events(
                self, instance=instance, combat=combat, target_id=target_id,
                target=target, effect=effect, blocked=blocked, delta=delta,
                intent_id=str(settlement.get("intent_id") or ""),
            ))
        return events

    def _legacy_finish_item_charge(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
        actor_id = str(decision.get("actor_id") or decision.get("window_owner_id") or "")
        actor = self._actor_view(instance, combat, actor_id)
        rolls = [int(value) for value in decision.get("rolls") or [0]]
        roll = rolls[0]
        threshold = int(settlement.get("threshold") or 0)
        declared = int(settlement.get("declared") or 0)
        waived = roll >= threshold
        spent_charges = 0 if waived else declared
        item_ref = str(settlement.get("item_ref") or "")
        instance_id = str(settlement.get("instance_id") or "")
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.item.charge_roll",
            "actor_id": actor_id,
            "item_ref": item_ref,
            "instance_id": instance_id,
            "declared": declared,
            "roll": roll,
            "threshold": threshold,
            "waived": waived,
        }]
        if spent_charges:
            events.append({
                "type": "dnd2024.item.charge_spent",
                "actor_id": actor_id,
                "item_ref": item_ref, "instance_id": instance_id,
                "amount": spent_charges,
            })
        target_id = str(settlement.get("target_id") or actor_id)
        target = actor if target_id == actor_id else self._actor_view(
            instance, combat, target_id,
        )
        declaration = settlement.get("declaration") or {}
        if bool(settlement.get("consumable")):
            events.append({
                "type": "dnd2024.item.consumed",
                "actor_id": actor_id,
                "item_ref": item_ref, "instance_id": instance_id,
                "amount": 1,
            })
        selected = settlement.get("selected")
        if selected is not None:
            events.extend(item_cast_events(
                self, instance, combat, actor_id, selected, target_id, rng,
                cast_fixed=declaration.get("cast_fixed"),
            ))
        else:
            events.extend(activation_effect_events(
                declaration, item_ref=item_ref, target_id=target_id,
                source_actor_id=actor_id, target=target, rng=rng,
                now_minute=world_minutes(instance), instance_id=instance_id,
            ))
        events.append({
            "type": "dnd2024.item.activated",
            "actor_id": actor_id,
            "item_ref": item_ref, "instance_id": instance_id,
            "target_id": target_id,
            "cost": declaration.get("cost"),
        })
        item = self.bundle.get("item", item_definition_id(item_ref))
        if isinstance(item, dict):
            events.extend(self._destroy_check_events(
                instance, actor_id, item_ref, item, instance_id,
                charge_cost=spent_charges, rng=rng,
            ))
        return events

    def _finish_heroic_transfer(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        del combat
        option = str(_intent_field(intent, "option") or "")
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared",
            "decision_id": decision["decision_id"],
            "option": option,
        }]
        if option == "decline":
            return events
        target = option
        owner = str(decision.get("owner_id") or "")
        eligible = [str(item) for item in (decision.get("eligible_target_ids") or [])]
        if (
            target == owner or target not in getattr(instance, "players", {})
            or target not in eligible
        ):
            return events
        sheet = instance.get_character_sheet(target)
        canonical = (sheet or {}).get("ruleset_character")
        flag = (canonical or {}).get("heroic_inspiration") if isinstance(canonical, dict) else None
        if isinstance(flag, dict) and flag.get("granted") is True:
            return events
        events.append({
            "type": "dnd2024.heroic_inspiration.changed",
            "actor_id": f"player:{target}",
            "granted": True,
            "feature_id": str(decision.get("source") or ""),
            "from_actor_id": f"player:{owner}",
        })
        return events

    # ------------------------------------------------------- shared recomputers

    @staticmethod
    def _heroic_natural(check: dict[str, Any], rolls: list[int]) -> int:
        mode = str(check.get("advantage_mode") or "")
        if mode == "advantage" and len(rolls) > 1:
            return max(rolls)
        if mode == "disadvantage" and len(rolls) > 1:
            return min(rolls)
        return int(rolls[0]) if rolls else int(check.get("natural") or 0)

    @staticmethod
    def _heroic_stamp_reroll(
        event: dict[str, Any], reroll: dict[str, Any], roll_id: str,
    ) -> None:
        suffix = str(reroll.get("stamp_suffix") or "hi")
        event["roll_id"] = f"{roll_id}-{suffix}"
        event["rerolled_from"] = roll_id
        event["rerolled_rolls"] = list(reroll["old_rolls"])
        event["rerolled_die_index"] = int(reroll["die_index"])
        event["rerolled_window_id"] = str(reroll["window_id"])
        if reroll.get("luck"):
            event["rerolled_by"] = str(reroll.get("source") or "")

    # ------------------------------------------------------------- attack d20

    def _attack_reroll_offers(
        self, instance: Any, actor: dict[str, Any], check_event: dict[str, Any],
        settlement: dict[str, Any],
    ) -> list[dict[str, Any]]:
        actor_id = str(actor["actor_id"])
        rolls = [int(value) for value in check_event.get("rolls") or []]
        if not rolls or not check_event.get("roll_id"):
            return []
        return self._reroll_offers(
            instance,
            owner_actor_id=actor_id,
            rolls=rolls,
            die_sides=[20] * len(rolls),
            roll_id=str(check_event["roll_id"]),
            surface="attack_check",
            settlement=settlement,
            check=check_event,
            target_id=str(settlement.get("target_id") or ""),
        )

    def _heroic_finish_attack_check(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], events: list[dict[str, Any]],
        reroll: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        del intent
        settlement = deepcopy(decision.get("settlement") or {})
        check = deepcopy(decision.get("check") or {})
        if reroll["spent"]:
            old_roll_id = str(decision.get("roll_id") or check.get("roll_id") or "")
            check["rolls"] = list(reroll["rolls"])
            natural = self._heroic_natural(check, check["rolls"])
            check["natural"] = natural
            check["total"] = (
                natural
                + int(check.get("modifier", 0) or 0)
                + int(check.get("check_bonus", 0) or 0)
                + int(check.get("sundering_bonus", 0) or 0)
                - int(check.get("check_penalty", 0) or 0)
                - int(check.get("revive_penalty", 0) or 0)
            )
            crit_threshold = int(
                settlement.get("crit_threshold") or check.get("crit_threshold") or 20
            )
            target_ac = int(check.get("target", 0) or 0)
            hit, critical, upgraded = attack_hit_and_critical(
                natural, int(check["total"]), target_ac, crit_threshold=crit_threshold,
                crit_on_hit_eligible=bool(settlement.get("crit_on_hit_eligible")),
                critical_defense=worn_critical_defense(
                    self._actor_view(instance, combat, str(settlement.get("target_id") or "")).get("worn")
                ),
            )
            if upgraded:
                check["critical_upgrade"] = True
            else:
                check.pop("critical_upgrade", None)
            check["critical"] = critical
            check["success"] = hit
            self._heroic_stamp_reroll(check, reroll, old_roll_id)
            settlement["crit_on_hit"] = upgraded
        actor = self._actor_view(instance, combat, str(settlement.get("actor_id") or ""))
        target = self._actor_view(instance, combat, str(settlement.get("target_id") or ""))
        weapon = deepcopy(settlement.get("weapon") or {})
        return self._attack_post_roll_events(
            instance, combat, actor, target, weapon, check, settlement, events, rng,
        )

    def _attack_post_roll_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], weapon: dict[str, Any], check_event: dict[str, Any],
        settlement: dict[str, Any], events: list[dict[str, Any]], rng: Any,
        *, rule_ctx: Any = None,
    ) -> list[dict[str, Any]]:
        actor_id = str(actor["actor_id"])
        target_id = str(target["actor_id"])
        intent = settlement["intent"]
        hit = bool(check_event.get("success"))
        if hit:
            window = self._attack_check_window_offer(
                instance, combat, actor, target, check_event, settlement,
            )
            if window is not None:
                events.append({"type": "dnd2024.decision.pending", **window})
                return events
        elif actor.get("side") == "party":
            window = self._failed_attack_window_offer(
                instance, combat, actor, check_event, settlement,
            )
            if window is not None:
                events.append({"type": "dnd2024.decision.pending", **window})
                return events
        events.append(check_event)
        if bool(settlement.get("rage_sustain")):
            events.append({
                "type": "dnd2024.condition.sustained", "target_id": actor_id,
                "condition": "rage",
            })
        ability = str(settlement.get("ability") or "")
        modifier = int(settlement.get("modifier", 0) or 0)
        damage_formula = str(settlement.get("damage_formula") or "")
        damage_type = str(settlement.get("damage_type") or "")
        crit_on_hit = bool(settlement.get("crit_on_hit"))
        granted_by = str(settlement.get("granted_by") or "")
        horde_breaker = bool(settlement.get("horde_breaker"))
        die_floor = int(settlement.get("die_floor") or 0)
        from_attack_action = bool(settlement.get("from_attack_action"))
        if hit:
            option = unarmed_option(intent)
            if bool(weapon.get("unarmed")) and option in {"grapple", "shove"}:
                if option == "grapple" and self._punch_and_grab_ready(
                    combat, actor, from_attack_action,
                ):
                    damage_events = self._hit_settlement_events(
                        instance, combat, actor, target, weapon, check_event, intent, rng,
                        ability=ability, modifier=modifier,
                        damage_formula=damage_formula, damage_type=damage_type,
                        crit_on_hit=crit_on_hit, granted_by=granted_by,
                        horde_breaker=horde_breaker, die_floor=die_floor,
                        punch_and_grab=self._punch_and_grab_marker(intent),
                        rule_ctx=rule_ctx,
                    )
                    events.extend(damage_events)
                    if any(
                        event.get("type") in {
                            "dnd2024.decision.pending", "dnd2024.combat.ended",
                        }
                        for event in damage_events
                    ):
                        return events
                else:
                    events.extend(self._unarmed_option_events(
                        instance, combat, actor, target, weapon, check_event, intent, rng,
                        option=option,
                    ))
            else:
                events.extend(self._hit_settlement_events(
                    instance, combat, actor, target, weapon, check_event, intent, rng,
                    ability=ability, modifier=modifier,
                    damage_formula=damage_formula, damage_type=damage_type,
                    crit_on_hit=crit_on_hit, granted_by=granted_by,
                    horde_breaker=horde_breaker, die_floor=die_floor,
                    rule_ctx=rule_ctx,
                ))
        else:
            events.extend(self._miss_mastery_events(
                instance, combat, actor, target, weapon, modifier, damage_type, rng,
            ))
            events.extend(self._studied_mark_events(actor, target_id))
        events.extend(self._consume_attack_conditions(actor_id, target_id, actor, target))
        return events

    # ----------------------------------------------------------- ability check

    def _ability_check_reroll_offers(
        self, instance: Any, actor: dict[str, Any], check_event: dict[str, Any],
    ) -> list[dict[str, Any]]:
        rolls = [int(value) for value in check_event.get("rolls") or []]
        if not rolls or not check_event.get("roll_id"):
            return []
        return self._reroll_offers(
            instance,
            owner_actor_id=str(actor["actor_id"]),
            rolls=rolls,
            die_sides=[20] * len(rolls),
            roll_id=str(check_event["roll_id"]),
            surface="ability_check",
            settlement={"actor_id": str(actor["actor_id"])},
            check=check_event,
        )

    def _heroic_finish_ability_check(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any],
    ) -> list[dict[str, Any]]:
        del instance, combat
        check = deepcopy(decision.get("check") or {})
        if reroll["spent"]:
            old_roll_id = str(decision.get("roll_id") or check.get("roll_id") or "")
            check["rolls"] = list(reroll["rolls"])
            natural = self._heroic_natural(check, check["rolls"])
            check["natural"] = natural
            check["total"] = (
                natural + int(check.get("modifier", 0) or 0)
                + int(check.get("ability_check_bonus", 0) or 0)
                - int(check.get("check_penalty", 0) or 0)
                - int(check.get("revive_penalty", 0) or 0)
            )
            check["success"] = int(check["total"]) >= int(check.get("target", 0) or 0)
            self._heroic_stamp_reroll(check, reroll, old_roll_id)
        events.append(check)
        return events

    # ------------------------------------------------------------ save action

    def _save_action_reroll_offers(
        self, instance: Any, actor: dict[str, Any], check_event: dict[str, Any],
        settlement: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if check_event.get("auto_failed") or check_event.get("auto_succeeded"):
            return []
        if check_event.get("legendary_resistance") is not None:
            return []
        rolls = [int(value) for value in check_event.get("rolls") or []]
        if not rolls or not check_event.get("roll_id"):
            return []
        return self._reroll_offers(
            instance,
            owner_actor_id=str(actor["actor_id"]),
            rolls=rolls,
            die_sides=[20] * len(rolls),
            roll_id=str(check_event["roll_id"]),
            surface="save_action",
            settlement=settlement,
            check=check_event,
            target_id=str(settlement.get("target_id") or ""),
        )

    def _heroic_finish_save_action(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
        check = deepcopy(decision.get("check") or {})
        if reroll["spent"]:
            old_roll_id = str(decision.get("roll_id") or check.get("roll_id") or "")
            check["rolls"] = list(reroll["rolls"])
            natural = self._heroic_natural(check, check["rolls"])
            total = natural + int(check.get("modifier", 0) or 0) + int(
                check.get("check_bonus", 0) or 0
            ) + int(check.get("saving_throw_bonus", 0) or 0) + int(
                check.get("aura_bonus", 0) or 0
            ) + int(check.get("cover_bonus", 0) or 0) + int(
                check.get("item_bonus", 0) or 0
            ) - int(check.get("check_penalty", 0) or 0)
            - int(check.get("revive_penalty", 0) or 0)
            check["natural"] = natural
            replaced = bool(check.get("total_replaced"))
            check.pop("ordinary_total", None)
            check.pop("replacement_score", None)
            check.pop("total_replaced", None)
            ability = str(check.get("ability") or "")
            target = self._actor_view(instance, combat, str(settlement.get("target_id") or ""))
            if replaced:
                total, replacement = self._strength_total_replacement(target, ability, total)
                check.update(replacement)
            check["total"] = total
            check["success"] = total >= int(check.get("target", 0) or 0)
            self._heroic_stamp_reroll(check, reroll, old_roll_id)
        actor_id = str(settlement.get("actor_id") or "")
        action = settlement.get("action") or {}
        action_id = str(settlement.get("action_id") or "")
        target_id = str(settlement.get("target_id") or "")
        target = self._actor_view(instance, combat, target_id)
        events.append(check)
        self._heroic_apply_save_action_branch(
            instance, combat, action, action_id, actor_id, target_id, target, check,
            events, rng,
        )
        remaining = [str(item) for item in settlement.get("remaining_target_ids") or []]
        for index, next_target in enumerate(remaining):
            pending = self._settle_save_action_for_target(
                instance, combat, action, action_id, actor_id, next_target, events, rng,
                remaining_target_ids=remaining[index + 1:],
                heroic_blocked=bool(reroll["spent"]) and not reroll.get("luck"),
            )
            if pending:
                return events
        return events

    def _heroic_apply_save_action_branch(
        self, instance: Any, combat: dict[str, Any], action: dict[str, Any],
        action_id: str, actor_id: str, target_id: str, target: dict[str, Any],
        check: dict[str, Any], events: list[dict[str, Any]], rng: Any,
        *, rule_ctx: Any = None,
    ) -> None:
        del action_id
        penalty_terms = damage_roll_penalty(
            self.catalog.conditions,
            self._effective_conditions(
                instance, combat, self._actor_view(instance, combat, actor_id),
            ),
        )
        branch = action.get("on_fail") if not check["success"] else action.get("on_success")
        for row in branch or []:
            if not isinstance(row, dict):
                continue
            for item in normalize_outcome_row(row):
                damage = item.get("damage")
                if isinstance(damage, dict) and damage.get("dice"):
                    event, _amount = self._damage_instance_event(
                        str(damage["dice"]), str(damage.get("type") or ""), target,
                        False, rng,
                        half=bool(check["success"] and damage.get("half_on_success")),
                        penalty_terms=penalty_terms,
                    )
                    if event is not None:
                        event["source_actor_id"] = actor_id
                        events.append(event)
                        # 豁免/效果伤害不是"攻击"：`melee_only` / `attack_kind` 判 false。
                        events.extend(self._ability_damage_events(
                            instance, combat, event, rng=rng,
                            ctx=self._ability_rule_context(rule_ctx), depth=0,
                            melee=False, victim=target,
                        ))
                    continue
                applied = self._apply_effect_items(
                    instance, combat, actor_id, target, [("save_action", item)], rng,
                    events=events, order=ORDER_APPLICATION,
                    save_dc=int(action.get("dc") or 0),
                    grapple_range_ft=int(action.get("range_ft") or 5),
                )
                stamp_turn_duration_events(applied, now_minute=self._logical_minutes(instance))
                events.extend(applied)

    # -------------------------------------------------------------- death save

    def _death_save_reroll_offers(
        self, instance: Any, actor: dict[str, Any], check_event: dict[str, Any],
    ) -> list[dict[str, Any]]:
        rolls = [int(value) for value in check_event.get("rolls") or []]
        if not rolls or not check_event.get("roll_id"):
            return []
        return self._reroll_offers(
            instance,
            owner_actor_id=str(actor["actor_id"]),
            rolls=rolls,
            die_sides=[20] * len(rolls),
            roll_id=str(check_event["roll_id"]),
            surface="death_save",
            settlement={"actor_id": str(actor["actor_id"])},
            check=check_event,
        )

    def _heroic_finish_death_save(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        check = deepcopy(decision.get("check") or {})
        actor_id = str(decision.get("actor_id") or check.get("actor_id") or "")
        actor = self._actor_view(instance, combat, actor_id)
        if reroll["spent"]:
            old_roll_id = str(decision.get("roll_id") or check.get("roll_id") or "")
            check["rolls"] = list(reroll["rolls"])
            natural = self._heroic_natural(check, check["rolls"])
            total = (
                natural + int(check.get("modifier", 0) or 0)
                + int(check.get("check_bonus", 0) or 0)
                + int(check.get("aura_bonus", 0) or 0)
                + int(check.get("item_bonus", 0) or 0)
                - int(check.get("check_penalty", 0) or 0)
                - int(check.get("revive_penalty", 0) or 0)
            )
            crit_threshold = int(check.get("death_save_crit_threshold", 20) or 20)
            check["natural"] = natural
            check["total"] = total
            check["success"] = natural != 1 and (
                natural >= crit_threshold or total >= 10
            )
            self._heroic_stamp_reroll(check, reroll, old_roll_id)
        settlement: dict[str, Any] = {"surface": "death_save"}
        if reroll["spent"]:
            settlement["heroic_rerolled"] = True
        window = self._death_save_check_window(
            instance, combat, actor, check, settlement,
        )
        if window is not None:
            events.append({"type": "dnd2024.decision.pending", **window})
            return events
        events.append(check)
        events.extend(self._consume_save_markers(actor_id, actor))
        events.extend(self._death_save_outcome_events(instance, combat, actor, check, rng))
        return events

    # -------------------------------------------------------------- initiative

    def _initiative_reroll_offers(
        self, instance: Any, context: dict[str, Any],
    ) -> list[dict[str, Any]]:
        offered = {str(item) for item in context.get("offered") or ()}
        dead = {str(item) for item in context.get("dead_actor_ids") or ()}
        for row in context.get("initiatives") or []:
            if row.get("kind") != "player":
                continue
            actor_id = str(row.get("actor_id") or "")
            if actor_id in offered or actor_id in dead:
                continue
            rolls = [int(value) for value in (row.get("rolls") or [row.get("roll")])]
            settlement = {
                "surface": "initiative_check",
                "context": deepcopy(context),
                "actor_id": actor_id,
                "row_actor_id": actor_id,
            }
            windows = self._reroll_offers(
                instance,
                owner_actor_id=actor_id,
                rolls=rolls,
                die_sides=[20] * len(rolls),
                roll_id=f"initiative:{actor_id}:1",
                surface="initiative_check",
                settlement=settlement,
                check={"advantage_mode": str(row.get("advantage_mode") or "")},
            )
            if windows:
                return windows
        return []

    def _heroic_finish_initiative(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        del combat
        settlement = deepcopy(decision.get("settlement") or {})
        context = deepcopy(settlement.get("context") or {})
        actor_id = str(settlement.get("actor_id") or "")
        if reroll["spent"]:
            for row in context.get("initiatives") or []:
                if str(row.get("actor_id") or "") != actor_id:
                    continue
                old_rolls = [int(value) for value in (row.get("rolls") or [row.get("roll")])]
                mode = str(row.get("advantage_mode") or "")
                rolls = list(reroll["rolls"])
                if mode == "advantage" and len(rolls) > 1:
                    natural = max(rolls)
                elif mode == "disadvantage" and len(rolls) > 1:
                    natural = min(rolls)
                else:
                    natural = int(rolls[0])
                old_roll_id = f"initiative:{actor_id}:1"
                suffix = str(reroll.get("stamp_suffix") or "hi")
                row["rolls"] = rolls
                row["roll"] = natural
                row["total"] = (
                    natural + int(row.get("modifier", 0) or 0)
                    + int(row.get("ability_check_bonus", 0) or 0)
                    - int(row.get("revive_penalty", 0) or 0)
                )
                row["roll_id"] = f"{old_roll_id}-{suffix}"
                row["rerolled_from"] = old_roll_id
                row["rerolled_rolls"] = old_rolls
                row["rerolled_die_index"] = int(reroll["die_index"])
                row["rerolled_window_id"] = str(reroll["window_id"])
                if reroll.get("luck"):
                    row["rerolled_by"] = str(reroll.get("source") or "")
                break
        offered = [str(item) for item in context.get("offered") or ()]
        if actor_id and actor_id not in offered:
            offered.append(actor_id)
        context["offered"] = offered
        following = self._initiative_reroll_offers(instance, context)
        if following:
            for window in following:
                events.append({"type": "dnd2024.decision.pending", **window})
            return events
        events.extend(self._heroic_start_combat_continue(instance, context, rng))
        return events

    def _heroic_start_combat_continue(
        self, instance: Any, context: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        intent = context["intent"]
        initiatives = context["initiatives"]
        enemies = context["enemies"]
        positions = context["positions"]
        dead_actor_ids = set(context.get("dead_actor_ids") or [])
        companions = context.get("companions") or {}
        summons = self._active_summons(instance)
        start_initiative(summons, rng, intent, initiatives, positions)
        initiatives.sort(
            key=lambda row: (-int(row["total"]), row["kind"] != "player", row["actor_id"])
        )
        order = [row["actor_id"] for row in initiatives]
        slots = self._turn_slots(instance, initiatives, enemies, companions)
        insert_linked_slots(slots, summons, initiatives)
        first_index = next(
            index for index, slot in enumerate(slots)
            if slot["actor_id"] not in dead_actor_ids
        )
        first = self._actor_view_from_data(
            instance, enemies, slots[first_index]["actor_id"], companions,
        )
        refills = self._heroic_superior_inspiration_refills(instance, dead_actor_ids)
        opening = self._initiative_opening_events(
            instance, enemies, companions,
            [actor_id for actor_id in order if actor_id not in dead_actor_ids],
            initiative_choices(intent), rng,
        )
        started = [{
            "type": "dnd2024.combat.started", "round": 1, "initiative": order,
            "turn_slots": slots, "turn_index": first_index,
            "initiative_rolls": initiatives, "enemies": enemies, "positions": positions,
            "economy": self._fresh_economy(first), "position_mode": "theater",
            "reactions": {actor_id: 1 for actor_id in order},
            **deepcopy(context.get("started_fields") or {}),
        }]
        surprise = surprise_event(intent)
        if surprise is not None:
            started[0]["surprise"] = surprise
        grid_input = start_input(intent)
        if grid_input is not None:
            board, grid_positions = grid_input
            from .species_effects import apply_party_size_footprints
            grid_positions = apply_party_size_footprints(
                instance, board, grid_positions, intent,
            )
            place_grid_summons(summons, board, grid_positions)
            missing = [actor for actor in order if actor not in grid_positions]
            if missing:
                raise CombatIntentError(
                    "GRID_START_MISSING_POSITION: no bound token position for "
                    + ", ".join(sorted(missing))
                )
            started[0].update({
                "position_mode": POSITION_MODE_GRID,
                "board": board,
                "spatial_position": {
                    actor: grid_positions[actor] for actor in order
                },
            })
        return [
            *self._condition_realignment_events(instance),
            *started, *refills, *opening,
            *self._turn_start_events(instance, None, first, rng),
        ]

    def _hit_settlement_tail(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], weapon: dict[str, Any], check: dict[str, Any],
        intent: dict[str, Any], rng: Any, damage_event: dict[str, Any],
        damage: int, tail: dict[str, Any], *,
        rule_ctx: Any = None, attack_melee: bool | None = None,
    ) -> list[dict[str, Any]]:
        target_id = str(target["actor_id"])
        actor_id = str(actor["actor_id"])
        melee = bool(
            attack_melee if attack_melee is not None
            else not attack_is_ranged(
                weapon, self._distance(combat, actor_id, target_id),
            )
        )
        offer = self._hit_trigger_offer(
            instance, combat, actor, weapon, target_id, damage_event, intent,
        )
        savage = self._savage_attacker_offer(
            instance, combat, actor, weapon, target_id,
            attempt_id=str(check.get("roll_id") or ""),
            damage_event=damage_event,
            weapon_node=tail["weapon_node"], weapon_dice=int(tail["weapon_dice"]),
            weapon_rolls=list(tail["weapon_rolls"]),
            extra_total=int(tail["extra_total"]),
            modifier=int(tail["modifier"]), rage_damage=int(tail["rage_damage"]),
            damage_type=str(tail["damage_type"]), die_floor=int(tail["die_floor"]),
            next_decision=offer, attack_melee=melee,
        )
        follow = savage or offer
        damage_window = self._damage_window_offer(
            instance, combat, actor, target, damage_event, intent,
            exclude_bards=tuple(tail.get("exclude_bards") or ()),
            next_decision=follow, attack_melee=melee,
        )
        next_decision = damage_window or follow
        reaction = self._hit_reaction_offer(
            instance, combat, actor, target, check, damage_event, intent,
            next_decision=next_decision, ranged=not melee,
        )
        if reaction is not None and target_id in tuple(tail.get("spent_reactions") or ()):
            reaction = None
        chosen = reaction or next_decision
        if chosen:
            return [{"type": "dnd2024.decision.pending", **chosen}]
        return self._resolve_committed_hit(
            instance, combat, actor_id, target, damage_event, damage, rng,
            settle_attack_declarations=True,
            rule_ctx=rule_ctx, attack_melee=melee,
        )
