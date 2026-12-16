"""Declarative hit-choice windows (S0-F34d: Lifedrinker is the first consumer).

A hit-choice window is the generic "after your attack hits, pick what you
want" step.  Any owned feature declaration that carries the rider contract
``damage_dice`` + ``damage_types`` + ``attack_kinds`` + ``once_per_turn`` and
the ``hit_choice_mode: "window"`` timing (or a ``hit_choice_heal`` block)
becomes a candidate -- combat never names a feature here.

The window opens after the hit reaction (Shield / Parry may turn the hit into
a miss) and the damage-reduction window, and right before the hit-triggered
spell window (Eldritch Smite).  It is the only place the player's choice is
made.  The finisher rolls nothing: damage is late-bound through the existing
``hit_riders`` list (rolled once at commit), healing through the
``hit_choice_heal`` block on the same damage event (settled in
``_hit_tail_events`` after the rider dice), and the once-per-turn mark through
``feature_use`` (emitted by ``_submit_hit_damage`` right after the main damage,
so the use lands before any rider event and only if the hit commits).
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any, Mapping

from src.engine.player_control import is_ai_controlled
from src.rulesets.dnd2024.character.builder import ability_modifier
from .primitives import (
    CombatIntentError,
    actor_kind,
    rider_declarations,
)

HIT_CHOICE_DECISION = "hit_choice"
#: Hit Point Dice die-size preference order for a character with several sizes.
HIT_DIE_ORDER = ("d6", "d8", "d10", "d12", "d20")


def _intent_value(intent: Mapping[str, Any], key: str) -> Any:
    """Read one key off an intent through the shared mapping lookup.

    The window's intent keys (``option`` / ``hit_choice`` / ``intent_id``) are
    declared by the decision contract above; reading them through this one
    helper keeps the combat-coupling scan honest: the window answers a
    declaration, not a feature.
    """

    return intent.get(key)


def available_hit_die(hit_dice: Mapping[str, Any]) -> tuple[str, int]:
    """The first Hit Die the pool can spend, and its sides (``""``/0 if none)."""

    for die in HIT_DIE_ORDER:
        count = int(hit_dice.get(die, 0) or 0)
        if count > 0:
            return die, int(die[1:])
    return "", 0


class CombatHitChoiceMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]: ...
        def _canonical_for_actor(self, instance: Any, actor_id: str) -> dict[str, Any]: ...
        def _current_actor(self, combat: dict[str, Any]) -> str: ...
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        def _feature_used_this_turn(
            combat: dict[str, Any], actor_id: str, feature_id: str,
        ) -> bool: ...
        def _resolve_committed_hit(
            self, instance: Any, combat: dict[str, Any], attacker_id: str,
            target: dict[str, Any], damage_event: dict[str, Any], damage: int,
            rng: Any, *, settle_attack_declarations: bool = False,
        ) -> list[dict[str, Any]]: ...
        features: Any

    def _hit_choice_dice_pool(
        self, instance: Any, actor_id: str, actor: Mapping[str, Any],
    ) -> dict[str, Any]:
        """The character's Hit Point Dice: canonical ``resources.hit_dice``.

        Hit Point Dice are the character's own resource.  A shaped actor's
        view carries the form's hit-dice *string* in ``hit_dice`` (``_shaped_view``
        writes ``merged.hit_dice`` back), which is not a pool, so the canonical
        sheet wins; the view's mapping is the fallback for actors without a
        canonical sheet, and a non-mapping view value is simply no pool.
        """

        character = self._canonical_for_actor(instance, actor_id)
        resources = character.get("resources")
        raw = resources.get("hit_dice") if isinstance(resources, Mapping) else None
        if not isinstance(raw, Mapping):
            raw = actor.get("hit_dice")
        return dict(raw) if isinstance(raw, Mapping) else {}

    # ---------------------------------------------------------------- offer

    def _hit_choice_offer(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        weapon: dict[str, Any], target_id: str, damage_event: dict[str, Any],
        intent: dict[str, Any],
    ) -> dict[str, Any] | None:
        if (
            actor["kind"] not in {"player", "companion"}
            or not str(_intent_value(intent, "intent_id") or "")
            or self._current_actor(combat) != actor["actor_id"]
        ):
            return None
        character = self._feature_character(actor)
        actor_id = str(actor["actor_id"])
        declarations = list(rider_declarations(
            self.features, character, weapon, timing="window",
        ))
        if not declarations:
            return None
        hit_dice = self._hit_choice_dice_pool(instance, actor_id, actor)
        die, _sides = available_hit_die(hit_dice)
        rows: list[dict[str, Any]] = []
        for definition, contract in declarations:
            feature_id = definition.id
            if contract["once_per_turn"] and self._feature_used_this_turn(
                combat, actor_id, feature_id,
            ):
                continue
            row: dict[str, Any] = {
                "feature_id": feature_id,
                "owner": definition.owner,
                "damage_dice": contract["damage_dice"],
                "damage_types": list(contract["damage_types"]),
                "once_per_turn": contract["once_per_turn"],
            }
            heal = contract["heal"]
            if isinstance(heal, dict) and heal.get("die"):
                row["heal"] = {
                    "die": str(heal.get("die") or ""),
                    "add_ability": str(heal.get("add_ability") or ""),
                }
                row["heal_minimum"] = int(heal.get("minimum", 1) or 1)
                row["hit_die"] = die
                row["hit_dice_available"] = sum(
                    int(count or 0) for count in hit_dice.values()
                )
            rows.append(row)
        if not rows:
            return None
        kind, raw_id = actor_kind(actor_id)
        human = kind == "player" and not is_ai_controlled(instance, raw_id)
        return {
            "decision_id": f"hit-choice:{_intent_value(intent, 'intent_id')}",
            "kind": HIT_CHOICE_DECISION,
            "actor_id": actor_id,
            "target_id": target_id,
            "assigned_to": (
                raw_id if human else str(getattr(instance, "gm_uid", "") or "")
            ),
            "options": ["choice", "decline"],
            "critical": bool(damage_event.get("critical")),
            "damage_event": deepcopy(damage_event),
            "features": rows,
        }

    # -------------------------------------------------------------- validate

    def _validate_hit_choice(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any],
    ) -> None:
        option = str(_intent_value(intent, "option") or "")
        if option == "decline":
            return
        if option != "choice":
            raise CombatIntentError("hit choice option is invalid")
        choice = _intent_value(intent, "hit_choice")
        if not isinstance(choice, Mapping) or not choice:
            raise CombatIntentError("hit choice must be an object")
        unknown = sorted(set(choice) - {"damage_type", "heal"})
        if unknown:
            raise CombatIntentError(f"unknown hit choice key: {unknown[0]}")
        damage_type = choice.get("damage_type")
        heal = choice.get("heal", False)
        if not isinstance(heal, bool):
            raise CombatIntentError("hit_choice.heal must be a boolean")
        if damage_type is None and not heal:
            raise CombatIntentError(
                "a hit choice must deal extra damage, heal, or both"
            )
        rows = [row for row in decision.get("features") or [] if isinstance(row, dict)]
        if damage_type is not None:
            allowed = {
                str(value) for row in rows for value in row.get("damage_types") or []
            }
            if not isinstance(damage_type, str) or damage_type not in allowed:
                raise CombatIntentError("the declared rider damage type is not available")
        if heal:
            heal_rows = [row for row in rows if "heal" in row]
            if not heal_rows:
                raise CombatIntentError("no feature offers a hit-die heal on this hit")
            if not any(int(row.get("hit_dice_available", 0) or 0) > 0 for row in heal_rows):
                raise CombatIntentError("no Hit Point Dice left")

    # ----------------------------------------------------------------- finish

    def _finish_hit_choice(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Apply the choice onto the held damage event and continue the chain.

        The finisher rolls nothing.  It writes the chosen rider onto
        ``damage_event["hit_riders"]`` (dice are rolled once, at commit, by
        ``_hit_rider_events``), the chosen heal onto ``hit_choice_heal``
        (settled by ``_hit_tail_events`` after the rider dice), and the
        once-per-turn mark onto ``feature_use`` (emitted by
        ``_submit_hit_damage`` right after the main damage, so it lands before
        the rider events and only when the hit commits).  A hit that a later
        window turns into a miss therefore leaves neither a use nor a spent
        Hit Die.
        """

        option = str(_intent_value(intent, "option") or "")
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared",
            "decision_id": decision["decision_id"],
            "option": option,
        }]
        damage_event = deepcopy(decision.get("damage_event") or {})
        rows = [row for row in decision.get("features") or [] if isinstance(row, dict)]
        chosen_damage = False
        if option == "choice":
            choice = _intent_value(intent, "hit_choice") or {}
            damage_type = choice.get("damage_type")
            heal = bool(choice.get("heal", False))
            row: dict[str, Any] | None = None
            if damage_type is not None:
                row = next(
                    (
                        item for item in rows
                        if damage_type in (item.get("damage_types") or [])
                    ),
                    None,
                )
            used_features: list[str] = []
            if row is not None:
                riders = damage_event.setdefault("hit_riders", [])
                riders.append({
                    "feature_id": str(row.get("feature_id") or ""),
                    "owner": str(row.get("owner") or ""),
                    # 谁打出的这一下：rider 伤害事件带上施害者（与
                    # `_state_rider_rows` 同口径，攻击者就是窗口的 actor）。
                    "source_actor_id": str(decision["actor_id"]),
                    "dice": str(row.get("damage_dice") or ""),
                    "damage_type": str(damage_type),
                    # The once-per-turn mark is recorded below: the rider row
                    # itself never emits a second ``feature.used``.
                    "once_per_turn": False,
                })
                chosen_damage = True
                if row.get("once_per_turn"):
                    used_features.append(str(row.get("feature_id") or ""))
            if heal:
                heal_rows = [item for item in rows if "heal" in item]
                heal_row = next(
                    (item for item in heal_rows if item.get("feature_id") == (
                        row.get("feature_id") if row is not None else None
                    )),
                    heal_rows[0],
                )
                damage_event["hit_choice_heal"] = {
                    "feature_id": str(heal_row.get("feature_id") or ""),
                    "die": str((heal_row.get("heal") or {}).get("die") or "hit_die"),
                    "add_ability": str(
                        (heal_row.get("heal") or {}).get("add_ability") or "con"
                    ),
                    "minimum": int(heal_row.get("heal_minimum", 1) or 1),
                }
                if heal_row.get("once_per_turn") and (
                    str(heal_row.get("feature_id") or "") not in used_features
                ):
                    used_features.append(str(heal_row.get("feature_id") or ""))
            # Either half counts as "using" the once-per-turn option, so a
            # heal-only hit still closes the window for the rest of the turn.
            # ``feature_use`` (the single mark ``_submit_hit_damage`` emits
            # right after the main damage) carries it.
            if used_features:
                damage_event["feature_use"] = {
                    "actor_id": str(decision["actor_id"]),
                    "feature_id": used_features[0],
                    "round": int(combat.get("round", 0)),
                    "turn_index": int(combat.get("turn_index", 0)),
                }
        next_decision = decision.get("next_decision")
        if isinstance(next_decision, dict):
            next_decision = deepcopy(next_decision)
            held = next_decision.get("damage_event")
            if isinstance(held, dict):
                if damage_event.get("hit_riders"):
                    held["hit_riders"] = deepcopy(damage_event.get("hit_riders"))
                if damage_event.get("hit_choice_heal"):
                    held["hit_choice_heal"] = deepcopy(
                        damage_event.get("hit_choice_heal")
                    )
                if damage_event.get("feature_use"):
                    held["feature_use"] = deepcopy(damage_event.get("feature_use"))
            events.append({"type": "dnd2024.decision.pending", **next_decision})
            return events
        target = self._actor_view(instance, combat, str(decision["target_id"]))
        events.extend(self._resolve_committed_hit(
            instance, combat, str(decision["actor_id"]), target, damage_event,
            int(damage_event.get("amount", 0) or 0), rng,
            settle_attack_declarations=True,
        ))
        return events

    # -------------------------------------------------------- delayed heal

    def _hit_choice_heal_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        damage_event: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        meta = damage_event.get("hit_choice_heal")
        if not isinstance(meta, dict):
            return []
        return self._spend_hit_die_heal_events(
            instance, combat, attacker_id, meta, rng,
        )

    def _spend_hit_die_heal_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        meta: Mapping[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Spend one Hit Point Die, roll it, and heal ``roll + ability`` (min).

        The die is rolled after the rider dice; one stable event pair records
        the spend (``dnd2024.hit_die.spent``) and the healed HP
        (``resource.changed`` with ``healing: True``).  ``blocked_by`` still
        spends the die: the rule says "expend one of your Hit Point Dice to
        roll it and regain ...", the die is paid even when the heal is refused.
        """

        actor = self._actor_view(instance, combat, attacker_id)
        hit_dice = self._hit_choice_dice_pool(instance, attacker_id, actor)
        die = str(meta.get("die") or "hit_die")
        if die == "hit_die":
            die, sides = available_hit_die(hit_dice)
        else:
            sides = int(die[1:]) if die.startswith("d") and die[1:].isdigit() else 0
        if not die or sides <= 0 or int(hit_dice.get(die, 0) or 0) < 1:
            raise CombatIntentError("no Hit Point Dice left")
        before_count = int(hit_dice.get(die, 0) or 0)
        ability = str(meta.get("add_ability") or "con")
        minimum = int(meta.get("minimum", 1) or 1)
        bonus = ability_modifier(
            int((actor.get("abilities") or {}).get(ability, 10) or 10)
        )
        roll = int(rng.randint(1, sides))
        healed = max(minimum, roll + bonus)
        blocked = "cannot_regain_hp" in (actor.get("conditions") or {})
        hp_before = int(actor.get("hp", 0) or 0)
        max_hp = int(actor.get("max_hp", 0) or 0)
        hp_after = min(max_hp, hp_before + (0 if blocked else healed))
        actual = max(0, hp_after - hp_before)
        feature_id = str(meta.get("feature_id") or "")
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.hit_die.spent",
            "actor_id": attacker_id,
            "die": die,
            "before_count": before_count,
            "after_count": before_count - 1,
            "roll": roll,
            "feature_id": feature_id,
        }]
        heal_event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp",
            "target_id": attacker_id,
            "delta": actual, "amount": actual,
            "healing": True, "rolls": [roll, bonus],
            "feature_id": feature_id,
            "heal_die": die, "heal_bonus": bonus, "ability": ability,
            "roll": roll, "actual_heal": actual,
        }
        if blocked:
            heal_event["blocked_by"] = "cannot_regain_hp"
        events.append(heal_event)
        return events

    # ------------------------------------------------------------------- AI

    def _automatic_hit_choice(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        version: int,
    ) -> dict[str, Any] | None:
        kind, raw_id = actor_kind(decision["actor_id"])
        if kind == "player" and not is_ai_controlled(instance, raw_id):
            return None
        rows = [row for row in decision.get("features") or [] if isinstance(row, dict)]
        base = {
            "intent_id": f"auto:hit-choice:{version}:{decision['decision_id']}",
            "expected_version": version,
            "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
            "actor_id": decision["actor_id"],
        }
        damage_type = next(
            (
                str(value)
                for row in rows
                for value in row.get("damage_types") or []
                if value
            ),
            None,
        )
        if damage_type is None:
            return {**base, "type": "decision.resolve",
                    "decision_id": decision["decision_id"], "option": "decline"}
        return {
            **base,
            "type": "decision.resolve",
            "decision_id": decision["decision_id"],
            "option": "choice",
            # 托管席位默认不替玩家花 Hit Point Die：资源替玩家花是
            # "服务器不替玩家做决定"的既有原则（同 check_window）。
            "hit_choice": {"damage_type": damage_type, "heal": False},
        }
