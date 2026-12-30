"""S0-MM23: triggered free attacks (Allosaurus Claws -> Bite, Rampage).

Two printed shapes share one bookkeeping layer.  A landing hit can grant a free
attack of a named profile ("the allosaurus can make one Bite attack against
it"), and a stat-block bonus action can arm right after damaging a creature
that was already Bloodied ("Rampage": half a Speed of movement plus one
attack).  Grants and armed triggers are stamped with the round/turn they were
earned in, so a stale entry can never be spent on a later turn.  The follow-up
attack itself is an ordinary attack intent carrying ``granted_attack: true``:
validation proves a matching grant exists, settlement pays no action pool and
consumes exactly one grant.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .check_modes import effective_speed
from .obscurement import zone_speed_halved
from .primitives import CombatIntentError, size_at_most

#: The printed trigger: "dealing damage to a creature that was already Bloodied".
TRIGGER_AFTER_DAMAGE_BLOODIED = "after_damage_bloodied"
#: Rampage intent: spend the Bonus Action, arm no target; the profile names the
#: attack to grant and the movement is half the actor's current Speed.
RAMPAGE_INTENT_KEYS = frozenset({
    "intent_id", "type", "expected_version", "submitted_by", "actor_id", "action_id",
})
#: Attack-intent field claiming one of the active free-attack grants.
GRANTED_ATTACK_FIELD = "granted_attack"


def _current_turn(combat: Mapping[str, Any]) -> tuple[int, int]:
    return int(combat.get("round", 0) or 0), int(combat.get("turn_index", 0) or 0)


def _bloodied(actor: Mapping[str, Any]) -> bool:
    """``1 <= hp <= max_hp // 2`` (the Bloodied rule, same as S0-MM13)."""

    hp = actor.get("hp")
    maximum = actor.get("max_hp")
    if isinstance(hp, bool) or not isinstance(hp, int):
        return False
    if isinstance(maximum, bool) or not isinstance(maximum, int):
        return False
    return maximum > 0 and 1 <= hp <= maximum // 2


def trigger_armed(
    combat: Mapping[str, Any], actor_id: str, trigger: str,
) -> bool:
    """Whether the actor holds a fresh grant for ``trigger`` this turn."""

    triggers = (combat.get("armed_triggers") or {}).get(actor_id)
    if not isinstance(triggers, Mapping):
        return False
    entry = triggers.get(trigger)
    if not isinstance(entry, Mapping):
        return False
    return (
        int(entry.get("round", -1)), int(entry.get("turn_index", -1)),
    ) == _current_turn(combat)


def active_free_attack_grants(
    combat: Mapping[str, Any], actor_id: str,
) -> list[dict[str, Any]]:
    """Unspent free-attack grants earned by this actor in the current turn."""

    entry = (combat.get("granted_attacks") or {}).get(actor_id)
    if not isinstance(entry, Mapping):
        return []
    if (
        int(entry.get("round", -1)), int(entry.get("turn_index", -1)),
    ) != _current_turn(combat):
        return []
    free = entry.get("free")
    if not isinstance(free, list):
        return []
    return [deepcopy(row) for row in free if isinstance(row, Mapping)]


def matching_free_attack_grant(
    combat: Mapping[str, Any], actor_id: str, attack_id: str, target_id: str,
) -> dict[str, Any] | None:
    """The first active grant that pays for this attack on this target."""

    for grant in active_free_attack_grants(combat, actor_id):
        if str(grant.get("attack_id") or "") != attack_id:
            continue
        locked = str(grant.get("target_id") or "")
        if locked and locked != target_id:
            continue
        return grant
    return None


def wants_granted_attack(payload: Mapping[str, Any]) -> bool:
    return payload.get(GRANTED_ATTACK_FIELD) is True


