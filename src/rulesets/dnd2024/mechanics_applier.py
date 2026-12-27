"""dnd2024 effect applier for sandboxed mechanics contributions (L3c).

The seven neutral ops enabled in :mod:`src.rulesets.dnd2024.mechanics_effects`
map onto dnd2024's existing authoritative containers -- never a second state:

* HP: ``ruleset_character.resources`` for players/companions, ``hp`` /
  ``max_hp`` / ``temp_hp`` fields on combat enemies and party summons;
* conditions: ``conditions`` (one entry per condition code, ``turns_remaining``
  for round-based durations);
* class/species resource pools: ``resources.class.<id>`` / ``resources.species.<id>``
  (``{current, maximum, ...}``).

Every mutation happens on the caller's staged aggregate; a ``ValueError`` (or
``MechanicsRuntimeError``) rejects the whole effect batch in the transaction
runner.  Condition metadata and the persisted action record carry the
``mechanics`` provenance; this layer never invents a second event stream.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from src.content_modules.refs import ContentRef
from src.engine.modules import ruleset_runtime
from src.plugin_host.mechanics.effects import TargetResolver
from src.rulesets.dnd2024.combat.primitives import CONDITION_CODES

CONDITION_NAMES = CONDITION_CODES | frozenset({"dead"})
TARGET_KINDS = frozenset({"player", "companion", "summon", "npc", "monster", "enemy"})
RESOURCE_SCOPES = ("class", "species")


@dataclass(frozen=True, slots=True)
class _Actor:
    kind: str
    raw_id: str
    health: dict[str, Any]
    conditions_owner: dict[str, Any]
    resources: Mapping[str, Any] | None = None

    @property
    def conditions(self) -> dict[str, Any]:
        conditions = self.conditions_owner.get("conditions")
        if conditions is None:
            conditions = {}
            self.conditions_owner["conditions"] = conditions
        if not isinstance(conditions, dict):
            raise ValueError("target conditions container is invalid")
        return conditions


def _ruleset_state(instance: Any) -> Mapping[str, Any]:
    raw = ruleset_runtime.read_state(instance)
    return raw if isinstance(raw, Mapping) else {}


def _combat_block(state: Mapping[str, Any]) -> Mapping[str, Any]:
    combat = state.get("combat")
    return combat if isinstance(combat, Mapping) else {}


def _party_block(state: Mapping[str, Any]) -> Mapping[str, Any]:
    party = state.get("party")
    return party if isinstance(party, Mapping) else {}


def _character_actor(kind: str, raw_id: str, character: Mapping[str, Any]) -> _Actor | None:
    resources = character.get("resources")
    if not isinstance(resources, dict):
        return None
    hp = resources.get("hp")
    max_hp = resources.get("max_hp")
    if not isinstance(hp, int) or isinstance(hp, bool):
        return None
    if not isinstance(max_hp, int) or isinstance(max_hp, bool):
        return None
    if not isinstance(character, dict):
        return None
    return _Actor(
        kind=kind,
        raw_id=raw_id,
        health=resources,
        conditions_owner=character,
        resources=resources,
    )


def _record_actor(kind: str, raw_id: str, record: Any) -> _Actor | None:
    if not isinstance(record, dict):
        return None
    hp = record.get("hp")
    max_hp = record.get("max_hp")
    if not isinstance(hp, int) or isinstance(hp, bool):
        return None
    if not isinstance(max_hp, int) or isinstance(max_hp, bool):
        return None
    return _Actor(
        kind=kind,
        raw_id=raw_id,
        health=record,
        conditions_owner=record,
        resources=None,
    )


def _player_sheet(players: Mapping[str, Any], raw_id: str) -> Mapping[str, Any] | None:
    player = players.get(raw_id)
    if not isinstance(player, Mapping):
        return None
    sheet = player.get("character_sheet")
    if not isinstance(sheet, Mapping):
        return None
    canonical = sheet.get("ruleset_character")
    return canonical if isinstance(canonical, Mapping) else None


def resolve_dnd2024_actor(
    instance: Any, ref: ContentRef,
) -> _Actor | None:
    """Locate the authoritative dict triple for ``ref`` or ``None``."""

    if ref.kind not in TARGET_KINDS:
        return None
    raw_id = ref.id
    state = _ruleset_state(instance)
    if ref.kind == "player":
        players = getattr(instance, "players", None)
        if not isinstance(players, Mapping):
            return None
        canonical = _player_sheet(players, raw_id)
        return _character_actor("player", raw_id, canonical) if canonical is not None else None
    if ref.kind == "companion":
        companions = _party_block(state).get("companions")
        if not isinstance(companions, Mapping):
            return None
        companion = companions.get(raw_id)
        if not isinstance(companion, Mapping):
            return None
        canonical = companion.get("ruleset_character")
        if not isinstance(canonical, Mapping):
            return None
        return _character_actor("companion", raw_id, canonical)
    if ref.kind == "summon":
        summons = _party_block(state).get("summons")
        if not isinstance(summons, Mapping):
            return None
        return _record_actor("summon", raw_id, summons.get(raw_id))
    enemies = _combat_block(state).get("enemies")
    if not isinstance(enemies, Mapping):
        return None
    return _record_actor("enemy", raw_id, enemies.get(raw_id))


def dnd2024_target_resolver(instance: Any) -> TargetResolver:
    """Build the ``run_mechanics_action`` target resolver for ``instance``."""

    def resolve(ref: ContentRef) -> bool:
        return resolve_dnd2024_actor(instance, ref) is not None

    return resolve


def _target_actor(staged: Any, target: Any) -> _Actor:
    if not isinstance(target, Mapping):
        raise ValueError("effect target is missing")
    kind = str(target.get("kind") or "")
    raw_id = str(target.get("id") or "")
    if kind not in TARGET_KINDS or not raw_id:
        raise ValueError("effect target is not a supported actor reference")
    state = ruleset_runtime.state(staged)
    actor: _Actor | None
    if kind == "player":
        players = getattr(staged, "players", None)
        if not isinstance(players, Mapping):
            raise ValueError("effect target player store is missing")
        canonical = _player_sheet(players, raw_id)
        actor = _character_actor(kind, raw_id, canonical) if canonical is not None else None
    elif kind == "companion":
        companions = _party_block(state).get("companions")
        companion = companions.get(raw_id) if isinstance(companions, Mapping) else None
        canonical = companion.get("ruleset_character") if isinstance(companion, Mapping) else None
        actor = (
            _character_actor(kind, raw_id, canonical)
            if isinstance(canonical, Mapping) else None
        )
    elif kind == "summon":
        summons = _party_block(state).get("summons")
        actor = _record_actor(kind, raw_id, summons.get(raw_id) if isinstance(summons, Mapping) else None)
    else:
        enemies = _combat_block(state).get("enemies")
        if isinstance(enemies, dict):
            actor = _record_actor(kind, raw_id, enemies.get(raw_id))
        else:
            actor = None
    if actor is None:
        raise ValueError("effect target does not exist or is not writable")
    return actor


def _strict_int(effect: Mapping[str, Any], field: str) -> int:
    value = effect.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"effect field {field} must be an integer")
    if value <= 0:
        raise ValueError(f"effect field {field} must be positive")
    return value


def _apply_deal_damage(actor: _Actor, effect: Mapping[str, Any]) -> None:
    amount = _strict_int(effect, "amount")
    health = actor.health
    before = int(health["hp"])
    maximum = int(health["max_hp"])
    temp = health.get("temp_hp", 0)
    temp_value = int(temp) if isinstance(temp, int) and not isinstance(temp, bool) else 0
    if temp_value > 0:
        absorbed = min(temp_value, amount)
        health["temp_hp"] = temp_value - absorbed
        amount -= absorbed
    next_hp = max(0, min(maximum, before - amount))
    health["hp"] = next_hp
    if next_hp == 0 and before > 0:
        conditions = actor.conditions
        marker = "unconscious" if actor.kind in {"player", "companion"} else "defeated"
        conditions[marker] = {"source": "mechanics"}


def _apply_heal(actor: _Actor, effect: Mapping[str, Any]) -> None:
    amount = _strict_int(effect, "amount")
    health = actor.health
    before = int(health["hp"])
    maximum = int(health["max_hp"])
    next_hp = min(maximum, before + amount)
    health["hp"] = next_hp
    if before <= 0 and next_hp > 0:
        conditions = actor.conditions
        conditions.pop("unconscious", None)
        conditions.pop("stable", None)
        if isinstance(conditions.get("death_saves"), dict):
            conditions["death_saves"] = {"successes": 0, "failures": 0}


def _condition_name(effect: Mapping[str, Any]) -> str:
    name = effect.get("condition")
    if not isinstance(name, str) or name not in CONDITION_NAMES:
        raise ValueError("effect condition is not a known dnd2024 condition")
    return name


def _apply_apply_condition(actor: _Actor, effect: Mapping[str, Any]) -> None:
    condition = _condition_name(effect)
    meta: dict[str, Any] = {"source": "mechanics"}
    if "duration_rounds" in effect:
        rounds = _strict_int(effect, "duration_rounds")
        meta["turns_remaining"] = rounds
    actor.conditions[condition] = meta


def _apply_remove_condition(actor: _Actor, effect: Mapping[str, Any]) -> None:
    condition = _condition_name(effect)
    actor.conditions.pop(condition, None)


def _resource_pool(actor: _Actor, effect: Mapping[str, Any]) -> dict[str, Any]:
    resource = effect.get("resource")
    if not isinstance(resource, str) or not resource:
        raise ValueError("effect resource is missing")
    if resource == "hp" or actor.resources is None:
        raise ValueError("effect resource is not a known resource pool")
    for scope in RESOURCE_SCOPES:
        bucket = actor.resources.get(scope)
        if not isinstance(bucket, Mapping):
            continue
        pool = bucket.get(resource)
        if not isinstance(pool, dict):
            continue
        current = pool.get("current")
        maximum = pool.get("maximum")
        if isinstance(current, bool) or not isinstance(current, int):
            raise ValueError("resource pool current is invalid")
        if isinstance(maximum, bool) or not isinstance(maximum, int):
            raise ValueError("resource pool maximum is invalid")
        return pool
    raise ValueError("effect resource is not a known resource pool")


def _apply_add_resource(actor: _Actor, effect: Mapping[str, Any]) -> None:
    amount = _strict_int(effect, "amount")
    pool = _resource_pool(actor, effect)
    pool["current"] = min(int(pool["maximum"]), int(pool["current"]) + amount)


def _apply_consume_resource(actor: _Actor, effect: Mapping[str, Any]) -> None:
    amount = _strict_int(effect, "amount")
    pool = _resource_pool(actor, effect)
    pool["current"] = max(0, int(pool["current"]) - amount)


def _apply_restore_resource(actor: _Actor, effect: Mapping[str, Any]) -> None:
    _strict_int(effect, "amount")
    pool = _resource_pool(actor, effect)
    pool["current"] = int(pool["maximum"])


_APPLIERS = {
    "deal_damage": _apply_deal_damage,
    "heal": _apply_heal,
    "apply_condition": _apply_apply_condition,
    "remove_condition": _apply_remove_condition,
    "add_resource": _apply_add_resource,
    "consume_resource": _apply_consume_resource,
    "restore_resource": _apply_restore_resource,
}


def apply_dnd2024_effect(staged: Any, effect: Mapping[str, Any]) -> None:
    """Apply one validated neutral effect to ``staged`` (raises ``ValueError``)."""

    if not isinstance(effect, Mapping):
        raise ValueError("effect must be an object")
    op = effect.get("op")
    handler = _APPLIERS.get(str(op or ""))
    if handler is None:
        raise ValueError("effect op is not enabled for dnd2024")
    actor = _target_actor(staged, effect.get("target"))
    handler(actor, effect)


def dnd2024_effect_applier() -> Any:
    """Return an ``EffectApplier`` callable for the staged transaction runner."""

    def apply(staged: Any, effect: Mapping[str, Any]) -> None:
        apply_dnd2024_effect(staged, effect)

    return apply


__all__ = [
    "CONDITION_NAMES",
    "RESOURCE_SCOPES",
    "TARGET_KINDS",
    "apply_dnd2024_effect",
    "dnd2024_effect_applier",
    "dnd2024_target_resolver",
    "resolve_dnd2024_actor",
]
