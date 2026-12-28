"""Action idempotency record tests (L3b, ABI §5.4/§10)."""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.plugin_host.mechanics import (
    ActionRecord,
    MechanicsRuntimeError,
    action_request_digest,
)
from src.plugin_host.mechanics.idempotency import (
    MAX_ACTION_RECORDS,
    MAX_ACTION_RECORDS_BYTES,
    read_action_record,
    write_action_record,
)
from src.plugin_host.mechanics.payload import canonical_json


def _error_code(callable_, *args, **kwargs) -> str:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value.code


def _digest(**overrides):
    values = {
        "hook": "resolve",
        "plugin_id": "example.pack",
        "contribution_id": "core-mechanics",
        "actor_ref": "player:hero-1",
        "action_id": "act-1",
        "round_number": 1,
        "turn_index": 0,
        "input_payload": {"intent": {"type": "use", "params": {"x": 1}}},
    }
    values.update(overrides)
    return action_request_digest(**values)


def _record(**overrides) -> ActionRecord:
    values = {
        "request_digest": _digest(),
        "response": {"ok": True, "derived": {"demo.roll": "0x0000000c"}},
        "rng_receipts": ({"stream": 1, "sides": 20, "value": 12, "counter": 0},),
        "effects": ({"op": "deal_damage", "target": {"kind": "npc", "id": "goblin", "source": "module:example.pack"}, "amount": 3},),
        "state_digest": "sha256:" + "1" * 64,
    }
    values.update(overrides)
    return ActionRecord(**values)


def test_request_digest_is_stable_and_field_sensitive() -> None:
    assert _digest() == _digest()
    assert _digest(input_payload={"intent": {"type": "use", "params": {"x": 1}}}) == _digest()
    assert _digest(input_payload={"intent": {"type": "use", "params": {"x": 2}}}) != _digest()
    assert _digest(action_id="act-2") != _digest()
    assert _digest(hook="on_event") != _digest()
    assert _digest(actor_ref="player:hero-2") != _digest()
    assert _digest(round_number=2) != _digest()
    assert _digest(turn_index=1) != _digest()
    assert _digest(plugin_id="other.pack") != _digest()
    assert _digest(contribution_id="other") != _digest()
    assert _digest().startswith("sha256:")


def test_missing_action_record_is_none() -> None:
    assert read_action_record({}, "act-1") is None
    assert read_action_record({"actions": {}}, "act-1") is None


def test_write_then_read_roundtrip_is_isolated_from_mutation() -> None:
    slot: dict = {}
    record = _record()
    write_action_record(slot, "act-1", record)
    loaded = read_action_record(slot, "act-1")
    assert loaded == record
    loaded.response["derived"]["demo.roll"] = "changed"  # type: ignore[index]
    assert read_action_record(slot, "act-1").response == record.response
    stored = deepcopy(slot["actions"]["act-1"])
    assert stored["request_digest"] == record.request_digest


def test_empty_action_id_is_not_recorded() -> None:
    slot: dict = {}
    write_action_record(slot, "", _record())
    assert "actions" not in slot


def test_corrupt_action_records_fail_closed() -> None:
    assert _error_code(read_action_record, {"actions": []}, "act-1") == "mechanics_payload_invalid"
    for broken in (
        {"request_digest": "sha256:" + "0" * 64},
        {"request_digest": "bad", "response": {}, "rng_receipts": [], "effects": [], "state_digest": ""},
        {"request_digest": "sha256:" + "0" * 64, "response": [], "rng_receipts": [], "effects": [], "state_digest": ""},
        {"request_digest": "sha256:" + "0" * 64, "response": {}, "rng_receipts": {}, "effects": [], "state_digest": ""},
        {"request_digest": "sha256:" + "0" * 64, "response": {}, "rng_receipts": ["x"], "effects": [], "state_digest": ""},
        {"request_digest": "sha256:" + "0" * 64, "response": {}, "rng_receipts": [], "effects": [1], "state_digest": ""},
        {"request_digest": "sha256:" + "0" * 64, "response": {}, "rng_receipts": [], "effects": [], "state_digest": 1},
    ):
        assert _error_code(read_action_record, {"actions": {"act-1": broken}}, "act-1") == (
            "mechanics_payload_invalid"
        )

    assert _error_code(
        write_action_record, {"actions": []}, "act-1", _record(),
    ) == "mechanics_payload_invalid"


def test_action_record_table_evicts_oldest_record_and_budget() -> None:
    slot: dict = {
        "budget": {
            "actions": {
                "act-0": {"calls": 1, "fuel": 1, "elapsed_ms": 1},
                "act-50": {"calls": 1, "fuel": 1, "elapsed_ms": 1},
            }
        }
    }
    for index in range(MAX_ACTION_RECORDS):
        write_action_record(slot, f"act-{index}", _record())
    assert len(slot["actions"]) == MAX_ACTION_RECORDS
    # Rewriting an existing action still succeeds at the cap.
    write_action_record(slot, "act-0", _record())
    assert "act-0" in slot["actions"]
    # A new record evicts the oldest key and its budget entry, never failing.
    write_action_record(slot, "act-overflow", _record())
    assert len(slot["actions"]) == MAX_ACTION_RECORDS
    assert "act-0" not in slot["actions"]
    assert "act-1" in slot["actions"]
    assert "act-overflow" in slot["actions"]
    assert "act-0" not in slot["budget"]["actions"]
    assert "act-50" in slot["budget"]["actions"]

def test_action_record_table_enforces_total_byte_budget() -> None:
    slot: dict = {}
    big = "x" * 400_000
    for index in range(20):
        write_action_record(
            slot, f"act-{index}", _record(response={"ok": True, "data": big}),
        )
        assert len(canonical_json(slot["actions"])) <= MAX_ACTION_RECORDS_BYTES
    assert "act-19" in slot["actions"]
    assert "act-0" not in slot["actions"]
    too_big = "y" * (MAX_ACTION_RECORDS_BYTES + 1)
    assert _error_code(
        write_action_record, slot, "act-huge",
        _record(response={"ok": True, "data": too_big}),
    ) == "mechanics_payload_too_large"