def validate_granted_attack(
    combat: Mapping[str, Any], actor: Mapping[str, Any],
    payload: Mapping[str, Any], weapon: Mapping[str, Any],
) -> None:
    """Reject a ``granted_attack`` claim that no active grant pays for."""

    raw = payload.get(GRANTED_ATTACK_FIELD)
    if raw is None or raw is False:
        return
    if raw is not True:
        raise CombatIntentError("granted_attack must be a boolean")
    # 免费攻击已经是「这一击不付动作池」；再叠 Cleave / Horde Breaker /
    # Light 追加攻击会把两份免费的授予混成一击，两边各自校验都能过，
    # 所以在这里互斥拒绝。Light 的读取与 declaration_value 同口径。
    declarations = payload.get("attack_declarations")
    if "attack_declarations" in payload:
        light_extra = (
            isinstance(declarations, list) and "light_extra_attack" in declarations
        )
    else:
        light_extra = bool(payload.get("light_extra_attack"))
    if (
        payload.get("cleave_from")
        or payload.get("second_target_of")
        or light_extra
    ):
        raise CombatIntentError(
            "granted_attack cannot be combined with another free attack"
        )
    actor_id = str(actor.get("actor_id") or "")
    attack_id = str(weapon.get("id") or "")
    target_id = str(payload.get("target_id") or "")
    if matching_free_attack_grant(combat, actor_id, attack_id, target_id) is None:
        raise CombatIntentError(
            "no granted free attack is available for this attack"
        )


