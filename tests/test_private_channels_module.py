"""Persistence, privacy filtering and live aliases for private channels."""

from copy import deepcopy

import pytest

from src.engine.game_instance import GameInstance
from src.engine.module_state import ModuleStateError
from src.engine.modules import private_channels as module
from src.migrations.instance import (
    CURRENT_INSTANCE_SCHEMA_VERSION,
    _migrate_v21_to_v22,
    migrate_game_state_payload,
)


def test_migration_moves_legacy_values_without_mutating_input():
    payload = {
        "instance_schema_version": 21,
        "private_log": {"p1": [{"text": "secret"}]},
        "table_talk": [{"id": "party", "visibility": "party"}],
        "modules": {"extension": {"schema_version": 9, "opaque": True}},
    }
    before = deepcopy(payload)
    migrated = migrate_game_state_payload(payload)
    assert payload == before
    assert "private_log" not in migrated and "table_talk" not in migrated
    assert migrated["modules"]["private_channels"] == {
        "schema_version": 1, "private_log": payload["private_log"], "table_talk": payload["table_talk"],
        "appeal_counts": {}, "utterances": [], "next_seq": 1,
    }
    assert migrated["modules"]["extension"] == payload["modules"]["extension"]
    assert migrate_game_state_payload(migrated) == migrated


@pytest.mark.parametrize("slot", [{}, {"schema_version": 99, "opaque": [1]}, module.fresh()])
def test_migration_preserves_existing_slots_and_is_idempotent(slot):
    payload = {"instance_schema_version": 21, "private_log": {"old": []}, "table_talk": [],
               "modules": {"private_channels": slot}}
    migrated = _migrate_v21_to_v22(payload)
    assert migrated["modules"]["private_channels"] is slot
    before = deepcopy(migrated)
    assert _migrate_v21_to_v22(migrated) == before


@pytest.mark.parametrize("value", [None, False, 1, "invalid"])
def test_missing_or_invalid_containers_default(value):
    payload = _migrate_v21_to_v22({"private_log": value, "table_talk": value})
    assert payload["modules"]["private_channels"] == module.fresh()
    assert module.ensure({"schema_version": 1, "private_log": value, "table_talk": value}) == module.fresh()
    assert module.ensure(value) == module.fresh()


def test_properties_keep_assigned_objects_and_round_trip():
    instance = GameInstance(game_key=("web", "private-module", "bot"))
    logs = {"p1": [{"text": "secret"}]}
    talks = [{"id": "a", "visibility": "party"}]
    module.replace_private_log(instance, logs)
    module.replace_table_talk(instance, talks)
    slot = instance.modules["private_channels"]
    assert module.private_log(instance) is logs is slot["private_log"]
    assert module.table_talk(instance) is talks is slot["table_talk"]
    module.private_log(instance)["p1"].append({"text": "another secret"})
    saved = instance.to_dict()
    assert "private_log" not in saved and "table_talk" not in saved
    restored = GameInstance.from_dict(saved)
    assert module.private_log(restored) == logs
    assert module.table_talk(restored) == talks
    assert restored.to_dict()["modules"]["private_channels"] == saved["modules"]["private_channels"]
    module.replace_private_log(instance, {})
    module.replace_table_talk(instance, [])
    assert logs and talks  # replacement does not clear the old containers


def test_decode_filters_before_truncating_and_ensure_keeps_list_identity():
    entries = [{"id": str(i), "visibility": "party"} for i in range(60)]
    entries.extend([None, "invalid", {"id": "secret", "visibility": "private"}, {}])
    slot = {"schema_version": 1, "private_log": {}, "table_talk": entries}
    assert module.ensure(slot) is slot
    assert slot["table_talk"] is entries
    assert [item["id"] for item in entries] == [str(i) for i in range(10, 60)]
    before = deepcopy(slot)
    assert module.ensure(slot) == before
    instance = GameInstance.from_dict({"game_key": ["web", "filter", "bot"], "state": "created",
                                      "table_talk": entries + [{"visibility": "private"}]})
    assert module.table_talk(instance) == entries


def test_failed_save_removal_preserves_live_list_and_other_exchanges():
    instance = GameInstance(game_key=("web", "rollback", "bot"))
    entries = [{"id": "keep", "visibility": "party"}, {"id": "remove", "visibility": "party"}]
    module.replace_table_talk(instance, entries)
    module.remove_table_talk_exchange(instance, "remove")
    assert module.table_talk(instance) is entries
    assert entries == [{"id": "keep", "visibility": "party"}]


def test_future_instance_and_module_versions_fail_closed():
    with pytest.raises(ValueError, match="unsupported game instance schema"):
        migrate_game_state_payload({"instance_schema_version": CURRENT_INSTANCE_SCHEMA_VERSION + 1})
    slot = {"schema_version": 99, "table_talk": [{"visibility": "private"}], "extra": [1]}
    before = deepcopy(slot)
    assert module.ensure(slot) is slot
    instance = GameInstance(game_key=("web", "future", "bot"), modules={"private_channels": slot})
    for field in ("private_log", "table_talk"):
        with pytest.raises(ModuleStateError):
            getattr(module, field)(instance)
        with pytest.raises(ModuleStateError):
            getattr(module, f"replace_{field}")(instance, None)
    assert instance.to_dict()["modules"]["private_channels"] == before


