"""D&D 2024 bridge between combat decision points and generic turn control.

Only ordinary enemy turns (explicit actor kind ``enemy``) participate in the
encounter control plane. Player seats keep ``player_control`` ownership, and
unmigrated windows (pending decisions, legendary windows) are never gated by
normal-turn sessions. Pure projections never write ``instance.modules``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from src.engine import decision_control as dc
from src.engine import turn_control as generic_tc
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.primitives import CombatIntentError, actor_kind

_K_TYPE = "type"
_K_ACTOR = "actor_id"
_K_SESSION = "session_id"
_K_REVISION = "combat_revision"
_K_EPOCH = "controller_epoch"

_WINDOW_INTENT_TYPES = frozenset({
    "decision.resolve", "legendary_action", "legendary_action.skip",
})


class TurnControlRefusal(CombatIntentError):
    """Normal-turn control fence refusal carrying a stable machine code."""


def encounter_scope_id(instance: Any) -> str:
    combat = ruleset_runtime.read_state(instance).get("combat") or {}
    explicit = str(combat.get("encounter_instance_id") or "")
    if explicit:
        return explicit
    for row in ruleset_runtime.event_ledger(instance):
        if isinstance(row, Mapping) and str(row.get("intent_type") or "") == "combat.start":
            return str(row.get("batch_id") or "")
    return ""


def is_managed_enemy_actor(instance: Any, actor_ref: str) -> bool:
    """Explicit enemy-kind membership check (not ``not actor_ref.startswith(player)``)."""

    kind, raw_id = actor_kind(str(actor_ref or ""))
    if kind != "enemy" or not raw_id:
        return False
    combat = ruleset_runtime.read_state(instance).get("combat") or {}
    return raw_id in (combat.get("enemies") or {})


def _combat_read(instance: Any) -> dict[str, Any]:
    return ruleset_runtime.read_state(instance).get("combat") or {}


def _stable_normal_point(engine: Any, combat: Mapping[str, Any]) -> bool:
    if combat.get("status") != "active":
        return False
    if combat.get("pending_decisions") or combat.get("legendary_window"):
        return False
    try:
        engine._current_actor(dict(combat))
    except CombatIntentError:
        return False
    return True


def _version_of(instance: Any) -> int:
    return int(ruleset_runtime.read_state(instance).get("version", 0) or 0)


def _mode_fingerprint(parts: Mapping[str, Any]) -> str:
    raw = json.dumps(dict(parts), sort_keys=True, ensure_ascii=True)
    return "tc1:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _choice_summary(
    engine: Any, instance: Any, actor_id: str, version: int,
) -> dict[str, Any]:
    # available_intents keys its GM branch off gm_uid; querying with the enemy
    # actor id returns the non-GM communication-only view.  Query as the host
    # GM and keep rows belonging to this normal turn (excludes combat.message
    # and combat.end, which carry no actor_id).
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    options = engine.available_intents(instance, gm_uid) if gm_uid else []
    rows = sorted(
        json.dumps(
            {
                k: row.get(k)
                for k in (
                    "type", "actor_id", "target_id", "weapon_ref", "attack_id",
                    "spell_ref", "slot_level",
                )
                if k in row
            },
            sort_keys=True,
            ensure_ascii=True,
        )
        for row in options
        if isinstance(row, Mapping) and row.get(_K_ACTOR) == actor_id
    )
    digest = hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()
    scope = encounter_scope_id(instance)
    return {
        "id": f"{scope}:{actor_id}:{version}:{digest[:12]}",
        "digest": digest,
        "count": len(rows),
    }


def sync_instance(instance: Any, engine: Any) -> None:
    """Materialise or reconcile the waiting session on the given instance."""

    scope = encounter_scope_id(instance)
    if not scope or generic_tc.read_entry(instance, scope) is None:
        return
    combat = _combat_read(instance)
    if combat.get("status") != "active":
        current_actor = ""
        stable = False
        managed = False
        generic_tc.sync_waiting_session(
            instance,
            scope_id=scope,
            current_actor_ref="",
            stable_normal_point=False,
            managed_actor=False,
            combat_revision=_version_of(instance),
            legal_choice_set={"id": f"{scope}:ended", "digest": "0" * 64, "count": 0},
            decision_ref="dnd2024.actor_turn",
        )
        return
    try:
        current_actor = str(engine._current_actor(combat))
    except CombatIntentError:
        return
    stable = _stable_normal_point(engine, combat)
    managed = is_managed_enemy_actor(instance, current_actor)
    version = _version_of(instance)
    summary = (
        _choice_summary(engine, instance, current_actor, version)
        if (stable and managed)
        else {"id": f"{scope}:{version}:inactive", "digest": "0" * 64, "count": 0}
    )
    generic_tc.sync_waiting_session(
        instance,
        scope_id=scope,
        current_actor_ref=current_actor,
        stable_normal_point=stable,
        managed_actor=managed,
        combat_revision=version,
        legal_choice_set=summary,
        decision_ref="dnd2024.actor_turn",
    )


def controlled_actor_context(
    instance: Any, engine: Any, *,
    viewer_is_authorized: bool,
    outcome_receipt: Any = None,
) -> dict[str, Any]:
    scope = encounter_scope_id(instance)
    combat = _combat_read(instance)
    try:
        current_actor = str(engine._current_actor(combat))
    except CombatIntentError:
        current_actor = ""
    stable = _stable_normal_point(engine, combat)
    managed = is_managed_enemy_actor(instance, current_actor) if current_actor else False
    return generic_tc.controlled_actor_context(
        instance,
        scope_id=scope,
        current_actor_ref=current_actor,
        combat_revision=_version_of(instance),
        stable_normal_point=stable,
        managed_actor=managed,
        viewer_is_authorized=viewer_is_authorized is True,
        outcome_receipt=outcome_receipt,
    )


def _require_b01_mode(mode: str) -> None:
    if mode not in {"human", "rules_auto"}:
        raise CombatIntentError(
            "mode is not enabled in the B01 basic turn stage", code="mode_not_supported",
        )


def configure_enemy_mode(
    instance: Any, engine: Any, *, actor_ref: str, mode: str,
) -> dict[str, Any]:
    """Explicit test-fixture / admin entry point to set an enemy's control mode."""

    _require_b01_mode(mode)
    if not is_managed_enemy_actor(instance, actor_ref):
        raise CombatIntentError("actor is not an encounter enemy", code="actor_domain_violation")
    scope = encounter_scope_id(instance)
    if not scope:
        raise CombatIntentError("no active encounter", code="no_active_encounter")
    generic_tc.configure_actor_mode(
        instance,
        scope_id=scope,
        actor_ref=actor_ref,
        mode=mode,
        run_id=str(getattr(instance, "run_id", "") or ""),
        config_fingerprint=_mode_fingerprint({"scope": scope, "actor": actor_ref, "mode": mode}),
    )
    sync_instance(instance, engine)
    return controlled_actor_context(instance, engine, viewer_is_authorized=True)


