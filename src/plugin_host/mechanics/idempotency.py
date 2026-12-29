"""Action idempotency records and replay lookup (ABI v1 §5.4, §10).

A committed ``action_id`` keeps its validated response, RNG receipts and
validated effects in the contribution slot so a repeated request returns the
recorded result without re-running the guest or re-rolling dice.  Reusing the
same ``action_id`` for a different request (hook / actor / round / input)
fails closed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from .diagnostics import MechanicsRuntimeError
from .payload import canonical_json

MAX_ACTION_RECORDS = 256
MAX_ACTION_RECORDS_BYTES = 4 * 1024 * 1024
_ACTION_FIELDS = frozenset({"request_digest", "response", "rng_receipts", "effects", "state_digest"})


@dataclass(frozen=True, slots=True)
class ActionRecord:
    """One committed action outcome kept for idempotent replay."""

    request_digest: str
    response: Mapping[str, Any]
    rng_receipts: tuple[dict[str, Any], ...]
    effects: tuple[dict[str, Any], ...]
    state_digest: str


def _invalid(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_payload_invalid", detail)


def action_request_digest(
    *,
    hook: str,
    plugin_id: str,
    contribution_id: str,
    actor_ref: str,
    action_id: str,
    round_number: int,
    turn_index: int,
    input_payload: Any,
) -> str:
    """Stable identity of one action request (excludes mutable game state)."""

    material = {
        "action_id": action_id,
        "actor": actor_ref,
        "contribution_id": contribution_id,
        "hook": hook,
        "input": input_payload,
        "plugin_id": plugin_id,
        "round": int(round_number),
        "turn_index": int(turn_index),
    }
    return "sha256:" + hashlib.sha256(canonical_json(material)).hexdigest()


def _record_to_mapping(record: ActionRecord) -> dict[str, Any]:
    return {
        "request_digest": record.request_digest,
        "response": deepcopy(dict(record.response)),
        "rng_receipts": [deepcopy(item) for item in record.rng_receipts],
        "effects": [deepcopy(item) for item in record.effects],
        "state_digest": record.state_digest,
    }


def read_action_record(slot: Mapping[str, Any], action_id: str) -> ActionRecord | None:
    """Return the stored record for ``action_id``, or ``None`` when absent."""

    actions = slot.get("actions")
    if actions is None:
        return None
    if not isinstance(actions, Mapping):
        raise _invalid("actions slot is not an object")
    raw = actions.get(action_id)
    if raw is None:
        return None
    if not isinstance(raw, Mapping) or set(raw) != _ACTION_FIELDS:
        raise _invalid("stored action record has an invalid shape")
    digest = raw.get("request_digest")
    response = raw.get("response")
    receipts = raw.get("rng_receipts")
    effects = raw.get("effects")
    state_digest = raw.get("state_digest")
    if not isinstance(digest, str) or not digest.startswith("sha256:"):
        raise _invalid("stored action record digest is invalid")
    if not isinstance(response, Mapping) or not isinstance(state_digest, str):
        raise _invalid("stored action record payload is invalid")
    if not isinstance(receipts, list) or not isinstance(effects, list):
        raise _invalid("stored action record lists are invalid")
    normalised_receipts: list[dict[str, Any]] = []
    for item in receipts:
        if not isinstance(item, Mapping):
            raise _invalid("stored RNG receipt is invalid")
        normalised_receipts.append(deepcopy(dict(item)))
    normalised_effects: list[dict[str, Any]] = []
    for item in effects:
        if not isinstance(item, Mapping):
            raise _invalid("stored effect is invalid")
        normalised_effects.append(deepcopy(dict(item)))
    return ActionRecord(
        request_digest=digest,
        response=deepcopy(dict(response)),
        rng_receipts=tuple(normalised_receipts),
        effects=tuple(normalised_effects),
        state_digest=state_digest,
    )


def write_action_record(slot: dict[str, Any], action_id: str, record: ActionRecord) -> None:
    """Persist one action record, bounding the table size."""

    if not action_id:
        return
    actions = slot.get("actions")
    if actions is None:
        actions = {}
        slot["actions"] = actions
    if not isinstance(actions, dict):
        raise _invalid("actions slot is not an object")
    def _evict(oldest_id: str) -> None:
        actions.pop(oldest_id, None)
        budget = slot.get("budget")
        if isinstance(budget, Mapping):
            budget_actions = budget.get("actions")
            if isinstance(budget_actions, dict):
                budget_actions.pop(oldest_id, None)

    if action_id not in actions:
        while len(actions) >= MAX_ACTION_RECORDS:
            _evict(next(iter(actions)))
    candidate = _record_to_mapping(record)
    if len(canonical_json(candidate)) > MAX_ACTION_RECORDS_BYTES:
        raise MechanicsRuntimeError(
            "mechanics_payload_too_large",
            "action record exceeds the per-contribution byte budget",
        )
    actions[action_id] = candidate
    while len(actions) > 1 and len(canonical_json(actions)) > MAX_ACTION_RECORDS_BYTES:
        oldest = next(iter(actions))
        if oldest == action_id:
            break
        _evict(oldest)
    if len(canonical_json(actions)) > MAX_ACTION_RECORDS_BYTES:
        actions.pop(action_id, None)
        raise MechanicsRuntimeError(
            "mechanics_payload_too_large",
            "action records exceed the per-contribution byte budget",
        )


__all__ = [
    "MAX_ACTION_RECORDS",
    "MAX_ACTION_RECORDS_BYTES",
    "ActionRecord",
    "action_request_digest",
    "read_action_record",
    "write_action_record",
]
