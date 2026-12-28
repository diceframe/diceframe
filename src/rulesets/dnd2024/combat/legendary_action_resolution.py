"""Settlement for legendary action window intents (LA-S1).

An attack option spends only its legendary action pool (never action / Bonus
Action / Reaction economy), optionally moves or teleports first, then reuses
``_attack_events`` for the named attack.  When the option opens an ordinary
pending decision (opportunity attack, Shield reaction, hit window ...), the
window enters ``phase: "settling"`` and the next decision resolution resumes
here once no pending decisions remain, sharing ``legendary_finish_events`` for
the advance so a turn is advanced exactly once.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .check_modes import condition_flags, vision_codes
from .legendary_actions import (
    LEGENDARY_ACTION_USED,
    LEGENDARY_WINDOW_CLOSED,
    advance_turn_events,
    legendary_candidates,
    legendary_finish_events,
    legendary_action_actor,
    legendary_action_attack,
    legendary_action_intent_id,
    legendary_action_option,
    legendary_action_target,
    legendary_option_by_id,
    pending_decisions_after,
    player_conditions_after_events,
    project_combat_after_events,
    window_settling_event,
)
from .item_cast import tag_cast_provenance
from .legendary_displacement import (
    combat_after_displacement,
    displacement_event,
    legendary_displacement_plan,
)
from .legendary_spellcasting import legendary_spellcasting_profile
from .primitives import CombatIntentError, save_action_target_ids
from .spatial import distance_ft, is_grid, position_of
from .spellcasting_intent import (
    spellcasting_cast_payload,
    spellcasting_target_ids,
)


class CombatLegendaryActionResolutionMixin:
    """Mixin assembled into ``CombatResolutionMixin``."""

    __slots__ = ()

    if TYPE_CHECKING:
        catalog: Any
        _actor_view: Any
        _attack_events: Any
        _available_attacks: Any
        _effective_conditions: Any
        _legendary_move_entry_events: Any
        _linked_grapple_removal_events: Any
        _grapple_release_events: Any
        _settle_save_action_for_target: Any
        _spell_events: Any
        _distance: Any
        _distance_after_move: Any
        _opportunity_attacks_waived: Any
        _reaction_eligible: Any
        _hostile_targets: Any
        _validate_attack: Any

    def _sees_invisible(
        self, combat: Mapping[str, Any], threat: Mapping[str, Any],
        target_id: str,
    ) -> bool:
        """Whether a threat can see a target hidden by the Invisible condition.

        Uses the same negation list as spell targeting and the attack matrix
        (``see_invisibility`` / ``truesight`` / ``blindsight`` via the
        condition's own ``attack_modes``), so Cloaked Flight does not provoke
        Opportunity Attacks from a creature that cannot see the dragon.
        """

        negations: set[str] = set()
        for declaration in (
            (self.catalog.conditions.get("invisible") or {}).get("attack_modes") or []
        ):
            negations.update(str(code) for code in declaration.get("negated_by") or [])
        if not negations:
            return False
        try:
            distance = self._distance(
                combat, str(threat["actor_id"]), target_id,
            )
        except CombatIntentError:
            distance = None
        return bool(negations & vision_codes(self, dict(threat), distance=distance))

    def _legendary_move_threats(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        plan: Mapping[str, Any],
    ) -> list[str]:
        actor = self._actor_view(instance, combat, actor_id)
        if self._opportunity_attacks_waived(actor):
            return []
        invisible = "invisible" in (actor.get("conditions") or {})
        threats: list[str] = []
        grid = bool(plan.get("grid"))
        for target in self._hostile_targets(instance, combat, actor_id):
            target_id = str(target["actor_id"])
            if self._distance(combat, actor_id, target_id) > 5:
                continue
            if grid:
                board = combat.get("board") or {}
                target_pos = position_of(combat, target_id)
                if distance_ft(board, target_pos, plan["target_cell"]) <= 5:
                    continue
            elif self._distance_after_move(
                combat, actor_id, target_id, int(plan["distance"]),
            ) <= 5:
                continue
            threat = self._actor_view(instance, combat, target_id)
            if not self._reaction_eligible(combat, threat, opportunity=True):
                continue
            if invisible and not self._sees_invisible(combat, threat, actor_id):
                continue
            if not any(
                int(attack.get("range") or 0) <= 5
                for attack in self._available_attacks(threat)
            ):
                continue
            threats.append(target_id)
        return threats

    def _legendary_attack_actor(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
    ) -> dict[str, Any] | None:
        """The actor view when it is still able to make the attack.

        Entry damage, conditions or death can change the board between the
        validated submission and the attack itself; both the after-move attack
        and the resumed attack re-ask this question on the projected state.
        """

        try:
            actor = self._actor_view(instance, combat, actor_id)
        except CombatIntentError:
            return None
        if int(actor.get("hp", 0) or 0) <= 0:
            return None
        if "dead" in (actor.get("conditions") or {}):
            return None
        conditions = self._effective_conditions(instance, combat, actor)
        if condition_flags(self.catalog.conditions, conditions)["incapacitated"]:
            return None
        return actor

    def _legendary_move_grapple_release_events(
        self, instance: Any, combat: Mapping[str, Any], actor_id: str,
        plan: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        """Grapples that end because a legendary move left their 5-foot reach."""

        events: list[dict[str, Any]] = []
        grapples = combat.get("grapples") or {}
        if plan.get("grid"):
            board = combat.get("board") or {}
            landing = plan["target_cell"]
            for target_id, record in grapples.items():
                if not isinstance(record, Mapping):
                    continue
                if str(record.get("by") or "") != actor_id:
                    continue
                target_pos = position_of(combat, str(target_id))
                if distance_ft(board, target_pos, landing) <= int(
                    record.get("range_ft") or 5
                ):
                    continue
                target = self._actor_view(instance, combat, str(target_id))
                anchor = (target.get("conditions") or {}).get("grappled")
                events.append({
                    "type": "condition.removed", "target_id": str(target_id),
                    "condition": "grappled",
                })
                events.extend(self._linked_grapple_removal_events(target, anchor))
            return events
        return self._grapple_release_events(
            instance, combat, actor_id, int(plan.get("distance") or 0), "",
        )

    def _legendary_attack_allowed(
        self, instance: Any, combat: dict[str, Any],
        actor_id: str, target_id: str, attack_id: str,
    ) -> bool:
        """Re-check the named attack against the projected combat state."""

        actor = self._legendary_attack_actor(instance, combat, actor_id)
        if actor is None:
            return False
        child = {
            "type": "attack", "actor_id": actor_id,
            "target_id": target_id, "attack_id": attack_id,
        }
        try:
            self._validate_attack(
                instance, combat, child, actor, spends_attack_action=False,
            )
        except CombatIntentError:
            return False
        return True

    def _legendary_attack_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        rng: Any, *, actor_id: str, window_id: str, option: Mapping[str, Any],
        effect: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        option_id = str(option.get("id") or "")
        attack_ids = [str(item) for item in (effect.get("attack_ids") or [])]
        attack_id = str(
            legendary_action_attack(intent) or (attack_ids[0] if attack_ids else "")
        )
        target_id = legendary_action_target(intent)
        displacement = effect.get("displacement")
        displacement = displacement if isinstance(displacement, Mapping) else None
        plan: dict[str, Any] | None = None
        if displacement is not None:
            plan = legendary_displacement_plan(
                self, instance, combat, actor_id, displacement, intent,
            )
        if (
            plan is not None and displacement is not None
            and str(plan.get("kind") or "") == "move" and displacement.get("provokes")
        ):
            threats = self._legendary_move_threats(
                instance, combat, actor_id, plan,
            )
            if threats:
                decision = {
                    "decision_id": f"decision:{legendary_action_intent_id(intent)}",
                    "kind": "opportunity_attack",
                    "assigned_to": str(getattr(instance, "gm_uid", "") or ""),
                    "options": ["resolve", "decline"],
                    "threat_actor_ids": threats,
                    "movement": {
                        "actor_id": actor_id,
                        "movement_cost": 0,
                        **(
                            {"target_cell": dict(plan["target_cell"])}
                            if plan.get("grid")
                            else {"distance": int(plan["distance"])}
                        ),
                    },
                }
                return [
                    {"type": "dnd2024.decision.pending", **decision},
                    window_settling_event(
                        window_id, actor_id=actor_id,
                        after_move_attack={
                            "actor_id": actor_id, "option_id": option_id,
                            "attack_id": attack_id, "target_id": target_id,
                        },
                    ),
                ]
        events: list[dict[str, Any]] = []
        combat_for_attack = combat
        entry_events: list[dict[str, Any]] = []
        if plan is not None:
            moved = displacement_event(actor_id, plan)
            events.append(moved)
            if str(plan.get("kind") or "") == "move":
                events.extend(
                    self._legendary_move_grapple_release_events(instance, combat, actor_id, plan)
                )
                entry_events = self._legendary_move_entry_events(
                    instance, combat, moved, rng,
                )
                events.extend(entry_events)
                if pending_decisions_after({}, events):
                    # Entry settlement opened a decision: hold the attack until
                    # the table resolves it, like an opportunity attack does.
                    events.append(window_settling_event(
                        window_id, actor_id=actor_id,
                        after_move_attack={
                            "actor_id": actor_id, "option_id": option_id,
                            "attack_id": attack_id, "target_id": target_id,
                        },
                    ))
                    return events
            combat_for_attack = combat_after_displacement(combat, actor_id, plan)
        if entry_events:
            combat_for_attack = project_combat_after_events(
                self, instance, combat_for_attack, entry_events,
            )
        if self._legendary_attack_allowed(
            instance, combat_for_attack, actor_id, target_id, attack_id,
        ):
            child = {
                "type": "attack", "actor_id": actor_id,
                "target_id": target_id, "attack_id": attack_id,
            }
            events.extend(self._attack_events(
                instance, combat_for_attack, child, rng,
                spend_attack_action=False, from_attack_action=False,
            ))
        return events

    def _legendary_action_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        rng: Any,
    ) -> list[dict[str, Any]]:
        window = combat.get("legendary_window")
        if not isinstance(window, dict):
            raise CombatIntentError("there is no legendary action window")
        window_id = str(window.get("window_id") or "")
        actor_id = legendary_action_actor(intent)
        raw_id = actor_id.removeprefix("enemy:")
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, Mapping):
            raise CombatIntentError("legendary action actor does not exist")
        option = legendary_option_by_id(enemy, legendary_action_option(intent))
        if option is None:
            raise CombatIntentError("that legendary action option does not exist")
        effect = option.get("effect")
        effect = effect if isinstance(effect, Mapping) else {}
        effect_kind = str(effect.get("kind") or "")
        if effect_kind == "attack":
            effect_events = self._legendary_attack_events(
                instance, combat, intent, rng, actor_id=actor_id,
                window_id=window_id, option=option, effect=effect,
            )
        elif effect_kind == "save_action":
            effect_events = self._legendary_save_action_events(
                instance, combat, intent, rng, actor_id=actor_id,
                option=option, effect=effect,
            )
        elif effect_kind == "spellcasting":
            effect_events = self._legendary_spellcasting_events(
                instance, combat, intent, rng, actor_id=actor_id,
                option=option, effect=effect,
            )
        else:
            raise CombatIntentError("that legendary action is not automated")
        events: list[dict[str, Any]] = [{
            "type": LEGENDARY_ACTION_USED,
            "window_id": window_id,
            "actor_id": actor_id,
            "option_id": str(option.get("id") or ""),
            "cost": int(option.get("cost") or 0),
            "option_limit": option.get("option_limit"),
        }]
        events.extend(effect_events)
        if pending_decisions_after({}, events):
            # A decision already governs the rest (displacement opportunity is
            # already marked settling by ``_legendary_attack_events``).
            if not any(
                event.get("type") == "dnd2024.legendary_window.updated"
                for event in effect_events
            ):
                events.append(window_settling_event(window_id, actor_id=actor_id))
            return events
        events.extend(legendary_finish_events(
            self, instance, combat, window, actor_id=actor_id,
            all_events=events, rng=rng,
        ))
        return events

    def _legendary_save_action_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        rng: Any, *, actor_id: str, option: Mapping[str, Any],
        effect: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        option_id = str(option.get("id") or "")
        action = {**dict(effect), "id": option_id,
                  "name": str(option.get("name") or option_id)}
        target_ids = save_action_target_ids(intent)
        events: list[dict[str, Any]] = []
        for index, target_id in enumerate(target_ids):
            if self._settle_save_action_for_target(
                instance, combat, action, option_id, actor_id, target_id,
                events, rng, remaining_target_ids=target_ids[index + 1:],
            ):
                break
        return events

    def _legendary_spellcasting_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        rng: Any, *, actor_id: str, option: Mapping[str, Any],
        effect: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        del option
        profile = legendary_spellcasting_profile(self, effect)
        if not profile.automated or profile.slot_level is None:
            raise CombatIntentError("that legendary action is not automated")
        ability = str(effect.get("ability") or "")
        if not ability:
            raise CombatIntentError("this spellcasting profile has no casting ability")
        cast_fixed: dict[str, Any] = {"ability": ability, "source": "statblock"}
        if effect.get("save_dc") is not None:
            cast_fixed["save_dc"] = int(effect["save_dc"])
        if effect.get("attack_bonus") is not None:
            cast_fixed["attack_bonus"] = int(effect["attack_bonus"])
        child: dict[str, Any] = {
            "type": "cast_spell", "actor_id": actor_id,
            "spell_ref": profile.spell_ref,
            "slot_level": int(profile.slot_level),
        }
        child.update(spellcasting_cast_payload(intent))
        target_ids = spellcasting_target_ids(intent)
        if not target_ids and str(effect.get("target_scope") or "") == "self":
            target_ids = [actor_id]
        child["target_ids"] = target_ids
        events = self._spell_events(
            instance, combat, child, rng, pay_cost=False, cast_fixed=cast_fixed,
        )
        tag_cast_provenance(events, actor_id, cast_fixed)
        displacement = effect.get("displacement")
        if not isinstance(displacement, Mapping):
            return events
        plan = legendary_displacement_plan(
            self, instance, combat, actor_id, displacement, intent,
        )
        if pending_decisions_after({}, events):
            # 施法自身留下待决（反制/专注等）时先不位移；窗口进入 settling。
            # 自施法 buff（Cloaked Flight）不会走到这里。
            return events
        if str(plan.get("kind") or "") == "move":
            # 位移发生在施法之后：隐形已经落在龙身上，威胁者与进格判定的
            # 视野/状态都读施法后的投影，不能拿施法前旧 state。
            after_cast = project_combat_after_events(
                self, instance, combat, events,
            )
            if displacement.get("provokes"):
                threats = self._legendary_move_threats(
                    instance, after_cast, actor_id, plan,
                )
                if threats:
                    events.append({
                        "type": "dnd2024.decision.pending",
                        "decision_id": f"decision:{legendary_action_intent_id(intent)}",
                        "kind": "opportunity_attack",
                        "assigned_to": str(getattr(instance, "gm_uid", "") or ""),
                        "options": ["resolve", "decline"],
                        "threat_actor_ids": threats,
                        "movement": {
                            "actor_id": actor_id,
                            "movement_cost": 0,
                            **(
                                {"target_cell": dict(plan["target_cell"])}
                                if plan.get("grid")
                                else {"distance": int(plan["distance"])}
                            ),
                        },
                    })
                    return events
            moved = displacement_event(actor_id, plan)
            events.append(moved)
            events.extend(self._legendary_move_entry_events(
                instance, after_cast, moved, rng,
            ))
            return events
        events.append(displacement_event(actor_id, plan))
        return events

    def _legendary_action_skip_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        rng: Any,
    ) -> list[dict[str, Any]]:
        window = combat.get("legendary_window")
        if not isinstance(window, dict):
            raise CombatIntentError("there is no legendary action window")
        player_conditions = player_conditions_after_events(
            self, instance, combat,
        )
        return [
            {
                "type": LEGENDARY_WINDOW_CLOSED,
                "window_id": str(window.get("window_id") or ""),
            },
            *advance_turn_events(
                self, instance, combat,
                str(window.get("after_actor_id") or ""),
                player_conditions, rng,
            ),
        ]

    def _legendary_resume_after_decision(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        rng: Any, events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Continue a settling window once all pending decisions are resolved."""

        window = combat.get("legendary_window")
        if not isinstance(window, dict) or window.get("phase") != "settling":
            return []
        if pending_decisions_after(combat, events):
            return []
        resume = window.get("resume")
        if not isinstance(resume, Mapping):
            return []
        window_id = str(window.get("window_id") or "")
        if str(resume.get("kind") or "") != "attack_after_move":
            return legendary_finish_events(
                self, instance, combat, window, actor_id="",
                all_events=events, rng=rng,
            )
        actor_id = str(resume.get("actor_id") or "")
        target_id = str(resume.get("target_id") or "")
        attack_id = str(resume.get("attack_id") or "")
        projected = project_combat_after_events(self, instance, combat, events)
        extra: list[dict[str, Any]] = []
        if self._legendary_attack_allowed(
            instance, projected, actor_id, target_id, attack_id,
        ):
            child = {
                "type": "attack", "actor_id": actor_id,
                "target_id": target_id, "attack_id": attack_id,
            }
            extra.extend(self._attack_events(
                instance, projected, child, rng,
                spend_attack_action=False, from_attack_action=False,
            ))
        all_events = [*events, *extra]
        if pending_decisions_after(combat, all_events):
            extra.append(window_settling_event(window_id, actor_id=actor_id))
            return extra
        extra.extend(legendary_finish_events(
            self, instance, combat, window, actor_id=actor_id,
            all_events=all_events, rng=rng,
        ))
        return extra
