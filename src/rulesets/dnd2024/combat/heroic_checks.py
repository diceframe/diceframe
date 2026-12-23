"""S2-HI post-roll windows on rolled skill checks (Hide / escape).

The window lifecycle itself lives in ``heroic_windows``; this mixin only holds
the per-surface offer and finisher so that module stays below the size line.
A skill check already has an existing post-roll ``check_window`` chain; Heroic
Inspiration (and Halfling Luck) run first and, once resolved, hand the updated
check back to that same chain.  With no window the straight-through path is
unchanged.
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from .effect_items import ORDER_HIDE, EffectSource, render_effect


class CombatHeroicCheckMixin:
    """Heroic Inspiration / Luck windows on skill checks."""

    __slots__ = ()

    if TYPE_CHECKING:
        _actor_view: Any
        _ability_check_window_offer: Any
        _check_total: Any

        def _reroll_offers(
            self, instance: Any, owner_actor_id: str, *,
            rolls: list[int], die_sides: list[int], roll_id: str,
            surface: str, settlement: dict[str, Any],
            check: dict[str, Any] | None = None,
            damage_event: dict[str, Any] | None = None,
            target_id: str = "", natural: int | None = None,
        ) -> list[dict[str, Any]]: ...
        def _heroic_natural(self, check: dict[str, Any], rolls: list[int]) -> int: ...
        @staticmethod
        def _heroic_stamp_reroll(
            event: dict[str, Any], reroll: dict[str, Any], roll_id: str,
        ) -> None: ...

    def _skill_check_reroll_offers(
        self, instance: Any, actor: dict[str, Any], check_event: dict[str, Any],
        settlement: dict[str, Any],
    ) -> list[dict[str, Any]]:
        rolls = [int(value) for value in check_event.get("rolls") or []]
        if not rolls or not check_event.get("roll_id"):
            return []
        natural = check_event.get("raw_d20")
        if isinstance(natural, bool) or not isinstance(natural, int):
            natural = check_event.get("natural")
        return self._reroll_offers(
            instance,
            owner_actor_id=str(actor["actor_id"]),
            rolls=rolls,
            die_sides=[20] * len(rolls),
            roll_id=str(check_event["roll_id"]),
            surface="skill_check",
            settlement=settlement,
            check=check_event,
            target_id=str(settlement.get("target_id") or ""),
            natural=natural if isinstance(natural, int) else None,
        )

    def _heroic_finish_skill_check(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any],
    ) -> list[dict[str, Any]]:
        check = deepcopy(decision.get("check") or {})
        settlement = deepcopy(decision.get("settlement") or {})
        actor_id = str(decision.get("actor_id") or "")
        actor = self._actor_view(instance, combat, actor_id)
        if reroll["spent"]:
            old_roll_id = str(decision.get("roll_id") or check.get("roll_id") or "")
            check["rolls"] = list(reroll["rolls"])
            raw = self._heroic_natural(check, check["rolls"])
            floor = int(check.get("d20_floor") or 0)
            effective = max(raw, floor) if floor else raw
            check["natural"] = effective
            if floor:
                check["raw_d20"] = raw
                check["effective_d20"] = effective
            check["total"] = self._check_total(check, effective)
            check["success"] = int(check["total"]) >= int(check.get("target", 0) or 0)
            self._heroic_stamp_reroll(check, reroll, old_roll_id)
        window = self._ability_check_window_offer(
            instance, combat, actor, check, settlement,
        )
        if window is not None:
            events.append({"type": "dnd2024.decision.pending", **window})
            return events
        escape_condition = (
            str(settlement.get("condition") or "")
            if str(settlement.get("kind") or "") == "escape" else ""
        )
        if escape_condition:
            check["condition"] = escape_condition
            check["source_actor_id"] = str(settlement.get("source_actor_id") or "")
        events.append(check)
        if check.get("success") and str(settlement.get("kind") or "") == "hide":
            events.extend(render_effect(
                {"condition": {"code": "invisible"},
                 "lifetime": {"duration": "combat",
                              "ends_on": ["attack_roll", "damage_dealt", "spell_cast"]}},
                target_id=actor_id, source_actor_id=actor_id,
                source=EffectSource(order=ORDER_HIDE),
            ))
        if escape_condition and check.get("success"):
            events.append({
                "type": "condition.removed", "target_id": actor_id,
                "condition": escape_condition,
            })
        return events
