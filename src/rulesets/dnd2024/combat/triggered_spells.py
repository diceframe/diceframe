"""Shared spell-trigger settlement helpers.

S0-HT1 removed the dedicated ``melee_hit_spell`` decision: real hit-triggered
spells now resolve inside the unified ``hit_trigger`` window
(``combat/hit_triggers.py``), alongside declarative feature triggers.  This
mixin keeps the two pieces of spell-side settlement that other paths still
share: the action/slot cost frame and Smite of Protection's aura cover.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.rulesets.dnd2024.spells.casting import spell_cost_events
from .effect_items import (
    ORDER_SMITE_OF_PROTECTION,
    EffectSource,
    render_effect,
)
from .primitives import (
    SMITE_OF_PROTECTION_CONDITION,
    SMITE_OF_PROTECTION_DURATION,
    CombatIntentError,
)


class CombatTriggeredSpellsMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        @staticmethod
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        features: Any

    def _spell_cost_events(
        self, actor, spell, slot_level, *, spend_action=True, quickened=False,
    ):
        # 反应法术（护盾术）不占用动作经济里的动作，由调用方另记 reaction.spent。
        # Quickened Spell 把这次施法的成本从动作换成附赠动作：换的是**哪一项**，
        # 不是"多扣一项"，所以仍只有一条 action.spent。
        as_bonus = quickened or str(spell["casting_time"]).startswith("Bonus Action")
        events = [
            {
                "type": "dnd2024.action.spent",
                "actor_id": actor["actor_id"],
                "resource": "bonus_action" if as_bonus else "action",
                "amount": 1,
            }
        ] if spend_action else []
        try:
            events.extend(spell_cost_events(actor, spell, slot_level))
        except ValueError as exc:
            raise CombatIntentError(str(exc)) from exc
        return events

    def _smite_of_protection_events(
        self, actor: dict[str, Any], spell_ref: str,
    ) -> list[dict[str, Any]]:
        """Half Cover for the aura, opened by an actual Divine Smite cast.

        The trigger is the cast, not the damage: a Smite whose damage is later
        cut by resistance still happened, while a declined hit-spell decision
        never reaches this method at all.  Nothing is paid here -- the feature
        costs no Channel use and no slot of its own.

        The condition sits on the Paladin rather than on each ally, because the
        benefit is positional: it comes from the aura and therefore has to be
        re-answered whenever anyone moves.
        """

        character = self._feature_character(actor)
        if not self.features.has_feature(
            character, "smite_of_protection", owner="subclass:oath_of_devotion",
        ):
            return []
        trigger = str(self.features.feature_value(
            character, "smite_of_protection", "cover_trigger_spell_id",
            "divine_smite",
        ) or "divine_smite")
        if str(spell_ref).removeprefix("spell:") != trigger:
            return []
        actor_id = str(actor["actor_id"])
        return render_effect(
            {"condition": {"code": SMITE_OF_PROTECTION_CONDITION},
             "lifetime": {"duration": SMITE_OF_PROTECTION_DURATION}},
            target_id=actor_id, source_actor_id=actor_id,
            source=EffectSource(
                feature_id="smite_of_protection",
                order=ORDER_SMITE_OF_PROTECTION,
                extra=(
                    # 触发它的法术是这次使用的事实，不是效应本体。
                    ("source_spell_ref", spell_ref),
                    ("cover_source_feature_id", str(self.features.feature_value(
                        character, "smite_of_protection", "cover_source_feature_id",
                        "aura_of_protection",
                    ) or "aura_of_protection")),
                    ("cover_armor_class_bonus", int(self.features.feature_value(
                        character, "smite_of_protection", "cover_armor_class_bonus", 2,
                    ) or 2)),
                    ("cover_dex_save_bonus", int(self.features.feature_value(
                        character, "smite_of_protection", "cover_dex_save_bonus", 2,
                    ) or 2)),
                ),
            ),
        )


#: 旧版挂起决策的拒绝文案；键是已退役的决策 kind。
_LEGACY_PENDING_ERRORS = {
    "melee_hit_spell": (
        "legacy hit-spell window cannot be resumed; "
        "finish it in the previous version"
    ),
    "hit_choice": (
        "legacy hit-choice window cannot be resumed; "
        "finish it in the previous version"
    ),
}


def reject_legacy_hit_windows(combat: Any) -> None:
    """Reject a pending decision from the retired hit-window kinds.

    S0-HT1 replaced them with the unified ``hit_trigger`` window.  Reading a
    stale state would leave the actor on a decision no consumer handles;
    refusing explicitly beats silently dropping the pending hit (and its
    damage) or faking a resume.
    """

    if not isinstance(combat, dict):
        return
    for row in combat.get("pending_decisions") or []:
        if not isinstance(row, dict):
            continue
        message = _LEGACY_PENDING_ERRORS.get(str(row.get("kind") or ""))
        if message is not None:
            raise CombatIntentError(message)
