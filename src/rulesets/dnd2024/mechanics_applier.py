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
from functools import lru_cache
from typing import Any

from src.content_modules.refs import ContentRef, ContentRefError, parse_content_ref
from src.engine.dice_rng import server_rng
from src.engine.modules import ruleset_runtime
from src.engine.player_control import is_ai_controlled, submission_block
from src.plugin_host.mechanics.effects import ACTOR_TARGET_KINDS, TargetResolver
from src.plugin_host.mechanics.transaction import MechanicsActionAdmission
from src.rulesets.dnd2024.combat.primitives import CONDITION_CODES, current_turn_slot
from src.rulesets.events import stable_batch_id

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
    sheet: dict[str, Any] | None = None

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


def _split_actor_ref(actor_ref: str) -> tuple[str, str]:
    kind, separator, raw_id = str(actor_ref or "").partition(":")
    if not separator or not raw_id:
        return "", ""
    return kind, raw_id


def _resolve_actor_ref(instance: Any, actor_ref: str) -> _Actor | None:
    kind, raw_id = _split_actor_ref(actor_ref)
    if kind not in TARGET_KINDS or not raw_id:
        return None
    try:
        ref = parse_content_ref(
            actor_ref, default_source="system:mechanics", extra_kinds=ACTOR_TARGET_KINDS,
        )
    except ContentRefError:
        return None
    return resolve_dnd2024_actor(instance, ref)


def _target_visible_to(instance: Any, target: _Actor, *, viewer_is_gm: bool) -> bool:
    if viewer_is_gm:
        return True
    # Party-side actors are always visible to a table actor; an enemy is only
    # a legitimate target while it is part of an active encounter.
    if target.kind in {"player", "companion", "summon"}:
        return True
    return _combat_block(_ruleset_state(instance)).get("status") == "active"


def dnd2024_target_resolver(
    instance: Any, *, actor_ref: str = "", viewer_is_gm: bool = False,
) -> TargetResolver:
    """Build the ``run_mechanics_action`` target resolver for ``instance``.

    A target must exist, belong to the party side or an active encounter, and
    be visible to the acting viewer; a non-GM request without a resolvable
    acting actor fails closed.
    """

    actor = _resolve_actor_ref(instance, actor_ref) if actor_ref else None

    def resolve(ref: ContentRef) -> bool:
        target = resolve_dnd2024_actor(instance, ref)
        if target is None:
            return False
        if viewer_is_gm:
            return True
        if actor is None:
            return False
        return _target_visible_to(instance, target, viewer_is_gm=False)

    return resolve


def dnd2024_entity_resolver(
    instance: Any, *, actor_ref: str = "", viewer_is_gm: bool = False,
):
    """Return a snapshot-facing entity projector for ruleset-owned actors.

    The neutral snapshot layer only knows ``instance.players`` / ``npcs``;
    combat entities (enemies, companions, summons, monsters) live in
    ``ruleset_runtime``.  This port lets the binding project them into the same
    canonical snapshot shape (name + health + active conditions) without the
    generic layer importing dnd2024 state.
    """

    _ = (actor_ref, viewer_is_gm)

    def resolve(ref: str) -> Mapping[str, Any] | None:
        actor = _resolve_actor_ref(instance, ref)
        if actor is None:
            return None
        owner = actor.conditions_owner
        raw_name = owner.get("name") if isinstance(owner, Mapping) else None
        health: dict[str, Any] = {}
        for field in ("hp", "max_hp", "temp_hp"):
            value = actor.health.get(field)
            if isinstance(value, int) and not isinstance(value, bool):
                health[field] = value
        conditions = owner.get("conditions") if isinstance(owner, Mapping) else None
        entity: dict[str, Any] = {
            "kind": actor.kind,
            "name": raw_name if isinstance(raw_name, str) else "",
            "health": health,
        }
        if isinstance(conditions, Mapping):
            entity["conditions"] = sorted(str(key) for key in conditions)
        return entity

    return resolve


def dnd2024_combat_indices(instance: Any) -> tuple[int, int]:
    """Current ``(round, turn_index)`` from the bound dnd2024 state."""

    combat = _combat_block(_ruleset_state(instance))
    raw_round = combat.get("round", 0)
    raw_turn = combat.get("turn_index", 0)
    round_index = raw_round if isinstance(raw_round, int) and not isinstance(raw_round, bool) else 0
    turn_index = raw_turn if isinstance(raw_turn, int) and not isinstance(raw_turn, bool) else 0
    return int(round_index), int(turn_index)


