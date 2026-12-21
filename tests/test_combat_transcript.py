"""Unit tests for the bounded in-combat narrative transcript module slot."""

from __future__ import annotations

from types import SimpleNamespace

from src.engine.module_state import ensure_module_states
from src.engine.modules import combat_transcript


def _instance() -> SimpleNamespace:
    return SimpleNamespace(modules={})


def test_append_trims_and_sequences():
    inst = _instance()
    assert combat_transcript.append_line(
        inst, speaker_id="player:u1", speaker_name="Aria", kind="speech", text="   ",
    ) is None
    assert combat_transcript.append_line(
        inst, speaker_id="player:u1", speaker_name="Aria", kind="unknown", text="hi",
    ) is None
    first = combat_transcript.append_line(
        inst, speaker_id="player:u1", speaker_name="Aria", kind="speech", text="hello",
        round_number=1, turn_index=0,
    )
    second = combat_transcript.append_line(
        inst, speaker_id="gm", speaker_name="GM", kind="gm_narration", text="x" * 600,
    )
    assert first["seq"] == 1 and second["seq"] == 2
    assert len(second["text"]) == combat_transcript.MAX_LINE_CHARS
    for index in range(combat_transcript.MAX_ENTRIES + 5):
        combat_transcript.append_line(
            inst, speaker_id="player:u1", speaker_name="Aria", kind="ally_line", text=f"line {index}",
        )
    rows = combat_transcript.entries(inst)
    assert len(rows) == combat_transcript.MAX_ENTRIES
    assert rows[-1]["text"] == f"line {combat_transcript.MAX_ENTRIES + 4}"
    assert [row["seq"] for row in rows] == sorted(row["seq"] for row in rows)
    assert len({row["seq"] for row in rows}) == len(rows)


def test_reset_clear_and_beat_budget():
    inst = _instance()
    combat_transcript.append_line(
        inst, speaker_id="player:u1", speaker_name="Aria", kind="speech", text="hello",
    )
    assert combat_transcript.beat_available(inst, 1)
    combat_transcript.record_beat_call(inst, 1)
    assert not combat_transcript.beat_available(inst, 1)
    assert combat_transcript.beat_available(inst, 2)
    for round_number in range(2, 9):
        combat_transcript.record_beat_call(inst, round_number)
    assert not combat_transcript.beat_available(inst, 9)
    combat_transcript.reset_for_combat(inst)
    assert combat_transcript.entries(inst) == []
    assert combat_transcript.beat_available(inst, 1)
    combat_transcript.append_line(
        inst, speaker_id="player:u1", speaker_name="Aria", kind="speech", text="hello",
    )
    combat_transcript.clear(inst)
    assert combat_transcript.entries(inst) == []


def test_recent_window_and_visible_projection():
    inst = _instance()
    assert combat_transcript.recent(inst) == []
    for index in range(20):
        kind = "speech" if index % 2 == 0 else "ally_line"
        combat_transcript.append_line(
            inst, speaker_id="player:u1", speaker_name="Aria", kind=kind,
            text=f"entry-{index}", round_number=1,
        )
    recent = combat_transcript.recent(inst, max_entries=3, max_chars=1000)
    assert [row["text"] for row in recent] == ["entry-17", "entry-18", "entry-19"]
    only_speech = combat_transcript.recent(inst, kinds=("speech",), max_entries=10, max_chars=1000)
    assert all(row["kind"] == "speech" for row in only_speech)
    bounded = combat_transcript.recent(inst, max_entries=20, max_chars=30)
    assert sum(len(row["text"]) for row in bounded) <= 30
    assert bounded[-1]["text"] == "entry-19"
    visible = combat_transcript.visible(inst)
    assert set(visible[0]) == {"seq", "speaker_id", "speaker_name", "kind", "text", "round"}
    assert "beat_calls" not in visible[0]


def test_ensure_repairs_slot_and_seeds_old_saves():
    assert combat_transcript.ensure(None) == combat_transcript.fresh()
    assert combat_transcript.ensure({"schema_version": 99, "entries": ["keep"]}) == {
        "schema_version": 99, "entries": ["keep"],
    }
    repaired = combat_transcript.ensure({
        "schema_version": 1, "entries": ["bad", {"kind": "speech", "speaker_id": "gm", "text": " ok "}],
        "beat_calls": "x", "beat_round": True,
    })
    assert len(repaired["entries"]) == 1 and repaired["entries"][0]["text"] == "ok"
    assert repaired["beat_calls"] == 0 and repaired["beat_round"] == 0
    seeded = ensure_module_states({})
    assert seeded[combat_transcript.MODULE_NAME] == combat_transcript.fresh()


def test_has_ally_line_is_scoped_by_speaker_round_and_turn():
    inst = _instance()
    assert not combat_transcript.has_ally_line(inst, "player:u1", 1, 0)
    combat_transcript.append_line(
        inst, speaker_id="player:u1", speaker_name="Aria", kind="ally_line", text="hi",
        round_number=1, turn_index=0,
    )
    assert combat_transcript.has_ally_line(inst, "player:u1", 1, 0)
    assert not combat_transcript.has_ally_line(inst, "player:u1", 1, 1)
    assert not combat_transcript.has_ally_line(inst, "player:u2", 1, 0)
    combat_transcript.append_line(
        inst, speaker_id="player:u2", speaker_name="Borin", kind="speech", text="hey",
        round_number=2, turn_index=1,
    )
    assert not combat_transcript.has_ally_line(inst, "player:u2", 2, 1)
    combat_transcript.reset_for_combat(inst)
    assert not combat_transcript.has_ally_line(inst, "player:u1", 1, 0)
