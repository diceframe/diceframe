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
        _save_window_offer: Any
        _strength_total_replacement: Any
        _repeat_fail_events: Any
        _save_repeat_events: Any
        _consume_save_markers: Any
        _healing_rider_events: Any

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

    def _concentration_reroll_offers(
        self, instance: Any, target: dict[str, Any],
        check_event: dict[str, Any], settlement: dict[str, Any],
    ) -> list[dict[str, Any]]:
        rolls = [int(value) for value in check_event.get("rolls") or []]
        if not rolls or not check_event.get("roll_id"):
            return []
        natural = check_event.get("natural")
        return self._reroll_offers(
            instance,
            owner_actor_id=str(target["actor_id"]),
            rolls=rolls,
            die_sides=[20] * len(rolls),
            roll_id=str(check_event["roll_id"]),
            surface="concentration",
            settlement=settlement,
            check=check_event,
            target_id=str(target["actor_id"]),
            natural=natural if isinstance(natural, int) and not isinstance(natural, bool) else None,
        )

    def _heroic_finish_concentration(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any],
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
        check = deepcopy(decision.get("check") or {})
        actor_id = str(
            decision.get("actor_id") or settlement.get("actor_id")
            or check.get("actor_id") or ""
        )
        actor = self._actor_view(instance, combat, actor_id)
        if reroll["spent"]:
            old_roll_id = str(decision.get("roll_id") or check.get("roll_id") or "")
            check["rolls"] = list(reroll["rolls"])
            rolls = check["rolls"]
            natural = max(rolls) if len(rolls) > 1 else int(rolls[0])
            total = (
                natural + int(check.get("modifier", 0) or 0)
                + int(check.get("check_bonus", 0) or 0)
                + int(check.get("aura_bonus", 0) or 0)
                + int(check.get("item_bonus", 0) or 0)
            )
            check["natural"] = natural
            check["total"] = total
            check["success"] = total >= int(check.get("target", 0) or 0)
            self._heroic_stamp_reroll(check, reroll, old_roll_id)
            settlement["heroic_rerolled"] = True
        if not check.get("success") and bool(settlement.get("post_window")):
            payload = deepcopy(settlement)
            payload.setdefault("surface", "concentration")
            follow_up = self._save_window_offer(
                instance, combat, actor, deepcopy(check), payload, "concentration",
                source=str(settlement.get("source") or actor_id),
                target_id=actor_id, allow_success_face=False,
            )
            if follow_up is not None:
                events.append({"type": "dnd2024.decision.pending", **follow_up})
                return events
        events.append(check)
        if not check.get("success"):
            events.append({
                "type": "dnd2024.concentration.ended", "actor_id": actor_id,
                "reason": "failed_concentration_save",
            })
        return events

    def _repeat_save_reroll_offers(
        self, instance: Any, actor: dict[str, Any],
        check_event: dict[str, Any], settlement: dict[str, Any],
    ) -> list[dict[str, Any]]:
        rolls = [int(value) for value in check_event.get("rolls") or []]
        if not rolls or not check_event.get("roll_id"):
            return []
        natural = check_event.get("natural")
        return self._reroll_offers(
            instance,
            owner_actor_id=str(actor["actor_id"]),
            rolls=rolls,
            die_sides=[20] * len(rolls),
            roll_id=str(check_event["roll_id"]),
            surface="repeat_save",
            settlement=settlement,
            check=check_event,
            target_id=str(settlement.get("target_id") or actor["actor_id"]),
            natural=natural if isinstance(natural, int) and not isinstance(natural, bool) else None,
        )

    def _heroic_finish_repeat_save(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        settlement = deepcopy(decision.get("settlement") or {})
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
                + int(check.get("saving_throw_bonus", 0) or 0)
                + int(check.get("aura_bonus", 0) or 0)
                + int(check.get("cover_bonus", 0) or 0)
                + int(check.get("item_bonus", 0) or 0)
            )
            check["natural"] = natural
            replaced = bool(check.get("total_replaced"))
            check.pop("ordinary_total", None)
            check.pop("replacement_score", None)
            check.pop("total_replaced", None)
            if replaced:
                total, replacement = self._strength_total_replacement(
                    actor, str(check.get("ability") or ""), total,
                )
                check.update(replacement)
            check["total"] = total
            check["success"] = total >= int(check.get("target", 0) or 0)
            self._heroic_stamp_reroll(check, reroll, old_roll_id)
            settlement["heroic_rerolled"] = True
        follow_up = self._save_window_offer(
            instance, combat, actor, deepcopy(check), settlement, "save",
            source=str(settlement.get("source") or actor_id),
            target_id=str(settlement.get("target_id") or actor_id),
        )
        if follow_up is not None:
            events.append({"type": "dnd2024.decision.pending", **follow_up})
            return events
        events.append(check)
        events.extend(self._consume_save_markers(actor_id, actor))
        condition_id = str(settlement.get("condition") or "")
        if check.get("success") and condition_id:
            events.append({
                "type": "condition.removed", "target_id": actor_id,
                "condition": condition_id, "reason": "save_repeat",
            })
        else:
            meta = settlement.get("repeat_meta")
            if isinstance(meta, dict) and condition_id:
                events.extend(self._repeat_fail_events(actor_id, condition_id, meta))
        remaining = [tuple(row) for row in settlement.get("remaining") or []]
        if remaining:
            events.extend(
                self._save_repeat_events(
                    instance, combat, actor_id, rng, pending=remaining,
                )
            )
        return events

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

    # ------------------------------------------------------------- spell heal

    def _heroic_finish_spell_heal(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        events: list[dict[str, Any]], reroll: dict[str, Any], rng: Any,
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
        actor = self._actor_view(instance, combat, actor_id)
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
        spell = settlement.get("spell") or {}
        slot_level = int(settlement.get("slot_level") or 0)
        if not blocked and amount > 0:
            # 与原路径一致：本次目标实际恢复了生命值，治疗骑手（如 Disciple
            # of Life）按"每个被治疗的生物"逐目标追加。
            events.extend(self._healing_rider_events(
                actor, target_id, target, slot_level, spell, actor_id,
            ))
        remaining = [str(item) for item in settlement.get("remaining_target_ids") or []]
        if remaining:
            from .spell_healing import healing_spell_events
            effect_items = settlement.get("effect_items") or []
            for index, next_target_id in enumerate(remaining):
                next_target = self._actor_view(instance, combat, next_target_id)
                next_events, restored = healing_spell_events(
                    self, instance=instance, combat=combat, actor=actor,
                    actor_id=actor_id, target_id=next_target_id, target=next_target,
                    effect=effect, effect_items=deepcopy(effect_items),
                    spell=deepcopy(spell), slot_level=slot_level, rng=rng,
                    intent_id=str(settlement.get("intent_id") or ""),
                    remaining_target_ids=remaining[index + 1:],
                    heroic_blocked=bool(reroll["spent"]) and not reroll.get("luck"),
                )
                events.extend(next_events)
                if restored:
                    events.extend(self._healing_rider_events(
                        actor, next_target_id, next_target, slot_level, spell, actor_id,
                    ))
                if any(
                    isinstance(event, dict)
                    and event.get("type") == "dnd2024.decision.pending"
                    and event.get("surface") == "spell_heal"
                    for event in next_events
                ):
                    return events
        return events
