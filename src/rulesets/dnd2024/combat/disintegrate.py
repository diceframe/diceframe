"""Disintegration dust marker, item dusting and revival-ban refusal (GAP-68).

Pure leaf module.  When ``disintegrate`` damage reduces a creature from positive
HP to 0 HP, the creature and its nonmagical worn/carried items turn to gray dust
and can be revived only by a True Resurrection spell or by Wish itself (not by
a lower-level spell duplicated via Wish).

Mechanics notes:
- Dusting is emitted from ``_ability_rule_damage_events`` when ``spell_ref``
  is ``disintegrate``, after ``on_reduced_to_0`` settlement and using the
  final predicted HP ledger (so ``hp_floor`` rules that kept the target above
  0 prevent dusting).  It is reduced after the
  damage events in the same batch; the reducer also refuses to dust any actor
  whose HP is currently above 0 (held reaction damage stays intact).
- Dust leaves no ordinary humanoid corpse (no ``remains.corpse``), no death-save
  track, and no normal equipment list for mundane items.  Surviving magic items
  (``rarity != "none"`` or an enchantment layer) stay on the sheet.
- ``revival_forbidden`` lives on canonical ``ruleset_character`` so it survives
  combat and out-of-combat state transitions.  Every ``character.revived``
  clears it, which is how GM-mediated Wish resurrection restores the creature.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.events import EventBatchError

from ..character.attunement import clear_attunement_on_death
from ..character.book_of_shadows import clear_book_of_shadows
from ..character.pact_weapon import clear_pact_weapon
from ..items.composition import is_enchantment_layer, resolve_item
from ..spells.feat_spells import concentration_holder
from .attachments import release_attachments
from .primitives import actor_kind as _actor_kind
from .reducer_common import remove_concentration_conditions
from .reducer_summons import dismiss_owned
from .revive_window import death_condition
from .swallows import mark_swallows_down

DISINTEGRATED_EVENT = "dnd2024.character.disintegrated"
DISINTEGRATE_BARE_ID = "disintegrate"
REVIVAL_FORBIDDEN_KEY = "revival_forbidden"
REVIVE_BAN_SOURCE = "spell:disintegrate"
REVIVAL_FORBIDDEN_CODE = "revival_forbidden"
REVIVAL_FORBIDDEN_ERROR = (
    "the target was disintegrated and can only be revived by True Resurrection "
    "or a Wish spell"
)
DISINTEGRATE_ALLOWED_SPELLS: tuple[str, ...] = ("spell:true_resurrection",)

_EVENT_FIELDS = frozenset({"type", "actor_id", "source"})


def revival_forbidden_refusal(
    canonical: Any, spell_ref: str = "",
) -> tuple[str, str] | None:
    """Refuse revival of a disintegrated target unless ``spell_ref`` is allowed.

    An empty ``spell_ref`` (callers whose branch is exclusively an ordinary
    revival spell) is never in the True Resurrection allowlist.
    """

    if not isinstance(canonical, Mapping):
        return None
    ban = canonical.get(REVIVAL_FORBIDDEN_KEY)
    if not isinstance(ban, Mapping):
        return None
    ref = str(spell_ref or "").strip()
    if ref and not ref.startswith("spell:"):
        ref = f"spell:{ref}"
    allowed = {str(item) for item in (ban.get("allowed_spells") or ())}
    if ref and ref in allowed:
        return None
    return REVIVAL_FORBIDDEN_CODE, REVIVAL_FORBIDDEN_ERROR


def disintegration_cast_events(
    spell_ref: str,
    rule_damage_events: list[dict[str, Any]],
    hp_before: Mapping[str, int],
    hp_after: Mapping[str, int],
) -> list[dict[str, Any]]:
    """Emit dusting events for targets this ``disintegrate`` cast reduced to 0 HP.

    ``hp_after`` must be the post-ability-rule predicted HP ledger so a creature
    kept at 1 HP by a ``hp_floor`` save is not marked disintegrated.  Order in
    the output batch is after the damage and saving-revival events.
    """

    bare = str(spell_ref or "").removeprefix("spell:")
    if bare != DISINTEGRATE_BARE_ID:
        return []
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for event in rule_damage_events:
        if not isinstance(event, dict) or event.get("type") != "resource.changed":
            continue
        if str(event.get("resource") or "hp") != "hp" or event.get("healing"):
            continue
        if int(event.get("delta", 0) or 0) >= 0:
            continue
        target_id = str(event.get("target_id") or "")
        if not target_id or target_id in seen:
            continue
        seen.add(target_id)
        if int(hp_before.get(target_id, 0) or 0) <= 0:
            continue
        if target_id not in hp_after or int(hp_after.get(target_id, 0) or 0) > 0:
            continue
        out.append({
            "type": DISINTEGRATED_EVENT,
            "actor_id": target_id,
            "source": REVIVE_BAN_SOURCE,
        })
    return out


def _ban_record() -> dict[str, Any]:
    return {
        "source": REVIVE_BAN_SOURCE,
        "allowed_spells": list(DISINTEGRATE_ALLOWED_SPELLS),
    }


def is_disintegrated(character: Mapping[str, Any]) -> bool:
    conditions = character.get("conditions")
    dead = conditions.get("dead") if isinstance(conditions, Mapping) else None
    return (
        isinstance(dead, Mapping)
        and dead.get("source") == REVIVE_BAN_SOURCE
        and REVIVAL_FORBIDDEN_KEY in character
    )


def reduce_disintegrated(
    snapshot: dict[str, Any], event: Mapping[str, Any], *,
    conditions_of: Any = None,
) -> None:
    """Apply immediate dust-death state on canonical snapshot (idempotent)."""

    unknown = sorted(set(event) - _EVENT_FIELDS)
    if unknown:
        raise EventBatchError(f"unknown {DISINTEGRATED_EVENT} field: {unknown[0]}")
    actor_id = str(event.get("actor_id") or "")
    if not actor_id:
        raise EventBatchError(f"{DISINTEGRATED_EVENT} requires actor_id")
    kind, raw_id = _actor_kind(actor_id)
    combat = snapshot["ruleset_state"].get("combat")
    combat_dict = combat if isinstance(combat, dict) else {}

    if kind == "enemy":
        enemy = (combat_dict.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, dict):
            raise EventBatchError("disintegrated enemy must exist in combat")
        if int(enemy.get("hp", 0) or 0) > 0:
            return
        enemy["hp"] = 0
        enemy.setdefault("conditions", {})["defeated"] = {"source": REVIVE_BAN_SOURCE}
        enemy[REVIVAL_FORBIDDEN_KEY] = _ban_record()
        return

    if kind != "player" or raw_id not in snapshot["characters"]:
        raise EventBatchError("disintegrated actor must be an existing player")
    character = snapshot["characters"][raw_id]
    resources = character.setdefault("resources", {})
    # Fail-safe: if damage was held by a reaction window or HP recovered above
    # 0 earlier in this batch, the creature was not reduced to 0 HP.
    if int(resources.get("hp", 0) or 0) > 0:
        return
    conditions = character.setdefault("conditions", {})
    if is_disintegrated(character):
        return
    resources["hp"] = 0
    for code in ("unconscious", "death_saves", "stable"):
        conditions.pop(code, None)
    conditions["dead"] = death_condition(snapshot, REVIVE_BAN_SOURCE)
    character[REVIVAL_FORBIDDEN_KEY] = _ban_record()

    clear_attunement_on_death(character)
    clear_pact_weapon(character)
    clear_book_of_shadows(character)
    concentration_holder(character).pop("concentration", None)
    if combat_dict:
        for zone_id, zone in list((combat_dict.get("zones") or {}).items()):
            if str((zone or {}).get("caster_id") or "") == actor_id and (zone or {}).get("concentration"):
                (combat_dict.get("zones") or {}).pop(zone_id, None)
        remove_concentration_conditions(snapshot, combat_dict, actor_id)
        dismiss_owned(snapshot, combat_dict, actor_id, "caster_death")
        release_attachments(combat_dict, actor_id)
        if conditions_of is not None:
            mark_swallows_down(snapshot, combat_dict, actor_id, conditions_of)


def is_magic_item_row(bundle: Any, row: Any) -> bool:
    """Whether a live inventory/equipment row is a magic item.

    Official rule: magic items declare ``rarity != "none"`` (see
    ``items/activation.py``); an enchantment layer is magic even when merged
    with a mundane base, and merged resolution covers generic ``+1`` layers.
    Rows not in the catalog without a rarity are mundane custom gear.
    """

    if not isinstance(row, Mapping):
        return False
    rarity = row.get("rarity")
    if isinstance(rarity, str) and rarity:
        return rarity != "none"
    if bundle is None:
        return False
    ref = str(row.get("item_ref") or "")
    base_ref = row.get("base_item_ref")
    if ref and base_ref:
        resolved = resolve_item(bundle, ref, base_ref)
        if isinstance(resolved, Mapping):
            merged_rarity = resolved.get("rarity")
            if isinstance(merged_rarity, str) and merged_rarity:
                return merged_rarity != "none"
    item_id = ref.split(":", 1)[-1] if ref else ""
    definition = bundle.get("item", item_id) if item_id else None
    if not isinstance(definition, Mapping):
        return False
    if is_enchantment_layer(definition):
        return True
    def_rarity = definition.get("rarity")
    return isinstance(def_rarity, str) and def_rarity != "none"


def strip_nonmagical_items(sheet: dict[str, Any], bundle: Any) -> list[str]:
    """Remove all nonmagical rows from live ``inventory`` and ``equipment``.

    Returns the bare ``item_ref`` list of removed rows for audit callers.
    Non-dict rows and non-item metadata are preserved untouched.
    """

    removed: list[str] = []
    for container in ("inventory", "equipment"):
        rows = sheet.get(container)
        if not isinstance(rows, list):
            continue
        kept: list[Any] = []
        for row in rows:
            if not isinstance(row, Mapping):
                kept.append(row)
                continue
            if is_magic_item_row(bundle, row):
                kept.append(row)
            else:
                ref = str(row.get("item_ref") or "")
                if ref:
                    removed.append(ref)
        sheet[container] = kept
    return removed


__all__ = [
    "DISINTEGRATED_EVENT",
    "DISINTEGRATE_ALLOWED_SPELLS",
    "REVIVAL_FORBIDDEN_CODE",
    "REVIVAL_FORBIDDEN_ERROR",
    "REVIVAL_FORBIDDEN_KEY",
    "disintegration_cast_events",
    "is_disintegrated",
    "is_magic_item_row",
    "reduce_disintegrated",
    "revival_forbidden_refusal",
    "strip_nonmagical_items",
]
