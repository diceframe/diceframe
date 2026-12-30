"""MONSTER-ABILITIES S1: passive roll sources, ``on_hit``/``on_damaged`` and uses.

This module owns the runtime half of the S1 slice:

* passive ``modifier.roll`` / ``modifier.opportunity_attacks`` consumers
  (attack check sources, saving throw sources, opportunity-attack threat table);
* ``on_hit`` (after a monster's weapon hit finishes settling) and ``on_damaged``
  (after an HP damage event lands on a monster that is still alive) settlement;
* the ``uses`` ledger (``usage["ability_rules"][rule_id]``) and its own-turn
  reset / recharge roll at turn start.

The resolver stays read-only and pure; everything here only appends events to
the batch produced by the authoritative resolution (never runs inside a
reducer and never mutates the live ``combat`` snapshot).  Uses and predicted
HP are tracked in a small per-resolution context so a second trigger in the
same batch sees what the first already spent or took, while replays are
idempotent through the existing ``apply_batch`` duplicate ledger.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from ..abilities import evaluator
from ..abilities.resolver import (
    effective_rules,
    passive_facts,
    rule_source_code,
    trigger_rules,
)
from .action_adapter import formula_node_from_dice_formula, roll_damage_node
from .check_modes import damage_roll_penalty
from .disintegrate import disintegration_cast_events
from .effect_items import (
    EffectSource,
    gate_of,
    render_effect,
)
from .primitives import CombatIntentError, enemy_actor, size_at_most

#: Monster ability-rule trigger emission (S1): the rule's source code rides in
#: `source_feature`; lifetime rounds keep the generic `turns_remaining` key.
ORDER_ABILITY_RULE = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "source_feature", "turns_remaining", "ends_on", "expires_after",
    "escape_dc", "escape_checks",
)

#: Rule-produced damage deeper than this is skipped silently (no roll, no event).
RULE_CASCADE_LIMIT = 8
_RULE_LEDGER_KEY = "ability_rules"


def _bloodied(actor: dict[str, Any]) -> bool:
    """S0-MM13: the Bloodied rule (``1 <= hp <= max_hp // 2``)."""

    hp = actor.get("hp")
    maximum = actor.get("max_hp")
    if isinstance(hp, bool) or not isinstance(hp, int):
        return False
    if isinstance(maximum, bool) or not isinstance(maximum, int):
        return False
    return maximum > 0 and 1 <= hp <= maximum // 2


class AbilityRuleContext:
    """Per-resolution working copy of what rules already spent or changed.

    ``combat`` stays read-only until ``apply_batch``; a Multiattack or a
    cascading ``on_damaged`` chain must therefore read the ledger it produced
    itself.  ``hp``/``temp_hp`` hold predicted current values, ``usage`` holds
    the pending ``{"ready", "used_turn"}`` rows.
    """

    __slots__ = ("hp", "temp_hp", "usage")

    def __init__(self) -> None:
        self.hp: dict[str, int] = {}
        self.temp_hp: dict[str, int] = {}
        self.usage: dict[tuple[str, str], dict[str, Any]] = {}


class CombatAbilityRulesMixin:
    """S1 ability-rule consumers and settlement (composed via turn_start)."""

    __slots__ = ()

    if TYPE_CHECKING:
        catalog: Any
        _effective_conditions: Any

        def _actor_view(
            self, instance: Any, combat: dict[str, Any], actor_id: str,
        ) -> dict[str, Any]: ...
        def _all_targets(
            self, instance: Any, combat: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _ally_within(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            target: dict[str, Any], feet: int,
        ) -> bool: ...
        def _damage_instance_event(
            self, dice: str, damage_type: str, target: dict[str, Any],
            critical: bool, rng: Any, *, half: bool = False,
            penalty_terms: Sequence[tuple[str, str]] = (),
        ) -> tuple[dict[str, Any] | None, int]: ...
        def _distance(
            self, combat: dict[str, Any], first: str, second: str,
        ) -> int: ...
        def _expires_after(
            self, combat: dict[str, Any], item: dict[str, Any],
            target_id: str, attacker_id: str,
        ) -> int | None: ...
        def _push_direction(
            self, combat: dict[str, Any], target_id: str, attacker_id: str,
        ) -> int: ...
        def _saving_throw_check(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            actor_id: str, ability: str, dc: int, source_actor_id: str,
            events: list[dict[str, Any]], rng: Any, *,
            against_spell: bool = False, forced_outcome: str = "",
        ) -> dict[str, Any]: ...

    # ------------------------------------------------------------------
    # Passive consumers (attack roll, saving throw, opportunity attacks)
    # ------------------------------------------------------------------

    def _passive_attack_sources(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], *, melee: bool = False,
    ) -> list[dict[str, Any]]:
        """Attack-roll sources from passive ``when.roll == "attack"`` rules.

        Effective rules include built-in default declarations for migrated
        traits when the stat block lists the trait and has no explicit row
        replacing it; explicit rules and defaults keep effective order.
        """

        rules = trigger_rules(actor, "passive")
        attack_rules = [
            rule for rule in rules
            if isinstance(rule.get("when"), dict)
            and rule["when"].get("roll") == "attack"
        ]
        ally = (
            bool(self._ally_within(instance, combat, actor, target, 5))
            if attack_rules else False
        )
        bloodied = bool(attack_rules) and _bloodied(actor)
        sources: list[dict[str, Any]] = []
        context = {
            "roll": "attack",
            "attack_kind": "melee" if melee else "ranged",
            "requires": {"ally_within_5ft": ally, "bloodied": bloodied},
        }
        for rule in attack_rules:
            mode = _modifier_roll_mode(rule)
            if mode is None or not evaluator.match(rule, context):
                continue
            sources.append({"code": rule_source_code(rule), "mode": mode})
        return sources

    def _passive_save_sources(
        self, actor: dict[str, Any], *, against_spell: bool,
    ) -> list[dict[str, Any]]:
        """Saving-throw sources from passive ``when.roll == "save"`` rules."""

        sources: list[dict[str, Any]] = []
        context = {
            "roll": "save",
            "against_spell": bool(against_spell),
            "requires": {"bloodied": _bloodied(actor)},
        }
        for rule in trigger_rules(actor, "passive"):
            when = rule.get("when")
            if not isinstance(when, dict) or when.get("roll") != "save":
                continue
            mode = _modifier_roll_mode(rule)
            if mode is None or not evaluator.match(rule, context):
                continue
            sources.append({"code": rule_source_code(rule), "mode": mode})
        return sources

    def _opportunity_attacks_waived(self, actor: dict[str, Any]) -> bool:
        """Whether moving out of reach provokes no opportunity attack.

        ``opportunity_attacks: "none"`` from a passive rule (including a
        migrated trait's default declaration) clears the threat table.
        """

        return passive_facts(actor).get("opportunity_attacks") == "none"

    # ------------------------------------------------------------------
    # Turn start: per_turn reset + recharge rolls (after action recharge)
    # ------------------------------------------------------------------

    def _turn_start_ability_rule_events(
        self, instance: Any, combat: dict[str, Any] | None,
        actor: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Reset ``per_turn`` rows, roll spent ``recharge`` rules, then S2
        ``on_turn_start`` effects (only when a combat aggregate exists)."""

        actor_id = str(actor.get("actor_id") or "")
        raw_usage = actor.get("usage")
        ledger = raw_usage.get(_RULE_LEDGER_KEY) if isinstance(raw_usage, dict) else None
        events: list[dict[str, Any]] = []
        rules = effective_rules(actor)
        if isinstance(ledger, dict):
            for rule in rules:
                uses = rule.get("uses")
                if not isinstance(uses, dict) or not uses:
                    continue
                rule_id = str(rule.get("id") or "")
                row = ledger.get(rule_id)
                if not isinstance(row, dict):
                    continue
                code = rule_source_code(rule)
                if "per_turn" in uses:
                    if row.get("used_turn") is not None:
                        events.append({
                            "type": "dnd2024.ability_rule.reset",
                            "actor_id": actor_id, "rule_id": rule_id,
                            "source_feature": code,
                        })
                    continue
                window = uses.get("recharge")
                if not isinstance(window, dict) or row.get("ready") is not False:
                    continue
                events.append({
                    "type": "dnd2024.ability_rule.recharge_rolled",
                    "actor_id": actor_id, "rule_id": rule_id,
                    "source_feature": code,
                    "roll": int(rng.randint(1, 6)),
                    "from": int(window.get("from", 6) or 6),
                    "to": int(window.get("to", 6) or 6),
                })
        if combat is None:
            # 战斗开始的那一刻还没有 combat 聚合：首个角色的回合开始只跑
            # 账本重置/充能，on_turn_start 效果与 aura/persistent 一样跳过。
            return events
        ctx = AbilityRuleContext()
        for rule in trigger_rules(actor, "on_turn_start"):
            settle, _produced = self._settle_ability_rule(
                instance, combat, actor, actor_id, rule, [actor_id], rng, ctx,
                own_turn=True,
            )
            events.extend(settle)
        return events

    # ------------------------------------------------------------------
    # Trigger entry points
    # ------------------------------------------------------------------

    def _ability_on_hit_events(
        self, instance: Any, combat: dict[str, Any], *, attacker_id: str,
        target_id: str, rng: Any, ctx: AbilityRuleContext,
        melee: bool | None,
    ) -> list[dict[str, Any]]:
        """Fire the attacker's ``on_hit`` rules after a weapon hit finished settling."""

        attacker = self._view_or_none(instance, combat, attacker_id)
        if attacker is None:
            return []
        rules = trigger_rules(attacker, "on_hit")
        if not rules:
            return []
        # A target brought to 0 HP by this hit skips the whole on_hit block
        # (including self-targeted rules).
        if self._ability_rule_resources(instance, combat, ctx, target_id)[0] <= 0:
            return []
        context = {
            "attack_kind": (
                "melee" if melee is True else "ranged" if melee is False else None
            ),
        }
        out: list[dict[str, Any]] = []
        for rule in rules:
            if not evaluator.match(rule, context):
                continue
            targets = evaluator.target_ids(
                rule, default="target", target_id=target_id, owner_id=attacker_id,
            )
            if not targets:
                continue
            if not self._ability_rule_usable(rule, attacker, attacker_id, combat, ctx):
                continue
            rule_events, produced = self._settle_ability_rule(
                instance, combat, attacker, attacker_id, rule, targets, rng, ctx,
            )
            out.extend(rule_events)
            for event, hp_before in produced:
                out.extend(self._ability_damage_events(
                    instance, combat, event, rng=rng, ctx=ctx, depth=1, melee=False,
                    hp_before=hp_before,
                ))
        return out

    def _ability_rule_damage_events(
        self, instance: Any, combat: dict[str, Any],
        events: list[dict[str, Any]], rng: Any, *,
        ctx: AbilityRuleContext | None = None, melee: bool | None = False,
        spell_ref: str = "",
    ) -> list[dict[str, Any]]:
        """Fire ``on_damaged`` for each new HP damage event in ``events``.

        For damage paths that do not settle through ``_resolve_committed_hit``
        (spell damage, area/zone settlement, persistent ticks, channelled and
        save-action damage, failed teleports, overchannel self-damage).  Rule
        produced events carry ``source_feature``: their accounting and cascade
        already ran in ``_ability_damage_events``, so they are never replayed
        here.  Events stay untouched; only rule events are returned, in damage
        event order.  When ``spell_ref`` is ``disintegrate``, dusting markers
        for targets left at 0 HP follow the ability-rule events.
        """

        rule_ctx = self._ability_rule_context(ctx)
        hp_before: dict[str, int] = {}
        out: list[dict[str, Any]] = []
        for event in list(events):
            if not isinstance(event, dict) or event.get("type") != "resource.changed":
                continue
            if str(event.get("resource") or "hp") != "hp":
                continue
            if event.get("healing") or event.get("source_feature"):
                continue
            if int(event.get("delta", 0) or 0) >= 0:
                continue
            target_id = str(event.get("target_id") or "")
            if target_id and target_id not in hp_before:
                hp_before[target_id] = self._ability_rule_resources(
                    instance, combat, rule_ctx, target_id,
                )[0]
            out.extend(self._ability_damage_events(
                instance, combat, event, rng=rng, ctx=rule_ctx, depth=0,
                melee=melee,
            ))
        if spell_ref:
            out.extend(disintegration_cast_events(
                spell_ref, events, hp_before, rule_ctx.hp,
            ))
        return out

    def _ability_settled_hit_rule_events(
        self, instance: Any, combat: dict[str, Any],
        events: list[dict[str, Any]], rng: Any, *,
        attacker_id: str, target_id: str, melee: bool | None,
        ctx: AbilityRuleContext | None = None,
    ) -> list[dict[str, Any]]:
        """Trigger rules after a weapon hit settles outside the straight path.

        Reaction and hit-trigger finishers land a weapon hit through
        ``_commit_hit_damage`` instead of ``_resolve_committed_hit``: fire the
        victim's ``on_damaged`` per landed damage event first, then the
        attacker's ``on_hit`` once after every trailing consequence.  One
        shared context keeps multi-part damage and rule cascades in order.
        """

        rule_ctx = self._ability_rule_context(ctx)
        out = self._ability_rule_damage_events(
            instance, combat, events, rng, ctx=rule_ctx, melee=melee,
        )
        out.extend(self._ability_on_hit_events(
            instance, combat, attacker_id=attacker_id, target_id=target_id,
            rng=rng, ctx=rule_ctx, melee=melee,
        ))
        return out

    def _ability_rule_damage_with_victory(
        self, instance: Any, combat: dict[str, Any],
        events: list[dict[str, Any]], rng: Any, *,
        ctx: AbilityRuleContext | None = None, melee: bool = False,
        target: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Rule chain for a damage path, then an optional victory event."""

        rule_ctx = self._ability_rule_context(ctx)
        out = self._ability_rule_damage_events(
            instance, combat, events, rng, ctx=rule_ctx, melee=melee,
        )
        out.extend(
            self._ability_victory_events(instance, combat, rule_ctx, target=target)
        )
        return out

    def _ability_victory_events(
        self, instance: Any, combat: dict[str, Any], ctx: AbilityRuleContext,
        *, target: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Victory event when every enemy is predicted dead after the chain."""

        if target is not None and str(target.get("kind") or "") != "enemy":
            return []
        enemies = combat.get("enemies") or {}
        if not isinstance(enemies, dict) or not enemies:
            return []
        for enemy_id, enemy in enemies.items():
            actor_id = enemy_actor(str(enemy_id))
            hp = ctx.hp.get(actor_id)
            if hp is None:
                hp = int((enemy or {}).get("hp", 0) or 0) if isinstance(enemy, dict) else 0
            if hp > 0:
                return []
        return [{"type": "dnd2024.combat.ended", "reason": "victory"}]

    def _ability_damage_events(
        self, instance: Any, combat: dict[str, Any], damage_event: dict[str, Any],
        *, rng: Any, ctx: AbilityRuleContext, depth: int, melee: bool | None,
        victim: dict[str, Any] | None = None, hp_before: int | None = None,
    ) -> list[dict[str, Any]]:
        """Unified damage chain: on_reduced_to_0 -> on_death -> on_damaged.

        One HP damage event predicts HP before writeback: a lethal hit runs
        the victim's ``on_reduced_to_0`` saves (success marks the event with
        ``hp_floor`` and emits the standard revived event, leaving HP 1),
        then -- only if still at 0 -- its ``on_death`` effects, then the
        ``on_damaged`` effects while alive after a real HP loss.  Rule-produced
        damage recurses at ``depth + 1`` up to ``RULE_CASCADE_LIMIT``.
        """

        if not isinstance(damage_event, dict):
            return []
        if damage_event.get("type") != "resource.changed":
            return []
        if str(damage_event.get("resource") or "hp") != "hp":
            return []
        if damage_event.get("healing"):
            return []
        target_id = str(damage_event.get("target_id") or "")
        if not target_id:
            return []
        if hp_before is None:
            # Top-level damage events from weapon hits / save actions are not
            # yet reflected in the predicted ledger; rule-produced damage was
            # already recorded when its payload was built, so the caller hands
            # in ``hp_before`` to avoid subtracting the same damage twice.
            hp_before = self._ability_rule_resources(instance, combat, ctx, target_id)[0]
            self._ability_record_damage(ctx, instance, combat, target_id, damage_event)
        hp_after = ctx.hp[target_id]
        amount = int(damage_event.get("amount", 0) or 0)
        if amount <= 0:
            return []
        if depth >= RULE_CASCADE_LIMIT:
            return []
        if victim is None:
            victim = self._view_or_none(instance, combat, target_id)
        if victim is None:
            return []
        out: list[dict[str, Any]] = []
        if hp_before > 0 and hp_after <= 0:
            reduced, revived = self._ability_reduced_to_0_events(
                instance, combat, victim, target_id, damage_event, rng, ctx,
            )
            out.extend(reduced)
            if revived:
                hp_after = ctx.hp[target_id]
        if hp_before > 0 and hp_after <= 0:
            out.extend(self._ability_death_events(
                instance, combat, victim, target_id, rng, ctx, depth,
            ))
            return out
        lost = hp_before - hp_after
        if lost <= 0 or hp_after <= 0:
            return out
        rules = trigger_rules(victim, "on_damaged")
        if not rules:
            return out
        source_id = str(damage_event.get("source_actor_id") or "")
        source = (
            self._view_or_none(instance, combat, source_id) if source_id else None
        )
        effective_source = source_id if source is not None else ""
        # ``melee_only`` / ``source_within_ft`` need a creature source; a
        # source-less damage event fails both closed even when the caller
        # classified the blow itself as melee.
        context = {
            "damage_type": str(damage_event.get("damage_type") or ""),
            "melee": bool(melee is True and effective_source),
            "source_distance_ft": (
                self._ability_source_distance(
                    instance, combat, target_id, effective_source,
                )
                if effective_source else None
            ),
        }
        for rule in rules:
            if not evaluator.match(rule, context):
                continue
            targets = evaluator.target_ids(
                rule, default="source", owner_id=target_id,
                source_id=effective_source or None,
            )
            if not targets:
                continue
            if not self._ability_rule_usable(rule, victim, target_id, combat, ctx):
                continue
            rule_events, produced = self._settle_ability_rule(
                instance, combat, victim, target_id, rule, targets, rng, ctx,
            )
            out.extend(rule_events)
            for event, hp_before in produced:
                out.extend(self._ability_damage_events(
                    instance, combat, event, rng=rng, ctx=ctx,
                    depth=depth + 1, melee=False, hp_before=hp_before,
                ))
        return out

    # ------------------------------------------------------------------
    # S2: on_reduced_to_0 / on_death / within_ft target resolution
    # ------------------------------------------------------------------

    def _ability_reduced_to_0_events(
        self, instance: Any, combat: dict[str, Any], victim: dict[str, Any],
        target_id: str, damage_event: dict[str, Any], rng: Any,
        ctx: AbilityRuleContext,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Run the victim's ``on_reduced_to_0`` rules; first save to succeed wins."""

        rules = trigger_rules(victim, "on_reduced_to_0")
        if not rules:
            return [], False
        context = {
            "damage_type": str(damage_event.get("damage_type") or ""),
            "critical": bool(damage_event.get("critical")),
        }
        events: list[dict[str, Any]] = []
        for rule in rules:
            if not evaluator.match(rule, context):
                continue
            if not self._ability_rule_usable(
                rule, victim, target_id, combat, ctx,
            ):
                continue
            code = rule_source_code(rule)
            uses = rule.get("uses")
            if isinstance(uses, dict) and uses:
                consumed = self._ability_rule_consume_event(
                    combat, victim, target_id, rule, code, uses, ctx,
                )
                if consumed is None:
                    continue
                events.append(consumed)
            item = (rule.get("effects") or [{}])[0]
            gate = gate_of(item) if isinstance(item, dict) else {}
            save = gate.get("save") if isinstance(gate, dict) else None
            if isinstance(save, dict):
                dc = self._ability_gate_dc(
                    save, int(damage_event.get("amount", 0) or 0),
                )
                if dc is None:
                    continue
                check = self._saving_throw_check(
                    instance, combat, victim, target_id,
                    str(save.get("ability") or ""), dc, target_id, events, rng,
                )
                check["source_feature"] = code
                events.append(check)
                if not check.get("success"):
                    continue
            ctx.hp[target_id] = 1
            damage_event["hp_floor"] = 1
            events.append({
                "type": "dnd2024.character.revived",
                "actor_id": target_id, "hp": 1, "source_feature": code,
            })
            return events, True
        return events, False

    @staticmethod
    def _ability_gate_dc(
        save: dict[str, Any], damage_taken: int,
    ) -> int | None:
        """Static DC, or ``{base, plus_damage_taken}`` = base + event amount."""

        dc = save.get("dc")
        if isinstance(dc, int) and not isinstance(dc, bool):
            return dc
        if isinstance(dc, dict):
            base = dc.get("base")
            if (
                set(dc) == {"base", "plus_damage_taken"}
                and isinstance(base, int) and not isinstance(base, bool)
                and dc.get("plus_damage_taken") is True
            ):
                return base + max(0, int(damage_taken))
        return None

    def _ability_death_events(
        self, instance: Any, combat: dict[str, Any], victim: dict[str, Any],
        target_id: str, rng: Any, ctx: AbilityRuleContext, depth: int,
    ) -> list[dict[str, Any]]:
        """Trigger the dead victim's ``on_death`` rules, cascading their damage."""

        rules = trigger_rules(victim, "on_death")
        if not rules:
            return []
        out: list[dict[str, Any]] = []
        for rule in rules:
            if not evaluator.match(rule, {}):
                continue
            targets = self._ability_death_targets(
                instance, combat, target_id, rule, ctx,
            )
            if not targets:
                continue
            rule_events, produced = self._settle_ability_rule(
                instance, combat, victim, target_id, rule, targets, rng, ctx,
            )
            out.extend(rule_events)
            for event, hp_before in produced:
                out.extend(self._ability_damage_events(
                    instance, combat, event, rng=rng, ctx=ctx,
                    depth=depth + 1, melee=False, hp_before=hp_before,
                ))
        return out

    def _ability_death_targets(
        self, instance: Any, combat: dict[str, Any], owner_id: str,
        rule: dict[str, Any], ctx: AbilityRuleContext,
    ) -> list[str]:
        selected = rule.get("targets", "self")
        if selected == "self":
            return [owner_id]
        feet = None
        if isinstance(selected, dict) and set(selected) == {"within_ft"}:
            feet = selected.get("within_ft")
        if isinstance(feet, bool) or not isinstance(feet, int):
            return []
        nearby: list[str] = []
        for row in self._all_targets(instance, combat):
            candidate_id = str(row.get("actor_id") or "")
            if not candidate_id or candidate_id == owner_id:
                continue
            view = self._view_or_none(instance, combat, candidate_id)
            if view is None:
                continue
            conditions = view.get("conditions") or {}
            if "dead" in conditions or "defeated" in conditions:
                continue
            predicted_hp = ctx.hp.get(
                candidate_id, int(view.get("hp", 0) or 0),
            )
            if str(view.get("kind") or "") in {"enemy", "summon"} and predicted_hp <= 0:
                continue
            try:
                distance = self._distance(combat, owner_id, candidate_id)
            except (CombatIntentError, KeyError, TypeError, ValueError):
                continue
            if distance <= feet:
                nearby.append(candidate_id)
        return evaluator.target_ids(
            rule, default="self", owner_id=owner_id, nearby_ids=nearby,
        )

    # ------------------------------------------------------------------
    # Rule + effect settlement
    # ------------------------------------------------------------------

    def _settle_ability_rule(
        self, instance: Any, combat: dict[str, Any], owner: dict[str, Any],
        owner_id: str, rule: dict[str, Any], targets: list[str], rng: Any,
        ctx: AbilityRuleContext, *, own_turn: bool = False,
    ) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], int]]]:
        """Settle one triggered rule: uses, then items in order, targets ascending."""

        resolved: list[tuple[str, dict[str, Any]]] = []
        for target_id in targets:
            raw_id = str(target_id or "")
            target = self._view_or_none(instance, combat, raw_id) if raw_id else None
            if target is not None:
                resolved.append((raw_id, target))
        if not resolved:
            return [], []
        resolved.sort(key=lambda pair: pair[0])
        # Gates filter targets before any roll or ledger write: an item only
        # reaches the targets its gate admits.  A rule whose gates admit no
        # target is a failed path -- no uses spent, no dice rolled, no event.
        plan: list[tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]] = []
        for item in rule.get("effects") or ():
            if not isinstance(item, dict):
                continue
            gate = gate_of(item)
            admitted = [
                (target_id, target) for target_id, target in resolved
                if _gate_allows_target(gate, target)
            ]
            if admitted:
                plan.append((item, admitted))
        if not plan:
            return [], []
        events: list[dict[str, Any]] = []
        produced: list[tuple[dict[str, Any], int]] = []
        code = rule_source_code(rule)
        uses = rule.get("uses")
        if isinstance(uses, dict) and uses:
            consumed = self._ability_rule_consume_event(
                combat, owner, owner_id, rule, code, uses, ctx,
                own_turn=own_turn,
            )
            if consumed is None:
                return [], []
            events.append(consumed)
        for item, admitted in plan:
            for target_id, target in admitted:
                item_events, item_damage = self._settle_ability_item(
                    instance, combat, owner_id, code, item, target_id, target,
                    rng, ctx,
                )
                events.extend(item_events)
                produced.extend(item_damage)
        return events, produced

    def _settle_ability_item(
        self, instance: Any, combat: dict[str, Any], owner_id: str, code: str,
        item: dict[str, Any], target_id: str, target: dict[str, Any],
        rng: Any, ctx: AbilityRuleContext,
    ) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], int]]]:
        gate = gate_of(item)
        events: list[dict[str, Any]] = []
        produced: list[tuple[dict[str, Any], int]] = []
        save_succeeded = False
        save = gate.get("save")
        if isinstance(save, dict) and str(save.get("ability") or ""):
            check = self._saving_throw_check(
                instance, combat, target, target_id,
                str(save["ability"]), int(save.get("dc") or 0),
                owner_id, events, rng,
            )
            check["source_feature"] = code
            events.append(check)
            save_succeeded = bool(check.get("success"))
        damage = item.get("damage")
        if save_succeeded:
            # A successful save keeps only a half-on-success damage payload.
            if isinstance(damage, dict) and damage.get("half_on_success") is True:
                self._ability_damage_payload(
                    instance, combat, owner_id, code, damage, target, target_id,
                    rng, ctx, events, produced, half=True,
                )
            return events, produced
        if isinstance(damage, dict):
            self._ability_damage_payload(
                instance, combat, owner_id, code, damage, target, target_id,
                rng, ctx, events, produced, half=False,
            )
        heal = item.get("heal")
        if isinstance(heal, dict):
            self._ability_heal_payload(
                instance, combat, owner_id, code, heal, target, target_id,
                rng, ctx, events,
            )
        temp_hp = item.get("temp_hp")
        if isinstance(temp_hp, dict):
            self._ability_temp_hp_payload(
                instance, combat, owner_id, code, temp_hp, target_id,
                rng, ctx, events,
            )
        self._ability_render_payload(
            combat, owner_id, code, item, target, target_id, events,
        )
        return events, produced

    def _ability_damage_payload(
        self, instance: Any, combat: dict[str, Any], owner_id: str, code: str,
        damage: dict[str, Any], target: dict[str, Any], target_id: str,
        rng: Any, ctx: AbilityRuleContext, events: list[dict[str, Any]],
        produced: list[tuple[dict[str, Any], int]], *, half: bool,
    ) -> None:
        if not str(damage.get("dice") or ""):
            return
        penalty_terms = damage_roll_penalty(
            self.catalog.conditions,
            self._effective_conditions(
                instance, combat, self._actor_view(instance, combat, owner_id),
            ),
        )
        event, _amount = self._damage_instance_event(
            str(damage["dice"]), str(damage.get("type") or ""), target,
            False, rng, half=half, penalty_terms=penalty_terms,
        )
        if event is None:
            return
        event["source_actor_id"] = owner_id
        event["source_feature"] = code
        hp_before = self._ability_rule_resources(
            instance, combat, ctx, target_id,
        )[0]
        self._ability_record_damage(ctx, instance, combat, target_id, event)
        events.append(event)
        produced.append((event, hp_before))

    def _ability_heal_payload(
        self, instance: Any, combat: dict[str, Any], owner_id: str, code: str,
        heal: dict[str, Any], target: dict[str, Any], target_id: str,
        rng: Any, ctx: AbilityRuleContext, events: list[dict[str, Any]],
    ) -> None:
        dice = str(heal.get("dice") or "")
        if not dice:
            return
        amount, rolls = roll_damage_node(formula_node_from_dice_formula(dice), rng)
        amount = max(0, int(amount))
        blocked = "cannot_regain_hp" in (target.get("conditions") or {})
        event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp", "target_id": target_id,
            "delta": 0 if blocked else amount,
            "amount": 0 if blocked else amount,
            "healing": True, "rolls": rolls,
            "source_actor_id": owner_id, "source_feature": code,
        }
        if blocked:
            event["blocked_by"] = "cannot_regain_hp"
        else:
            hp_before = self._ability_rule_resources(
                instance, combat, ctx, target_id,
            )[0]
            maximum = int(target.get("max_hp", 0) or 0)
            healed = hp_before + amount
            ctx.hp[target_id] = max(hp_before, min(maximum, healed)) if maximum else healed
        events.append(event)

    def _ability_temp_hp_payload(
        self, instance: Any, combat: dict[str, Any], owner_id: str, code: str,
        payload: dict[str, Any], target_id: str, rng: Any,
        ctx: AbilityRuleContext, events: list[dict[str, Any]],
    ) -> None:
        rolls: list[int] = []
        dice = str(payload.get("dice") or "")
        if dice:
            rolled, rolls = roll_damage_node(
                formula_node_from_dice_formula(dice), rng,
            )
            amount = max(0, int(rolled))
        else:
            flat = payload.get("flat")
            if isinstance(flat, bool) or not isinstance(flat, int):
                return
            amount = flat
        _hp, temp_before = self._ability_rule_resources(
            instance, combat, ctx, target_id,
        )
        ctx.temp_hp[target_id] = max(temp_before, amount)
        events.append({
            "type": "resource.changed", "resource": "temp_hp",
            "target_id": target_id, "delta": amount, "amount": amount,
            "rolls": rolls, "source_actor_id": owner_id, "source_feature": code,
        })

    def _ability_render_payload(
        self, combat: dict[str, Any], owner_id: str, code: str,
        item: dict[str, Any], target: dict[str, Any], target_id: str,
        events: list[dict[str, Any]],
    ) -> None:
        render_keys = ("condition", "remove_condition", "push")
        render_item = item
        push = item.get("push")
        if isinstance(push, dict):
            limit = push.get("size_at_most")
            if isinstance(limit, str) and limit and not size_at_most(
                str(target.get("size") or ""), limit,
            ):
                render_item = {key: value for key, value in item.items() if key != "push"}
        if not any(key in render_item for key in render_keys):
            return
        rendered = render_effect(
            render_item,
            target_id=target_id,
            source_actor_id=owner_id,
            source=EffectSource(
                order=ORDER_ABILITY_RULE, extra=(("source_feature", code),),
            ),
            direction=self._push_direction(combat, target_id, owner_id),
            expires_after=self._expires_after(combat, render_item, target_id, owner_id),
            present_conditions=target.get("conditions") or {},
        )
        for event in rendered:
            if "source_feature" not in event:
                event["source_feature"] = code
        events.extend(rendered)

    # ------------------------------------------------------------------
    # Ledger + predicted resources
    # ------------------------------------------------------------------

    @staticmethod
    def _ability_rule_context(
        rule_ctx: AbilityRuleContext | None,
    ) -> AbilityRuleContext:
        return rule_ctx if rule_ctx is not None else AbilityRuleContext()

    def _ability_rule_usage_row(
        self, owner: dict[str, Any], owner_id: str, rule: dict[str, Any],
        ctx: AbilityRuleContext,
    ) -> dict[str, Any]:
        rule_id = str(rule.get("id") or "")
        key = (owner_id, rule_id)
        row = ctx.usage.get(key)
        if row is not None:
            return row
        raw_usage = owner.get("usage")
        ledger = raw_usage.get(_RULE_LEDGER_KEY) if isinstance(raw_usage, dict) else None
        existing = ledger.get(rule_id) if isinstance(ledger, dict) else None
        if isinstance(existing, dict):
            used = existing.get("used_turn")
            row = {
                "ready": existing.get("ready", True) is not False,
                "used_turn": used if isinstance(used, int) and not isinstance(used, bool) else None,
            }
        else:
            row = {"ready": True, "used_turn": None}
        ctx.usage[key] = row
        return row

    def _ability_rule_usable(
        self, rule: dict[str, Any], owner: dict[str, Any], owner_id: str,
        combat: dict[str, Any], ctx: AbilityRuleContext,
    ) -> bool:
        uses = rule.get("uses")
        if not isinstance(uses, dict) or not uses:
            return True
        row = self._ability_rule_usage_row(owner, owner_id, rule, ctx)
        if "per_turn" in uses:
            economy = combat.get("economy") or {}
            if str(economy.get("actor_id") or "") != owner_id:
                return False
            turn_index = int(combat.get("turn_index", 0) or 0)
            return row.get("used_turn") != turn_index
        if "recharge" in uses:
            return row.get("ready") is True
        return False

    def _ability_rule_consume_event(
        self, combat: dict[str, Any], owner: dict[str, Any], owner_id: str,
        rule: dict[str, Any], code: str, uses: dict[str, Any],
        ctx: AbilityRuleContext, *, own_turn: bool = False,
    ) -> dict[str, Any] | None:
        row = self._ability_rule_usage_row(owner, owner_id, rule, ctx)
        scope = "per_turn" if "per_turn" in uses else "recharge"
        turn_index = int(combat.get("turn_index", 0) or 0)
        if scope == "per_turn":
            economy = combat.get("economy") or {}
            if not own_turn and str(economy.get("actor_id") or "") != owner_id:
                return None
            if row.get("used_turn") == turn_index:
                return None
            row["used_turn"] = turn_index
        else:
            if row.get("ready") is not True:
                return None
            row["ready"] = False
        return {
            "type": "dnd2024.ability_rule.used", "actor_id": owner_id,
            "rule_id": str(rule.get("id") or ""), "source_feature": code,
            "scope": scope, "round": int(combat.get("round", 0) or 0),
            "turn_index": turn_index,
        }

    def _ability_rule_resources(
        self, instance: Any, combat: dict[str, Any], ctx: AbilityRuleContext,
        actor_id: str,
    ) -> tuple[int, int]:
        if actor_id not in ctx.hp:
            actor = self._view_or_none(instance, combat, actor_id)
            view = actor or {}
            ctx.hp[actor_id] = int(view.get("hp", 0) or 0)
            ctx.temp_hp[actor_id] = int(view.get("temp_hp", 0) or 0)
        return ctx.hp[actor_id], ctx.temp_hp.get(actor_id, 0)

    def _ability_record_damage(
        self, ctx: AbilityRuleContext, instance: Any, combat: dict[str, Any],
        target_id: str, event: dict[str, Any],
    ) -> None:
        hp_before, temp_before = self._ability_rule_resources(
            instance, combat, ctx, target_id,
        )
        delta = int(event.get("delta", 0) or 0)
        if delta >= 0:
            return
        absorbed = min(temp_before, -delta) if temp_before > 0 else 0
        ctx.temp_hp[target_id] = temp_before - absorbed
        ctx.hp[target_id] = max(0, hp_before + delta + absorbed)

    def _ability_source_distance(
        self, instance: Any, combat: dict[str, Any], target_id: str,
        source_id: str,
    ) -> int | None:
        if not source_id or source_id == target_id:
            return None
        if self._view_or_none(instance, combat, source_id) is None:
            return None
        try:
            return int(self._distance(combat, target_id, source_id))
        except (CombatIntentError, KeyError, TypeError, ValueError):
            return None

    def _view_or_none(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
    ) -> dict[str, Any] | None:
        if not actor_id:
            return None
        try:
            return self._actor_view(instance, combat, actor_id)
        except CombatIntentError:
            return None


def _modifier_roll_mode(rule: dict[str, Any]) -> str | None:
    for item in rule.get("effects") or ():
        if not isinstance(item, dict):
            continue
        modifier = item.get("modifier")
        if not isinstance(modifier, dict):
            continue
        roll = modifier.get("roll")
        if isinstance(roll, dict) and roll.get("mode") in {"advantage", "disadvantage"}:
            return str(roll["mode"])
    return None


def _gate_allows_target(gate: dict[str, Any], target: dict[str, Any]) -> bool:
    limit = gate.get("size_at_most")
    if limit is not None:
        if not isinstance(limit, str):
            return False
        if limit and not size_at_most(str(target.get("size") or ""), limit):
            return False
    allowed = gate.get("creature_types")
    if allowed is not None:
        if not isinstance(allowed, list) or not allowed:
            return False
        kinds = {
            str(entry).lower() for entry in allowed if isinstance(entry, str)
        }
        if str(target.get("creature_type") or "").lower() not in kinds:
            return False
    return True
