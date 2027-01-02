"""C03: pausable Multiattack step sequences (D4 hybrid representation).

A ``multiattack`` intent submitted in step mode resolves exactly one attack step
per batch; the remaining steps are persisted as ``sequence_progress`` on the
active turn-control session envelope.  Continuation steps are ordinary
``attack`` intents carrying ``sequence_id`` / ``step_id`` / ``action_id`` and
resolve from the attack budget opened by the first step, so each step is
validated, settled and committed atomically on its own and the player may
choose a fresh legal target after the previous one drops.

This module is pure: it never writes ``instance``.  It holds the step grammar,
the progress envelope transitions and the continuation fence checks shared by
validation, settlement sync, catalog projection and receipt projection.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from copy import deepcopy
from itertools import combinations_with_replacement
from typing import Any

from .multiattack_parts import expand_multiattack_parts
from .primitives import CombatIntentError

SEQUENCE_MODE = "sequence_mode"
SEQUENCE_MODE_STEP = "step"
SEQUENCE_ID = "sequence_id"
STEP_ID = "step_id"

#: Intent keys that only a pausable sequence step may carry.
SEQUENCE_INTENT_KEYS = frozenset({SEQUENCE_MODE, SEQUENCE_ID, STEP_ID})
#: Keys accepted on the wire on a step-mode Multiattack initiator.
SEQUENCE_INIT_KEYS = frozenset({SEQUENCE_MODE})
#: Keys accepted on the wire on a continuation Attack step.
SEQUENCE_STEP_KEYS = frozenset({SEQUENCE_ID, STEP_ID})

EV_SEQUENCE_STARTED = "dnd2024.multiattack.sequence.started"
EV_SEQUENCE_STEP = "dnd2024.multiattack.sequence.step"
EV_TRUNCATED = "dnd2024.multiattack.truncated"

_MAX_POOL_SEQUENCES = 24


def turn_id_of(scope: str, combat: Mapping[str, Any], actor_id: str) -> str:
    """Same identity format as the B03 OutcomeReceipt ``turn_id``."""

    return f"{scope}:{combat.get('round', 0)}:{combat.get('turn_index', 0)}:{actor_id}"


def is_step_mode(intent: Mapping[str, Any]) -> bool:
    """Whether this Multiattack intent asks for the pausable first-step form."""

    return str(intent.get(SEQUENCE_MODE) or "") == SEQUENCE_MODE_STEP


def has_sequence_fields(intent: Mapping[str, Any]) -> bool:
    return any(key in intent and intent.get(key) not in (None, "") for key in SEQUENCE_INTENT_KEYS)


def is_continuation_intent(intent: Mapping[str, Any]) -> bool:
    return str(intent.get("type") or "") == "attack" and any(
        key in intent and intent.get(key) not in (None, "") for key in SEQUENCE_STEP_KEYS
    )


def sequence_id_for(actor_id: str, intent_id: str, expected_version: Any) -> str:
    """Deterministic sequence id so replays/recovery resolve the same steps."""

    raw = f"{actor_id}:{intent_id}:{expected_version}".encode("utf-8")
    return "seq_" + hashlib.sha256(raw).hexdigest()[:16]


def step_id_for(sequence_id: str, index: int) -> str:
    return f"{sequence_id}:{int(index)}"


def attack_only_steps(
    actor: Mapping[str, Any], action: Mapping[str, Any], intent: Mapping[str, Any],
    *, sequence_id: str,
) -> list[dict[str, Any]]:
    """Expand a Multiattack into flat per-attack steps or fail closed.

    Only attack parts are pausable in C03: save-action / cast replacement parts
    keep their existing whole-batch settlement when no step mode is requested;
    a managed step-mode request with a replacement part is refused explicitly
    rather than silently resolving half of it.
    """

    parts = expand_multiattack_parts(
        dict(actor), dict(action), intent.get("choice"), intent.get("sequence"),
    )
    if any(kind != "attack" for kind, _payload, _count in parts):
        raise CombatIntentError(
            "a pausable multiattack sequence requires attack-only parts",
            code="unsupported_sequence_part",
        )
    steps: list[dict[str, Any]] = []
    index = 0
    for _kind, payload, count in parts:
        attack_id = str(payload.get("id") or "")
        for _ in range(int(count)):
            steps.append({
                "step_index": index,
                "step_id": step_id_for(sequence_id, index),
                "attack_id": attack_id,
                "kind": "attack",
            })
            index += 1
    if not steps:
        raise CombatIntentError(
            "a pausable multiattack sequence needs at least one attack step",
            code="unsupported_sequence_part",
        )
    return steps


def started_event(
    *, sequence_id: str, actor_id: str, action_id: str, target_id: str,
    steps: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    first = steps[0]
    return {
        "type": EV_SEQUENCE_STARTED,
        "sequence_id": sequence_id,
        "actor_id": actor_id,
        "action_id": action_id,
        "target_id": target_id,
        "step_id": str(first["step_id"]),
        "step_index": int(first["step_index"]),
        "attack_id": str(first["attack_id"]),
        "total_steps": len(steps),
        "steps": [deepcopy(dict(step)) for step in steps],
        "remaining_steps": [deepcopy(dict(step)) for step in steps[1:]],
    }


def step_event(intent: Mapping[str, Any], *, actor_id: str) -> dict[str, Any]:
    return {
        "type": EV_SEQUENCE_STEP,
        "sequence_id": str(intent.get(SEQUENCE_ID) or ""),
        "step_id": str(intent.get(STEP_ID) or ""),
        "action_id": str(intent.get("action_id") or ""),
        "attack_id": str(intent.get("attack_id") or ""),
        "actor_id": actor_id,
    }


def pool_sequences(pool: Mapping[str, Any]) -> list[list[str]]:
    """Deterministic pool sequences satisfying the declaration's constraints."""

    attacks = sorted({
        str(item) for item in pool.get("attacks") or [] if str(item)
    })
    raw_count = pool.get("count")
    if isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count <= 0:
        return []
    at_least = [
        (str(row.get("attack_id") or ""), int(row.get("count") or 0))
        for row in pool.get("at_least") or []
        if isinstance(row, Mapping)
    ]
    at_most = [
        (str(row.get("attack_id") or ""), int(row.get("count") or 0))
        for row in pool.get("at_most") or []
        if isinstance(row, Mapping)
    ]
    out: list[list[str]] = []
    if not attacks:
        return out
    for combo in combinations_with_replacement(attacks, raw_count):
        rows = list(combo)
        if any(rows.count(attack_id) < need for attack_id, need in at_least):
            continue
        if any(rows.count(attack_id) > room for attack_id, room in at_most):
            continue
        out.append(rows)
        if len(out) >= _MAX_POOL_SEQUENCES:
            break
    return out


