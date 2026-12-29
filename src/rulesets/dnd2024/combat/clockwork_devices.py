"""Clockwork device capabilities for the Rock Gnome (Gnomish Lineage).

A device lives on its creator's canonical character (``clockwork_devices``),
not in combat state: it lasts eight hours across fights.  This module turns
those records into the shared capability vocabulary:

* its creator -- and, while a fight is on, any creature within touch of the
  creator -- may activate it with a Bonus Action (a narrative event carrying
  the fixed Prestidigitation function);
* only its creator may dismantle it with an action;
* the creator's own species rule projects one field-only creation capability
  (``clockwork_device_create``), which the field engine settles as a 10-minute
  activity.

Capability ids embed the device id, so every live device is its own row;
``declared_clockwork`` is the single declaration predicate for those ids,
mirroring the spell-construct source in ``spell_repeat.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.engine.modules import ruleset_runtime
from src.localization.messages import t

from ..character.clockwork import (
    clockwork_device_record,
    clockwork_function_code,
    clockwork_function_codes,
    live_clockwork_devices,
    next_clockwork_device_id,
    parse_clockwork_function,
)
from ..character.species_rules import SpeciesTraitResolver
from ..features.models import (
    CapabilityAction,
    CapabilityCost,
    CapabilityCostView,
    CombatCapabilityView,
    FeatureCapability,
)
from .primitives import CombatIntentError, slot_available, world_minutes
from .spatial import is_grid

#: Action kinds this source contributes to the shared KIND_HANDLERS registry.
CREATE_KIND = "clockwork_device_create"
ACTIVATE_KIND = "clockwork_device_activate"
DISMANTLE_KIND = "clockwork_device_dismantle"
#: Capability-id namespaces for device instances (distinct from feature ids).
ACTIVATE_PREFIX = "clockwork_device_activate:"
DISMANTLE_PREFIX = "clockwork_device_dismantle:"
#: 2024 "with a touch": the creator and any creature within this distance.
TOUCH_FT = 5
#: Single source for each device capability's id prefix, cost slot and label key.
#: Projection rows and the declaration predicate both read this table so the
#: advertised cost can never drift from what settlement actually spends.
DEVICE_CAPABILITY_MODES: dict[str, tuple[str, str, str]] = {
    ACTIVATE_KIND: (ACTIVATE_PREFIX, "bonus_action", "clockwork_device_activate"),
    DISMANTLE_KIND: (DISMANTLE_PREFIX, "action", "clockwork_device_dismantle"),
}


def function_label(code: str, language: str = "") -> str:
    """Localized display name of one device function code."""

    key = str(code).replace(":", "_")
    return t(
        f"rulesets.dnd2024.combat.engine.clockwork_function_{key}",
        language or None,
    )


def clockwork_function_options(language: str = "") -> list[dict[str, str]]:
    """Creation payload candidates: every legal Prestidigitation function."""

    return [
        {"ref": code, "name": function_label(code, language)}
        for code in clockwork_function_codes()
    ]


def _player_canonical(instance: Any, uid: str) -> Mapping[str, Any] | None:
    sheet = instance.get_character_sheet(uid)
    if isinstance(sheet, Mapping):
        canonical = sheet.get("ruleset_character")
        if isinstance(canonical, Mapping):
            return canonical
    return None


def _party_devices(instance: Any, now_minutes: int) -> list[tuple[str, dict[str, Any]]]:
    """``(owner_actor_id, device_record)`` for every live party device."""

    found: list[tuple[str, dict[str, Any]]] = []
    for uid in sorted(getattr(instance, "players", {}) or {}):
        canonical = _player_canonical(instance, str(uid))
        if canonical is None:
            continue
        for device_id, record in sorted(live_clockwork_devices(canonical, now_minutes).items()):
            found.append((f"player:{uid}", {**record, "id": device_id}))
    state = ruleset_runtime.read_state(instance) or {}
    companions = ((state.get("party") or {}).get("companions") or {})
    if isinstance(companions, Mapping):
        for companion_id, companion in sorted(companions.items()):
            if not isinstance(companion, Mapping) or not companion.get("active", True):
                continue
            canonical = companion.get("ruleset_character")
            if not isinstance(canonical, Mapping):
                continue
            for device_id, record in sorted(
                live_clockwork_devices(canonical, now_minutes).items(),
            ):
                found.append((f"companion:{companion_id}", {**record, "id": device_id}))
    return found


def _has_position(combat: Mapping[str, Any], actor_id: str) -> bool:
    if is_grid(combat):
        positions = combat.get("spatial_position")
    else:
        positions = combat.get("positions")
    return isinstance(positions, Mapping) and actor_id in positions


def _within_touch(engine: Any, combat: Mapping[str, Any], actor_id: str, owner_id: str) -> bool:
    """Whether ``actor_id`` is within 5 feet of ``owner_id`` on this map.

    Missing positions fail closed: a creature with no place on the board is
    not silently treated as touching somebody.
    """

    if not _has_position(combat, actor_id) or not _has_position(combat, owner_id):
        return False
    try:
        return int(engine._distance(dict(combat), actor_id, owner_id)) <= TOUCH_FT
    except Exception:
        return False


def clockwork_devices_in_reach(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
) -> list[dict[str, Any]]:
    """Devices one actor may touch right now, as actor-view rows.

    The owner always touches their own device.  During an active fight another
    creature must be within 5 feet of the owner (devices are carried by their
    creator: the engine has no independent object position).  Out of combat
    there is no map, so every party member is treated as able to touch it and
    the table adjudicates proximity.
    """

    now = world_minutes(instance)
    active = str(combat.get("status") or "") == "active"
    language = str(getattr(instance, "language", "") or "")
    rows: list[dict[str, Any]] = []
    for owner_id, record in _party_devices(instance, now):
        owner_is_actor = owner_id == actor_id
        if owner_is_actor:
            reachable = True
        elif active:
            reachable = _within_touch(engine, combat, actor_id, owner_id)
        else:
            reachable = True
        if not reachable:
            continue
        effect = str(record.get("effect") or "")
        option = str(record.get("option") or "")
        code = clockwork_function_code(effect, option)
        rows.append({
            "id": str(record.get("id") or ""),
            "owner_id": owner_id,
            "owner_is_actor": owner_is_actor,
            "effect": effect,
            "option": option,
            "function": code,
            "function_label": function_label(code, language),
            "source_ref": str(record.get("source_ref") or ""),
            "armor_class": int(record.get("armor_class", 0) or 0),
            "hit_points": int(record.get("hit_points", 0) or 0),
            "size": str(record.get("size") or ""),
            "created_at": record.get("created_at"),
            "expires_at": record.get("expires_at"),
        })
    return rows


def _device_entry(actor: Mapping[str, Any], device_id: str) -> Mapping[str, Any] | None:
    for entry in actor.get("clockwork_devices") or ():
        if isinstance(entry, Mapping) and str(entry.get("id") or "") == device_id:
            return entry
    return None


def _device_id_from(capability_id: str, prefix: str) -> str:
    return capability_id[len(prefix):] if capability_id.startswith(prefix) else ""


def declared_clockwork(actor: Mapping[str, Any], capability_id: str) -> FeatureCapability | None:
    """The synthesized device capability ``capability_id`` names, or ``None``.

    Activation is offered for every device in the actor's reach; dismantling
    only for the device's owner.  A forge naming an absent device (or another
    creature's device for dismantling) resolves to ``None`` and is refused by
    the shared availability gate.
    """

    wanted = str(capability_id or "")
    for kind, (prefix, slot, _key) in DEVICE_CAPABILITY_MODES.items():
        device_id = _device_id_from(wanted, prefix)
        if not device_id:
            continue
        entry = _device_entry(actor, device_id)
        if entry is None:
            return None
        if kind == DISMANTLE_KIND and not entry.get("owner_is_actor"):
            return None
        return FeatureCapability(
            id=wanted,
            feature_id=str(entry.get("source_ref") or f"clockwork_device:{device_id}"),
            cost=CapabilityCost(slot=slot),
            requires_hostile_target=False,
            actions=(CapabilityAction(kind=kind),),
        )
    return None


def clockwork_capability_table(actor: Mapping[str, Any]) -> dict[str, FeatureCapability]:
    """Synthesized device capabilities for one actor, keyed by capability id.

    Field scope classifies ``class_capability`` intents against a declaration
    table; synthesized per-device ids have to be added to it explicitly, the
    same way the field layer merges species capability declarations.
    """

    table: dict[str, FeatureCapability] = {}
    for entry in actor.get("clockwork_devices") or ():
        if not isinstance(entry, Mapping):
            continue
        device_id = str(entry.get("id") or "")
        for prefix in (ACTIVATE_PREFIX, DISMANTLE_PREFIX):
            capability = declared_clockwork(actor, f"{prefix}{device_id}")
            if capability is not None:
                table[capability.id] = capability
    return table


def clockwork_device_views(
    actor: Mapping[str, Any], economy: Mapping[str, Any],
    *, include_unavailable: bool = False, language: str = "",
) -> tuple[CombatCapabilityView, ...]:
    """One activation row per reachable device, plus a dismantle row for the owner."""

    if actor.get("kind") not in {"player", "companion"}:
        return ()
    rows: list[CombatCapabilityView] = []
    entries = actor.get("clockwork_devices") or ()
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        device_id = str(entry.get("id") or "")
        source_ref = str(entry.get("source_ref") or f"clockwork_device:{device_id}")
        label = str(entry.get("function_label") or "")
        kinds = (
            (ACTIVATE_KIND, DISMANTLE_KIND)
            if entry.get("owner_is_actor") else (ACTIVATE_KIND,)
        )
        for kind in kinds:
            prefix, slot, key = DEVICE_CAPABILITY_MODES[kind]
            usable = slot_available(economy, slot)
            if not usable and not include_unavailable:
                continue
            reason = ""
            if not usable:
                reason_key = (
                    "clockwork_device_bonus_action_spent"
                    if slot == "bonus_action"
                    else "clockwork_device_action_spent"
                )
                reason = t(f"rulesets.dnd2024.combat.engine.{reason_key}", language or None)
            rows.append(CombatCapabilityView(
                id=f"{prefix}{device_id}",
                feature_id=source_ref,
                name=t(
                    f"rulesets.dnd2024.combat.engine.{key}",
                    language or None, function=label,
                ),
                available=usable,
                blocked_reason=reason,
                requires_hostile_target=False,
                costs=(CapabilityCostView(
                    kind=slot,
                    name=slot.replace("_", " "),
                    amount=1,
                    current=1 if usable else 0,
                    maximum=1,
                ),),
                target_kind="none",
            ))
    return tuple(rows)


# ---------------------------------------------------------------------------
# Settlement helpers called by the species capability handlers
# ---------------------------------------------------------------------------


def declared_effect(
    engine: Any, character: Mapping[str, Any] | None, rule_id: str,
) -> dict[str, Any]:
    """The active ``clockwork_device`` effect of one species capability."""

    _rule, effect = SpeciesTraitResolver(engine.bundle).active_rule_effect(
        character, rule_id, "clockwork_device",
    )
    return effect


def _limit_refusal(
    character: Mapping[str, Any] | None, effect: Mapping[str, Any],
    instance: Any,
) -> str:
    limit = int(effect.get("max_devices") or 0)
    if not limit:
        return ""
    live = live_clockwork_devices(character, world_minutes(instance))
    if len(live) < limit:
        return ""
    language = str(getattr(instance, "language", "") or "")
    return t(
        "rulesets.dnd2024.combat.engine.clockwork_device_limit_reached",
        language or None,
        limit=limit,
    )


def clockwork_create_limit_reason(
    engine: Any, instance: Any, actor: Mapping[str, Any], capability_id: str,
) -> str:
    """Localized refusal when the actor already holds the maximum devices.

    Shared by the action-dock projection and creation validation/settlement so
    a full creator is never shown a create button that validation then refuses.
    An absent declaration or non-limited rule yields ``""``.
    """

    character = engine._canonical_for_actor(
        instance, str(actor.get("actor_id") or ""),
    )
    effect = declared_effect(engine, character, capability_id)
    if not effect:
        return ""
    return _limit_refusal(character, effect, instance)


def validate_create(
    engine: Any, instance: Any, actor: Mapping[str, Any], capability: FeatureCapability,
) -> str:
    language = str(getattr(instance, "language", "") or "")
    character = engine._canonical_for_actor(instance, str(actor.get("actor_id") or ""))
    effect = declared_effect(engine, character, capability.id)
    if not effect:
        return t(
            "rulesets.dnd2024.combat.engine.clockwork_device_unavailable",
            language or None,
        )
    return _limit_refusal(character, effect, instance)


def create_events(
    engine: Any, instance: Any, actor: Mapping[str, Any],
    capability: FeatureCapability, intent: Mapping[str, Any],
) -> list[dict[str, Any]]:
    language = str(getattr(instance, "language", "") or "")
    character = engine._canonical_for_actor(instance, str(actor.get("actor_id") or ""))
    effect = declared_effect(engine, character, capability.id)
    field = str(capability.payload_field or "")
    parsed = parse_clockwork_function(intent.get(field) if field else None)
    if parsed is None:
        raise CombatIntentError(t(
            "rulesets.dnd2024.combat.engine.clockwork_device_function_invalid",
            language or None,
        ))
    parsed_effect, parsed_option = parsed
    refusal = _limit_refusal(character, effect, instance)
    now = world_minutes(instance)
    if refusal:
        raise CombatIntentError(refusal)
    actor_id = str(actor.get("actor_id") or "")
    minutes = int(effect.get("minutes") or 0)
    record = clockwork_device_record(
        device_id=next_clockwork_device_id(character, actor_id),
        effect=parsed_effect,
        option=parsed_option,
        created_at=now + minutes,
        lifetime_minutes=int(effect.get("lifetime_minutes") or 0),
        armor_class=int(effect.get("armor_class") or 0),
        hit_points=int(effect.get("hit_points") or 0),
        size=str(effect.get("size") or ""),
        source_ref=str(capability.feature_id or capability.id),
    )
    event = {
        "type": "dnd2024.clockwork_device.created",
        "actor_id": actor_id,
        "device_id": record["id"],
        "effect": record["effect"],
        "option": record["option"],
        "created_at": record["created_at"],
        "expires_at": record["expires_at"],
        "armor_class": record["armor_class"],
        "hit_points": record["hit_points"],
        "size": record["size"],
        "source_ref": record["source_ref"],
        "creation_seconds": minutes * 60,
    }
    return [event]


def validate_activate(
    engine: Any, instance: Any, actor: Mapping[str, Any],
    capability: FeatureCapability,
) -> str:
    del engine
    language = str(getattr(instance, "language", "") or "")
    device_id = _device_id_from(str(capability.id or ""), ACTIVATE_PREFIX)
    if not device_id or _device_entry(actor, device_id) is None:
        return t(
            "rulesets.dnd2024.combat.engine.clockwork_device_not_in_reach",
            language or None,
        )
    return ""


def activate_events(
    engine: Any, instance: Any, actor: Mapping[str, Any],
    capability: FeatureCapability,
) -> list[dict[str, Any]]:
    del engine
    language = str(getattr(instance, "language", "") or "")
    device_id = _device_id_from(str(capability.id or ""), ACTIVATE_PREFIX)
    entry = _device_entry(actor, device_id) if device_id else None
    if entry is None:
        raise CombatIntentError(t(
            "rulesets.dnd2024.combat.engine.clockwork_device_not_in_reach",
            language or None,
        ))
    return [{
        "type": "dnd2024.clockwork_device.activated",
        "actor_id": str(actor.get("actor_id") or ""),
        "owner_id": str(entry.get("owner_id") or ""),
        "device_id": device_id,
        "effect": str(entry.get("effect") or ""),
        "option": str(entry.get("option") or ""),
        "function": str(entry.get("function") or ""),
        "source_ref": str(entry.get("source_ref") or ""),
    }]


def validate_dismantle(
    engine: Any, instance: Any, actor: Mapping[str, Any],
    capability: FeatureCapability,
) -> str:
    del engine
    language = str(getattr(instance, "language", "") or "")
    device_id = _device_id_from(str(capability.id or ""), DISMANTLE_PREFIX)
    entry = _device_entry(actor, device_id) if device_id else None
    if entry is None or not entry.get("owner_is_actor"):
        return t(
            "rulesets.dnd2024.combat.engine.clockwork_device_not_owned",
            language or None,
        )
    return ""


def dismantle_events(
    engine: Any, instance: Any, actor: Mapping[str, Any],
    capability: FeatureCapability,
) -> list[dict[str, Any]]:
    del engine
    language = str(getattr(instance, "language", "") or "")
    device_id = _device_id_from(str(capability.id or ""), DISMANTLE_PREFIX)
    entry = _device_entry(actor, device_id) if device_id else None
    if entry is None or not entry.get("owner_is_actor"):
        raise CombatIntentError(t(
            "rulesets.dnd2024.combat.engine.clockwork_device_not_owned",
            language or None,
        ))
    return [{
        "type": "dnd2024.clockwork_device.dismantled",
        "actor_id": str(actor.get("actor_id") or ""),
        "owner_id": str(entry.get("owner_id") or ""),
        "device_id": device_id,
        "reason": "dismantled",
    }]


__all__ = [
    "ACTIVATE_KIND",
    "ACTIVATE_PREFIX",
    "CREATE_KIND",
    "DEVICE_CAPABILITY_MODES",
    "DISMANTLE_KIND",
    "DISMANTLE_PREFIX",
    "TOUCH_FT",
    "activate_events",
    "clockwork_capability_table",
    "clockwork_create_limit_reason",
    "clockwork_device_views",
    "clockwork_devices_in_reach",
    "clockwork_function_options",
    "create_events",
    "declared_clockwork",
    "declared_effect",
    "dismantle_events",
    "function_label",
    "validate_activate",
    "validate_create",
    "validate_dismantle",
]
