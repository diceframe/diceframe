"""S2-HI Heroic Inspiration consumption, post-roll reroll windows and transfer.

Heroic Inspiration is a character-scoped flag.  Spending it rerolls one die of
an already-rolled group and *must use the new face*.  The window is a pending
decision (``heroic_inspiration_reroll``) offered after the dice are known and
before any consequence lands; declining is byte-identical to the original
straight-through path (the pending/cleared pair aside).

The overflow transfer is the optional ``heroic_inspiration_transfer`` pending
decision: it never blocks a rest or turn, and an AI-controlled holder declines
it deterministically.

This module is a leaf mixin: it holds the window lifecycle, the dice
recomputation helpers and the per-surface finishers.  Roll sites only call
``_heroic_reroll_offer``; they never hand-write spend events or bypass the
shared grant helper.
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
from .effect_items import ORDER_APPLICATION, normalize_outcome_row, render_effect
from .item_cast import item_cast_events
from .primitives import (
    CombatIntentError,
    actor_kind as _actor_kind,
    canonical as _canonical,
    player_actor as _player_actor,
    save_action_target_ids,
    world_minutes,
)
from .initiative import initiative_choices
from .reaction_spells import attack_is_ranged
from .visibility import public_pending_decisions
from ..surprise import surprise_event

HEROIC_REROLL_DECISION = "heroic_inspiration_reroll"
HEROIC_TRANSFER_DECISION = "heroic_inspiration_transfer"
SPECIES_TRAIT_REROLL_DECISION = "species_trait_reroll"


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
        _attack_check_window_offer: Any
        _consume_attack_conditions: Any
        _consume_save_markers: Any
        _damage_instance_event: Any
        _damage_window_offer: Any
        _death_save_check_window: Any
        _death_save_outcome_events: Any
        _destroy_check_events: Any
        _distance: Any
        _failed_attack_window_offer: Any
        _fresh_economy: Any
        _heroic_superior_inspiration_refills: Any
        _ability_damage_events: Any
        _ability_rule_context: Any
        _heroic_finish_skill_check: Any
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

        bundle: Any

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

    def _heroic_reroll_offer(
        self,
        instance: Any,
        *,
        owner_actor_id: str,
        rolls: list[int],
        die_sides: list[int],
        roll_id: str,
        surface: str,
        settlement: dict[str, Any],
        check: dict[str, Any] | None = None,
        damage_event: dict[str, Any] | None = None,
        target_id: str = "",
    ) -> dict[str, Any] | None:
        source = self._heroic_holder_source(instance, owner_actor_id)
        if source is None:
            return None
        if not rolls or not roll_id or len(die_sides) != len(rolls):
            return None
        kind, raw_uid = _actor_kind(str(owner_actor_id))
        if kind != "player" or not raw_uid:
            return None
        # ``roll_id`` numbers restarts inside each intent batch, so the same
        # attack roll id comes back on a later turn.  The state version at
        # offer time makes the window id unique per roll instance without a
        # clock or mutable counter; the spent ledger keys on it.
        state_version = int((self.read_state(instance) or {}).get("version", 0) or 0)
        decision_id = f"heroic-reroll:{state_version}:{roll_id}:{raw_uid}"
        decision: dict[str, Any] = {
            "decision_id": decision_id,
            "kind": HEROIC_REROLL_DECISION,
            "surface": surface,
            "roll_id": roll_id,
            "window_id": decision_id,
            "window_owner_id": str(owner_actor_id),
            "actor_id": str(owner_actor_id),
            "assigned_to": raw_uid,
            "options": ["spend", "decline"],
            "rolls": [int(value) for value in rolls],
            "die_sides": [int(value) for value in die_sides],
            "selectable_indexes": list(range(len(rolls))),
            "source": source,
            "settlement": deepcopy(settlement),
        }
        if target_id:
            decision["target_id"] = str(target_id)
        if check is not None:
            decision["check"] = deepcopy(check)
        if damage_event is not None:
            decision["damage_event"] = deepcopy(damage_event)
        return decision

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

    def _luck_reroll_offer(
        self,
        instance: Any,
        *,
        owner_actor_id: str,
        rolls: list[int],
        die_sides: list[int],
        roll_id: str,
        surface: str,
        settlement: dict[str, Any],
        check: dict[str, Any] | None = None,
        damage_event: dict[str, Any] | None = None,
        target_id: str = "",
    ) -> dict[str, Any] | None:
        source = self._luck_reroll_source(instance, owner_actor_id)
        if source is None:
            return None
        if not rolls or not roll_id or len(die_sides) != len(rolls):
            return None
        kind, raw_uid = _actor_kind(str(owner_actor_id))
        if kind != "player" or not raw_uid:
            return None
        selectable = [
            index for index, value in enumerate(rolls) if int(value) == 1
        ] or list(range(len(rolls)))
        state_version = int((self.read_state(instance) or {}).get("version", 0) or 0)
        decision_id = f"species-reroll:{state_version}:{roll_id}:{raw_uid}"
        decision: dict[str, Any] = {
            "decision_id": decision_id,
            "kind": SPECIES_TRAIT_REROLL_DECISION,
            "surface": surface,
            "roll_id": roll_id,
            "window_id": decision_id,
            "window_owner_id": str(owner_actor_id),
            "actor_id": str(owner_actor_id),
            "assigned_to": raw_uid,
            "options": ["spend", "decline"],
            "rolls": [int(value) for value in rolls],
            "die_sides": [int(value) for value in die_sides],
            "selectable_indexes": selectable,
            "source": source,
            "settlement": deepcopy(settlement),
        }
        if target_id:
            decision["target_id"] = str(target_id)
        if check is not None:
            decision["check"] = deepcopy(check)
        if damage_event is not None:
            decision["damage_event"] = deepcopy(damage_event)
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
        """Post-roll reroll windows for one rolled face group.

        Heroic Inspiration can reroll any die while held; the species
        ``d20_test`` trait (Halfling Luck) only opens on a natural 1 and never
        spends Heroic Inspiration.  Both windows may be pending for the same
        roll; resolving either one clears the sibling so the check is rerolled
        at most once.
        """

        windows: list[dict[str, Any]] = []
        heroic = self._heroic_reroll_offer(
            instance,
            owner_actor_id=owner_actor_id,
            rolls=rolls,
            die_sides=die_sides,
            roll_id=roll_id,
            surface=surface,
            settlement=settlement,
            check=check,
            damage_event=damage_event,
            target_id=target_id,
        )
        if heroic is not None:
            windows.append(heroic)
        if natural is None:
            raw_natural = (check or {}).get("natural")
            if isinstance(raw_natural, int) and not isinstance(raw_natural, bool):
                natural = raw_natural
            else:
                natural = self._heroic_natural(check or {}, rolls)
        if natural == 1:
            luck = self._luck_reroll_offer(
                instance,
                owner_actor_id=owner_actor_id,
                rolls=rolls,
                die_sides=die_sides,
                roll_id=roll_id,
                surface=surface,
                settlement=settlement,
                check=check,
                damage_event=damage_event,
                target_id=target_id,
            )
            if luck is not None:
                windows.append(luck)
        return windows

    def _clear_conflicting_reroll_windows(
        self, combat: dict[str, Any], decision: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Clear a sibling Heroic Inspiration / Luck window for the same roll."""

        decision_id = str(decision.get("decision_id") or "")
        roll_id = str(decision.get("roll_id") or "")
        owner = str(
            decision.get("window_owner_id") or decision.get("actor_id") or ""
        )
        if not roll_id:
            return []
        events: list[dict[str, Any]] = []
        for item in combat.get("pending_decisions") or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("decision_id") or "") == decision_id:
                continue
            if item.get("kind") not in {
                HEROIC_REROLL_DECISION, SPECIES_TRAIT_REROLL_DECISION,
            }:
                continue
            if str(item.get("roll_id") or "") != roll_id:
                continue
            if str(item.get("window_owner_id") or item.get("actor_id") or "") != owner:
                continue
            events.append({
                "type": "dnd2024.decision.cleared",
                "decision_id": str(item.get("decision_id") or ""),
                "option": "superseded",
            })
        return events

    def _validate_heroic_reroll(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any],
    ) -> None:
        del combat
        option = str(_intent_field(intent, "option") or "")
        if option != "spend":
            return
        owner = str(decision.get("window_owner_id") or "")
        if decision.get("kind") == SPECIES_TRAIT_REROLL_DECISION:
            if self._luck_reroll_source(instance, owner) is None:
                raise CombatIntentError(
                    t("rulesets.dnd2024.combat.engine.species_trait_reroll_unavailable")
                )
            selectable = [
                int(item) for item in (decision.get("selectable_indexes") or [])
            ] or list(range(len(decision.get("rolls") or [])))
            default_index = selectable[0] if selectable else 0
            index = _intent_field(intent, "die_index", default_index)
            if (
                isinstance(index, bool)
                or not isinstance(index, int)
                or index not in selectable
            ):
                raise CombatIntentError(
                    t("rulesets.dnd2024.combat.engine.species_trait_reroll_die_index_invalid")
                )
            return
        if self._heroic_holder_source(instance, owner) is None:
            raise CombatIntentError(t("rulesets.dnd2024.combat.engine.heroic_inspiration_unavailable"))
        index = _intent_field(intent, "die_index", 0)
        count = len(decision.get("rolls") or [])
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < count:
            raise CombatIntentError(t("rulesets.dnd2024.combat.engine.heroic_inspiration_die_index_invalid"))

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

    def _finish_heroic_reroll(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        option = str(_intent_field(intent, "option") or "")
        is_luck = decision.get("kind") == SPECIES_TRAIT_REROLL_DECISION
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared",
            "decision_id": decision["decision_id"],
            "option": option,
        }]
        events.extend(self._clear_conflicting_reroll_windows(combat, decision))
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
        selectable = [
            int(item) for item in (decision.get("selectable_indexes") or [])
        ]
        default_index = (selectable[0] if selectable else 0) if is_luck else 0
        die_index = _intent_field(intent, "die_index", default_index) if spent else None
        if spent:
            message = t(
                "rulesets.dnd2024.combat.engine.species_trait_reroll_die_index_invalid"
                if is_luck
                else "rulesets.dnd2024.combat.engine.heroic_inspiration_die_index_invalid"
            )
            index = (
                die_index
                if isinstance(die_index, int) and not isinstance(die_index, bool)
                else None
            )
            if index is None:
                raise CombatIntentError(message)
            if is_luck:
                if index not in selectable:
                    raise CombatIntentError(message)
            elif not 0 <= index < len(rolls):
                raise CombatIntentError(message)
            rng = dice_for(instance, rng, owner)
            rolls[index] = int(rng.randint(1, die_sides[index]))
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
        if surface == "hit_damage":
            return self._heroic_finish_hit_damage(
                instance, combat, decision, events, reroll, rng,
            )
        if surface == "spell_heal":
            return self._heroic_finish_spell_heal(
                instance, combat, decision, events, reroll,
            )
        if surface == "item_charge":
            return self._heroic_finish_item_charge(
                instance, combat, decision, events, reroll, rng,
            )
        raise CombatIntentError(
            t(
                "rulesets.dnd2024.combat.engine.species_trait_reroll_window_unsupported"
                if is_luck
                else "rulesets.dnd2024.combat.engine.heroic_inspiration_window_unsupported"
            )
        )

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

    @staticmethod
    def _heroic_node_dice_sides(node: Any) -> list[int]:
        """Per-die sides of an AST node in roll order (mis-parsed dice fail closed)."""

        sides: list[int] = []

        def walk(item: Any) -> None:
            if not isinstance(item, dict):
                return
            op = item.get("op")
            if op == "dice":
                formula = str(item.get("formula") or "")
                if "d" not in formula:
                    raise CombatIntentError("damage dice formula is invalid")
                count_text, sides_text = formula.split("d", 1)
                sides.extend([int(sides_text)] * int(count_text))
            elif op in {"add", "subtract", "multiply", "min", "max"}:
                for arg in item.get("args") or []:
                    walk(arg)

        walk(node)
        return sides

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
            )
            crit_threshold = int(
                settlement.get("crit_threshold") or check.get("crit_threshold") or 20
            )
            critical = natural >= crit_threshold
            target_ac = int(check.get("target", 0) or 0)
            hit = natural != 1 and (critical or int(check["total"]) >= target_ac)
            upgraded = bool(
                hit and not critical and settlement.get("crit_on_hit_eligible")
            )
            if upgraded:
                critical = True
                check["critical_upgrade"] = True
            else:
                check.pop("critical_upgrade", None)
            check["critical"] = critical
            check["success"] = hit
            self._heroic_stamp_reroll(check, reroll, old_roll_id)
            settlement["crit_on_hit"] = upgraded
            if not reroll.get("luck"):
                settlement["heroic_spent"] = True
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
        heroic_blocked = bool(settlement.get("heroic_spent"))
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
                        heroic_blocked=heroic_blocked,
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
                    heroic_blocked=heroic_blocked,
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
            check["total"] = natural + int(check.get("modifier", 0) or 0)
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
            )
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
                events.extend(self._apply_effect_items(
                    instance, combat, actor_id, target, [("save_action", item)], rng,
                    events=events, order=ORDER_APPLICATION,
                ))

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
                row["total"] = natural + int(row.get("modifier", 0) or 0)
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
            *started, *refills, *opening,
            *self._turn_start_events(instance, None, first, rng),
        ]

    # --------------------------------------------------------------- hit damage

    def _heroic_hit_damage_offer(
        self, instance: Any, actor_id: str, check: dict[str, Any],
        intent: dict[str, Any], damage_event: dict[str, Any],
        tail_ctx: dict[str, Any], raw_damage: int,
    ) -> dict[str, Any] | None:
        rolls = [int(value) for value in damage_event.get("rolls") or []]
        sides = list(tail_ctx.get("sides") or [])
        if not rolls or len(sides) != len(rolls):
            return None
        check_roll_id = str(check.get("roll_id") or "")
        roll_id = f"hit-damage:{check_roll_id}" if check_roll_id else ""
        if not roll_id:
            return None
        settlement = {
            "surface": "hit_damage",
            "actor_id": str(actor_id),
            "target_id": str(damage_event.get("target_id") or ""),
            "raw_damage": int(raw_damage),
            "damage_type": str(tail_ctx.get("damage_type") or ""),
            "weapon": deepcopy(tail_ctx.get("weapon") or {}),
            "check": deepcopy(check),
            "intent": deepcopy(intent),
            "tail": deepcopy({k: v for k, v in tail_ctx.items() if k != "weapon"}),
        }
        return self._heroic_reroll_offer(
            instance,
            owner_actor_id=str(actor_id),
            rolls=rolls,
            die_sides=sides,
            roll_id=roll_id,
            surface="hit_damage",
            settlement=settlement,
            damage_event=damage_event,
            target_id=str(damage_event.get("target_id") or ""),
        )

    def _heroic_finish_hit_damage(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
        damage_event = deepcopy(decision.get("damage_event") or {})
        actor_id = str(settlement.get("actor_id") or "")
        target_id = str(settlement.get("target_id") or "")
        actor = self._actor_view(instance, combat, actor_id)
        target = self._actor_view(instance, combat, target_id)
        weapon = deepcopy(settlement.get("weapon") or {})
        check = deepcopy(settlement.get("check") or {})
        intent = deepcopy(settlement.get("intent") or {})
        tail_ctx = deepcopy(settlement.get("tail") or {})
        damage = int(damage_event.get("amount", 0) or 0)
        if reroll["spent"]:
            old_roll_id = str(decision.get("roll_id") or "")
            old_rolls = [int(value) for value in reroll["old_rolls"]]
            rolls = [int(value) for value in reroll["rolls"]]
            index = int(reroll["die_index"] or 0)
            die_floor = int(tail_ctx.get("die_floor") or 0)
            weapon_dice = int(tail_ctx.get("weapon_dice") or 0)
            old_effective = int(old_rolls[index])
            raw_new = int(rolls[index])
            new_effective = (
                max(raw_new, die_floor) if index < weapon_dice and die_floor > 0
                else raw_new
            )
            rolls[index] = new_effective
            delta = new_effective - old_effective
            raw_damage = int(settlement.get("raw_damage") or 0) + delta
            resisted_raw = max(0, raw_damage)
            damage_type = str(settlement.get("damage_type") or "")
            damage, resistance = self._resist_damage(target, resisted_raw, damage_type)
            damage_event["rolls"] = rolls
            damage_event["amount"] = damage
            damage_event["delta"] = -damage
            if resistance:
                damage_event["resisted"] = True
                damage_event["resistance"] = resistance
            else:
                damage_event.pop("resisted", None)
                damage_event.pop("resistance", None)
            if die_floor > 0 and weapon_dice > 0:
                reconstructed: list[tuple[int, int]] = []
                pool = list(tail_ctx.get("floored") or [])
                raw_rolls: list[int] = []
                for position in range(weapon_dice):
                    value = int(rolls[position])
                    raw_value = value
                    if pool and int(pool[0][1]) == value and int(pool[0][0]) != value:
                        raw_value = int(pool.pop(0)[0])
                    raw_rolls.append(raw_value)
                    if raw_value != value:
                        reconstructed.append((raw_value, value))
                if index < weapon_dice:
                    raw_rolls[index] = raw_new
                    effective_new = max(raw_new, die_floor)
                    rolls[index] = effective_new
                    damage_event["rolls"] = rolls
                    # Amount recalculated with the effective floor face.
                    rebuilt: list[tuple[int, int]] = []
                    for position in range(weapon_dice):
                        raw_value = raw_rolls[position]
                        value = max(raw_value, die_floor)
                        if raw_value != value:
                            rebuilt.append((raw_value, value))
                    floored_list = rebuilt
                else:
                    floored_list = reconstructed
                if floored_list:
                    damage_event["damage_die_floor"] = die_floor
                    damage_event["floored_rolls"] = [
                        [rolled, effective] for rolled, effective in floored_list
                    ]
                else:
                    damage_event.pop("damage_die_floor", None)
                    damage_event.pop("floored_rolls", None)
            if index < weapon_dice:
                weapon_rolls = list(tail_ctx.get("weapon_rolls") or [])
                if index < len(weapon_rolls):
                    weapon_rolls[index] = rolls[index]
                tail_ctx["weapon_rolls"] = weapon_rolls
            else:
                tail_ctx["extra_total"] = int(tail_ctx.get("extra_total") or 0) + delta
            self._heroic_stamp_reroll(damage_event, reroll, old_roll_id)
        return [*events, *self._hit_settlement_tail(
            instance, combat, actor, target, weapon, check, intent, rng,
            damage_event, damage, tail_ctx,
        )]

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

    # ------------------------------------------------------------- spell heal

    def _heroic_finish_spell_heal(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any],
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
        rolls = [int(value) for value in reroll["rolls"]]
        old_rolls = [int(value) for value in reroll["old_rolls"]]
        amount = int(settlement.get("raw_amount") or 0) + (sum(rolls) - sum(old_rolls))
        amount = max(1, amount)
        blocked = bool(settlement.get("blocked"))
        delta = 0 if blocked else amount
        target_id = str(settlement.get("target_id") or "")
        actor_id = str(settlement.get("actor_id") or "")
        event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp", "target_id": target_id,
            "delta": delta, "amount": delta,
            "healing": True, "rolls": rolls,
        }
        if settlement.get("maximized"):
            event["maximized"] = True
        if blocked:
            event["blocked_by"] = "cannot_regain_hp"
        if reroll["spent"]:
            self._heroic_stamp_reroll(event, reroll, str(decision.get("roll_id") or ""))
        events.append(event)
        target = self._actor_view(instance, combat, target_id)
        conditions = target.get("conditions") or {}
        effect = settlement.get("effect") or {}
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

    # ------------------------------------------------------------- item charge

    def _heroic_finish_item_charge(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
        actor_id = str(decision.get("actor_id") or decision.get("window_owner_id") or "")
        actor = self._actor_view(instance, combat, actor_id)
        roll = int(reroll["rolls"][0])
        threshold = int(settlement.get("threshold") or 0)
        declared = int(settlement.get("declared") or 0)
        waived = roll >= threshold
        spent_charges = 0 if waived else declared
        charge_event: dict[str, Any] = {
            "type": "dnd2024.item.charge_roll",
            "actor_id": actor_id,
            "item_ref": str(settlement.get("item_ref") or ""),
            "instance_id": str(settlement.get("instance_id") or ""),
            "declared": declared,
            "roll": roll,
            "threshold": threshold,
            "waived": waived,
        }
        if reroll["spent"]:
            self._heroic_stamp_reroll(
                charge_event, reroll, str(decision.get("roll_id") or ""),
            )
        events.append(charge_event)
        if spent_charges:
            events.append({
                "type": "dnd2024.item.charge_spent",
                "actor_id": actor_id,
                "item_ref": str(settlement.get("item_ref") or ""),
                "instance_id": str(settlement.get("instance_id") or ""),
                "amount": spent_charges,
            })
        item_ref = str(settlement.get("item_ref") or "")
        instance_id = str(settlement.get("instance_id") or "")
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
                now_minute=world_minutes(instance),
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
            # 与直通路径同一条销毁判定，且排在全部效果之后：免收时
            # ``spent_charges`` 为 0，辅助方法按既有契约不掷骰。
            events.extend(self._destroy_check_events(
                instance, actor_id, item_ref, item, instance_id,
                charge_cost=spent_charges, rng=rng,
            ))
        return events
