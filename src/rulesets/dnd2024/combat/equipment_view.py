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
from .primitives import CombatIntentError


def equipment_entries(actor: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(base item_ref, addressed weapon_ref) pairs in equipment order.

    New actor views carry ``equipment_items``; hand-built or legacy views only
    carry ``equipment_refs`` and fall back to base refs without synthetic
    instance ids.
    """

    items = actor.get("equipment_items")
    entries: list[tuple[str, str]] = []
    if isinstance(items, list) and items:
        for item in items:
            if not isinstance(item, dict):
                continue
            base_ref = str(item.get("item_ref") or "")
            if not base_ref:
                continue
            entries.append((
                base_ref,
                target_for_instance(base_ref, item.get("instance_id")),
            ))
        return entries
    for raw in actor.get("equipment_refs") or []:
        ref = str(raw)
        entries.append((ref.split("@", 1)[0], ref))
    return entries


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
    for base_ref, ref in equipment_entries(actor):
        weapon_id = item_definition_id(base_ref)
        weapon = catalog.weapons.get(weapon_id)
        if isinstance(weapon, dict):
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


def worn_damage_bonus(actor: Mapping[str, Any], weapon: Mapping[str, Any]) -> int:
    """Worn-item damage bonus for the weapon in hand, keyed by item definition."""

    worn = actor.get("worn")
    bonuses = worn.get("damage_bonus") if isinstance(worn, Mapping) else None
    if not isinstance(bonuses, Mapping):
        return 0
    weapon_ref = str(weapon.get("weapon_ref") or "").split("@", 1)[0]
    return int(bonuses.get(weapon_ref, 0) or 0)
