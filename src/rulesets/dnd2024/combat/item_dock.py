"""Project carried item instances into activatable dock rows.

The combat dock and the exploration dock both need to know which carried item
instances may legally be activated right now: owned, declared, attuned when the
item asks for it, and holding enough charges for the activation.  Keeping the
walk in its own leaf module lets the availability mixin call it without growing
past the size ratchet.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from typing import Any

from ..character.attunement import (
    attuned_instances,
    attuned_refs,
    item_requires_attunement,
)
from ..character.item_condition import is_instance_broken
from ..character.item_targets import (
    item_definition_id,
    owned_item_instances,
    target_for_instance,
)
from ..items.activation import (
    ItemActivationError,
    activation_condition_is_active,
    activation_deactivate_declaration,
    activation_requires_held,
    activation_requires_worn,
    validate_activation_declaration,
    validate_consumable_declaration,
)
from ..items.charges import (
    ChargesError,
    charges_of,
    validate_charges_declaration,
)
from ..spells.adjudications import branch_spell_ids
from .availability_items import build_item_row
from .primitives import slot_available


def project_item_activation_rows(
    bundle: Any,
    payload: Any,
    canonical: Mapping[str, Any],
    economy: Mapping[str, Any],
    form_item_mode: Callable[[str], str],
    *,
    held_refs: Collection[str | None] | None = None,
    spell_effects: Mapping[str, Any] | None = None,
    spell_catalog: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return one dock row per carried instance the actor may activate now."""

    owned = owned_item_instances(payload, canonical)
    attuned_inst = attuned_instances(canonical)
    attuned_base = attuned_refs(canonical)
    items: list[dict[str, Any]] = []
    for entry in sorted(owned, key=lambda row: (row["item_ref"], row["instance_id"])):
        count = int(entry.get("qty", 0) or 0)
        if count < 1:
            continue
        item_ref = str(entry["item_ref"])
        instance_id = str(entry.get("instance_id") or "")
        if is_instance_broken(canonical, instance_id):
            continue
        if form_item_mode(item_ref) in {"merge", "drop"}:
            continue
        item = bundle.get("item", item_definition_id(item_ref))
        if not isinstance(item, dict):
            continue
        try:
            declaration = validate_activation_declaration(item)
            validate_consumable_declaration(item)
            maximum = validate_charges_declaration(item)
        except (ItemActivationError, ChargesError):
            continue
        if declaration is None:
            continue
        if (
            activation_requires_worn(declaration)
            and entry.get("container") not in {"equipment", "canonical"}
        ):
            continue
        item_target = target_for_instance(item_ref, instance_id)
        if held_refs is not None and activation_requires_held(declaration) and item_target not in held_refs:
            continue
        deactivate = activation_deactivate_declaration(declaration)
        active_condition = (
            activation_condition_is_active(
                canonical.get("conditions"), item_ref, declaration,
                instance_id=instance_id,
            )
            if deactivate else ""
        )
        deactivating = bool(deactivate and active_condition)
        cost = str(deactivate["cost"]) if deactivating else declaration["cost"]
        if not slot_available(economy, cost):
            continue
        if item_requires_attunement(bundle, item_ref) and not (
            instance_id in attuned_inst if instance_id else item_ref in attuned_base
        ):
            continue
        row = build_item_row(
            item=item, item_ref=item_ref, instance_id=instance_id,
            item_target=item_target,
            cost=cost, declaration=declaration, maximum=maximum,
            current=(
                charges_of(canonical, instance_id or item_ref)
                if maximum else None
            ),
            count=count, spell_effects=spell_effects or {},
            spell_catalog=spell_catalog or {},
            deactivating=deactivating, branch_spells=branch_spell_ids(bundle),
            bundle=bundle,
        )
        if row is not None:
            items.append(row)
    return items
