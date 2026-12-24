"""Equipment-list projections for the combat actor view.

The actor view carries two equipment shapes: ``equipment_items`` (one entry per
owned instance, the authority for weapons and the bond) and the derived
``equipment_refs`` list kept for older readers.  This module owns the single
reading order of those shapes, the opening-grip derivation and the lookup of a
declared attack against the per-instance profiles.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ..character.item_targets import (
    ItemTargetError,
    item_definition_id,
    resolve_item_target_in,
    target_for_instance,
)
from ..items.composition import (
    is_enchantment_layer,
    resolve_item,
    resolve_weapon_profile,
)
from .primitives import CombatIntentError


def equipment_details(actor: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Equipped instances in equipment order, keeping the layer/base pair.

    New actor views carry ``equipment_items``; hand-built or legacy views only
    carry ``equipment_refs`` and fall back to base refs without synthetic
    instance ids (and without a base item).
    """

    items = actor.get("equipment_items")
    entries: list[dict[str, Any]] = []
    if isinstance(items, list) and items:
        for item in items:
            if not isinstance(item, dict):
                continue
            base_ref = str(item.get("item_ref") or "")
            if not base_ref:
                continue
            entries.append({
                "item_ref": base_ref,
                "base_item_ref": str(item.get("base_item_ref") or ""),
                "instance_id": item.get("instance_id"),
                "weapon_ref": target_for_instance(base_ref, item.get("instance_id")),
            })
        return entries
    for raw in actor.get("equipment_refs") or []:
        ref = str(raw)
        entries.append({
            "item_ref": ref.split("@", 1)[0],
            "base_item_ref": "",
            "instance_id": ref.split("@", 1)[1] if "@" in ref else None,
            "weapon_ref": ref,
        })
    return entries


