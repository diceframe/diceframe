"""D&D 2024 ``OutcomeReceipt`` derivation and turn continuation projection (B03).

Receipt references are B02's atomic ``receipt_ref`` (the applied batch id, also
stored on the closed session row and idempotency ledger). Receipt bodies and
TurnContext views are **derived projections**: they are never persisted into
``instance.modules`` or character sheets. Historical receipt fields come
exclusively from the stored event ledger batch (caller-supplied ``batch`` dicts
are only used to locate ``batch_id``; their events are never trusted over the
ledger). ``runtime.decision_outcome`` returns a structured ``ok=False`` refusal
with ``receipt_ref=None`` for a missing or unledgered ``batch_id`` — it never
mints a dangling receipt reference from caller-supplied events. Live fields sit
under ``state`` and always project current authority.

Scope and continuation contract notes:
- ``legal_choices`` (view) and ``state.legal_choices`` are the **turn submission
  catalog** (managed enemy attacks, five basic actions and validated reachable
  ``move`` destinations, capped at 256; spells remain a C01 handoff), marked by
  ``legal_choices_scope = "b04_turn_catalog"``. They are not the full engine
  ``available_intents`` list.
- A ``plan`` passed to ``turn_context_projection`` is only eligible for
  ``plan_status == "valid"`` when bound to the current ``turn_id`` and while the
  current actor is in ``human`` control with an active controllable session
  (optional ``controller_epoch`` is also verified when supplied). Old plans
  never revive across round wrap-around or after ``restore_enemy_for_turn``.
- ``complete`` and ``handoff_human`` always return ``remaining_steps == []``
  (incoming steps are kept only in the audit-only ``unexecuted_plan_snapshot``).
  ``replan_remaining`` ``remaining_steps`` contains only non-completed steps
  passing current ``step_issue`` checks; only ``plan_status == "valid"`` means
  "continue original plan without re-planning".
- Receipt rebuild (``receipt_for_ref`` / ``build_outcome_receipt``) is a pure
  read: optional ``replan_callback`` parameters are accepted solely for call
  compatibility and are never invoked. ``replan_callback`` runs only inside
  ``turn_context_projection`` for an authorised viewer.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from typing import Any

from src.engine import decision_control as dc
from src.engine import turn_control as generic_tc
from src.engine.modules import ruleset_runtime
from src.engine.turn_continuation import evaluate_plan_continuation
from .multiattack_sequence import (
    completed_step_identity as _ms_completed_step_identity, project_progress as _ms_project_progress,
)
from src.rulesets.dnd2024.combat.check_modes import condition_flags
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.turn_control import (
    TURN_CHOICES_SCOPE,
    controlled_actor_context as bridge_controlled_actor_context,
    encounter_scope_id,
    is_managed_enemy_actor,
    legal_turn_choices,
)

RECEIPT_SCHEMA_VERSION = 1
LEGAL_CHOICES_SCOPE = TURN_CHOICES_SCOPE

_CHECK_ATTACK = "attack"
_SAVE_CHECK_KINDS = frozenset({"saving_throw"})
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

# Explicit production spend / consumption / usage-ledger event types, verified
# against their reducer emitters (suffix guessing missed `_spent` and `.used`).
_SPEND_EVENT_TYPES = frozenset({
    "dnd2024.attack.spent",
    "dnd2024.action.spent",
    "dnd2024.reaction.spent",
    "dnd2024.spell.slot_spent",
    "dnd2024.spell.font_slot_spent",
    "dnd2024.feat_spell.free_cast_spent",
    "dnd2024.free_cast.spent",
    "dnd2024.action.used",
    "dnd2024.feature.used",
    "dnd2024.class_resource.spent",
    "dnd2024.capability.used",
    "dnd2024.ability_rule.used",
    "dnd2024.wild_resurgence.used",
    "dnd2024.metamagic.free_used",
    "dnd2024.attack.grant_used",
    "dnd2024.item.charge_spent",
    "dnd2024.item.consumed",
    "dnd2024.hit_die.spent",
    "dnd2024.legendary_resistance.spent",
    "dnd2024.heroic_inspiration.spent",
    "dnd2024.bardic.consumed",
    "dnd2024.trigger.consumed",
})

_SPENT_COPY_KEYS = (
    "actor_id", "target_id", "resource", "resource_id", "amount", "delta",
    "attacks_per_action", "weapon_ref", "attack_id", "action_id",
    "slot_level", "spell_ref", "spell_level", "free_slot_id", "feat_ref",
    "holder_id", "die", "before_count", "after_count", "per_day",
    "item_ref", "item_id", "instance_id", "capability_id", "feature_id",
    "rule_id", "source", "reason", "usage_limits",
)
_POS_COPY_KEYS = ("distance", "target_cell", "movement_cost", "forced")

# Mechanics keys matched when deciding whether an unexecuted step still has a
# concrete legal choice in the current server-validated turn choice list.
_MATCH_KEYS = frozenset({
    "type", "actor_id", "target_id", "target_ids", "weapon_ref", "attack_id",
    "spell_ref", "slot_level", "distance", "target_cell", "direction_deg",
    "area_origin", "capability_id", "action_id", "sequence_id", "step_id",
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


def _turn_id_of(scope: str, combat: Mapping[str, Any], current_actor: str) -> str:
    return f"{scope}:{combat.get('round', 0)}:{combat.get('turn_index', 0)}:{current_actor}"


def _extract_ledger_row(
    instance: Any, receipt_ref: str,
) -> tuple[int, Mapping[str, Any]] | None:
    if not receipt_ref:
        return None
    for index, row in enumerate(ruleset_runtime.event_ledger(instance)):
        if isinstance(row, Mapping) and str(row.get("batch_id") or "") == receipt_ref:
            return index, row
    return None


def _segment_actor_from_events(events: Sequence[Mapping[str, Any]]) -> str:
    """Resolve segment actor without mistaking a saver for the caster/actor."""

    for ev in events:
        if str(ev.get("type") or "") == _EV_SUBMITTED and ev.get("actor_id"):
            return str(ev["actor_id"])
    for ev in events:
        if str(ev.get("type") or "") == _EV_TURN_ADV and ev.get("previous_actor_id"):
            return str(ev["previous_actor_id"])
    # Save checks name the saver in actor_id and the caster/source in
    # source_actor_id; prefer source_actor_id when intent.submitted is absent.
    for ev in events:
        if str(ev.get("type") or "") != _EV_PENDING and ev.get("source_actor_id"):
            return str(ev["source_actor_id"])
    for ev in events:
        if str(ev.get("type") or "") != _EV_PENDING and ev.get("actor_id"):
            return str(ev["actor_id"])
    return ""


def _is_spend_event(ev_type: str, ev: Mapping[str, Any]) -> bool:
    if ev_type in _SPEND_EVENT_TYPES:
        return True
    if ev_type == _EV_RESOURCE and str(ev.get("resource") or "") != _HP_RESOURCE:
        # Negative non-HP resource delta = resource expenditure (positive
        # temp_hp/resource deltas are grants, not spends).
        try:
            return int(ev.get("delta") or 0) < 0
        except (TypeError, ValueError):
            return False
    return False


def extract_batch_facts(
    batch: Mapping[str, Any], *,
    segment_index: int = 0,
    ledger_index: int | None = None,
    decision_ref: str = "",
) -> dict[str, Any]:
    """Pure historical extraction from a batch's real event list (no I/O).

    ``ledger_index`` is the global row index in the event ledger (the legacy
    ``segment_index`` key/param is retained as an alias, not a per-turn counter).
    For ``saving_throw`` checks the real event's ``actor_id`` is the saver: both
    ``checks[].target_id`` and ``segment.target_ids`` name that saver, while
    ``checks[].actor_id`` and ``source_actor_id`` preserve raw event roles.
    """

    events = [ev for ev in (batch.get("events") or []) if isinstance(ev, Mapping)]
    actor_id = _segment_actor_from_events(events)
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
        if ev_type == _EV_SUBMITTED and not intent_type and ev.get("intent_type"):
            intent_type = str(ev["intent_type"])

        if ev_type == _EV_CHECK:
            kind_str = str(ev.get("kind") or "")
            if kind_str in _SAVE_CHECK_KINDS:
                tid = str(ev.get("actor_id") or ev.get("target_id") or "")
                check_target: Any = tid or None
            else:
                tid = str(ev.get("target_id") or "")
                check_target = ev.get("target_id")
            if tid:
                targets.add(tid)
            checks.append({
                "kind": kind_str,
                "actor_id": ev.get("actor_id"),
                "target_id": check_target,
                "source_actor_id": ev.get("source_actor_id"),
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

        if _is_spend_event(ev_type, ev):
            entry: dict[str, Any] = {"type": ev_type}
            for key in _SPENT_COPY_KEYS:
                if ev.get(key) is not None:
                    entry[key] = deepcopy(ev[key])
            if entry.get("amount") is None:
                entry["amount"] = 1
            spent.append(entry)

    for check in checks:
        if check["kind"] == _CHECK_ATTACK:
            observations.append({
                "type": "attack_observed",
                "actor_id": check["actor_id"],
                "target_id": check["target_id"],
                "hit": check["success"],
                "critical": check["critical"],
            })
        elif check["kind"] in _SAVE_CHECK_KINDS:
            observations.append({
                "type": "save_observed",
                "target_id": check["target_id"],
                "source_actor_id": check.get("source_actor_id"),
                "success": check["success"],
                "natural": check["natural"],
                "total": check["total"],
                "target_number": check["target_number"],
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
    ledger_pos = int(ledger_index) if ledger_index is not None else int(segment_index)
    return {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "receipt_ref": batch_id,
        "batch_id": batch_id,
        "ledger_index": ledger_pos,
        "segment_index": ledger_pos,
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
        try:
            view = engine._actor_view(instance, dict(combat), tid)
        except (CombatIntentError, KeyError, TypeError, ValueError):
            # Vanished or non-actor target reference: omit live state snapshot.
            continue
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
        val = plan.get(key)
        if isinstance(val, str) and val:
            ids.append(val)
        elif isinstance(val, Sequence) and not isinstance(val, (str, bytes, bytearray)):
            ids.extend(v for v in val if isinstance(v, str) and v)
    for step in plan.get("remaining_steps") or []:
        if isinstance(step, Mapping):
            tid = step.get("target_id")
            if isinstance(tid, str) and tid:
                ids.append(tid)
            tids = step.get("target_ids")
            if isinstance(tids, Sequence) and not isinstance(tids, (str, bytes, bytearray)):
                ids.extend(v for v in tids if isinstance(v, str) and v)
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


def _segment_actor_of(row: Mapping[str, Any]) -> str:
    events = [ev for ev in (row.get("events") or []) if isinstance(ev, Mapping)]
    return _segment_actor_from_events(events)


def _ledger_rows(instance: Any) -> list[tuple[int, Mapping[str, Any]]]:
    return [
        (idx, row)
        for idx, row in enumerate(ruleset_runtime.event_ledger(instance))
        if isinstance(row, Mapping)
    ]


def _current_turn_segment_refs(
    instance: Any, actor_ref: str, rows: Sequence[tuple[int, Mapping[str, Any]]],
) -> list[str]:
    """Batch refs of this actor's segments in the current live turn, from ledger.

    Independent of the bounded (max 8, encounter-shared) ``recent_sessions``
    archive, which can evict or lose older closed rows.
    """

    start_idx = 0
    for pos in range(len(rows) - 1, -1, -1):
        row = rows[pos][1]
        evs = [ev for ev in (row.get("events") or []) if isinstance(ev, Mapping)]
        if any(str(ev.get("type") or "") == _EV_TURN_ADV for ev in evs):
            start_idx = pos + 1
            break
    refs: list[str] = []
    for _idx, row in rows[start_idx:]:
        if str(row.get("intent_type") or "") == "combat.start":
            continue
        if str(row.get("batch_id") or "") and _segment_actor_of(row) == actor_ref:
            refs.append(str(row["batch_id"]))
    return refs


def _completed_records(
    refs: Sequence[str],
    rows_by_ref: Mapping[str, tuple[int, Mapping[str, Any]]],
    *,
    plan_actor: str,
) -> list[dict[str, Any]]:
    """Build completed segment descriptors; drop other actors' batches."""

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ref in refs:
        if ref in seen:
            continue
        found = rows_by_ref.get(ref)
        if found is None:
            continue
        idx, row = found
        seg_actor = _segment_actor_of(row)
        if plan_actor and seg_actor and seg_actor != plan_actor:
            continue
        seen.add(ref)
        facts = extract_batch_facts(row)
        record = {
            "receipt_ref": ref,
            "ledger_index": idx,
            "intent_type": str(row.get("intent_type") or ""),
            "intent_id": str(row.get("intent_id") or ""),
            "actor_id": seg_actor,
            "target_ids": list(facts["segment"]["target_ids"]),
        }
        events = [ev for ev in (row.get("events") or []) if isinstance(ev, Mapping)]
        record.update(_ms_completed_step_identity(events))
        out.append(record)
    return out


