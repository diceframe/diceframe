"""Settlement for the enemy ``spellcasting`` intent (MC-S1).

The stat block already pays for the action and records its own per-day
allowances; the spell itself is settled by the normal pipeline with
``pay_cost=False`` and the printed casting numbers injected through
``cast_fixed``.  The source tag on resolved checks becomes ``statblock``.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from .item_cast import tag_cast_provenance
from .primitives import CombatIntentError
from .spellcasting_intent import (
    spellcasting_cast_payload,
    spellcasting_entry,
    spellcasting_slot_level,
    spellcasting_spell_id,
    spellcasting_target_ids,
)


class CombatEnemySpellcastingMixin:
    """Mixin assembled into ``CombatResolutionMixin``."""

    __slots__ = ()

    if TYPE_CHECKING:
        _actor_view: Any
        _declared_action: Any
        spells: Any
        catalog: Any
        _spend_action_resource: Any
        _spell_events: Any

    def _enemy_spellcasting_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        actor_id = str(intent["actor_id"])
        actor = self._actor_view(instance, combat, actor_id)
        action = self._declared_action(actor, intent)
        if not isinstance(action, Mapping) or str(action.get("kind") or "") != "spellcasting":
            raise CombatIntentError("that action is not spellcasting")
        action_id = str(action.get("id") or "")
        spell_id = spellcasting_spell_id(str(intent.get("spell_ref") or ""))
        entry = spellcasting_entry(action, spell_id)
        if entry is None:
            raise CombatIntentError("this spellcasting action does not list that spell")
        spell = self.spells.get(f"spell:{spell_id}")
        effect = self.catalog.spell_effects.get(spell_id)
        if not isinstance(spell, Mapping) or not isinstance(effect, Mapping):
            raise CombatIntentError("spell is not deterministically automated yet")
        slot_level = spellcasting_slot_level(entry, spell)
        if slot_level is None:
            raise CombatIntentError("this spellcasting entry has no valid slot level")
        cost = str(action.get("cost") or "action")
        events: list[dict[str, Any]] = [
            {
                "type": "dnd2024.action.spent", "actor_id": actor_id,
                "resource": self._spend_action_resource(combat, cost), "amount": 1,
            },
        ]
        events.extend(self._enemy_cast_part_events(
            instance, combat, actor_id=actor_id, action=action,
            action_id=action_id, spell_id=spell_id, entry=entry,
            slot_level=slot_level, payload=spellcasting_cast_payload(intent),
            target_ids=spellcasting_target_ids(intent), rng=rng,
        ))
        return events

    def _enemy_cast_part_events(
        self, instance: Any, combat: dict[str, Any], *, actor_id: str,
        action: Mapping[str, Any], action_id: str, spell_id: str,
        entry: Mapping[str, Any], slot_level: int,
        payload: Mapping[str, Any], target_ids: list[str], rng: Any,
    ) -> list[dict[str, Any]]:
        """One stat-block cast without paying for the action.

        Charges the usage ledger (the spellcasting action plus a per-spell
        allowance when the listing has one) and settles the spell with the
        printed numbers.  A Multiattack cast part shares this tail because the
        Multiattack already bought the action.
        """

        events: list[dict[str, Any]] = [
            {
                "type": "dnd2024.action.used", "actor_id": actor_id,
                "action_id": action_id,
                "usage_limits": deepcopy(action.get("usage_limits")),
            },
        ]
        if entry.get("usage_limits") is not None:
            events.append({
                "type": "dnd2024.action.used", "actor_id": actor_id,
                "action_id": f"{action_id}:{spell_id}",
                "usage_limits": deepcopy(entry["usage_limits"]),
            })
        ability = str(action.get("ability") or "")
        if not ability:
            raise CombatIntentError("this spellcasting profile has no casting ability")
        cast_fixed: dict[str, Any] = {"ability": ability, "source": "statblock"}
        if action.get("save_dc") is not None:
            cast_fixed["save_dc"] = int(action["save_dc"])
        if action.get("attack_bonus") is not None:
            cast_fixed["attack_bonus"] = int(action["attack_bonus"])
        resolved_targets = list(target_ids)
        if str(entry.get("target_scope") or "") == "self" and not resolved_targets:
            resolved_targets = [actor_id]
        child: dict[str, Any] = {
            "type": "cast_spell", "actor_id": actor_id,
            "spell_ref": f"spell:{spell_id}", "slot_level": int(slot_level),
        }
        child.update(payload)
        child["target_ids"] = resolved_targets
        spell_events = self._spell_events(
            instance, combat, child, rng, pay_cost=False, cast_fixed=cast_fixed,
        )
        tag_cast_provenance(spell_events, actor_id, cast_fixed)
        events.extend(spell_events)
        return events
