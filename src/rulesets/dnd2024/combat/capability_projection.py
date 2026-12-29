"""Projection of one class capability into a dock action.

Combat and the field (out-of-combat) engine must offer the same capability
row: the same cost, target question, payload choices and runtime preconditions.
The old code built the row inline in ``availability.py``; keeping the builder
here gives both entry points one implementation without making either engine
re-derive the declaration.

The builder returns ``None`` when a runtime precondition has already closed
the capability (no active form, no owned zone, no payload candidate).  Callers
skip those rows instead of offering a button the validator would refuse.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.rulesets.dnd2024.character.species_rules import (
    BREATH_WEAPON_SHAPE_AREAS,
    SpeciesTraitResolver,
)


def _shape_payload(engine: Any, actor: dict[str, Any], capability: Any) -> dict[str, Any] | None:
    """S5 species breath shape candidates come from the active rule's shapes."""

    profile = SpeciesTraitResolver(engine.bundle).breath_weapon_profile(
        engine._feature_character(actor), str(capability.id),
    )
    options = list((profile or {}).get("shapes") or [])
    if not options:
        return None
    return {
        "kind": "shape",
        "field": "shape",
        "options": options,
        "shapes": {
            option: deepcopy(dict(BREATH_WEAPON_SHAPE_AREAS[option]))
            for option in options
            if option in BREATH_WEAPON_SHAPE_AREAS
        },
    }


def project_capability_action(
    engine: Any,
    capability: Any,
    *,
    instance: Any,
    combat: dict[str, Any],
    actor: dict[str, Any],
    actor_id: str,
    version: int,
    include_self: bool = False,
) -> dict[str, Any] | None:
    """Build one dock entry from a capability view owned by ``engine``."""

    entry = capability.to_dict()
    entry.update({
        "type": "class_capability",
        "actor_id": actor_id,
        "expected_version": version,
    })
    if capability.requires_hostile_target or capability.requires_target:
        entry["targets"] = engine._capability_targets(
            capability, instance, combat, actor_id, include_self=include_self,
        )
    declared = engine._declared_capability(actor, capability.id)
    if declared is not None:
        # 上限检查读工程模块自带的 kind 常量，不再在投射层写具体特性名字面量。
        from .clockwork_devices import CREATE_KIND, clockwork_create_limit_reason

        if any(action.kind == CREATE_KIND for action in declared.actions):
            if clockwork_create_limit_reason(engine, instance, actor, capability.id):
                return None
        if declared.requires_active_form and not str(actor.get("form_ref") or ""):
            return None
        if (
            declared.requires_zone_kind
            and not engine._owns_zone_kind(
                combat, actor_id, declared.requires_zone_kind,
            )
        ):
            return None
        if declared.payload_kind:
            payload = (
                _shape_payload(engine, actor, declared)
                if declared.payload_kind == "shape"
                else engine._capability_payload(declared, instance, actor)
            )
            if payload is None:
                # No candidate means the price cannot be paid: unlearned form,
                # empty slots or exhausted uses all leave nothing to pick.
                return None
            entry["payload"] = payload
        if declared.target_kind in {"position", "teleport"}:
            # A construct row measures its reach from the construct's own place
            # (`origin_anchor_ft`) and carries that reach on the row itself.
            entry["origin_limit_ft"] = declared.origin_limit_ft or capability.origin_limit_ft
            if declared.origin_move_limit_ft:
                entry["origin_move_limit_ft"] = declared.origin_move_limit_ft
            if capability.origin_anchor_ft is not None:
                entry["origin_anchor_ft"] = capability.origin_anchor_ft
        if declared.requires_active_form:
            entry["requires_active_form"] = True
    return entry


__all__ = ["project_capability_action"]