def equipment_entries(actor: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(base item_ref, addressed weapon_ref) pairs in equipment order."""

    return [
        (str(entry["item_ref"]), str(entry["weapon_ref"]))
        for entry in equipment_details(actor)
    ]


def equipped_base_ref(actor: Mapping[str, Any], ref: str) -> str:
    """The ``base_item_ref`` an equipped weapon ref names, or ``""``.

    An addressed target matches its own instance; a bare ref matches the one
    equipped instance of that item ref and falls back to any instance's base
    when several share the ref (they can only share it with different bases,
    in which case the caller should have addressed the instance).
    """

    raw = str(ref or "")
    base, _, instance = raw.partition("@")
    items = actor.get("equipment_items")
    if not isinstance(items, list):
        return ""
    fallback = ""
    for item in items:
        if not isinstance(item, Mapping):
            continue
        if str(item.get("item_ref") or "") != base:
            continue
        base_item = str(item.get("base_item_ref") or "")
        if not base_item:
            continue
        if instance and str(item.get("instance_id") or "") == instance:
            return base_item
        if not instance:
            fallback = fallback or base_item
    return fallback


def weapon_identity(
    actor: Mapping[str, Any], bundle: Any, ref: Any,
) -> str:
    """Definition id naming the weapon a carried ref is.

    A plain weapon keeps its own definition id.  A generic enchantment layer
    answers for its base item: ``Weapon +1`` on a shortsword and the same
    layer on a scimitar are two different weapons even though both refs carry
    the layer's definition id.  A layer with no usable base keeps its layer id
    (the profile lookup already rejects it as a weapon).
    """

    raw = str(ref or "")
    resolved = resolve_item(bundle, raw, equipped_base_ref(actor, raw))
    base_ref = str((resolved or {}).get("base_item_ref") or "")
    if base_ref:
        base_id = item_definition_id(base_ref)
        if base_id:
            return base_id
    return item_definition_id(raw)


def weapon_profile_inputs(
    actor: Mapping[str, Any], bundle: Any, weapons: Mapping[str, Any],
) -> list[tuple[str, str, Any, str, Mapping[str, Any], str]]:
    """Equipped weapon instances as (ref, item_ref, instance_id, id, profile, name).

    A generic enchantment layer borrows its base weapon's profile and the
    composite display name; its own ref stays the instance identity so grips,
    swaps and worn bonuses keep addressing the same item.
    """

    rows: list[tuple[str, str, Any, str, Mapping[str, Any], str]] = []
    for detail in equipment_details(actor):
        item_ref = str(detail["item_ref"])
        weapon_ref = str(detail["weapon_ref"])
        base_item_ref = detail.get("base_item_ref")
        profile = resolve_weapon_profile(bundle, weapons, item_ref, base_item_ref)
        if not isinstance(profile, Mapping):
            continue
        item_id = item_definition_id(item_ref)
        definition = bundle.get("item", item_id) or {}
        if is_enchantment_layer(definition):
            resolved = resolve_item(bundle, item_ref, base_item_ref) or {}
            weapon_id = item_definition_id(resolved.get("base_item_ref")) or item_id
            name = str(resolved.get("name") or "")
        else:
            weapon_id = item_id
            name = str(definition.get("name") or "")
        rows.append((
            weapon_ref, item_ref, detail.get("instance_id"), weapon_id, profile,
            name or str(profile.get("name") or weapon_id),
        ))
    return rows


def default_hands(
    actor: Mapping[str, Any],
    catalog: Any,
    bundle: Any,
    hand_exception: Callable[[Mapping[str, Any], Mapping[str, Any]], bool],
) -> dict[str, Any]:
    """Derive the opening grip from the equipment list.

    ``equipment`` is a loadout, not a pose: it says what the character
    carries by default.  This derivation is what turns it into two hands,
    once per encounter, and only a declared swap may change it afterwards.
    A two-handed weapon wins both hands; otherwise one-handed weapons fill
    the right hand first, and shields take whatever hand is left.
    """

    two_handed: str = ""
    one_handed: list[str] = []
    shields: list[str] = []
    for detail in equipment_details(actor):
        base_ref = str(detail["item_ref"])
        ref = str(detail["weapon_ref"])
        weapon_id = item_definition_id(base_ref)
        weapon = resolve_weapon_profile(
            bundle, catalog.weapons, base_ref, detail.get("base_item_ref"),
        )
        if isinstance(weapon, Mapping):
            if weapon.get("two_handed") and not hand_exception(actor, weapon):
                two_handed = two_handed or ref
            else:
                one_handed.append(ref)
            continue
        item = bundle.get("item", weapon_id) or {}
        if item.get("item_type") == "shield":
            shields.append(ref)
    if two_handed:
        if shields:
            # 盾牌是绑在手臂上的：戴着盾就不可能把两只手都交给双手武器。
            # 这种"实际握不住"的姿势要如实表达出来，让校验拒绝，而不是
            # 在投影里把盾悄悄摘掉。
            return {"left": shields[0], "right": two_handed}
        return {"left": two_handed, "right": two_handed}
    hands: dict[str, Any] = {"left": None, "right": None}
    for ref in one_handed:
        if hands["right"] is None:
            hands["right"] = ref
        elif hands["left"] is None:
            hands["left"] = ref
        else:
            break
    for ref in shields:
        if hands["left"] is None:
            hands["left"] = ref
        elif hands["right"] is None:
            hands["right"] = ref
    return hands


def declared_attack_profile(
    profiles: Sequence[Mapping[str, Any]], weapon_ref: str,
) -> Mapping[str, Any] | None:
    """Pick the one attack profile a declared ``weapon_ref`` names.

    An addressed target matches exactly.  A bare ref resolves only when it
    names one owned weapon instance; two same-looking weapons raise
    :class:`CombatIntentError` instead of picking the first one.
    """

    for item in profiles:
        if str(item.get("weapon_ref") or "") == weapon_ref:
            return item
    if not weapon_ref.startswith("item:"):
        return None
    candidates = [item for item in profiles if not item.get("unarmed")]
    try:
        resolved = resolve_item_target_in(
            [
                {
                    "instance_id": item.get("instance_id"),
                    "item_ref": str(item.get("item_ref") or ""),
                }
                for item in candidates
            ],
            weapon_ref,
        )
    except ItemTargetError as exc:
        raise CombatIntentError(str(exc)) from None
    if resolved is None:
        return None
    for item in candidates:
        if (
            str(item.get("instance_id") or "") == str(resolved.get("instance_id") or "")
            and str(item.get("item_ref") or "") == str(resolved.get("item_ref") or "")
        ):
            return item
    return None


def _worn_weapon_bonus(
    actor: Mapping[str, Any], weapon: Mapping[str, Any],
    item_field: str, scope_field: str,
) -> int:
    """Worn bonus for one attack: ``this_weapon`` by item ref + scoped by identity."""

    worn = actor.get("worn")
    if not isinstance(worn, Mapping):
        return 0
    total = 0
    bonuses = worn.get(item_field)
    if isinstance(bonuses, Mapping):
        weapon_ref = str(weapon.get("weapon_ref") or "").split("@", 1)[0]
        total += int(bonuses.get(weapon_ref, 0) or 0)
    scoped = worn.get(scope_field)
    weapon_id = str(weapon.get("id") or "")
    if isinstance(scoped, Mapping) and weapon_id:
        total += int(scoped.get(weapon_id, 0) or 0)
    return total


def worn_attack_bonus(actor: Mapping[str, Any], weapon: Mapping[str, Any]) -> int:
    """Worn-item attack bonus for the weapon in hand (this_weapon or scoped)."""

    return _worn_weapon_bonus(actor, weapon, "attack_bonus", "weapon_attack_bonus")


def worn_damage_bonus(actor: Mapping[str, Any], weapon: Mapping[str, Any]) -> int:
    """Worn-item damage bonus for the weapon in hand (this_weapon or scoped)."""

    return _worn_weapon_bonus(actor, weapon, "damage_bonus", "weapon_damage_bonus")


def worn_grants_weapon_proficiency(
    actor: Mapping[str, Any], weapon: Mapping[str, Any],
) -> bool:
    """Whether worn items grant proficiency with this weapon's identity."""

    worn = actor.get("worn")
    granted = worn.get("weapon_proficiency") if isinstance(worn, Mapping) else None
    weapon_id = str(weapon.get("id") or "")
    return bool(weapon_id) and isinstance(granted, Mapping) and weapon_id in granted