def damage_bloodied_trigger_events(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    attacker_id: str, target: Mapping[str, Any],
    damage_event: Mapping[str, Any], events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Arm ``after_damage_bloodied`` when a hit damages a pre-Bloodied creature.

    ``target`` is the pre-hit view, so "was already Bloodied" is answered
    against the Hit Points the creature had before this damage landed.
    """

    if not _bloodied(target):
        return []
    if str((combat.get("economy") or {}).get("actor_id") or "") != attacker_id:
        return []
    dealt = int(damage_event.get("amount") or 0)
    if dealt <= 0:
        dealt = sum(
            int(event.get("amount") or 0)
            for event in events
            if event.get("type") == "resource.changed"
            and event.get("resource") == "hp"
            and int(event.get("delta") or 0) < 0
            and str(event.get("target_id") or "") == str(target.get("actor_id") or "")
        )
    if dealt <= 0:
        return []
    actor = engine._actor_view(instance, dict(combat), attacker_id)
    actions = actor.get("actions") or []
    if not any(
        isinstance(row, Mapping) and str(row.get("kind") or "") == "rampage"
        for row in actions
    ):
        return []
    return [{
        "type": "dnd2024.trigger.armed",
        "actor_id": attacker_id,
        "trigger": TRIGGER_AFTER_DAMAGE_BLOODIED,
    }]


def free_attack_rider_events(
    attacker_id: str, target: Mapping[str, Any], rider: Mapping[str, Any],
    *, combat: Mapping[str, Any], granted: bool = False,
) -> list[dict[str, Any]]:
    """Events for a stat-block ``free_attack`` rider on a landed hit."""

    target_id = str(target.get("actor_id") or "")
    limit = str(rider.get("max_target_size") or "")
    if limit and not size_at_most(str(target.get("size") or ""), limit):
        return [{
            "type": "dnd2024.rider.skipped",
            "target_id": target_id,
            "source_actor_id": attacker_id,
            "kind": "rider",
            "reason": "size_gate",
        }]
    if granted:
        # 这一击本身就是免费攻击换来的：不再继续发放，单层上限。加载期
        # 的 DAG 校验已经挡住印刷数据里的环，这一条是运行期的兜底。
        return []
    if str((combat.get("economy") or {}).get("actor_id") or "") != attacker_id:
        # 授予账本按当前行动者的 round/turn 盖戳：非本回合（借机等）的
        # 命中写进去也取不出来，门槛与 damage_bloodied_trigger_events 一致。
        return []
    return [{
        "type": "dnd2024.attack.granted",
        "actor_id": attacker_id,
        "attack_id": str(rider.get("attack_id") or ""),
        "target_id": target_id,
        "source": "statblock_rider",
    }]


def half_speed_feet(
    conditions: Mapping[str, Any], actor: Mapping[str, Any],
    combat: Mapping[str, Any],
) -> int:
    """Half the actor's effective Speed, rounded down (Rampage's allowance)."""

    actor_id = str(actor.get("actor_id") or "")
    speed = effective_speed(
        conditions, actor.get("conditions") or {},
        max(0, int(actor.get("speed", 0) or 0)),
        zone_halved=zone_speed_halved(combat, actor_id),
        worn=actor.get("worn"),
    )
    return speed // 2


def prepare_rampage_entry(
    entry: dict[str, Any], declaration: Mapping[str, Any],
    combat: Mapping[str, Any], actor: Mapping[str, Any],
    conditions: Mapping[str, Any],
) -> bool:
    """Fill the availability row, or hide it until the trigger is armed."""

    actor_id = str(actor.get("actor_id") or "")
    if not trigger_armed(combat, actor_id, TRIGGER_AFTER_DAMAGE_BLOODIED):
        return False
    entry["targets"] = []
    entry["attack_id"] = str(declaration.get("attack_id") or "")
    entry["move_distance_ft"] = half_speed_feet(conditions, actor, combat)
    return True


def validate_rampage_intent(
    engine: Any, combat: Mapping[str, Any], payload: Mapping[str, Any],
    actor: Mapping[str, Any],
) -> None:
    unknown = sorted(set(payload) - RAMPAGE_INTENT_KEYS)
    if unknown:
        raise CombatIntentError("rampage intent has unknown field(s)")
    action = engine._declared_action(actor, payload)
    kind = str(action.get("kind") or "") if isinstance(action, Mapping) else ""
    if not isinstance(action, Mapping) or kind != "rampage":
        raise CombatIntentError("rampage action profile is not available to the actor")
    if not trigger_armed(
        combat, str(actor.get("actor_id") or ""), TRIGGER_AFTER_DAMAGE_BLOODIED,
    ):
        raise CombatIntentError(
            "Rampage can only be used after damaging a Bloodied creature"
        )
    if not engine._action_usage(actor, str(action.get("id") or ""))["available"]:
        raise CombatIntentError("this action is not available yet")


def rampage_intent_events(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Spend the Bonus Action, grant the move and grant one attack profile."""

    actor_id = str(payload["actor_id"])
    actor = engine._actor_view(instance, combat, actor_id)
    action = engine._declared_action(actor, payload)
    kind = str(action.get("kind") or "") if isinstance(action, Mapping) else ""
    if not isinstance(action, Mapping) or kind != "rampage":
        raise CombatIntentError("rampage action profile is not available to the actor")
    amount = half_speed_feet(engine.catalog.conditions, actor, combat)
    events: list[dict[str, Any]] = [
        {
            "type": "dnd2024.action.spent",
            "actor_id": actor_id,
            "resource": engine._spend_action_resource(combat, "bonus_action"),
            "amount": 1,
        },
        {
            "type": "dnd2024.action.used",
            "actor_id": actor_id,
            "action_id": str(action.get("id") or ""),
            "usage_limits": deepcopy(action.get("usage_limits")),
        },
        {
            "type": "dnd2024.trigger.consumed",
            "actor_id": actor_id,
            "trigger": TRIGGER_AFTER_DAMAGE_BLOODIED,
        },
    ]
    if amount > 0:
        events.append({
            "type": "dnd2024.movement.granted",
            "actor_id": actor_id,
            "amount": amount,
            "reason": "rampage",
        })
    events.append({
        "type": "dnd2024.attack.granted",
        "actor_id": actor_id,
        "attack_id": str(action.get("attack_id") or ""),
        "source": "rampage",
    })
    return events


def granted_attack_rows(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor: Mapping[str, Any], version: int,
) -> list[dict[str, Any]]:
    """Availability rows for unspent free-attack grants."""

    actor_id = str(actor.get("actor_id") or "")
    grants = active_free_attack_grants(combat, actor_id)
    if not grants:
        return []
    weapons = {
        str(row.get("id") or ""): row
        for row in engine._available_attacks(actor)
        if isinstance(row, Mapping)
    }
    targets = engine._hostile_targets(instance, combat, actor_id)
    rows: list[dict[str, Any]] = []
    for grant in grants:
        attack_id = str(grant.get("attack_id") or "")
        weapon = weapons.get(attack_id)
        if weapon is None:
            continue
        chosen = targets
        locked = str(grant.get("target_id") or "")
        if locked:
            chosen = [
                row for row in targets
                if str(row.get("actor_id") or "") == locked
            ]
            if not chosen:
                continue
        rows.append({
            "type": "granted_attack",
            "label": str(weapon.get("name") or "Attack"),
            "actor_id": actor_id,
            "expected_version": version,
            GRANTED_ATTACK_FIELD: True,
            "attack_id": attack_id,
            "weapons": [dict(weapon)],
            "targets": list(chosen),
            "cost": "",
        })
    return rows