def set_encounter_default_mode(
    instance: Any, engine: Any, *, mode: str,
) -> dict[str, Any]:
    _require_b01_mode(mode)
    scope = encounter_scope_id(instance)
    if not scope:
        raise CombatIntentError("no active encounter", code="no_active_encounter")
    generic_tc.set_default_mode(
        instance,
        scope_id=scope,
        mode=mode,
        run_id=str(getattr(instance, "run_id", "") or ""),
        config_fingerprint=_mode_fingerprint({"scope": scope, "default": mode}),
    )
    sync_instance(instance, engine)
    return controlled_actor_context(instance, engine, viewer_is_authorized=True)


def takeover_enemy(
    instance: Any, engine: Any, *, actor_ref: str, mode: str = "human",
) -> dict[str, Any]:
    """Temporary decision-point takeover (B01 supports human/rules_auto only)."""

    _require_b01_mode(mode)
    if not is_managed_enemy_actor(instance, actor_ref):
        raise CombatIntentError("actor is not an encounter enemy", code="actor_domain_violation")
    scope = encounter_scope_id(instance)
    generic_tc.takeover_actor(
        instance, scope_id=scope, actor_ref=actor_ref, mode=mode,
    )
    sync_instance(instance, engine)
    return controlled_actor_context(instance, engine, viewer_is_authorized=True)


def after_batch(engine: Any, instance: Any) -> None:
    """Post-apply hook on the applied instance (staged during transactions)."""

    sync_instance(instance, engine)


def guard_automatic_intent(
    engine: Any, instance: Any, intent: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Stop the server automatic ladder before a ``human``-mode enemy normal turn."""

    if not isinstance(intent, Mapping):
        return None
    result = dict(intent)
    if str(result.get(_K_TYPE) or "") in _WINDOW_INTENT_TYPES:
        return result
    scope = encounter_scope_id(instance)
    if not scope:
        return result
    try:
        entry = generic_tc.read_entry(instance, scope)
        if entry is None:
            return result
        combat = _combat_read(instance)
        if not _stable_normal_point(engine, combat):
            return result
        current_actor = str(engine._current_actor(combat))
        actor_id = str(result.get(_K_ACTOR) or "")
        if (
            actor_id
            and actor_id == current_actor
            and is_managed_enemy_actor(instance, actor_id)
            and dc.effective_mode(entry["control"], actor_id) == "human"
        ):
            return None
        return result
    except CombatIntentError:
        return result
    except dc.DecisionContractError:
        # Broken persisted control state: fail closed (pause ladder, never blind-act).
        return None


def check_normal_turn_intent(
    engine: Any, instance: Any, intent: Mapping[str, Any],
    combat: Mapping[str, Any], current_version: int,
) -> None:
    """Fence ordinary turn intents on connected ``human`` decision points only."""

    scope = encounter_scope_id(instance)
    if not scope:
        return
    try:
        entry = generic_tc.read_entry(instance, scope)
        if entry is None:
            return
        if not _stable_normal_point(engine, combat):
            return
        current_actor = str(engine._current_actor(dict(combat)))
        control = entry["control"]
        active = control.get("active_session")
        current_kind = actor_kind(current_actor)[0]
        current_human = (
            current_kind == "enemy"
            and is_managed_enemy_actor(instance, current_actor)
            and dc.effective_mode(control, current_actor) == "human"
        )
        active_for_current = (
            isinstance(active, Mapping)
            and active.get("actor_ref") == current_actor
            and active.get("state") in dc.ACTIVE_STATES
        )
        # An explicitly presented session token must also be live and matching,
        # so a closed pre-takeover session can never be replayed on a released turn.
        session_presented = intent.get(_K_SESSION) is not None
        if not (current_human or active_for_current or session_presented):
            return
        generic_tc.assert_session_fences(
            entry,
            actor_id=str(intent.get(_K_ACTOR) or ""),
            current_actor_id=current_actor,
            session_id=intent.get(_K_SESSION),
            combat_revision=intent.get(_K_REVISION),
            controller_epoch=intent.get(_K_EPOCH),
            current_revision=int(current_version),
        )
    except CombatIntentError:
        # _current_actor refused an unreadable order: leave mechanics validation.
        return
    except dc.DecisionContractError as exc:
        raise TurnControlRefusal(str(exc), code=exc.code or "invalid_control_state") from exc
