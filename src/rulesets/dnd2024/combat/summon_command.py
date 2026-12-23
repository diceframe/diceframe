"""Bonus-action command over a remains summon and the 24 hour control leash.

A servant raised by *Animate Dead* / *Create Undead* is not a free actor the
moment its turn comes: the caster spends a Bonus Action within the declared
range to command every servant of that spell, and until then the servant only
takes the Dodge action (or moves and ends its turn).  This module owns that
rule on both sides of the engine:

* the capability source ``summon_command:<spell>`` (a fourth source next to
  features, spell repeats and constructs) and its row;
* the command gate on the summon's own intents, the automatic fallback and the
  locked availability rows;
* the 24 hour control deadline swept through the engine's expiry hook.

``validate_summon_control`` is called from validation for every summon intent;
it reads the record written by ``summon_remains``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.engine.modules import ruleset_runtime
from src.localization.messages import t

from ..features.models import (
    CapabilityAction,
    CapabilityCost,
    CapabilityCostView,
    CombatCapabilityView,
    FeatureCapability,
)
from .check_modes import condition_flags
from .primitives import CombatIntentError, slot_available, world_minutes
from .summoning import summon_owner_can_command, summon_owner_view

#: The ``capability_id`` namespace for a command row.
COMMAND_PREFIX = "summon_command:"
#: The one action kind a command capability runs through.
COMMAND_ACTION_KIND = "command_summon"
#: The action costs a command may charge in v1.
COMMAND_COSTS = frozenset({"bonus_action"})
#: Intents an uncommanded servant still owns.
UNCOMMANDED_INTENTS = frozenset({"dodge", "move", "end_turn"})
#: Catalog key of the command capability row's display name.
COMMAND_NAME_KEY = "rulesets.dnd2024.combat.summon_command.command_summon_name"


def _summon_records(instance: Any) -> Mapping[str, Any]:
    state = ruleset_runtime.read_state(instance)
    party = state.get("party") if isinstance(state, Mapping) else None
    summons = party.get("summons") if isinstance(party, Mapping) else None
    return summons if isinstance(summons, Mapping) else {}


def summon_command_lock(record: Any, now_minutes: int) -> str:
    """``"expired"``, ``"uncommanded"`` or ``""`` for one stored record."""

    if not isinstance(record, Mapping) or not record.get("command_cost"):
        return ""
    deadline = record.get("control_expires_at_minute")
    if (
        isinstance(deadline, int) and not isinstance(deadline, bool)
        and int(now_minutes) >= deadline
    ):
        return "expired"
    if not record.get("commanded"):
        return "uncommanded"
    return ""


def commandable_summons(instance: Any, owner_actor_id: str) -> list[dict[str, Any]]:
    """The owner's command-bearing summons, sorted by ``summon_id``."""

    rows: list[dict[str, Any]] = []
    records = _summon_records(instance)
    now = int(world_minutes(instance))
    for summon_id in sorted(records):
        record = records[summon_id]
        if not isinstance(record, Mapping):
            continue
        if not record.get("command_cost"):
            continue
        if str(record.get("owner_actor_id") or "") != str(owner_actor_id):
            continue
        deadline = record.get("control_expires_at_minute")
        if (
            isinstance(deadline, int) and not isinstance(deadline, bool)
            and now >= deadline
        ):
            continue
        effect_id = str(record.get("effect_id") or "")
        rows.append({
            "summon_id": str(summon_id),
            "actor_id": str(record.get("actor_id") or ""),
            "spell_ref": str(record.get("source_spell_ref") or f"spell:{effect_id}"),
            "effect_id": effect_id,
            "command_cost": str(record.get("command_cost") or ""),
            "command_range_ft": int(record.get("command_range_ft", 0) or 0),
            "commanded": bool(record.get("commanded")),
            "control_expires_at_minute": record.get("control_expires_at_minute"),
        })
    return rows