def _admission_rejected(code: str, detail: str) -> MechanicsActionAdmission:
    return MechanicsActionAdmission(error_code=code, error_detail=detail)


def _admit_actor_turn(
    instance: Any,
    combat: Mapping[str, Any],
    *,
    active: bool,
    actor_ref: str,
    requester_is_gm: bool,
) -> MechanicsActionAdmission:
    kind, raw_id = _split_actor_ref(actor_ref)
    if kind not in TARGET_KINDS or not raw_id:
        return _admission_rejected(
            "mechanics_actor_unavailable", "the acting actor reference is invalid",
        )
    actor = _resolve_actor_ref(instance, actor_ref)
    if actor is None:
        return _admission_rejected(
            "mechanics_actor_unavailable", "subject entity was not found",
        )
    if kind == "player" and not requester_is_gm:
        blocked = submission_block(instance, raw_id)
        if blocked:
            return _admission_rejected(blocked, "this seat is not under human control")
        if instance.is_dead(raw_id):
            return _admission_rejected("ACTOR_DECEASED", "a dead character cannot act")
    if active:
        slot = current_turn_slot(combat)
        current = str(slot.get("actor_id") or "") if isinstance(slot, Mapping) else ""
        if current != actor_ref:
            return _admission_rejected("INTENT_REJECTED", "it is not this actor's turn")
    hp = actor.health.get("hp")
    if isinstance(hp, int) and not isinstance(hp, bool) and hp <= 0:
        return _admission_rejected("ACTOR_DECEASED", "a dead or unconscious actor cannot act")
    conditions = actor.conditions_owner.get("conditions")
    if isinstance(conditions, Mapping) and (
        "dead" in conditions or "defeated" in conditions
    ):
        return _admission_rejected("ACTOR_DECEASED", "a dead actor cannot act")
    return MechanicsActionAdmission(actor_ref=actor_ref)


def dnd2024_admit_action(
    instance: Any, *, requester_id: str, requester_is_gm: bool,
) -> MechanicsActionAdmission:
    """Admission policy for ``mechanics.action`` mirroring native intents.

    * A seated player acts only as ``player:<self>``, only while that character
      holds the current combat turn, is human-controlled and alive.
    * A GM proxies the current combat actor (owned companions/enemies/summons
      and AI-hosted player characters), or, outside combat, their own seat.
    """

    state = _ruleset_state(instance)
    combat = _combat_block(state)
    active = combat.get("status") == "active"
    if requester_is_gm:
        if active:
            slot = current_turn_slot(combat)
            actor_ref = str(slot.get("actor_id") or "") if isinstance(slot, Mapping) else ""
            if not actor_ref:
                return _admission_rejected(
                    "mechanics_actor_unavailable", "combat turn state is invalid",
                )
            kind, raw_id = _split_actor_ref(actor_ref)
            if kind not in TARGET_KINDS or not raw_id:
                return _admission_rejected(
                    "mechanics_actor_unavailable", "current combat actor is invalid",
                )
            if kind == "player" and not is_ai_controlled(instance, raw_id):
                return _admission_rejected(
                    "mechanics_actor_unavailable",
                    "the GM cannot submit a mechanics action for a human-controlled character",
                )
            return _admit_actor_turn(
                instance, combat, active=True, actor_ref=actor_ref, requester_is_gm=True,
            )
        players = getattr(instance, "players", None)
        if requester_id and isinstance(players, Mapping) and requester_id in players:
            return _admit_actor_turn(
                instance, combat, active=False,
                actor_ref=f"player:{requester_id}", requester_is_gm=True,
            )
        return _admission_rejected(
            "mechanics_actor_unavailable",
            "the GM does not occupy a player seat and no combat is active",
        )
    players = getattr(instance, "players", None)
    if not requester_id or not isinstance(players, Mapping) or requester_id not in players:
        return _admission_rejected("PLAYER_NOT_IN_GAME", "the requester does not occupy a player seat")
    return _admit_actor_turn(
        instance, combat, active=active,
        actor_ref=f"player:{requester_id}", requester_is_gm=False,
    )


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
        player = players.get(raw_id)
        sheet = player.get("character_sheet") if isinstance(player, Mapping) else None
        canonical = sheet.get("ruleset_character") if isinstance(sheet, Mapping) else None
        base = _character_actor(kind, raw_id, canonical) if isinstance(canonical, Mapping) else None
        actor = (
            _Actor(
                kind=base.kind,
                raw_id=base.raw_id,
                health=base.health,
                conditions_owner=base.conditions_owner,
                resources=base.resources,
                sheet=sheet if isinstance(sheet, dict) else None,
            )
            if base is not None
            else None
        )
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
            actor = _record_actor("enemy", raw_id, enemies.get(raw_id))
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


