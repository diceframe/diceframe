"""RECEIPT-01: unified EventBatch identity, replay and conflict contract."""

from copy import deepcopy

import pytest

import test_dnd2024_failed_d20_windows as f
import test_dnd2024_free_casting as fc
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError, apply_event_batch, stable_batch_id


def _reducer(state, event):
    state["total"] = state.get("total", 0) + int(event.get("n", 0))


def _batch(**over):
    batch = {
        "batch_id": "batch_a",
        "intent_id": "i1",
        "intent_type": "t.one",
        "expected_version": 0,
        "result_version": 1,
        "events": [{"type": "x", "n": 2}],
    }
    batch.update(over)
    return batch


def _applied():
    snapshot, ledger, dup = apply_event_batch({"version": 0}, [], _batch(), _reducer)
    assert not dup
    return snapshot, ledger


def test_identical_replay_is_duplicate_noop():
    snapshot, ledger = _applied()
    again, again_ledger, dup = apply_event_batch(snapshot, ledger, _batch(), _reducer)
    assert dup and again == snapshot and again_ledger == ledger
    assert snapshot["total"] == 2


@pytest.mark.parametrize(
    "override",
    [
        {"events": [{"type": "x", "n": 99}]},
        {"expected_version": 5, "result_version": 6},
        {"result_version": 7},
        {"intent_type": "t.other"},
        {"intent_id": "i2"},
    ],
)
def test_same_batch_id_with_different_contents_is_rejected(override):
    snapshot, ledger = _applied()
    with pytest.raises(EventBatchError):
        apply_event_batch(snapshot, ledger, _batch(**override), _reducer)


def test_same_intent_id_with_different_batch_id_is_rejected():
    snapshot, ledger = _applied()
    other = _batch(batch_id="batch_b", expected_version=1, result_version=2)
    with pytest.raises(EventBatchError):
        apply_event_batch(snapshot, ledger, other, _reducer)
    assert snapshot["version"] == 1


def test_legacy_entries_without_optional_fields_still_replay_and_conflict():
    legacy = {"batch_id": "batch_a", "intent_id": "i1", "events": [{"type": "x", "n": 2}]}
    snapshot = {"version": 1, "total": 2}
    _, _, dup = apply_event_batch(snapshot, [legacy], _batch(), _reducer)
    assert dup
    with pytest.raises(EventBatchError):
        apply_event_batch(snapshot, [legacy], _batch(events=[{"type": "x", "n": 3}]), _reducer)


def test_distinct_intents_apply_sequentially():
    snapshot, ledger = _applied()
    second = _batch(batch_id="batch_b", intent_id="i2", expected_version=1, result_version=2)
    snapshot, ledger, dup = apply_event_batch(snapshot, ledger, second, _reducer)
    assert not dup and snapshot["total"] == 4 and len(ledger) == 2


def test_stable_batch_id_format_is_unchanged():
    value = stable_batch_id({"intent_id": "a"}, 0)
    assert value.startswith("batch_") and len(value) == 38


class _NoRng:
    def __getattr__(self, name):
        raise AssertionError("retry must not consume RNG")


@pytest.fixture(scope="module")
def runtime():
    return Dnd2024Runtime()


def _intent(instance, **extra):
    version = f._state(instance).get("version", 0)
    return {
        "intent_id": "cast-once",
        "type": "exploration.cast_spell",
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "expected_version": version,
        "spell_ref": "spell:mage_armor",
        "slot_level": 1,
        "target_ids": ["player:gm"],
        **extra,
    }


def test_exploration_retry_returns_original_receipt_and_conflicts_rejected(runtime):
    instance = f.monk_instance(
        runtime, fc._sheet(runtime, "class:wizard", 18, free_cast={"spell_mastery_1": "spell:mage_armor"}),
    )[1]
    engine = runtime._exploration_engine("en")
    intent = _intent(instance)
    first = engine.resolve_intent(instance, deepcopy(intent), f.SequenceRng([]))
    assert first["ok"], first
    assert engine.apply_batch(instance, first["event_batch"])["applied"]
    # Version is now stale, yet the genuine retry returns the original receipt.
    retry = engine.resolve_intent(instance, deepcopy(intent), _NoRng())
    assert retry["ok"] and retry["replayed"] is True
    assert retry["event_batch"] == first["event_batch"]
    assert engine.apply_batch(instance, retry["event_batch"])["duplicate"]
    # The same intent_id with any different content is a conflict.
    for change in (
        {"slot_level": 2},
        {"actor_id": "player:other"},
        {"type": "exploration.roll_treasure"},
        {"expected_version": intent["expected_version"] + 1},
    ):
        rejected = engine.resolve_intent(instance, {**intent, **change}, _NoRng())
        assert not rejected["ok"] and rejected["code"] == "INTENT_ID_CONFLICT", change


def test_exploration_batch_id_binds_full_intent(runtime):
    instance = f.monk_instance(
        runtime, fc._sheet(runtime, "class:wizard", 18, free_cast={"spell_mastery_1": "spell:mage_armor"}),
    )[1]
    engine = runtime._exploration_engine("en")
    intent = _intent(instance)
    batch = engine.resolve_intent(instance, intent, f.SequenceRng([]))["event_batch"]
    assert batch["batch_id"] == stable_batch_id(intent, intent["expected_version"])
    other = engine.resolve_intent(
        instance, {**intent, "slot_level": 2, "intent_id": "cast-two"}, f.SequenceRng([]),
    )
    assert other["event_batch"]["batch_id"] != batch["batch_id"]