def declared(
    effects: Mapping[str, Mapping[str, Any]],
    actor: Mapping[str, Any],
    wanted: str,
) -> FeatureCapability | None:
    """The command capability an owner declares under ``wanted``."""

    wanted = str(wanted or "")
    if not wanted.startswith(COMMAND_PREFIX):
        return None
    spell_ref = wanted[len(COMMAND_PREFIX):]
    effect = effects.get(spell_ref.removeprefix("spell:"))
    if not isinstance(effect, Mapping):
        return None
    control = effect.get("summon_control")
    if not isinstance(control, Mapping):
        return None
    cost = str(control.get("cost") or "")
    if cost not in COMMAND_COSTS:
        return None
    owned = actor.get("commandable_summons") or ()
    if not any(
        isinstance(row, Mapping) and str(row.get("spell_ref") or "") == spell_ref
        for row in owned
    ):
        return None
    return FeatureCapability(
        id=wanted,
        feature_id=spell_ref,
        cost=CapabilityCost(slot=cost),
        requires_hostile_target=False,
        actions=(CapabilityAction(kind=COMMAND_ACTION_KIND),),
        target_kind="none",
    )


def capability_views(
    effects: Mapping[str, Mapping[str, Any]],
    spells: Any,
    actor: Mapping[str, Any],
    economy: Mapping[str, Any],
    *,
    include_unavailable: bool = False,
    language: str = "",
) -> tuple[CombatCapabilityView, ...]:
    """One command row per spell the owner has servants of."""

    if actor.get("kind") not in {"player", "companion"}:
        return ()
    spell_refs = sorted({
        str(row.get("spell_ref") or "")
        for row in actor.get("commandable_summons") or ()
        if isinstance(row, Mapping) and str(row.get("spell_ref") or "")
    })
    rows: list[CombatCapabilityView] = []
    for spell_ref in spell_refs:
        effect = effects.get(spell_ref.removeprefix("spell:"))
        if not isinstance(effect, Mapping):
            continue
        control = effect.get("summon_control")
        if not isinstance(control, Mapping):
            continue
        cost = str(control.get("cost") or "")
        if cost not in COMMAND_COSTS:
            continue
        usable = slot_available(economy, cost)
        if not usable and not include_unavailable:
            continue
        spell = spells.get(spell_ref) or {}
        rows.append(CombatCapabilityView(
            id=f"{COMMAND_PREFIX}{spell_ref}",
            feature_id=spell_ref,
            name=t(
                COMMAND_NAME_KEY, language,
                spell=str(spell.get("name") or spell_ref),
            ),
            available=usable,
            blocked_reason="" if usable else f"no {cost.replace('_', ' ')} left this turn",
            requires_hostile_target=False,
            requires_target=False,
            target_kind="none",
            costs=(CapabilityCostView(
                kind=cost, name=cost.replace("_", " "), amount=1,
                current=1 if usable else 0, maximum=1,
            ),),
        ))
    return tuple(rows)


def targets_in_range(
    engine: Any, instance: Any, combat: Mapping[str, Any], owner_id: str,
    spell_ref: str,
) -> list[Mapping[str, Any]]:
    """Live, unexpired servants of ``spell_ref`` within command range."""

    records = _summon_records(instance)
    now = int(world_minutes(instance))
    in_range: list[Mapping[str, Any]] = []
    for summon_id in sorted(records):
        record = records[summon_id]
        if not isinstance(record, Mapping) or not record.get("command_cost"):
            continue
        if str(record.get("owner_actor_id") or "") != str(owner_id):
            continue
        effect_id = str(record.get("effect_id") or "")
        source = str(record.get("source_spell_ref") or f"spell:{effect_id}")
        if source != str(spell_ref):
            continue
        deadline = record.get("control_expires_at_minute")
        if (
            isinstance(deadline, int) and not isinstance(deadline, bool)
            and now >= deadline
        ):
            continue
        actor_id = str(record.get("actor_id") or "")
        try:
            distance = int(engine._distance(combat, str(owner_id), actor_id))
        except CombatIntentError:
            continue
        if distance <= int(record.get("command_range_ft", 0) or 0):
            in_range.append(record)
    return in_range


def validate_command_summon(
    engine: Any, capability: FeatureCapability, context: Any,
) -> None:
    spell_ref = str(capability.feature_id)
    if not targets_in_range(
        engine, context.instance, context.combat, context.actor_id, spell_ref,
    ):
        raise CombatIntentError("no undead of this spell is within command range")


