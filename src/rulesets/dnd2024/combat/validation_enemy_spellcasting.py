"""Validation for the enemy ``spellcasting`` intent (MC-S1).

The player ``cast_spell`` validator owns class rules (prepared spells, slots,
metamagic, features).  An enemy spellcaster instead declares its printed
casting numbers and a per-spell allowance on the stat block; this mixin checks
that declaration and delegates targets/geometry to the shared spell gate.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .action_adapter import spell_caster_level
from .primitives import CombatIntentError, designated_unaffected
from .spell_origin import resolve_spell_origin
from .spell_shapes import Resolution, Window, shape_of
from .spellcasting_intent import (
    SPELLCASTING_INTENT_KEYS,
    SPELLCASTING_TRANSPORT_KEYS,
    spellcasting_entry,
    spellcasting_numeric_blocker,
    spellcasting_resolved_effect,
    spellcasting_slot_level,
    spellcasting_spell_id,
    spellcasting_target_ids,
)


class CombatEnemySpellcastingValidationMixin:
    """Mixin assembled into ``CombatValidationMixin``."""

    __slots__ = ()

    if TYPE_CHECKING:
        _declared_action: Any
        _action_usage: Any
        spells: Any
        catalog: Any
        _validate_spell_unaffected: Any
        _validate_spell_targets: Any

    def _validate_spellcasting_intent(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], economy: dict[str, Any],
    ) -> None:
        if str(actor.get("kind") or "") != "enemy":
            raise CombatIntentError("only enemies cast from a stat block")
        unknown = set(intent) - SPELLCASTING_INTENT_KEYS - SPELLCASTING_TRANSPORT_KEYS
        if unknown:
            raise CombatIntentError("spellcasting intent has unknown field")
        action = self._declared_action(actor, intent)
        if not isinstance(action, Mapping) or str(action.get("kind") or "") != "spellcasting":
            raise CombatIntentError("that action is not spellcasting")
        action_id = str(action.get("id") or "")
        if not self._action_usage(actor, action_id)["available"]:
            raise CombatIntentError("this spellcasting action has no uses left")
        spell_ref = str(intent.get("spell_ref") or "")
        spell_id = spellcasting_spell_id(spell_ref)
        entry = spellcasting_entry(action, spell_id)
        if entry is None:
            raise CombatIntentError("this spellcasting action does not list that spell")
        if entry.get("usage_limits") is not None and not self._action_usage(
            actor, f"{action_id}:{spell_id}",
        )["available"]:
            raise CombatIntentError("that spell has no uses left")
        self._validate_enemy_spell_profile(
            instance, combat, actor, intent,
            spell_ref=spell_ref, spell_id=spell_id,
            action=action, entry=entry,
        )

    def _validate_enemy_spell_profile(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        intent: dict[str, Any], *, spell_ref: str, spell_id: str,
        action: Mapping[str, Any], entry: Mapping[str, Any],
    ) -> None:
        """Shared spell gate: stat-block actions and legendary options alike.

        ``action`` is whichever profile prints the numbers (save DC / attack
        bonus); ``entry`` is the spell listing (slot level / target scope).
        """

        spell = self.spells.get(spell_ref)
        effect = self.catalog.spell_effects.get(spell_id)
        if not isinstance(spell, Mapping) or not isinstance(effect, Mapping):
            raise CombatIntentError("spell is not deterministically automated yet")
        shape = shape_of(effect)
        if shape.window is not Window.CAST:
            raise CombatIntentError("this spell cannot be cast with an action or bonus action")
        slot_level = spellcasting_slot_level(entry, spell)
        if slot_level is None:
            raise CombatIntentError("this spellcasting entry has no valid slot level")
        numeric = spellcasting_numeric_blocker(action, effect, shape)
        if numeric == "missing_save_dc":
            raise CombatIntentError("this spellcasting profile has no spell save DC")
        if numeric == "missing_attack_bonus":
            raise CombatIntentError("this spellcasting profile has no spell attack bonus")
        effective_effect = spellcasting_resolved_effect(effect, entry)
        target_ids = spellcasting_target_ids(intent)
        if str(entry.get("target_scope") or "") == "self" and not target_ids:
            target_ids = [str(actor["actor_id"])]
        unaffected = designated_unaffected(intent)
        self._validate_spell_unaffected(
            instance, combat, effective_effect, target_ids, unaffected,
        )
        origin = resolve_spell_origin(self, instance, combat, actor, intent, active=False)
        self._validate_spell_targets(
            instance, combat, actor, intent, spell_ref=spell_ref, spell=dict(spell),
            effect=effective_effect, shape=shape, slot_level=int(slot_level),
            target_ids=target_ids, origin=origin,
            character_level=spell_caster_level(actor), plan=None,
        )
