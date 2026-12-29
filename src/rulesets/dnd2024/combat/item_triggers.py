"""Item-carried hit-trigger options for the unified post-hit window (IT-24).

A ``weapon_riders`` row with ``charge_cost`` is not a passive property: the
printed text says the wielder *may* spend charges on a hit.  Such rows are
offered as ``source: "item"`` options inside the existing ``hit_trigger``
window, where the player picks how many charges to spend and the settlement
emits the same ``charge_roll`` / ``charge_spent`` events activation uses.

The module is a leaf: it reads the pure weapon-rider readers and the charge
helpers and never imports ``hit_triggers`` or ``hit_trigger_candidates``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..character.attunement import (
    attuned_instances,
    attuned_refs,
    item_requires_attunement,
)
from ..character.item_targets import owned_item_instances
from ..items.charges import charge_spend_events, charges_of
from ..items.errors import ItemActivationError
from ..items.weapon_riders import (
    charge_rider_dice,
    item_weapon_riders,
    rider_charge_cost,
    rider_damage_type,
    rider_matches_target,
)
from .primitives import CombatIntentError, attack_kind_matches, rider_attack_kind

ITEM_TRIGGER_PREFIX = "item:"


def _item_identity(weapon: Mapping[str, Any]) -> tuple[str, str, str] | None:
    """``(item_ref, instance_id, item_id)`` of the weapon making this attack."""

    weapon_ref = str(weapon.get("weapon_ref") or "")
    if not weapon_ref:
        return None
    item_ref = str(weapon.get("item_ref") or weapon_ref.split("@", 1)[0])
    if not item_ref.startswith(ITEM_TRIGGER_PREFIX):
        # Catalog weapons and unarmed strikes carry bare ids (for example
        # ``unarmed_strike``): no item definition, no charge state, no row.
        return None
    instance_id = str(
        weapon.get("instance_id")
        or (weapon_ref.partition("@")[2] if "@" in weapon_ref else "")
    )
    item_id = item_ref.removeprefix(ITEM_TRIGGER_PREFIX)
    if not item_id:
        return None
    return item_ref, instance_id, item_id


def item_charge_state_key(trigger_id: str) -> str:
    """Canonical ``item_state`` key (``instance_id or item_ref``) of a row."""

    body = str(trigger_id or "").removeprefix(ITEM_TRIGGER_PREFIX)
    item_id, separator, instance_id = body.partition("@")
    if separator and instance_id:
        return instance_id
    return f"item:{item_id}"


def item_charge_eligible(
    engine: Any, instance: Any, actor: Mapping[str, Any], *,
    item_ref: str, instance_id: str,
) -> bool:
    """Instance-level gate shared by preview rows and settlement.

    ``worn_effects`` aggregates ``weapon_riders`` by base item ref, so two
    copies of one charged weapon share a bucket.  That bucket must not let an
    unattuned copy borrow an attuned copy's row (attunement is per instance),
    nor let an instance that left the equipped list keep spending from a
    frozen window snapshot.  Stacked rows (``qty > 1``) stay closed: canonical
    charges live per instance and one stack cannot name one pool.
    """

    actor_id = str(actor.get("actor_id") or "")
    canonical = engine._canonical_for_actor(instance, actor_id)
    payload = engine._activation_payload(instance, actor)
    if item_requires_attunement(engine.bundle, item_ref):
        if instance_id:
            if instance_id not in attuned_instances(canonical):
                return False
        elif item_ref not in attuned_refs(canonical):
            return False
    entries = [
        entry
        for entry in owned_item_instances(payload, canonical)
        if entry.get("item_ref") == item_ref
        and (not instance_id or entry.get("instance_id") == instance_id)
    ]
    if not entries:
        return False
    if not instance_id and len(entries) > 1:
        # Two instances of one ref without an id cannot say whose charges
        # ``state_key = item_ref`` means; fail closed like the dock does.
        return False
    if any(int(entry.get("qty") or 0) > 1 for entry in entries):
        return False
    return any(
        entry.get("container") in {"equipment", "canonical"}
        for entry in entries
    )


def item_charge_remaining(
    engine: Any, instance: Any, actor: Mapping[str, Any],
    state: Any, state_key: str,
) -> int | None:
    """Charges left for one instance after earlier picks in the same window."""

    tracked = getattr(state, "item_charges", None)
    if isinstance(tracked, Mapping) and state_key in tracked:
        return int(tracked[state_key])
    canonical = engine._canonical_for_actor(
        instance, str(actor.get("actor_id") or ""),
    )
    return charges_of(canonical, state_key)


def item_hit_trigger_rows(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor: Mapping[str, Any], state: Any, *,
    weapon: Mapping[str, Any], target_id: str,
) -> list[dict[str, Any]]:
    """Available ``source: "item"`` trigger rows for the attacking weapon."""

    if actor.get("kind") not in {"player", "companion"}:
        return []
    identity = _item_identity(weapon)
    if identity is None:
        return []
    item_ref, instance_id, item_id = identity
    if not item_charge_eligible(
        engine, instance, actor, item_ref=item_ref, instance_id=instance_id,
    ):
        return []
    rows = item_weapon_riders(actor.get("worn"), weapon)
    if not rows:
        return []
    actor_id = str(actor.get("actor_id") or "")
    distance = (
        engine._distance(combat, actor_id, target_id) if target_id else None
    )
    attack_kind = rider_attack_kind(dict(weapon), distance)
    pact_weapon = bool(weapon.get("pact_weapon"))
    target = (
        engine._actor_view(instance, combat, target_id) if target_id else {}
    )
    target_kind = str(target.get("creature_type") or "").lower()
    weapon_damage_type = str(weapon.get("damage_type") or "")
    definition = engine.bundle.get("item", item_id)
    name = str(
        (definition.get("name") if isinstance(definition, Mapping) else "")
        or item_id
    )
    state_key = instance_id or item_ref
    trigger_id = f"{ITEM_TRIGGER_PREFIX}{item_id}" + (
        f"@{instance_id}" if instance_id else ""
    )
    if trigger_id in (getattr(state, "picked", None) or set()):
        return []
    offered: list[dict[str, Any]] = []
    for _owner_ref, row in rows:
        cost = rider_charge_cost(row)
        if cost is None or str(row.get("on") or "") != "hit":
            continue
        declared_kinds = row.get("attack_kinds")
        if isinstance(declared_kinds, list) and not attack_kind_matches(
            {str(value) for value in declared_kinds}, attack_kind,
            pact_weapon=pact_weapon,
        ):
            continue
        if not rider_matches_target(row, target_kind):
            continue
        damage_type = rider_damage_type(row, weapon_damage_type)
        if not damage_type:
            continue
        available = item_charge_remaining(
            engine, instance, actor, state, state_key,
        )
        if available is None or available < cost["min"]:
            continue
        offered.append({
            "trigger_id": trigger_id,
            "source": "item",
            "name": name,
            "owner": item_ref,
            "item_ref": item_ref,
            "instance_id": instance_id,
            "cost": {"slot": "", "resources": [], "timing": ""},
            "charge_cost": {
                "min": cost["min"], "max": cost["max"], "available": available,
            },
            "damage_dice": str(row.get("dice") or ""),
            "damage_types": [damage_type],
            "once_per_turn": False,
        })
    return offered


def apply_item_trigger_pick(
    engine: Any, instance: Any, actor: Mapping[str, Any],
    state: Any, pick: Mapping[str, Any],
) -> None:
    """Charge the preview budget so a later pick in the window cannot overdraw."""

    trigger_id = str(pick.get("trigger_id") or "")
    state_key = item_charge_state_key(trigger_id)
    if not hasattr(state, "item_charges"):
        return
    remaining = item_charge_remaining(engine, instance, actor, state, state_key)
    if remaining is None:
        return
    charges = pick.get("charges")
    amount = (
        charges
        if isinstance(charges, int) and not isinstance(charges, bool)
        else 0
    )
    state.item_charges[state_key] = max(0, remaining - max(0, amount))


def item_trigger_pick_settlement(
    engine: Any, instance: Any, actor: Mapping[str, Any],
    weapon: Mapping[str, Any], pick: Mapping[str, Any], *, rng: Any,
    budget: int | None = None,
) -> tuple[
    list[dict[str, Any]], dict[str, Any], dict[str, Any] | None, int,
]:
    """Settle one item pick into ``(events, rider_row, destroy, remaining)``.

    Everything is re-derived from canonical state and the attacking weapon's
    data: the pick only supplies ``trigger_id`` and the chosen ``charges``.
    ``budget`` is the remaining pool after earlier picks in the same commit
    (maintained by ``_commit_hit_trigger``); canonical state is the ceiling,
    the ledger can only tighten it.  ``remaining`` is the declared deduction
    for the caller's ledger, independent of a Use Magic Device waiver.
    """

    actor_id = str(actor.get("actor_id") or "")
    identity = _item_identity(weapon)
    if identity is None:
        raise CombatIntentError("this hit trigger item is no longer wielded")
    item_ref, instance_id, item_id = identity
    expected_id = f"{ITEM_TRIGGER_PREFIX}{item_id}" + (
        f"@{instance_id}" if instance_id else ""
    )
    if str(pick.get("trigger_id") or "") != expected_id:
        raise CombatIntentError("this hit trigger item is no longer wielded")
    if not item_charge_eligible(
        engine, instance, actor, item_ref=item_ref, instance_id=instance_id,
    ):
        raise CombatIntentError("this hit trigger item is no longer wielded")
    row = next(
        (
            candidate
            for _owner, candidate in item_weapon_riders(actor.get("worn"), weapon)
            if rider_charge_cost(candidate) is not None
            and str(candidate.get("on") or "") == "hit"
        ),
        None,
    )
    cost = rider_charge_cost(row) if isinstance(row, Mapping) else None
    if row is None or cost is None:
        raise CombatIntentError("this hit trigger item is no longer declared")
    charges = pick.get("charges")
    if isinstance(charges, bool) or not isinstance(charges, int):
        raise CombatIntentError("the selected charge count is not available")
    canonical = engine._canonical_for_actor(instance, actor_id)
    state_key = instance_id or item_ref
    current = charges_of(canonical, state_key)
    if current is None:
        raise CombatIntentError("this hit trigger item has no charge state")
    if budget is not None:
        current = min(current, max(0, int(budget)))
    if not cost["min"] <= charges <= min(cost["max"], current):
        raise CombatIntentError("the selected charge count is not available")
    damage_type = rider_damage_type(row, str(weapon.get("damage_type") or ""))
    if not damage_type:
        raise CombatIntentError("this hit trigger item has no damage type")
    try:
        dice = charge_rider_dice(str(row.get("dice") or ""), charges)
    except ItemActivationError:
        raise CombatIntentError(
            "this hit trigger item's dice are not a plain formula",
        ) from None
    spent, charge_events = charge_spend_events(
        character=engine._feature_character(actor),
        features=engine.features,
        actor_id=actor_id,
        item_ref=item_ref,
        instance_id=instance_id,
        declared=charges,
        rng=rng,
    )
    rider = {
        "feature_id": "weapon_rider",
        "owner": item_ref,
        "source_actor_id": actor_id,
        "dice": dice,
        "damage_type": damage_type,
        "once_per_turn": False,
    }
    pending: dict[str, Any] | None = None
    if spent > 0:
        definition = engine.bundle.get("item", item_id)
        if isinstance(definition, Mapping):
            pending = {
                "item": definition,
                "item_ref": item_ref,
                "instance_id": instance_id,
                "remaining": current - spent,
            }
    return charge_events, rider, pending, max(0, current - charges)