# --------------------------------------------------------------- speech timeline


def test_a_slot_written_before_the_timeline_gains_numbers_and_a_cursor():
    # A1 stored lines without numbers. Leaving them unnumbered would make every
    # ``since`` filter treat them as "before the cursor" and hide the history.
    slot = {
        "schema_version": 1, "private_log": {}, "table_talk": [],
        "utterances": [{"id": "a", "text": "一"}, {"id": "b", "text": "二"}],
    }
    repaired = module.ensure(slot)
    assert [item["seq"] for item in repaired["utterances"]] == [1, 2]
    assert repaired["next_seq"] == 3


def test_numbers_already_in_order_are_not_rewritten():
    # Renumbering would move a cursor a client is already holding to a different
    # line, so an ordered store is left exactly as it is.
    slot = {
        "schema_version": 1, "private_log": {}, "table_talk": [],
        "utterances": [{"id": "a", "seq": 7}, {"id": "b", "seq": 9}],
        "next_seq": 10,
    }
    repaired = module.ensure(slot)
    assert [item["seq"] for item in repaired["utterances"]] == [7, 9]
    assert repaired["next_seq"] == 10


def test_a_missing_number_continues_from_the_highest_one_seen():
    # The realistic mixed save: numbered lines, then lines written by a binary
    # that predates numbering. The newcomers continue the sequence in place
    # instead of pushing every existing number down.
    slot = {
        "schema_version": 1, "private_log": {}, "table_talk": [],
        "utterances": [{"id": "a", "seq": 5}, {"id": "b"}, {"id": "c", "seq": 7}],
        "next_seq": 8,
    }
    repaired = module.ensure(slot)
    assert [item["seq"] for item in repaired["utterances"]] == [5, 6, 7]
    assert repaired["next_seq"] == 8


def test_a_stored_cursor_behind_its_lines_is_lifted_not_rewound():
    # A gap is harmless; a reused number is not. A stale cursor is corrected
    # upwards so the next line cannot take a number already spoken.
    slot = {
        "schema_version": 1, "private_log": {}, "table_talk": [],
        "utterances": [{"id": "a", "seq": 3}, {"id": "b", "seq": 5}],
        "next_seq": 2,
    }
    repaired = module.ensure(slot)
    assert repaired["next_seq"] == 6
    assert [item["seq"] for item in repaired["utterances"]] == [3, 5]


def test_appending_hands_out_the_number_and_moves_the_cursor():
    instance = GameInstance(game_key=("web", "timeline", "numbering"))
    assert module.speech_cursor(instance) == 0
    assert module.append_utterance(instance, {"id": "a", "text": "一"}) == 1
    assert module.append_utterance(instance, {"id": "b", "text": "二"}) == 2
    assert module.speech_cursor(instance) == 2
    assert module.utterances(instance)[0]["seq"] == 1


def test_a_removed_line_does_not_give_its_number_back():
    # The failed-save rollback removes the line, but a reader may already have
    # seen that number in flight. Reusing it would hide the next line.
    instance = GameInstance(game_key=("web", "timeline", "rollback"))
    module.append_utterance(instance, {"id": "a", "text": "一"})
    module.append_utterance(instance, {"id": "b", "text": "二"})
    module.remove_utterance(instance, "b")
    assert module.append_utterance(instance, {"id": "c", "text": "三"}) == 3
    assert [item["seq"] for item in module.utterances(instance)] == [1, 3]


def test_trimming_the_window_keeps_the_cursor_above_the_surviving_lines():
    instance = GameInstance(game_key=("web", "timeline", "window"))
    for index in range(module.MAX_UTTERANCES + 2):
        module.append_utterance(instance, {"id": f"u{index}", "text": str(index)})
    entries = module.utterances(instance)
    assert len(entries) == module.MAX_UTTERANCES
    assert entries[0]["seq"] == 3
    assert module.speech_cursor(instance) == module.MAX_UTTERANCES + 2


def test_restoring_speech_keeps_the_higher_cursor():
    # Publication replaces ``modules`` wholesale. A copy taken before someone
    # spoke must not wind the counter back past numbers already handed out —
    # but the surviving lines alone cannot say how far it went if they were
    # emptied, so the captured cursor has to travel with them.
    instance = GameInstance(game_key=("web", "timeline", "restore"))
    slot = module.get_module_state(instance, module.MODULE_NAME)
    slot["next_seq"] = 9  # eight lines were handed out and then dropped
    captured = module.capture_speech(instance)
    slot["next_seq"] = 1  # the staged copy predates all of them

    module.restore_speech(instance, captured)

    assert module.speech_cursor(instance) == 8
    assert module.append_utterance(instance, {"id": "b", "text": "二"}) == 9
