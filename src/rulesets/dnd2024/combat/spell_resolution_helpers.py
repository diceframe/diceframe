"""Spell resolution helpers extracted from ``spell_resolution.py`` (size ratchet)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .action_adapter import roll_damage_node
from .check_modes import apply_damage_roll_penalty
from .effect_items import ORDER_INNATE_SORCERY, EffectSource, render_effect


class CombatSpellResolutionHelpersMixin:

    if TYPE_CHECKING:
        catalog: Any

        def _logical_minutes(self, instance: Any) -> int: ...

        def _effective_conditions(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        ) -> dict[str, Any]: ...

        def _damage_roll(
            self, damage_node: Any, plan: Any, rng: Any,
            *, allow_metamagic: bool = True,
        ) -> tuple[int, list[int], dict[str, Any] | None]: ...
    def _consume_save_markers(
        self, target_id: str, target: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Remove the "next saving throw" markers a save just consumed.

        Called at every real saving-throw site with the actor who rolled.  The
        two Staggering halves are independent: this only ever removes the
        saving-throw half, so the Opportunity Attack the other half forbids
        still lasts until the attacker's next turn.
        """

        conditions = target.get("conditions") or {}
        if "next_save_disadvantage" not in conditions:
            return []
        return [{
            "type": "condition.removed", "target_id": str(target_id),
            "condition": "next_save_disadvantage", "reason": "save_resolved",
        }]

    def _mark_duration_hours(self, effect: dict[str, Any], slot_level: int) -> int:
        """How long this cast's instance may last, from the slot it used.

        There is no clock in the combat state, so this is the declared number
        carried by the instance rather than an expiry that gets enforced -- the
        same honesty the rest of the concentration model applies.
        """

        base = int(effect.get("mark_duration_hours", 1) or 1)
        thresholds = effect.get("mark_duration_hours_by_slot") or {}
        best = base
        for raw_level, hours in thresholds.items():
            level = int(raw_level)
            if int(slot_level) >= level and int(hours) > best:
                best = int(hours)
        return best

    def _duration_for(
        self, effect: dict[str, Any], spell: dict[str, Any] | None,
        slot_level: int, plan: Any,
    ) -> Any:
        """One place that answers "how long does this cast last".

        Base comes from the catalogue (rounds / condition code / mark hours),
        upcasting adds its own increments, and Extended Spell doubles the
        result — all in `spells.duration`, so zones, conditions and marks can
        never disagree.
        """

        from ..spells import duration

        extended = bool(plan is not None and plan.has("extended_spell"))
        return duration.effective(
            effect, spell, slot_level=int(slot_level or 0), extended=extended,
        )

    def _damage_roll(
        self, damage_node: Any, plan: Any, rng: Any, *, allow_metamagic: bool = True,
    ) -> tuple[int, list[int], dict[str, Any] | None]:
        """Roll spell damage, then let Empowered Spell reroll the lowest dice.

        Re-rolling the *same node* is what keeps each die's size honest: the
        second pass draws d6/d8/d10 exactly where the first did, and only the
        chosen positions are adopted.  Picking the lowest dice is what a player
        would do after seeing them, and it keeps the server the only roller --
        the client never receives dice and sends back a "chosen" subset.
        """

        damage, rolls = roll_damage_node(damage_node, rng)
        if not allow_metamagic or plan is None or not plan.has("empowered_spell"):
            return damage, rolls, None
        count = int(plan.parameter("empowered_spell") or 0)
        if count <= 0 or not rolls:
            return damage, rolls, None
        chosen = sorted(range(len(rolls)), key=lambda index: rolls[index])[
            : min(count, len(rolls))
        ]
        _second, second_rolls = roll_damage_node(damage_node, rng)
        updated = list(rolls)
        for index in chosen:
            updated[index] = second_rolls[index]
        empowered = {
            "dice": chosen,
            "before": [rolls[index] for index in chosen],
            "after": [updated[index] for index in chosen],
        }
        return damage + (sum(updated) - sum(rolls)), updated, empowered

    def _spell_damage_roll(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        damage_node: Any, plan: Any, rng: Any, *, allow_metamagic: bool = True,
    ) -> tuple[int, list[int], dict[str, Any] | None, dict[str, Any] | None]:
        """``_damage_roll`` plus the dealer's damage-roll subtraction, if any.

        Weakening Breath subtracts a rolled die from the caster's damage rolls;
        the subtraction is applied after Empowered Spell has finished its
        rerolls and before any half-on-success or resistance step.
        """

        damage, rolls, empowered = self._damage_roll(
            damage_node, plan, rng, allow_metamagic=allow_metamagic,
        )
        damage, penalty = apply_damage_roll_penalty(
            self.catalog.conditions,
            self._effective_conditions(instance, combat, actor),
            damage, rng,
        )
        return damage, rolls, empowered, penalty

    def _innate_sorcery_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        capability: Any,
    ) -> list[dict[str, Any]]:
        """Innate Sorcery: one minute of +1 DC and Advantage.

        The price is not decided here: the capability declares it（1 次使用，
        或次数用完后 2 点术法点），通用的成本块在本方法之前已经付掉。这里只
        记录**付的是哪一种**，因为 Arcane Apotheosis 与审计都要区分两条路径。
        """

        actor_id = str(intent["actor_id"])
        paid = "use" if capability.id == "innate_sorcery" else "points"
        return render_effect(
            {"condition": {"code": "innate_sorcery"},
             # 没有 `duration` 词：它的结束由到期分钟判定，不是某个时点名词。
             "lifetime": {"open_ended": True}},
            target_id=actor_id, source_actor_id=actor_id,
            source=EffectSource(
                order=ORDER_INNATE_SORCERY,
                extra=(
                    ("paid_with", paid),
                    ("expires_at_minute", self._logical_minutes(instance) + 1),
                ),
            ),
        )
