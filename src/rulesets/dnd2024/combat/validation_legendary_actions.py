"""Validation for the legendary action window intents (LA-S1).

``legendary_action`` and ``legendary_action.skip`` are window verbs, not the
current actor's ordinary turn actions.  Only the GM submits them while the
window is open; a creature may take at most one option per window, only its own
printed options, only while it has enough uses left and the option is not
locked, and the effect payload is validated by the same subsystems that settle
ordinary attacks (and, in S2, save actions / spellcasting).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .check_modes import condition_flags
from .legendary_actions import (
    BLOCKED_INSUFFICIENT_USES,
    BLOCKED_MISSING_ATTACK_BONUS,
    BLOCKED_MISSING_SAVE_DC,
    BLOCKED_NOT_AUTOMATED,
    BLOCKED_OPTION_SPENT,
    legendary_action_actor,
    legendary_action_attack,
    legendary_action_option,
    legendary_action_target,
    legendary_option_blocker,
    legendary_option_by_id,
    legendary_runtime_state,
)
from .legendary_displacement import (
    combat_after_displacement,
    legendary_displacement_plan,
)
from .legendary_spellcasting import legendary_spellcasting_entry
from .primitives import CombatIntentError, actor_kind
from .spatial import is_grid
from .spellcasting_intent import SPELLCASTING_CAST_PAYLOAD_KEYS

_BASE_KEYS = frozenset({
    "intent_id", "type", "expected_version", "submitted_by", "window_id",
    "actor_id", "option_id",
})
_SKIP_KEYS = frozenset({
    "intent_id", "type", "expected_version", "submitted_by", "window_id",
    "actor_id",
})
_BLOCKER_MESSAGES = {
    BLOCKED_NOT_AUTOMATED: "that legendary action is not automated",
    BLOCKED_OPTION_SPENT: "that legendary action option is already spent",
    BLOCKED_INSUFFICIENT_USES: "not enough legendary action uses remain",
    BLOCKED_MISSING_SAVE_DC: "this spellcasting profile has no spell save DC",
    BLOCKED_MISSING_ATTACK_BONUS: "this spellcasting profile has no spell attack bonus",
}


class CombatLegendaryActionValidationMixin:
    """Mixin assembled into ``CombatValidationMixin``."""

    __slots__ = ()

    if TYPE_CHECKING:
        catalog: Any
        _actor_view: Any
        _validate_attack: Any
        _validate_enemy_spell_profile: Any
        _validate_save_action_payload: Any

    def _validate_legendary_action(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        submitted_by: str, gm_uid: str,
    ) -> None:
        if submitted_by != gm_uid:
            raise CombatIntentError("only the GM can resolve the legendary action window")
        window = combat.get("legendary_window")
        if not isinstance(window, dict):
            raise CombatIntentError("there is no legendary action window")
        window_id = str(intent.get("window_id") or "")
        if not window_id or window_id != str(window.get("window_id") or ""):
            raise CombatIntentError("legendary action window is stale")
        if str(window.get("phase") or "choosing") != "choosing":
            raise CombatIntentError("resolve the legendary action window first")
        intent_type = str(intent.get("type") or "")
        if intent_type == "legendary_action.skip":
            unknown = set(intent) - _SKIP_KEYS
            if unknown:
                raise CombatIntentError("legendary action skip intent has unknown field(s)")
            if "actor_id" in intent and legendary_action_actor(intent) != gm_uid:
                raise CombatIntentError(
                    "legendary action skip actor_id must be the GM when present"
                )
            return

        actor_id = legendary_action_actor(intent)
        kind, raw_id = actor_kind(actor_id)
        if kind != "enemy":
            raise CombatIntentError("legendary action actor must be an enemy")
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, Mapping):
            raise CombatIntentError("legendary action actor does not exist")
        if actor_id == str(window.get("after_actor_id") or ""):
            raise CombatIntentError(
                "a creature cannot take a legendary action after its own turn"
            )
        if actor_id in {str(item) for item in (window.get("acted_actor_ids") or [])}:
            raise CombatIntentError(
                "this creature already used a legendary action in this window"
            )
        if not enemy.get("legendary_actions"):
            raise CombatIntentError("this creature has no legendary actions")
        actor = self._actor_view(instance, combat, actor_id)
        if int(actor.get("hp", 0) or 0) <= 0 or "dead" in (actor.get("conditions") or {}):
            raise CombatIntentError("a dead creature cannot take a legendary action")
        flags = condition_flags(
            self.catalog.conditions, actor.get("conditions") or {},
        )
        if flags["incapacitated"]:
            raise CombatIntentError(
                "an incapacitated creature cannot take a legendary action"
            )
        option_id = legendary_action_option(intent)
        if not option_id:
            raise CombatIntentError("legendary action intent needs option_id")
        option = legendary_option_by_id(enemy, option_id)
        if option is None:
            raise CombatIntentError("that legendary action option does not exist")
        state = legendary_runtime_state(combat, actor_id, enemy)
        blocker = legendary_option_blocker(self, option, state)
        if blocker:
            raise CombatIntentError(
                _BLOCKER_MESSAGES.get(blocker, "that legendary action is not available")
            )
        effect = option.get("effect")
        effect = effect if isinstance(effect, Mapping) else {}
        effect_kind = str(effect.get("kind") or "")
        if effect_kind == "attack":
            self._validate_legendary_attack(
                instance, combat, intent, actor_id, effect,
            )
            return
        if effect_kind == "save_action":
            self._validate_save_action_payload(
                instance, combat, effect, actor, intent,
                allowed_keys=set(_BASE_KEYS) | {"target_id", "target_ids"},
                label="legendary action",
            )
            return
        if effect_kind == "spellcasting":
            self._validate_legendary_spellcasting(
                instance, combat, actor, intent, effect,
            )
            return
        raise CombatIntentError("that legendary action is not automated")

    def _validate_legendary_spellcasting(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        intent: dict[str, Any], effect: Mapping[str, Any],
    ) -> None:
        grid = is_grid(combat)
        displacement = effect.get("displacement")
        allowed = set(_BASE_KEYS) | set(SPELLCASTING_CAST_PAYLOAD_KEYS)
        if isinstance(displacement, Mapping):
            if str(displacement.get("kind") or "") == "move":
                allowed.add("target_cell" if grid else "distance")
            else:
                allowed.add("target_cell" if grid else "teleport_distance")
        unknown = sorted(set(intent) - allowed)
        if unknown:
            raise CombatIntentError(
                f"legendary action intent has unknown field(s): {', '.join(unknown)}"
            )
        spell_id = str(effect.get("spell") or "")
        self._validate_enemy_spell_profile(
            instance, combat, actor, intent,
            spell_ref=f"spell:{spell_id}", spell_id=spell_id,
            action=effect, entry=legendary_spellcasting_entry(effect),
        )
        if isinstance(displacement, Mapping):
            # 施法先落地，位移的落点仍按同一份位移校验（半速预算 / 格子合法性）。
            legendary_displacement_plan(
                self, instance, combat, str(actor["actor_id"]),
                displacement, intent,
            )

    def _validate_legendary_attack(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor_id: str, effect: Mapping[str, Any],
    ) -> None:
        grid = is_grid(combat)
        allowed = set(_BASE_KEYS) | {"target_id", "attack_id"}
        displacement = effect.get("displacement")
        if isinstance(displacement, Mapping):
            if str(displacement.get("kind") or "") == "move":
                allowed.add("target_cell" if grid else "distance")
            else:
                allowed.add("target_cell" if grid else "teleport_distance")
        unknown = sorted(set(intent) - allowed)
        if unknown:
            raise CombatIntentError(
                f"legendary action intent has unknown field(s): {', '.join(unknown)}"
            )
        target_id = legendary_action_target(intent)
        if not target_id:
            raise CombatIntentError("legendary action attack needs target_id")
        attack_ids = [str(item) for item in (effect.get("attack_ids") or [])]
        if not attack_ids:
            raise CombatIntentError("this legendary action has no attack profile")
        provided = legendary_action_attack(intent)
        if provided is None:
            if len(attack_ids) != 1:
                raise CombatIntentError("this legendary action needs attack_id")
            attack_id = attack_ids[0]
        else:
            attack_id = str(provided)
            if attack_id not in attack_ids:
                raise CombatIntentError(
                    "that attack is not offered by this legendary action"
                )
        combat_for_attack = combat
        if isinstance(displacement, Mapping):
            plan = legendary_displacement_plan(
                self, instance, combat, actor_id, displacement, intent,
            )
            combat_for_attack = combat_after_displacement(combat, actor_id, plan)
        child = {
            "type": "attack", "actor_id": actor_id,
            "target_id": target_id, "attack_id": attack_id,
        }
        actor_after = self._actor_view(instance, combat_for_attack, actor_id)
        self._validate_attack(
            instance, combat_for_attack, child, actor_after,
            spends_attack_action=False,
        )
