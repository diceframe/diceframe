"""RECEIPT-01: unified EventBatch identity, replay and conflict contract."""

from copy import deepcopy
import json

import pytest

import test_dnd2024_failed_d20_windows as f
import test_dnd2024_free_casting as fc
from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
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


def test_bool_vs_int_event_payload_is_rejected_as_conflict():
    batch_bool = _batch(events=[{"type": "x", "flag": True}])
    snapshot, ledger, dup = apply_event_batch({"version": 0}, [], batch_bool, _reducer)
    assert not dup
    batch_int = _batch(events=[{"type": "x", "flag": 1}])
    with pytest.raises(EventBatchError):
        apply_event_batch(snapshot, ledger, batch_int, _reducer)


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
    assert retry["events"] == first["events"]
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


def test_combat_retry_returns_original_receipt_and_conflicts_rejected(runtime):
    engine, instance = f.monk_instance(runtime, fc._sheet(runtime, "class:wizard", 18))
    intent = {
        "intent_id": "combat-start-1",
        "type": "combat.start",
        "expected_version": 0,
        "submitted_by": "gm",
        "encounter_preset_id": "goblin_patrol",
    }
    first = engine.resolve_intent(instance, deepcopy(intent), f.SequenceRng([20, 1]))
    assert first["ok"] is True
    applied = engine.apply_batch(instance, first["event_batch"])
    assert applied["applied"] is True

    # Replay with _NoRng returns identical receipt
    retry = engine.resolve_intent(instance, deepcopy(intent), _NoRng())
    assert retry["ok"] is True and retry["replayed"] is True
    assert retry["event_batch"] == first["event_batch"]

    # Reused intent_id with different payload / expected_version / type rejected
    for change in (
        {"expected_version": 1},
        {"encounter_preset_id": "other_preset"},
        {"type": "combat.end"},
        {"submitted_by": "other_user"},
    ):
        rejected = engine.resolve_intent(instance, {**intent, **change}, _NoRng())
        assert not rejected["ok"] and rejected["code"] == "INTENT_ID_CONFLICT", change


def test_save_reload_preserves_replay_protection(runtime):
    instance = f.monk_instance(
        runtime, fc._sheet(runtime, "class:wizard", 18, free_cast={"spell_mastery_1": "spell:mage_armor"}),
    )[1]
    engine = runtime._exploration_engine("en")
    intent = _intent(instance)
    first = engine.resolve_intent(instance, deepcopy(intent), f.SequenceRng([]))
    assert first["ok"], first
    assert engine.apply_batch(instance, first["event_batch"])["applied"]

    # Round trip through serialization
    reloaded = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))

    # Retry on reloaded instance works without RNG
    retry = engine.resolve_intent(reloaded, deepcopy(intent), _NoRng())
    assert retry["ok"] is True and retry["replayed"] is True
    assert retry["event_batch"] == first["event_batch"]

    # Conflicting intent on reloaded instance rejected
    conflict = engine.resolve_intent(reloaded, {**intent, "slot_level": 3}, _NoRng())
    assert conflict["ok"] is False and conflict["code"] == "INTENT_ID_CONFLICT"


