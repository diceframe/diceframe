"""The ``form`` spell mode's target rule and settlement (S0-MV S4).

One module owns both halves of one rule: what a Polymorph cast may accept as a
target, and what events a failed save produces.  The shape table decides
*whether* a spell changes shape (``ModeShape.form_target``); nothing in the
validation or resolution path compares a mode name.

Why only party targets: an enemy's stat block is rebuilt on ``combat.start``
and has no container for temporary Hit Points or a composed character panel, so
shaping it would silently drop half the spell.  Refusing it is the fail-closed
answer until that container exists, not an oversight.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..forms import FormStateError, cr_value, polymorph_state
from .primitives import CombatIntentError


def _target_level(target: dict[str, Any]) -> int:
    """The level a Polymorph target can reach a form's CR ceiling from.

    Player canonical characters carry ``build.level``; companions in the party
    ledger may only carry ``build.class_levels``.  Missing both reads as level
    0, which keeps the CR ceiling closed instead of guessing.
    """

    build = target.get("build")
    build = build if isinstance(build, dict) else {}
    level = build.get("level")
    if isinstance(level, int) and not isinstance(level, bool):
        return max(0, level)
    total = 0
    for row in build.get("class_levels") or []:
        if isinstance(row, dict):
            total += max(0, int(row.get("level", 0) or 0))
    return total


# Intent reading (``payload`` is the parameter name on purpose: the coupling
# audit flags any ``intent.get(...)`` read; structure helpers take ``payload``
# — same seam as ``teleport.has_teleport_passengers``).


def carries_form_ref(payload: Mapping[str, Any]) -> bool:
    """Whether a cast names a form at all; ``form_ref: null`` is "no form"."""

    return isinstance(payload, Mapping) and payload.get("form_ref") is not None


def validate_form_target(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    target_id: str, effect: dict[str, Any], payload: Mapping[str, Any],
) -> None:
    """Refuse a form target the engine cannot shape, before any cost is paid."""

    side = str(actor.get("side") or "")
    target = engine._actor_view(instance, combat, target_id)
    if str(target.get("side") or "") != side or str(target.get("kind") or "") not in {
        "player", "companion",
    }:
        raise CombatIntentError("polymorph cannot target an enemy actor yet")
    if "dead" in (target.get("conditions") or {}):
        raise CombatIntentError("a dead creature cannot shape-shift")
    form_ref = str(payload.get("form_ref") or "")
    if not form_ref:
        raise CombatIntentError("polymorph requires a form_ref")
    entry = engine._catalog_entry(form_ref)
    if entry is None:
        raise CombatIntentError(f"unknown form reference: {form_ref!r}")
    allowed_type = str(effect.get("form_creature_type") or "")
    if str(entry.get("creature_type") or "") != allowed_type:
        raise CombatIntentError(f"the chosen form is not a {allowed_type}")
    level = _target_level(target)
    if cr_value(str(entry.get("cr") or "0")) > level:
        raise CombatIntentError(
            f"a level {level} target cannot take a CR {entry.get('cr')} form"
        )


def form_cast_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    actor_id: str, target_id: str, payload: Mapping[str, Any],
    effect: dict[str, Any], spell: dict[str, Any], slot_level: int, plan: Any,
) -> list[dict[str, Any]]:
    """Settle one failed save: grant the form's temporary HP, then the form.

    The duration is resolved through ``engine._duration_for`` so Extended Spell
    and the spell's own "up to 1 hour" ceiling cannot drift apart.  A form the
    target already has ends first (``reshaped``) rather than being overwritten:
    an overwrite would silently refresh the clock for free.
    """

    form_ref = str(payload.get("form_ref") or "")
    entry = engine._catalog_entry(form_ref)
    if entry is None:  # pragma: no cover - validation guards this
        raise CombatIntentError(f"unknown form reference: {form_ref!r}")
    resolved = engine._duration_for(effect, spell, slot_level, plan)
    try:
        state = polymorph_state(
            entry,
            source_actor_id=actor_id,
            source_spell_ref=str(payload.get("spell_ref") or ""),
            duration_hours=int(resolved.hours),
            ends_on_temp_hp=bool(effect.get("form_ends_on_temp_hp")),
            assumed_at_turn=int(combat.get("round", 0) or 0),
            assumed_at_minute=int(engine._logical_minutes(instance)),
        )
    except FormStateError as exc:
        raise CombatIntentError(str(exc)) from None
    events: list[dict[str, Any]] = []
    character = engine._canonical_for_actor(instance, target_id)
    forms = character.get("forms")
    active = forms.get("active") if isinstance(forms, dict) else None
    if isinstance(active, dict):
        events.append({
            "type": "dnd2024.form.reverted", "actor_id": target_id,
            "reason": "reshaped",
        })
    events.extend([
        # 临时 HP 走既有 resource.changed（keep-max 由 reducer 决定）；形态的
        # HP 是这次变形给的那份，之后归零即触发 `temp_hp_zero` 退出。
        {"type": "resource.changed", "target_id": target_id,
         "resource": "temp_hp", "amount": max(0, int(entry.get("hp", 0) or 0))},
        {"type": "dnd2024.form.assumed", "actor_id": target_id,
         "form": state.as_payload()},
    ])
    return events