def _normalize_steps(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            return []
        step_id = str(item.get("step_id") or "")
        attack_id = str(item.get("attack_id") or "")
        index = item.get("step_index")
        if not step_id or not attack_id or not isinstance(index, int) or isinstance(index, bool):
            return []
        out.append({
            "step_index": int(index),
            "step_id": step_id,
            "attack_id": attack_id,
            "kind": "attack",
        })
    return out


def sequence_progress_of(control: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Raw validated progress envelope from the active session, if any."""

    if not isinstance(control, Mapping):
        return None
    active = control.get("active_session")
    if not isinstance(active, Mapping):
        return None
    raw = active.get("sequence_progress")
    if not isinstance(raw, Mapping):
        return None
    remaining = _normalize_steps(raw.get("remaining_steps"))
    current_raw = raw.get("current_step")
    current = _normalize_steps([current_raw]) if isinstance(current_raw, Mapping) else []
    if remaining:
        if not current or current[0]["step_id"] != remaining[0]["step_id"]:
            current = [deepcopy(remaining[0])]
        current_step: dict[str, Any] | None = current[0]
    else:
        current_step = None
        remaining = []
    sequence_id = str(raw.get("sequence_id") or "")
    actor_id = str(raw.get("actor_id") or "")
    action_id = str(raw.get("action_id") or "")
    turn_id = str(raw.get("turn_id") or "")
    epoch = raw.get("controller_epoch")
    if (
        not sequence_id or not actor_id or not action_id or not turn_id
        or not isinstance(epoch, int) or isinstance(epoch, bool)
    ):
        return None
    completed = [
        str(item) for item in raw.get("completed_step_ids") or [] if str(item)
    ]
    receipts = [
        str(item) for item in raw.get("receipt_refs") or [] if str(item)
    ]
    return {
        "sequence_id": sequence_id,
        "actor_id": actor_id,
        "action_id": action_id,
        "turn_id": turn_id,
        "controller_epoch": int(epoch),
        "total_steps": int(raw.get("total_steps") or 0),
        "current_step": deepcopy(current_step),
        "remaining_steps": [deepcopy(step) for step in remaining],
        "completed_step_ids": completed,
        "receipt_refs": receipts,
        "last_receipt_ref": str(raw.get("last_receipt_ref") or ""),
        "started_receipt_ref": str(raw.get("started_receipt_ref") or ""),
        "target_id": str(raw.get("target_id") or ""),
    }


def active_progress(
    control: Mapping[str, Any] | None, *, actor_id: str, turn_id: str, epoch: int,
) -> dict[str, Any] | None:
    """Progress envelope valid for this actor/turn/epoch, else ``None``."""

    progress = sequence_progress_of(control)
    if progress is None:
        return None
    if (
        progress["actor_id"] != str(actor_id)
        or progress["turn_id"] != str(turn_id)
        or int(progress["controller_epoch"]) != int(epoch)
    ):
        return None
    return progress


def current_step(progress: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(progress, Mapping):
        return None
    step = progress.get("current_step")
    return deepcopy(dict(step)) if isinstance(step, Mapping) else None


def validate_continuation(
    control: Mapping[str, Any] | None, intent: Mapping[str, Any], *,
    actor_id: str, turn_id: str, epoch: int,
) -> tuple[str, str]:
    """Return ``(code, message)`` for a continuation Attack; empty means ok."""

    raw = sequence_progress_of(control)
    if raw is None:
        return "no_active_sequence", "there is no active multiattack sequence to continue"
    progress = active_progress(
        control, actor_id=actor_id, turn_id=turn_id, epoch=epoch,
    )
    if progress is None:
        return (
            "stale_sequence_context",
            "the multiattack sequence does not belong to this turn, actor or controller epoch",
        )
    seq = intent.get(SEQUENCE_ID)
    step = intent.get(STEP_ID)
    if not isinstance(seq, str) or not seq.strip():
        return "sequence_required", "a sequence continuation needs a sequence_id"
    if not isinstance(step, str) or not step.strip():
        return "sequence_step_required", "a sequence continuation needs a step_id"
    if seq != progress["sequence_id"]:
        return "sequence_mismatch", "the sequence_id does not match the active multiattack sequence"
    current = current_step(progress)
    if current is None:
        return "sequence_complete", "the active multiattack sequence has no remaining steps"
    if step != str(current["step_id"]):
        return "sequence_step_mismatch", "the step_id is not the next step of the active sequence"
    action_id = intent.get("action_id")
    if action_id is not None and str(action_id) != progress["action_id"]:
        return "sequence_action_mismatch", "the action_id does not match the active multiattack sequence"
    attack_id = str(intent.get("attack_id") or "")
    if attack_id != str(current["attack_id"]):
        return (
            "sequence_attack_mismatch",
            "the attack_id does not match the current multiattack step",
        )
    if str(intent.get("actor_id") or "") != progress["actor_id"]:
        return "sequence_actor_mismatch", "the actor does not own the active multiattack sequence"
    return "", ""


def advance_progress(
    prior: Mapping[str, Any] | None, *, events: Sequence[Mapping[str, Any]],
    actor_id: str, turn_id: str, epoch: int, receipt_ref: str,
    combat_active: bool,
) -> dict[str, Any] | None:
    """Advance the persisted progress from one applied batch's events."""

    if not combat_active:
        return None
    prior_progress = sequence_progress_of({"active_session": {"sequence_progress": prior}}) if prior else None
    if prior_progress is not None and (
        prior_progress["actor_id"] != str(actor_id)
        or prior_progress["turn_id"] != str(turn_id)
        or int(prior_progress["controller_epoch"]) != int(epoch)
    ):
        prior_progress = None

    started = next(
        (ev for ev in events if str(ev.get("type") or "") == EV_SEQUENCE_STARTED),
        None,
    )
    if started is not None:
        sequence_id = str(started.get("sequence_id") or "")
        steps = _normalize_steps(started.get("steps"))
        first_id = str(started.get("step_id") or "")
        if not sequence_id or not steps or not first_id:
            return None
        remaining = [step for step in steps if step["step_id"] != first_id]
        if not remaining:
            return None
        return {
            "sequence_id": sequence_id,
            "actor_id": str(actor_id),
            "action_id": str(started.get("action_id") or ""),
            "turn_id": str(turn_id),
            "controller_epoch": int(epoch),
            "total_steps": len(steps),
            "current_step": deepcopy(remaining[0]),
            "remaining_steps": [deepcopy(step) for step in remaining],
            "completed_step_ids": [first_id],
            "receipt_refs": [str(receipt_ref)] if receipt_ref else [],
            "last_receipt_ref": str(receipt_ref or ""),
            "started_receipt_ref": str(receipt_ref or ""),
            "target_id": str(started.get("target_id") or ""),
        }

    completed = next(
        (ev for ev in events if str(ev.get("type") or "") == EV_SEQUENCE_STEP),
        None,
    )
    if prior_progress is None:
        return None
    if completed is None:
        return prior_progress
    if str(completed.get("sequence_id") or "") != prior_progress["sequence_id"]:
        return prior_progress
    if str(completed.get("actor_id") or "") != prior_progress["actor_id"]:
        return prior_progress
    done_id = str(completed.get("step_id") or "")
    remaining = [
        step for step in prior_progress["remaining_steps"]
        if step["step_id"] != done_id
    ]
    if len(remaining) == len(prior_progress["remaining_steps"]):
        return prior_progress
    receipts = [*prior_progress["receipt_refs"]]
    if receipt_ref:
        receipts.append(str(receipt_ref))
    if not remaining:
        return None
    return {
        **prior_progress,
        "current_step": deepcopy(remaining[0]),
        "remaining_steps": [deepcopy(step) for step in remaining],
        "completed_step_ids": [*prior_progress["completed_step_ids"], done_id],
        "receipt_refs": receipts,
        "last_receipt_ref": str(receipt_ref or prior_progress["last_receipt_ref"]),
        "target_id": str(completed.get("target_id") or prior_progress["target_id"]),
    }


def completed_step_identity(
    events: Sequence[Mapping[str, Any]],
) -> dict[str, str]:
    """Step identity carried by one batch's sequence events, if any."""

    for event in events:
        if not isinstance(event, Mapping):
            continue
        event_type = str(event.get("type") or "")
        if event_type not in {EV_SEQUENCE_STARTED, EV_SEQUENCE_STEP}:
            continue
        out: dict[str, str] = {}
        for key in (STEP_ID, "attack_id", SEQUENCE_ID, "action_id"):
            value = event.get(key)
            if value is not None and str(value):
                out[key] = str(value)
        if out:
            return out
    return {}


def multiattack_candidate_payloads(
    row: Mapping[str, Any], actor_id: str, target_ids: Sequence[str],
) -> list[dict[str, Any]]:
    """Step-mode catalog payloads for one available Multiattack row."""

    base = {
        "type": "multiattack",
        "actor_id": actor_id,
        "action_id": str(row.get("action_id") or ""),
        SEQUENCE_MODE: SEQUENCE_MODE_STEP,
    }
    out: list[dict[str, Any]] = []
    pool = row.get("pool")
    if isinstance(pool, Mapping):
        for seq in pool_sequences(pool):
            for target_id in target_ids:
                out.append({**base, "target_id": target_id, "sequence": list(seq)})
        return out
    raw_choices = row.get("choice_ids")
    if isinstance(raw_choices, list) and raw_choices:
        unavailable = {str(item) for item in row.get("unavailable_choice_ids") or ()}
        for label in raw_choices:
            text = str(label)
            if not text or text in unavailable:
                continue
            for target_id in target_ids:
                out.append({**base, "target_id": target_id, "choice": text})
        return out
    for target_id in target_ids:
        out.append({**base, "target_id": target_id})
    return out


def continuation_payload(
    actor_id: str, progress: Mapping[str, Any], step: Mapping[str, Any],
    target_id: str,
) -> dict[str, Any]:
    return {
        "type": "attack",
        "actor_id": actor_id,
        "attack_id": str(step.get("attack_id") or ""),
        "target_id": target_id,
        "action_id": str(progress.get("action_id") or ""),
        SEQUENCE_ID: str(progress.get("sequence_id") or ""),
        STEP_ID: str(step.get("step_id") or ""),
    }


def check_sequence_intent(
    instance: Any, combat: Mapping[str, Any], intent: Mapping[str, Any],
    actor: Mapping[str, Any], *, scope: str,
) -> None:
    """Engine validation gate for sequence fields and open sequences (C03)."""

    itype = str(intent.get("type") or "")
    if itype not in {"attack", "multiattack"}:
        if has_sequence_fields(intent):
            raise CombatIntentError(
                "sequence fields are only valid on attack or multiattack intents",
                code="sequence_not_allowed",
            )
        return
    from src.engine import turn_control as generic_tc

    entry = generic_tc.read_entry(instance, scope) if scope else None
    control = entry.get("control") if isinstance(entry, Mapping) else None
    actor_id = str(actor.get("actor_id") or "")
    turn_id = turn_id_of(scope, combat, actor_id)
    epoch = int(control["controller_epoch"]) if isinstance(control, Mapping) else 0
    progress = (
        active_progress(control, actor_id=actor_id, turn_id=turn_id, epoch=epoch)
        if isinstance(control, Mapping) else None
    )
    if itype == "multiattack":
        # Structural checks (closed key set, attack-only parts) live in the
        # multiattack validator.  While a sequence is open no fresh Multiattack
        # may start; malformed sequence_id/step_id keys fall through to the
        # structural validator's unknown-field rejection.
        if (
            progress is not None
            and SEQUENCE_ID not in intent and STEP_ID not in intent
        ):
            raise CombatIntentError(
                "a multiattack sequence is already in progress; "
                "continue it with an attack step",
                code="sequence_already_active",
            )
        return
    if not has_sequence_fields(intent):
        if progress is not None:
            raise CombatIntentError(
                "an attack during an open multiattack sequence must carry "
                "sequence_id and step_id",
                code="sequence_required",
            )
        return
    if SEQUENCE_MODE in intent:
        raise CombatIntentError(
            "attack intent has unknown field(s)", code="invalid_sequence_field",
        )
    code, message = validate_continuation(
        control, intent, actor_id=actor_id, turn_id=turn_id, epoch=epoch,
    )
    if code:
        raise CombatIntentError(message, code=code)


def session_progress_fields(
    instance: Any, *, scope: str, engine: Any, combat: Mapping[str, Any],
    prior_progress: Mapping[str, Any] | None, receipt_ref: str | None,
) -> dict[str, Any]:
    """Session extension fields for ``sync_waiting_session`` (C03).

    Computed *before* the turn session is written so the stored
    ``legal_choice_set`` is derived from the advanced sequence progress.
    """

    from src.engine import turn_control as generic_tc
    from src.engine.modules import ruleset_runtime

    entry = generic_tc.read_entry(instance, scope) if scope else None
    control = entry.get("control") if isinstance(entry, Mapping) else None
    if not isinstance(control, Mapping):
        return {"sequence_progress": None}
    epoch = int(control.get("controller_epoch") or 1)
    try:
        current_actor = str(engine._current_actor(dict(combat)))
    except Exception:
        return {"sequence_progress": None}
    turn_id = turn_id_of(scope, combat, current_actor)
    events: list[Mapping[str, Any]] = []
    if receipt_ref:
        row = next(
            (
                item for item in ruleset_runtime.event_ledger(instance)
                if str(item.get("batch_id") or "") == str(receipt_ref)
            ),
            None,
        )
        if isinstance(row, Mapping):
            events = [ev for ev in row.get("events") or [] if isinstance(ev, Mapping)]
    progress = advance_progress(
        prior_progress,
        events=events,
        actor_id=current_actor,
        turn_id=turn_id,
        epoch=epoch,
        receipt_ref=str(receipt_ref or ""),
        combat_active=str(combat.get("status") or "") == "active",
    )
    return {"sequence_progress": progress}


def project_progress(
    instance: Any, *, scope: str, actor_id: str, combat: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Authorized projection of the active progress for the current actor."""

    if not scope or not actor_id:
        return None
    from src.engine import turn_control as generic_tc

    try:
        control = generic_tc.read_control(instance, scope)
    except Exception:
        return None
    return active_progress(
        control, actor_id=actor_id,
        turn_id=turn_id_of(scope, combat, actor_id),
        epoch=int(control.get("controller_epoch") or 1) if isinstance(control, Mapping) else 0,
    )