def _default_completed_records(
    instance: Any, actor_ref: str,
    rows: Sequence[tuple[int, Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    by_ref = {str(row.get("batch_id") or ""): (idx, row) for idx, row in rows}
    refs = _current_turn_segment_refs(instance, actor_ref, rows) if actor_ref else []
    if refs:
        return _completed_records(refs, by_ref, plan_actor=actor_ref)
    fallback_refs = [r["receipt_ref"] for r in _recent_closed_segments(instance, actor_ref)]
    return _completed_records(fallback_refs, by_ref, plan_actor=actor_ref)


def _control_snapshot(instance: Any, engine: Any) -> tuple[str | None, int | None, bool]:
    ctx = bridge_controlled_actor_context(
        instance, engine, viewer_is_authorized=True,
    )
    mode = ctx.get("controller_mode")
    epoch = ctx.get("controller_epoch")
    mode_val = str(mode) if isinstance(mode, str) else None
    ep_val = int(epoch) if isinstance(epoch, int) and not isinstance(epoch, bool) else None
    return mode_val, ep_val, bool(ctx.get("can_control"))


def _plan_epoch_arg(plan: Mapping[str, Any]) -> int | None:
    raw = plan.get("controller_epoch")
    if raw is None:
        return None
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    # Non-integer supplied epoch is never a match for a real integer epoch.
    return -1


def _evaluate_plan_cont(
    *,
    plan: Mapping[str, Any],
    plan_actor: str,
    current_actor: str,
    stable: bool,
    open_window: bool,
    completed: Sequence[Mapping[str, Any]],
    receipt: Mapping[str, Any],
    target_states: Mapping[str, Mapping[str, Any]],
    legal_choices: Sequence[Mapping[str, Any]],
    version: int,
    current_turn_id: str,
    controller_mode: str | None,
    current_epoch: int | None,
    can_control: bool,
    replan_callback: Callable[[dict[str, Any]], Any] | None,
) -> dict[str, Any]:
    raw_turn = plan.get("turn_id")
    plan_turn = raw_turn if isinstance(raw_turn, str) and raw_turn else None
    remaining_in = [
        dict(step) for step in (plan.get("remaining_steps") or [])
        if isinstance(step, Mapping)
    ]
    return evaluate_plan_continuation(
        actor_ref=plan_actor,
        current_actor_ref=current_actor,
        stable_normal_point=stable,
        open_window=open_window,
        remaining_steps=remaining_in,
        completed_segments=completed,
        receipt=receipt,
        step_issue=_make_step_issue(target_states, legal_choices),
        legal_choices=legal_choices,
        combat_revision=version,
        replan_callback=replan_callback,
        plan_turn_id=plan_turn,
        current_turn_id=current_turn_id,
        plan_epoch=_plan_epoch_arg(plan),
        current_epoch=current_epoch,
        controller_mode=controller_mode if controller_mode is not None else "unavailable",
        can_control=can_control,
    )


def build_outcome_receipt(
    instance: Any,
    engine: Any,
    batch: Mapping[str, Any],
    *,
    decision_ref: str = "",
    segment_index: int = 0,
    ledger_index: int | None = None,
    ledger_confirmed: bool = False,
    plan: Mapping[str, Any] | None = None,
    replan_callback: Callable[[dict[str, Any]], Any] | None = None,
    completed_segments: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble one OutcomeReceipt from real batch facts plus live projection.

    Pure read: ``replan_callback`` is never invoked here (accepted only for
    compatibility). ``receipt["state"]["legal_choices"]`` is the B02 session
    submission catalog (see module docstring), not full ``available_intents``.
    """

    del replan_callback  # pure assembly never triggers external callbacks
    pos = int(ledger_index) if ledger_index is not None else int(segment_index)
    facts = extract_batch_facts(
        batch, segment_index=pos, ledger_index=pos, decision_ref=decision_ref,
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

    moved_ids = sorted({
        str(row["actor_id"]) for row in facts["positions"] if row.get("actor_id")
    })
    target_ids = list(facts["segment"]["target_ids"])
    if isinstance(plan, Mapping):
        target_ids.extend(_plan_target_ids(plan))
    target_ids.extend(moved_ids)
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
        "moved_actor_ids": moved_ids,
        "legal_choices": legal_choices,
        "legal_choices_scope": LEGAL_CHOICES_SCOPE,
        "next_decision": _next_human_decision(instance, scope),
        "sequence_progress": _ms_project_progress(
            instance, scope=scope or "", actor_id=current_actor, combat=combat,
        ),
    }
    receipt: dict[str, Any] = {
        **facts,
        "state": state,
        "plan_status": None,
        "invalidation_reasons": [],
    }

    if isinstance(plan, Mapping):
        plan_actor = str(plan.get("actor_ref") or facts["actor_id"] or current_actor)
        completed = (
            [deepcopy(dict(seg)) for seg in completed_segments]
            if completed_segments is not None
            else _default_completed_records(instance, plan_actor, _ledger_rows(instance))
        )
        mode_now, epoch_now, can_now = (
            _control_snapshot(instance, engine) if engine is not None
            else (None, None, False)
        )
        cont = _evaluate_plan_cont(
            plan=plan,
            plan_actor=plan_actor,
            current_actor=current_actor,
            stable=stable,
            open_window=bool(open_windows or combat.get("legendary_window")),
            completed=completed,
            receipt={"receipt_ref": facts["receipt_ref"], "revision": facts["revision"]},
            target_states=target_states,
            legal_choices=legal_choices,
            version=version,
            current_turn_id=_turn_id_of(scope, combat, current_actor),
            controller_mode=mode_now,
            current_epoch=epoch_now,
            can_control=can_now,
            replan_callback=None,  # M-5: receipt assembly never runs callbacks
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
    fabricating a result. Rebuilding the same ref never writes state and never
    invokes ``replan_callback`` (accepted only for call compatibility).
    """

    if not isinstance(receipt_ref, str) or not receipt_ref:
        return None
    found = _extract_ledger_row(instance, receipt_ref)
    if found is None:
        return None
    index, row = found
    # Historical body depends only on immutable ledger data; plan evaluation
    # (when requested) uses deterministic step_issue and no external callbacks.
    resolved_ref = decision_ref if decision_ref is not None else str(row.get("intent_id") or "")
    return build_outcome_receipt(
        instance, engine, row,
        decision_ref=str(resolved_ref or ""),
        ledger_index=index,
        ledger_confirmed=True,
        plan=plan,
        replan_callback=None,
    )


def latest_receipt_for_actor(
    instance: Any,
    engine: Any,
    actor_ref: str,
    *,
    viewer_is_authorized: bool = True,
) -> dict[str, Any] | None:
    """Latest ledger segment receipt for ``actor_ref`` (None if unauthorized).

    Looks up the actor's batches directly in the event ledger first, so eviction
    from the max-8 ``recent_sessions`` window cannot hide a valid receipt.
    """

    if viewer_is_authorized is not True or not actor_ref:
        return None
    rows = _ledger_rows(instance)
    for _idx, row in reversed(rows):
        if str(row.get("intent_type") or "") == "combat.start":
            continue
        if _segment_actor_of(row) == actor_ref and row.get("batch_id"):
            return receipt_for_ref(instance, engine, str(row["batch_id"]))
    closed = _recent_closed_segments(instance, actor_ref)
    if closed:
        return receipt_for_ref(instance, engine, closed[-1]["receipt_ref"])
    return None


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
    """Derived ``TurnContext`` view for one turn (never persisted, pure read).

    ``plan`` must carry ``turn_id`` (matching the current view's ``turn_id``) to
    be eligible for ``plan_status == "valid"``; supplying ``controller_epoch``
    adds takeover fencing. Explicit ``completed_receipt_refs`` are filtered to
    batches of ``plan_actor`` and never persisted. When ``viewer_is_authorized``
    is not ``True``, plan intent, preferred target, remaining steps, candidate
    choices and session references are redacted and no callback is invoked.
    ``legal_choices`` (when authorised) is the B04 turn catalog
    (``legal_choices_scope``), not full ``available_intents``.
    """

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
    mode_now, epoch_now, can_now = _control_snapshot(instance, engine)
    turn_id = _turn_id_of(scope, combat, current_actor)

    rows = _ledger_rows(instance)
    ledger_index = {
        str(row.get("batch_id") or ""): (idx, row) for idx, row in rows
    }

    if completed_receipt_refs is not None:
        refs = [str(ref) for ref in completed_receipt_refs if ref]
    else:
        refs = [
            rec["receipt_ref"]
            for rec in _default_completed_records(instance, plan_actor, rows)
        ]

    completed_segments = _completed_records(refs, ledger_index, plan_actor=plan_actor)
    included_refs = [rec["receipt_ref"] for rec in completed_segments]

    latest_receipt: dict[str, Any] | None = None
    if authorized:
        latest_ref = included_refs[-1] if included_refs else ""
        if latest_ref:
            latest_receipt = receipt_for_ref(instance, engine, latest_ref)
        else:
            latest_receipt = latest_receipt_for_actor(instance, engine, current_actor)

    legal_choices = _safe_legal_choices(instance, engine, stable, current_actor)

    pending_raw = combat.get("pending_decisions") or []
    open_windows = [
        {"decision_id": str(d.get("decision_id") or ""), "kind": str(d.get("kind") or "")}
        for d in pending_raw if isinstance(d, Mapping)
    ] if isinstance(pending_raw, list) else []

    plan_status: str | None = None
    invalidation_reasons: list[str] = []
    remaining_steps: list[dict[str, Any]] = []
    unexecuted_snapshot: list[dict[str, Any]] = []
    replan_performed = False

    if isinstance(plan, Mapping) and authorized:
        t_ids = _plan_target_ids(plan)
        t_states = _target_states_for(
            instance, engine, combat, t_ids,
            {"positions": [], "visible_reactions": []},
        )
        cont = _evaluate_plan_cont(
            plan=plan,
            plan_actor=plan_actor,
            current_actor=current_actor,
            stable=stable,
            open_window=bool(open_windows or combat.get("legendary_window")),
            completed=completed_segments,
            receipt=latest_receipt or {"receipt_ref": (included_refs[-1] if included_refs else None)},
            target_states=t_states,
            legal_choices=legal_choices,
            version=version,
            current_turn_id=turn_id,
            controller_mode=mode_now,
            current_epoch=epoch_now,
            can_control=can_now,
            replan_callback=replan_callback,
        )
        plan_status = str(cont["plan_status"])
        invalidation_reasons = list(cont["invalidation_reasons"])
        remaining_steps = list(cont["remaining_steps"])
        unexecuted_snapshot = list(cont["unexecuted_plan_snapshot"])
        replan_performed = bool(cont["replan_performed"])

    return {
        "actor_ref": current_actor,
        "plan_actor_ref": plan_actor if isinstance(plan, Mapping) and authorized else None,
        "turn_id": turn_id,
        "combat_revision": version,
        "controller_epoch": epoch_now,
        "intent": (
            deepcopy(plan.get("intent") or plan.get("goal"))
            if isinstance(plan, Mapping) and authorized else None
        ),
        "preferred_target": (
            deepcopy(plan.get("preferred_target"))
            if isinstance(plan, Mapping) and authorized else None
        ),
        "completed_segments": completed_segments if authorized else [],
        "remaining_resources": deepcopy(combat.get("economy") or {}),
        "latest_receipt": latest_receipt,
        "plan_status": plan_status,
        "invalidation_reasons": invalidation_reasons,
        "replan_performed": replan_performed,
        "remaining_steps": remaining_steps,
        "unexecuted_plan_snapshot": unexecuted_snapshot,
        "legal_choices": legal_choices if authorized else [],
        "legal_choices_scope": LEGAL_CHOICES_SCOPE,
        "next_decision": _next_human_decision(instance, scope) if authorized else None,
        "controller_mode": mode_now,
        "stable_normal_point": bool(stable),
        "sequence_progress": (
            _ms_project_progress(
                instance, scope=scope or "", actor_id=current_actor, combat=combat,
            ) if authorized else None
        ),
    }


def runtime_decision_outcome(
    runtime: Any,
    instance: Any,
    decision_ref: str,
    batch: dict[str, Any],
) -> dict[str, Any]:
    """``DecisionOutcomeRuntime.decision_outcome`` implementation body.

    Ledger-authoritative: a ``batch_id`` present in this instance's event ledger
    derives from that ledger row and ignores caller-supplied ``events``. A
    missing ``batch_id`` or a ``batch_id`` absent from the ledger returns a
    structured ``ok=False`` refusal with ``receipt_ref=None`` and
    ``ledger_confirmed=False`` — never a receipt carrying a dangling reference
    or caller-fabricated damage/checks. Canonical state is never written.
    """

    batch_id = str(batch.get("batch_id") or "") if isinstance(batch, Mapping) else ""
    found_row = _extract_ledger_row(instance, batch_id) if batch_id else None
    if not batch_id:
        return {
            "ok": False,
            "code": "missing_batch_id",
            "receipt_ref": None,
            "decision_ref": str(decision_ref or ""),
            "ledger_confirmed": False,
            "error": "decision_outcome requires a batch_id present in the event ledger",
        }
    if found_row is None:
        return {
            "ok": False,
            "code": "unknown_receipt_ref",
            "receipt_ref": None,
            "candidate_batch_id": batch_id,
            "decision_ref": str(decision_ref or ""),
            "ledger_confirmed": False,
            "error": "batch_id is not present in this instance event ledger",
        }

    locale = str(getattr(instance, "language", "") or "en")
    campaign_engine = runtime._campaign_engine(instance, locale)
    campaign = campaign_engine.gameplay_view(instance)
    access = runtime._encounter_access(instance, campaign, None)
    engine = runtime._combat_engine(instance, access, locale)
    rebuilt = receipt_for_ref(instance, engine, batch_id, decision_ref=decision_ref)
    if rebuilt is not None:
        return rebuilt
    return {
        "ok": False,
        "code": "unknown_receipt_ref",
        "receipt_ref": None,
        "decision_ref": str(decision_ref or ""),
        "ledger_confirmed": False,
        "error": "receipt could not be rebuilt from ledger",
    }