@lru_cache(maxsize=1)
def _effect_runtime() -> Any:
    from .runtime import Dnd2024Runtime

    return Dnd2024Runtime()


def _sync_actor_display(actor: _Actor) -> None:
    if actor.sheet is not None:
        from src.rulesets.dnd2024.character.health_display import sync_health_display

        sync_health_display(actor.sheet, actor.conditions_owner)


def _apply_deal_damage(
    instance: Any, actor: _Actor, effect: Mapping[str, Any], *, runtime: Any = None,
) -> None:
    amount = _strict_int(effect, "amount")
    damage_type = str(effect.get("damage_type") or "")
    target_id = f"{actor.kind}:{actor.raw_id}"
    resolved_runtime = runtime if runtime is not None else _effect_runtime()
    engine = resolved_runtime._combat_engine(instance, locale=str(getattr(instance, "language", "") or ""))
    state = engine.read_state(instance)
    combat = state["combat"]

    if damage_type:
        # Companions and player sheets use derived defenses alongside the
        # simple lists defined on stat blocks.
        target = engine._actor_view(instance, combat, target_id)
        amount, _ = engine._resist_damage(target, amount, damage_type)
        if amount <= 0:
            return

    event = {
        "type": "resource.changed", "resource": "hp", "target_id": target_id,
        "delta": -amount, "amount": amount, "damage_type": damage_type,
        "critical": False, "source": "mechanics",
    }
    events = [event]
    casting = actor.conditions_owner.get("spellcasting") or {}
    class_magic = casting.get("class") or {}
    if combat.get("status") == "active" and (
        actor.conditions_owner.get("concentration") or class_magic.get("concentration")
        or casting.get("concentration")
    ):
        target = engine._actor_view(instance, combat, target_id)
        events += engine._concentration_events(instance, combat, target, amount, server_rng())

    version = int(state.get("version", 0) or 0)
    intent = {"intent_id": f"mechanics-damage:{version}", "type": "mechanics.damage"}
    result = resolved_runtime.apply_event_batch(instance, {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": intent["type"],
        "expected_version": version, "result_version": version + 1,
        "events": events,
    })
    if not result.get("applied"):
        raise ValueError("the ruleset could not settle mechanics damage")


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
    _sync_actor_display(actor)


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
    if condition == "dead":
        _sync_actor_display(actor)


def _apply_remove_condition(actor: _Actor, effect: Mapping[str, Any]) -> None:
    condition = _condition_name(effect)
    actor.conditions.pop(condition, None)
    if condition == "dead":
        _sync_actor_display(actor)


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
    "heal": _apply_heal,
    "apply_condition": _apply_apply_condition,
    "remove_condition": _apply_remove_condition,
    "add_resource": _apply_add_resource,
    "consume_resource": _apply_consume_resource,
    "restore_resource": _apply_restore_resource,
}


def apply_dnd2024_effect(
    staged: Any, effect: Mapping[str, Any], *, runtime: Any = None,
) -> None:
    """Apply one validated neutral effect to ``staged`` (raises ``ValueError``)."""

    if not isinstance(effect, Mapping):
        raise ValueError("effect must be an object")
    op = effect.get("op")
    if op == "deal_damage":
        _apply_deal_damage(
            staged, _target_actor(staged, effect.get("target")), effect, runtime=runtime,
        )
        return
    handler = _APPLIERS.get(str(op or ""))
    if handler is None:
        raise ValueError("effect op is not enabled for dnd2024")
    actor = _target_actor(staged, effect.get("target"))
    handler(actor, effect)


def dnd2024_effect_applier(runtime: Any = None) -> Any:
    """Return an ``EffectApplier`` callable for the staged transaction runner."""

    def apply(staged: Any, effect: Mapping[str, Any]) -> None:
        apply_dnd2024_effect(staged, effect, runtime=runtime)

    return apply


__all__ = [
    "CONDITION_NAMES",
    "RESOURCE_SCOPES",
    "TARGET_KINDS",
    "apply_dnd2024_effect",
    "dnd2024_admit_action",
    "dnd2024_combat_indices",
    "dnd2024_effect_applier",
    "dnd2024_entity_resolver",
    "dnd2024_target_resolver",
    "resolve_dnd2024_actor",
]
