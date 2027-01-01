"""D&D 2024 ``OutcomeReceipt`` derivation and turn continuation projection (B03).

Receipt references are B02's atomic ``receipt_ref`` (the applied batch id, also
stored on the closed session row and idempotency ledger). Receipt bodies and
TurnContext views are **derived projections**: they are never persisted into
``instance.modules`` or character sheets. Historical receipt fields come
exclusively from the stored event ledger batch (caller-supplied ``batch`` dicts
are only used to locate ``batch_id``; their events are never trusted over the
ledger). Live fields sit under ``state`` and always project current authority.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from typing import Any

from src.engine import decision_control as dc
from src.engine import turn_control as generic_tc
from src.engine.modules import ruleset_runtime
from src.engine.turn_continuation import evaluate_plan_continuation
from src.rulesets.dnd2024.combat.check_modes import condition_flags
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.turn_control import (
    controlled_actor_context as bridge_controlled_actor_context,
    encounter_scope_id,
    is_managed_enemy_actor,
    legal_turn_choices,
)

RECEIPT_SCHEMA_VERSION = 1

_CHECK_ATTACK = "attack"
_EV_CHECK = "check.resolved"
_EV_RESOURCE = "resource.changed"
_EV_COND_APPLIED = "condition.applied"
_EV_COND_REMOVED = "condition.removed"
_EV_POS = "dnd2024.position.changed"
_EV_PENDING = "dnd2024.decision.pending"
_EV_REACTION_SPENT = "dnd2024.reaction.spent"
_EV_SUBMITTED = "intent.submitted"
_EV_TURN_ADV = "dnd2024.turn.advanced"
_HP_RESOURCE = "hp"

_SPENT_COPY_KEYS = (
    "actor_id", "target_id", "resource", "resource_id", "amount",
    "attacks_per_action", "weapon_ref", "slot_level", "item_ref", "item_id",
)
_POS_COPY_KEYS = ("distance", "target_cell", "movement_cost", "forced")

# Mechanics keys matched when deciding whether an unexecuted step still has a
# concrete legal choice in the current server-validated turn choice list.
_MATCH_KEYS = frozenset({
    "type", "actor_id", "target_id", "target_ids", "weapon_ref", "attack_id",
    "spell_ref", "slot_level", "distance", "target_cell", "direction_deg",
    "area_origin", "capability_id",
})


def _stable_point(engine: Any, combat: Mapping[str, Any]) -> bool:
    if combat.get("status") != "active":
        return False
    if combat.get("pending_decisions") or combat.get("legendary_window"):
        return False
    try:
        engine._current_actor(dict(combat))
    except CombatIntentError:
        return False
    return True


def _current_actor(engine: Any, combat: Mapping[str, Any]) -> str:
    try:
        return str(engine._current_actor(dict(combat)))
    except CombatIntentError:
        return ""


def _extract_ledger_row(
    instance: Any, receipt_ref: str,
) -> tuple[int, Mapping[str, Any]] | None:
    if not receipt_ref:
        return None
    for index, row in enumerate(ruleset_runtime.event_ledger(instance)):
        if isinstance(row, Mapping) and str(row.get("batch_id") or "") == receipt_ref:
            return index, row
    return None


def extract_batch_facts(
    batch: Mapping[str, Any], *,
    segment_index: int = 0,
    decision_ref: str = "",
) -> dict[str, Any]:
    """Pure historical extraction from a batch's real event list (no I/O)."""

    events = [ev for ev in (batch.get("events") or []) if isinstance(ev, Mapping)]
    actor_id = ""
    intent_type = str(batch.get("intent_type") or "")
    targets: set[str] = set()
    checks: list[dict[str, Any]] = []
    damage: list[dict[str, Any]] = []
    healing: list[dict[str, Any]] = []
    conditions: list[dict[str, Any]] = []
    spent: list[dict[str, Any]] = []
    positions: list[dict[str, Any]] = []
    windows: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []

    for ev in events:
        ev_type = str(ev.get("type") or "")
        if ev_type == _EV_SUBMITTED:
            if not actor_id and ev.get("actor_id"):
                actor_id = str(ev["actor_id"])
            if not intent_type and ev.get("intent_type"):
                intent_type = str(ev["intent_type"])
        if (
            not actor_id
            and ev.get("actor_id")
            and ev_type not in {_EV_PENDING}
        ):
            actor_id = str(ev["actor_id"])
        if ev_type == _EV_TURN_ADV and not actor_id and ev.get("previous_actor_id"):
            actor_id = str(ev["previous_actor_id"])

        if ev_type == _EV_CHECK:
            tid = str(ev.get("target_id") or "")
            if tid:
                targets.add(tid)
            checks.append({
                "kind": str(ev.get("kind") or ""),
                "actor_id": ev.get("actor_id"),
                "target_id": ev.get("target_id"),
                "natural": ev.get("natural"),
                "modifier": ev.get("modifier"),
                "total": ev.get("total"),
                "target_number": ev.get("target"),
                "success": bool(ev.get("success")),
                "critical": bool(ev.get("critical")),
            })
        elif ev_type == _EV_RESOURCE and str(ev.get("resource") or "") == _HP_RESOURCE:
            tid = str(ev.get("target_id") or "")
            if tid:
                targets.add(tid)
            try:
                delta = int(ev.get("delta") or 0)
            except (TypeError, ValueError):
                delta = 0
            if delta < 0 and not ev.get("healing"):
                damage.append({
                    "target_id": ev.get("target_id"),
                    "source_actor_id": ev.get("source_actor_id"),
                    "amount": ev.get("amount", -delta),
                    "delta": delta,
                    "damage_type": ev.get("damage_type"),
                    "critical": bool(ev.get("critical")),
                })
            elif delta > 0 or ev.get("healing"):
                healing.append({
                    "target_id": ev.get("target_id"),
                    "source_actor_id": ev.get("source_actor_id"),
                    "amount": ev.get("amount", delta),
                    "delta": delta,
                })
        elif ev_type in {_EV_COND_APPLIED, _EV_COND_REMOVED}:
            tid = str(ev.get("target_id") or ev.get("actor_id") or "")
            if tid:
                targets.add(tid)
            conditions.append({
                "change": "applied" if ev_type == _EV_COND_APPLIED else "removed",
                "target_id": ev.get("target_id") or ev.get("actor_id"),
                "condition": str(ev.get("condition") or ""),
            })
        elif ev_type.endswith(".spent") or ev_type.endswith(".consumed"):
            entry: dict[str, Any] = {"type": ev_type}
            for key in _SPENT_COPY_KEYS:
                if ev.get(key) is not None:
                    entry[key] = deepcopy(ev[key])
            spent.append(entry)
        elif ev_type == _EV_POS:
            row: dict[str, Any] = {"actor_id": ev.get("actor_id")}
            for key in _POS_COPY_KEYS:
                if ev.get(key) is not None:
                    row[key] = deepcopy(ev[key])
            positions.append(row)
        elif ev_type == _EV_PENDING:
            windows.append({
                "type": "decision_window",
                "decision_id": ev.get("decision_id"),
                "kind": ev.get("kind"),
                "assigned_to": ev.get("assigned_to"),
                "threat_actor_ids": list(ev.get("threat_actor_ids") or []),
            })
        elif ev_type == _EV_REACTION_SPENT:
            windows.append({
                "type": "reaction_spent",
                "actor_id": ev.get("actor_id"),
            })

    for check in checks:
        if check["kind"] == _CHECK_ATTACK:
            observations.append({
                "type": "attack_observed",
                "actor_id": check["actor_id"],
                "target_id": check["target_id"],
                "hit": check["success"],
                "critical": check["critical"],
            })
    for dmg in damage:
        observations.append({
            "type": "damage_observed",
            "target_id": dmg["target_id"],
            "damage_type": dmg["damage_type"],
            "amount": dmg["amount"],
        })
    for window in windows:
        if window.get("decision_id") is not None:
            observations.append({
                "type": "window_opened",
                "window_kind": window.get("kind"),
                "decision_id": window["decision_id"],
            })

    batch_id = str(batch.get("batch_id") or "")
    return {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "receipt_ref": batch_id,
        "batch_id": batch_id,
        "segment_index": int(segment_index),
        "decision_ref": str(decision_ref or batch.get("intent_id") or ""),
        "intent_id": str(batch.get("intent_id") or ""),
        "intent_type": intent_type,
        "actor_id": actor_id,
        "revision": int(batch.get("result_version") or 0),
        "ledger_confirmed": False,
        "segment": {
            "type": intent_type,
            "actor_id": actor_id,
            "target_ids": sorted(targets),
        },
        "checks": checks,
        "damage": damage,
        "healing": healing,
        "conditions": conditions,
        "resources_spent": spent,
        "positions": positions,
        "visible_reactions": windows,
        "observations": observations,
    }