def command_summon_events(
    engine: Any, capability: FeatureCapability, context: Any, rng: Any,
) -> list[dict[str, Any]]:
    del rng
    spell_ref = str(capability.feature_id)
    targets = targets_in_range(
        engine, context.instance, context.combat, context.actor_id, spell_ref,
    )
    if not targets:
        raise CombatIntentError("no undead of this spell is within command range")
    effect = engine.catalog.spell_effects.get(spell_ref.removeprefix("spell:")) or {}
    control = effect.get("summon_control") if isinstance(effect, Mapping) else None
    range_ft = int(control.get("range_ft", 0) or 0) if isinstance(control, Mapping) else 0
    return [{
        "type": "dnd2024.summon.commanded",
        "actor_id": context.actor_id,
        "spell_ref": spell_ref,
        "summon_ids": [str(row.get("summon_id") or "") for row in targets],
        "range_ft": range_ft,
    }]


def validate_summon_control(
    instance: Any, combat: Any, summon_raw_id: str, intent_type: str,
) -> None:
    """Refuse intents of an uncommanded or expired servant."""

    del combat
    record = _summon_records(instance).get(str(summon_raw_id))
    status = summon_command_lock(record, int(world_minutes(instance)))
    if status == "expired" and intent_type != "end_turn":
        raise CombatIntentError("this summon's control has expired")
    if status == "uncommanded" and intent_type not in UNCOMMANDED_INTENTS:
        raise CombatIntentError("this summon has not been commanded this turn")


def forced_automatic_intent(
    engine: Any, instance: Any, combat: Any, summon_raw_id: str, base: dict[str, Any],
) -> dict[str, Any] | None:
    """The automatic pick when the servant cannot choose freely, or ``None``."""

    owner = summon_owner_view(instance, combat, summon_raw_id, engine._actor_view)
    owner_flags = (
        condition_flags(engine.catalog.conditions, owner.get("conditions") or {})
        if owner is not None else {}
    )
    if not summon_owner_can_command(owner, owner_flags):
        return {**base, "intent_id": f"{base['intent_id']}:end", "type": "end_turn"}
    record = _summon_records(instance).get(str(summon_raw_id))
    status = summon_command_lock(record, int(world_minutes(instance)))
    if status == "expired":
        return {**base, "intent_id": f"{base['intent_id']}:end", "type": "end_turn"}
    if status == "uncommanded":
        return {**base, "intent_id": f"{base['intent_id']}:dodge", "type": "dodge"}
    return None


def locked_summon_rows(
    engine: Any, instance: Any, actor_id: str, version: int,
) -> list[dict[str, Any]] | None:
    """The only rows an uncommanded or expired servant may be offered."""

    del engine
    actor_text = str(actor_id)
    if not actor_text.startswith("summon:"):
        return None
    raw_id = actor_text.removeprefix("summon:")
    record = _summon_records(instance).get(raw_id)
    status = summon_command_lock(record, int(world_minutes(instance)))
    if status not in {"expired", "uncommanded"}:
        return None
    rows: list[dict[str, Any]] = []
    if status == "uncommanded":
        rows.append({
            "type": "dodge", "label": "Dodge",
            "actor_id": str(actor_id), "expected_version": version,
        })
    rows.append({
        "type": "end_turn", "label": "End turn",
        "actor_id": str(actor_id), "expected_version": version,
    })
    return rows


def expiry_events(
    engine: Any, instance: Any, combat: Any,
) -> list[dict[str, Any]]:
    """Dismiss every servant whose 24 hour control deadline has passed."""

    del engine, combat
    now = int(world_minutes(instance))
    events: list[dict[str, Any]] = []
    records = _summon_records(instance)
    for summon_id in sorted(records):
        record = records[summon_id]
        if not isinstance(record, Mapping):
            continue
        deadline = record.get("control_expires_at_minute")
        if (
            isinstance(deadline, int) and not isinstance(deadline, bool)
            and now >= deadline
        ):
            events.append({
                "type": "dnd2024.summon.dismissed",
                "summon_id": str(summon_id),
                "reason": "control_expired",
            })
    return events


__all__ = [
    "COMMAND_ACTION_KIND",
    "COMMAND_NAME_KEY",
    "COMMAND_PREFIX",
    "capability_views",
    "command_summon_events",
    "commandable_summons",
    "declared",
    "expiry_events",
    "forced_automatic_intent",
    "locked_summon_rows",
    "summon_command_lock",
    "targets_in_range",
    "validate_command_summon",
    "validate_summon_control",
]