def test_exploration_rejections_without_runtime_slot_do_not_materialize_it(runtime):
    """Replay lookup and validation are pure reads (#971 READ-01 alignment)."""

    instance = GameInstance(
        game_key=("test", "receipt-01", "no-runtime-slot"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": {}}
    instance.modules.pop(ruleset_runtime.MODULE_NAME, None)
    before = deepcopy(instance.modules)
    engine = runtime._exploration_engine("en")

    for intent in (
        # Unsupported intent type: rejected before any state read.
        {
            "intent_id": "probe-type", "type": "exploration.unknown",
            "expected_version": 0, "submitted_by": "gm", "actor_id": "player:gm",
        },
        # Supported type but stale version: the state read must stay pure.
        {
            "intent_id": "probe-version", "type": "exploration.cast_spell",
            "expected_version": 5, "submitted_by": "gm", "actor_id": "player:gm",
            "spell_ref": "spell:mage_armor",
        },
        # Non-JSON payload: a structured rejection, never a leaked TypeError.
        {
            "intent_id": "probe-json", "type": "exploration.cast_spell",
            "expected_version": 0, "submitted_by": "gm", "actor_id": "player:gm",
            "spell_ref": "spell:mage_armor", "unexpected": {1, 2},
        },
    ):
        rejected = engine.resolve_intent(instance, intent, _NoRng())
        assert rejected["ok"] is False
        assert rejected["code"] == "INVALID_INTENT"
        assert instance.modules == before
        assert ruleset_runtime.MODULE_NAME not in instance.modules

    assert engine.validate_intent(instance, {
        "intent_id": "probe-validate", "type": "exploration.cast_spell",
        "expected_version": 0, "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:mage_armor", "unexpected": {1, 2},
    }) == {"ok": False, "code": "INVALID_INTENT", "error": "intent must be JSON serializable"}
    assert instance.modules == before


def test_replay_lookup_with_non_json_intent_is_a_structured_rejection(runtime):
    """A non-serializable retry cannot match a JSON ledger receipt; reject it cleanly."""

    instance = GameInstance(
        game_key=("test", "receipt-01", "non-json-replay"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": {}}
    instance.modules[ruleset_runtime.MODULE_NAME] = {
        "schema_version": ruleset_runtime.SCHEMA_VERSION,
        "binding": {"id": "core:dnd2024", "version": 1, "state_schema_version": 1},
        "state": {"state_schema_version": 1},
        "event_ledger": [{
            "batch_id": "batch_deadbeef",
            "intent_id": "cast-once",
            "intent_type": "exploration.cast_spell",
            "expected_version": 0,
            "result_version": 1,
            "events": [{"type": "intent.submitted"}],
        }],
    }
    before = deepcopy(instance.modules)
    engine = runtime._exploration_engine("en")

    rejected = engine.resolve_intent(instance, {
        "intent_id": "cast-once", "type": "exploration.cast_spell",
        "expected_version": 0, "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:mage_armor", "unexpected": {1, 2},
    }, _NoRng())
    assert rejected["ok"] is False
    assert rejected["code"] == "INVALID_INTENT"
    assert "JSON" in rejected["error"]
    assert instance.modules == before


def test_rollback_marker_rewinds_ledger_so_retrying_with_new_payload_succeeds(runtime):
    instance = f.monk_instance(
        runtime, fc._sheet(runtime, "class:wizard", 18, free_cast={"spell_mastery_1": "spell:mage_armor"}),
    )[1]
    engine = runtime._exploration_engine("en")
    intent_base = _intent(instance)

    # Apply batch 1 (pre-rollback)
    res1 = engine.resolve_intent(instance, deepcopy(intent_base), f.SequenceRng([]))
    assert res1["ok"] is True
    assert engine.apply_batch(instance, res1["event_batch"])["applied"]

    # Snapshot before batch 2
    snapshot = ruleset_runtime.round_entry_snapshot(instance)

    # Apply batch 2 (to be rolled back)
    intent2 = {**intent_base, "intent_id": "cast-rolled-back", "expected_version": 1, "slot_level": 1}
    res2 = engine.resolve_intent(instance, deepcopy(intent2), f.SequenceRng([]))
    assert res2["ok"] is True
    assert engine.apply_batch(instance, res2["event_batch"])["applied"]

    # Roll back to snapshot
    assert ruleset_runtime.restore_round_entry(instance, snapshot) is True
    assert ruleset_runtime.state(instance)["version"] == 1

    # Pre-rollback intent_base is STILL conflict-protected
    conflict1 = engine.resolve_intent(instance, {**intent_base, "slot_level": 2}, _NoRng())
    assert conflict1["ok"] is False and conflict1["code"] == "INTENT_ID_CONFLICT"

    # But rolled back intent_id can now be submitted with a NEW payload and succeeds!
    intent2_new = {**intent_base, "intent_id": "cast-rolled-back", "expected_version": 1, "slot_level": 2}
    res2_new = engine.resolve_intent(instance, intent2_new, f.SequenceRng([]))
    assert res2_new["ok"] is True
    assert engine.apply_batch(instance, res2_new["event_batch"])["applied"]