def _visible_reaction_actor_ids(facts: Mapping[str, Any]) -> set[str]:
    ids: set[str] = set()
    for entry in facts.get("visible_reactions") or []:
        for ref in entry.get("threat_actor_ids") or []:
            ids.add(str(ref))
        if entry.get("actor_id"):
            ids.add(str(entry["actor_id"]))
    return ids


def _target_states_for(
    instance: Any,
    engine: Any,
    combat: Mapping[str, Any],
    target_ids: Sequence[str],
    facts: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    registry = getattr(getattr(engine, "catalog", None), "conditions", {}) or {}
    moved_ids = {
        str(row.get("actor_id")) for row in facts.get("positions") or []
        if row.get("actor_id")
    }
    reaction_ids = _visible_reaction_actor_ids(facts)
    out: dict[str, dict[str, Any]] = {}
    for tid in sorted({str(t) for t in target_ids if t}):
        view = engine._actor_view(instance, dict(combat), tid)
        conds = dict(view.get("conditions") or {})
        flags = (
            condition_flags(registry, conds)
            if registry else {
                "incapacitated": "unconscious" in conds or "incapacitated" in conds,
            }
        )
        try:
            hp = int(view.get("hp") or 0)
            max_hp = int(view.get("max_hp") or 0)
        except (TypeError, ValueError):
            hp, max_hp = 0, 0
        dead = "dead" in conds or bool(view.get("dead"))
        down = hp <= 0 or "defeated" in conds or dead
        try:
            position: Any = deepcopy(engine._position(combat, tid))
        except (AttributeError, KeyError, TypeError):
            position = deepcopy(view.get("position"))
        out[tid] = {
            "actor_id": tid,
            "hp": hp,
            "max_hp": max_hp,
            "position": position,
            "conditions": sorted(str(key) for key in conds),
            "dead": dead,
            "down": down,
            "incapacitated": bool(flags.get("incapacitated")),
            "moved": tid in moved_ids,
            "visible_reaction": tid in reaction_ids,
        }
    return out


def _safe_control(instance: Any, scope: str) -> dict[str, Any] | None:
    try:
        return generic_tc.read_control(instance, scope) if scope else None
    except dc.DecisionContractError:
        return None


def _safe_entry(instance: Any, scope: str) -> dict[str, Any] | None:
    try:
        return generic_tc.read_entry(instance, scope) if scope else None
    except dc.DecisionContractError:
        return None


def _next_human_decision(
    instance: Any, scope: str,
) -> dict[str, Any] | None:
    control = _safe_control(instance, scope)
    active = control.get("active_session") if isinstance(control, Mapping) else None
    if not isinstance(active, Mapping):
        return None
    if (
        active.get("state") not in dc.AWAITING_HUMAN_STATES
        or active.get("controller_mode") != "human"
    ):
        return None
    return {
        "session_id": str(active.get("session_id") or ""),
        "actor_ref": str(active.get("actor_ref") or ""),
        "state": str(active.get("state") or ""),
    }


def _safe_legal_choices(
    instance: Any, engine: Any, stable: bool, current_actor: str,
) -> list[dict[str, Any]]:
    if not (stable and current_actor and is_managed_enemy_actor(instance, current_actor)):
        return []
    try:
        return legal_turn_choices(instance, engine)
    except dc.DecisionContractError:
        # Broken control fences cannot certify candidates; still derive facts.
        return []


def _step_fits_choice(step: Mapping[str, Any], choice: Mapping[str, Any]) -> bool:
    fields = [
        (key, step[key]) for key in _MATCH_KEYS
        if key in step and step[key] is not None
    ]
    return bool(fields) and all(choice.get(key) == value for key, value in fields)


def _make_step_issue(
    target_states: Mapping[str, Mapping[str, Any]],
    legal_choices: Sequence[Mapping[str, Any]],
) -> Callable[[Mapping[str, Any]], str | None]:
    def _issue(step: Mapping[str, Any]) -> str | None:
        if not str(step.get("type") or ""):
            return "choice_not_legal"
        tid_raw = step.get("target_id")
        if tid_raw is not None and str(tid_raw):
            ts = target_states.get(str(tid_raw))
            if ts is not None:
                if ts.get("dead"):
                    return "target_dead"
                if ts.get("incapacitated") or ts.get("down"):
                    return "target_incapacitated"
        for choice in legal_choices:
            if _step_fits_choice(step, choice):
                return None
        return "choice_not_legal"

    return _issue


def _plan_target_ids(plan: Mapping[str, Any]) -> list[str]:
    ids: list[str] = []
    for key in ("preferred_target", "target_id"):
        if plan.get(key):
            ids.append(str(plan[key]))
    for step in plan.get("remaining_steps") or []:
        if isinstance(step, Mapping) and step.get("target_id"):
            ids.append(str(step["target_id"]))
    return ids


def _recent_closed_segments(
    instance: Any, actor_ref: str = "",
) -> list[dict[str, Any]]:
    scope = encounter_scope_id(instance)
    control = _safe_control(instance, scope)
    recent = control.get("recent_sessions") if isinstance(control, Mapping) else []
    out: list[dict[str, Any]] = []
    for row in recent or []:
        if not isinstance(row, Mapping) or not row.get("receipt_ref"):
            continue
        if actor_ref and str(row.get("actor_ref") or "") != actor_ref:
            continue
        out.append({
            "receipt_ref": str(row["receipt_ref"]),
            "session_id": str(row.get("session_id") or ""),
        })
    return out


def build_outcome_receipt(
    instance: Any,
    engine: Any,
    batch: Mapping[str, Any],
    *,
    decision_ref: str = "",
    segment_index: int = 0,
    ledger_confirmed: bool = False,
    plan: Mapping[str, Any] | None = None,
    replan_callback: Callable[[dict[str, Any]], Any] | None = None,
    completed_segments: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble one OutcomeReceipt from real batch facts plus live projection."""

    facts = extract_batch_facts(
        batch, segment_index=segment_index, decision_ref=decision_ref,
    )
    facts["ledger_confirmed"] = bool(ledger_confirmed)
    state_all = ruleset_runtime.read_state(instance)
    combat = state_all.get("combat") or {}
    version = int(state_all.get("version", 0) or 0)
    scope = encounter_scope_id(instance)
    current_actor = _current_actor(engine, combat) if engine is not None else ""
    stable = _stable_point(engine, combat) if engine is not None else False

    legal_choices: list[dict[str, Any]] = (
        _safe_legal_choices(instance, engine, stable, current_actor)
        if engine is not None else []
    )

    pending_raw = combat.get("pending_decisions") or []
    open_windows = [
        {"decision_id": str(d.get("decision_id") or ""), "kind": str(d.get("kind") or "")}
        for d in pending_raw if isinstance(d, Mapping)
    ] if isinstance(pending_raw, list) else []

    target_ids = list(facts["segment"]["target_ids"])
    if isinstance(plan, Mapping):
        target_ids.extend(_plan_target_ids(plan))
    target_states = (
        _target_states_for(instance, engine, combat, target_ids, facts)
        if engine is not None else {}
    )

    state = {
        "combat_revision": version,
        "segment_revision": int(facts["revision"]),
        "current_actor_ref": current_actor,
        "remaining_resources": deepcopy(combat.get("economy") or {}),
        "open_windows": open_windows,
        "legendary_window": bool(combat.get("legendary_window")),
        "stable_normal_point": bool(stable),
        "target_states": target_states,
        "legal_choices": legal_choices,
        "next_decision": _next_human_decision(instance, scope),
    }
    receipt: dict[str, Any] = {
        **facts,
        "state": state,
        "plan_status": None,
        "invalidation_reasons": [],
    }

    if isinstance(plan, Mapping):
        plan_actor = str(plan.get("actor_ref") or facts["actor_id"] or current_actor)
        if completed_segments is not None:
            completed = [dict(seg) for seg in completed_segments]
        else:
            completed = _recent_closed_segments(instance, plan_actor)
            if not completed and facts["receipt_ref"]:
                completed = [{"receipt_ref": facts["receipt_ref"]}]
        cont = evaluate_plan_continuation(
            actor_ref=plan_actor,
            current_actor_ref=current_actor,
            stable_normal_point=stable,
            open_window=bool(open_windows or combat.get("legendary_window")),
            remaining_steps=list(plan.get("remaining_steps") or []),
            completed_segments=completed,
            receipt={"receipt_ref": facts["receipt_ref"], "revision": facts["revision"]},
            step_issue=_make_step_issue(target_states, legal_choices),
            legal_choices=legal_choices,
            combat_revision=version,
            replan_callback=replan_callback,
        )
        receipt["plan_status"] = cont["plan_status"]
        receipt["invalidation_reasons"] = cont["invalidation_reasons"]
    return receipt


def receipt_for_ref(
    instance: Any,
    engine: Any,
    receipt_ref: str,
    *,
    decision_ref: str | None = None,
    plan: Mapping[str, Any] | None = None,
    replan_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any] | None:
    """Rebuild a receipt from the authoritative event ledger (pure read).

    Returns ``None`` for an unknown or empty ``receipt_ref`` rather than
    fabricating a result. Rebuilding the same ref never writes state.
    """

    if not isinstance(receipt_ref, str) or not receipt_ref:
        return None
    found = _extract_ledger_row(instance, receipt_ref)
    if found is None:
        return None
    index, row = found
    # Historical body must depend only on immutable ledger data, never on the
    # bounded recent-session archive (which can evict or be damaged).
    resolved_ref = decision_ref if decision_ref is not None else str(row.get("intent_id") or "")
    row_actor = _segment_actor_of(row)
    closed_rows = _recent_closed_segments(instance, row_actor) if row_actor else []
    completed = [
        {"receipt_ref": item["receipt_ref"], "session_id": item["session_id"]}
        for item in closed_rows
    ]
    return build_outcome_receipt(
        instance, engine, row,
        decision_ref=str(resolved_ref or ""),
        segment_index=index,
        ledger_confirmed=True,
        plan=plan,
        replan_callback=replan_callback,
        completed_segments=completed,
    )


def _segment_actor_of(row: Mapping[str, Any]) -> str:
    for ev in row.get("events") or []:
        if isinstance(ev, Mapping) and str(ev.get("type") or "") == _EV_SUBMITTED:
            if ev.get("actor_id"):
                return str(ev["actor_id"])
    return ""


def latest_receipt_for_actor(
    instance: Any,
    engine: Any,
    actor_ref: str,
    *,
    viewer_is_authorized: bool = True,
) -> dict[str, Any] | None:
    """Latest closed-session receipt for ``actor_ref`` (None if unauthorized)."""

    if viewer_is_authorized is not True or not actor_ref:
        return None
    closed = _recent_closed_segments(instance, actor_ref)
    if not closed:
        return None
    return receipt_for_ref(instance, engine, closed[-1]["receipt_ref"])


def controlled_context_view(
    instance: Any,
    engine: Any,
    *,
    viewer_is_authorized: bool,
) -> dict[str, Any]:
    """B04-ready ControlledActorContext with derived ``outcome_receipt`` wired."""

    if viewer_is_authorized is not True:
        return bridge_controlled_actor_context(
            instance, engine, viewer_is_authorized=False, outcome_receipt=None,
        )
    combat = ruleset_runtime.read_state(instance).get("combat") or {}
    current_actor = _current_actor(engine, combat)
    receipt = (
        latest_receipt_for_actor(instance, engine, current_actor)
        if current_actor else None
    )
    return bridge_controlled_actor_context(
        instance, engine, viewer_is_authorized=True, outcome_receipt=receipt,
    )


def turn_context_projection(
    instance: Any,
    engine: Any,
    *,
    plan: Mapping[str, Any] | None = None,
    completed_receipt_refs: Sequence[str] | None = None,
    viewer_is_authorized: bool = True,
    replan_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Derived ``TurnContext`` view for one turn (never persisted)."""

    state_all = ruleset_runtime.read_state(instance)
    combat = state_all.get("combat") or {}
    version = int(state_all.get("version", 0) or 0)
    scope = encounter_scope_id(instance)
    current_actor = _current_actor(engine, combat)
    stable = _stable_point(engine, combat)
    plan_actor = (
        str(plan.get("actor_ref") or current_actor)
        if isinstance(plan, Mapping) else current_actor
    )
    authorized = viewer_is_authorized is True

    if completed_receipt_refs is not None:
        refs = [str(ref) for ref in completed_receipt_refs if ref]
    else:
        refs = [
            row["receipt_ref"]
            for row in _recent_closed_segments(instance, plan_actor)
        ]

    ledger_index: dict[str, tuple[int, Mapping[str, Any]]] = {}
    for index, row in enumerate(ruleset_runtime.event_ledger(instance)):
        if isinstance(row, Mapping):
            ledger_index[str(row.get("batch_id") or "")] = (index, row)

    completed_segments: list[dict[str, Any]] = []
    for ref in refs:
        found = ledger_index.get(ref)
        if found is not None:
            index, row = found
            completed_segments.append({
                "receipt_ref": ref,
                "segment_index": index,
                "intent_type": str(row.get("intent_type") or ""),
            })

    latest_ref = refs[-1] if refs else ""
    if latest_ref and authorized:
        latest_receipt = receipt_for_ref(instance, engine, latest_ref)
    elif authorized:
        latest_receipt = latest_receipt_for_actor(instance, engine, current_actor)
    else:
        latest_receipt = None

    legal_choices = _safe_legal_choices(instance, engine, stable, current_actor)

    pending_raw = combat.get("pending_decisions") or []
    open_windows = [
        {"decision_id": str(d.get("decision_id") or ""), "kind": str(d.get("kind") or "")}
        for d in pending_raw if isinstance(d, Mapping)
    ] if isinstance(pending_raw, list) else []

    plan_status: str | None = None
    invalidation_reasons: list[str] = []
    remaining_steps: list[dict[str, Any]] = []
    replan_performed = False

    if isinstance(plan, Mapping):
        remaining_steps_in = [
            dict(step) for step in (plan.get("remaining_steps") or [])
            if isinstance(step, Mapping)
        ]
        t_ids = _plan_target_ids(plan)
        t_states = _target_states_for(
            instance, engine, combat, t_ids,
            {"positions": [], "visible_reactions": []},
        )
        cont = evaluate_plan_continuation(
            actor_ref=plan_actor,
            current_actor_ref=current_actor,
            stable_normal_point=stable,
            open_window=bool(open_windows or combat.get("legendary_window")),
            remaining_steps=remaining_steps_in,
            completed_segments=completed_segments,
            receipt=latest_receipt or {"receipt_ref": None},
            step_issue=_make_step_issue(t_states, legal_choices),
            legal_choices=legal_choices,
            combat_revision=version,
            replan_callback=replan_callback,
        )
        plan_status = str(cont["plan_status"])
        invalidation_reasons = list(cont["invalidation_reasons"])
        remaining_steps = list(cont["remaining_steps"])
        replan_performed = bool(cont["replan_performed"])

    controller_mode: str | None = None
    try:
        entry = _safe_entry(instance, scope)
        if entry is not None and current_actor:
            controller_mode = str(dc.effective_mode(entry["control"], current_actor))
    except dc.DecisionContractError:
        controller_mode = None

    return {
        "actor_ref": current_actor,
        "plan_actor_ref": plan_actor if isinstance(plan, Mapping) else None,
        "turn_id": (
            f"{scope}:{combat.get('round', 0)}:{combat.get('turn_index', 0)}:{current_actor}"
        ),
        "combat_revision": version,
        "intent": deepcopy(plan.get("intent") or plan.get("goal")) if isinstance(plan, Mapping) else None,
        "preferred_target": plan.get("preferred_target") if isinstance(plan, Mapping) else None,
        "completed_segments": completed_segments if authorized else [],
        "remaining_resources": deepcopy(combat.get("economy") or {}),
        "latest_receipt": latest_receipt,
        "plan_status": plan_status,
        "invalidation_reasons": invalidation_reasons,
        "replan_performed": replan_performed,
        "remaining_steps": remaining_steps,
        "legal_choices": legal_choices,
        "next_decision": _next_human_decision(instance, scope),
        "controller_mode": controller_mode,
        "stable_normal_point": bool(stable),
    }


def runtime_decision_outcome(
    runtime: Any,
    instance: Any,
    decision_ref: str,
    batch: dict[str, Any],
) -> dict[str, Any]:
    """``DecisionOutcomeRuntime.decision_outcome`` implementation body."""

    locale = str(getattr(instance, "language", "") or "en")
    campaign_engine = runtime._campaign_engine(instance, locale)
    campaign = campaign_engine.gameplay_view(instance)
    access = runtime._encounter_access(instance, campaign, None)
    engine = runtime._combat_engine(instance, access, locale)
    batch_id = str(batch.get("batch_id") or "") if isinstance(batch, Mapping) else ""
    found = (
        receipt_for_ref(instance, engine, batch_id, decision_ref=decision_ref)
        if batch_id else None
    )
    if found is not None:
        return found
    payload = batch if isinstance(batch, Mapping) else {"batch_id": "", "events": []}
    return build_outcome_receipt(
        instance, engine, payload, decision_ref=decision_ref, ledger_confirmed=False,
    )
