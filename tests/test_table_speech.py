"""Spoken lines at the table: who may hear them, and what must never be saved.

Speech is the third way to say something, next to declaring an action and asking
the GM a question. It resolves nothing, so the tests here are about two things
only: the line must not be lost or reordered by a round in flight, and it must
not reach a reader the speaker did not address.
"""

from __future__ import annotations

import asyncio

import pytest

from src.engine import table_speech
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import private_channels
from src.webui.services.table_speech import SpeechDependencies, TableSpeechService


def _instance() -> GameInstance:
    instance = GameInstance(
        game_key=("web", "speech", "table"),
        world_id="",
        world_name="渡鸦港",
        gm_uid="gm",
    )
    instance.players = {
        "p1": {"user_id": "p1", "character_name": "莱拉", "character_sheet": {"hp": 10}},
        "p2": {"user_id": "p2", "character_name": "张恕轩", "character_sheet": {"hp": 12}},
        "gm": {"user_id": "gm", "character_name": "主持人", "character_sheet": {}},
    }
    instance.round_number = 4
    return instance


class _Registry:
    def __init__(self, instance: GameInstance | None) -> None:
        self.instance = instance
        self.save_calls = 0
        self.fail_save = False

    def get(self, _key):
        return self.instance

    async def save(self, _instance) -> None:
        self.save_calls += 1
        if self.fail_save:
            raise OSError("disk full")


def _service(instance: GameInstance, registry: _Registry) -> TableSpeechService:
    return TableSpeechService(SpeechDependencies(
        registry=registry,
        parse_game_key=lambda _game_key: ("web", "speech", "table"),
    ))


# --------------------------------------------------------------- audience shape


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("table", ("table", "")),
        ("gm", ("gm", "")),
        ("player:p2", ("player", "p2")),
        ("  player:p2  ", ("player", "p2")),
    ],
)
def test_an_audience_splits_into_a_kind_and_a_target(value, expected) -> None:
    assert table_speech.parse_audience(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", None, "character:goblin-1", "player:", "players:p2", "everyone", 7],
)
def test_an_audience_the_server_cannot_verify_is_refused(value) -> None:
    # ``character:<id>`` has no canonical actor lookup at this layer, so it is
    # deliberately not accepted: naming a recipient the server cannot resolve
    # would let a client decide who hears fiction.
    assert table_speech.parse_audience(value) is None


# --------------------------------------------------------------- visibility


def _line(**overrides):
    base = {
        "id": "u1",
        "actor_uid": "p1",
        "actor_name": "莱拉",
        "text": "别碰那扇门。",
        "mode": table_speech.MODE_IN_CHARACTER,
        "audience": table_speech.AUDIENCE_TABLE,
        "round": 4,
        "created_at": "2026-12-08T00:00:00+00:00",
    }
    base.update(overrides)
    return base


def test_a_public_line_reaches_everyone_including_the_gm() -> None:
    line = _line()
    assert table_speech.visible_to(line, "p1")
    assert table_speech.visible_to(line, "p2")
    assert table_speech.visible_to(line, "gm", is_gm=True)


def test_a_private_question_reaches_only_the_gm() -> None:
    line = _line(audience=table_speech.AUDIENCE_GM)
    assert not table_speech.visible_to(line, "p2")
    assert table_speech.visible_to(line, "gm", is_gm=True)


def test_an_in_character_whisper_still_reaches_the_gm() -> None:
    # The GM has to keep the fiction coherent; a private word between characters
    # is fiction. Hiding it would make the next narration contradict it.
    line = _line(audience="player:p2")
    assert table_speech.visible_to(line, "p2")
    assert not table_speech.visible_to(line, "gm"), "no GM privilege, no read"
    assert table_speech.visible_to(line, "gm", is_gm=True)
    assert table_speech.enters_fiction(line)


def test_an_out_of_character_whisper_stays_between_its_players() -> None:
    # Table talk that the GM reads stops being table talk: it would leak into
    # the narrator prompt and come back as canon.
    line = _line(audience="player:p2", mode=table_speech.MODE_OUT_OF_CHARACTER)
    assert table_speech.visible_to(line, "p2")
    assert not table_speech.visible_to(line, "gm", is_gm=True)
    assert not table_speech.enters_fiction(line)


def test_the_author_always_sees_their_own_line() -> None:
    assert table_speech.visible_to(_line(audience="player:p2"), "p1")


# --------------------------------------------------------------- validation


def test_a_bad_request_is_rejected_before_anything_is_written() -> None:
    players = {"p1": {}, "p2": {}}
    cases = [
        (("   ", "in_character", "table"), table_speech.ERR_EMPTY),
        (("字" * 1001, "in_character", "table"), table_speech.ERR_TOO_LONG),
        (("你好", "shouting", "table"), table_speech.ERR_INVALID_MODE),
        (("你好", "in_character", "character:goblin-1"), table_speech.ERR_INVALID_AUDIENCE),
        (("你好", "in_character", "player:p9"), table_speech.ERR_UNKNOWN_PLAYER),
    ]
    for args, expected in cases:
        fields, code = table_speech.normalize(*args, players=players)
        assert code == expected, args
        assert fields == {}


def test_a_valid_line_is_trimmed_and_normalized() -> None:
    fields, code = table_speech.normalize(
        "  我推开门。 ", "in_character", "  table ", players={"p1": {}},
    )
    assert code == ""
    assert fields == {"text": "我推开门。", "mode": "in_character", "audience": "table"}


# --------------------------------------------------------------- service write

@pytest.mark.asyncio
async def test_saying_something_advances_nothing_and_consumes_nothing() -> None:
    instance = _instance()
    registry = _Registry(instance)
    result = await _service(instance, registry).say("game", "p1", "这扇门我见过。")

    assert result["status"] == 200
    payload = result["payload"]
    assert payload["advanced"] is False
    assert payload["action_consumed"] is False
    assert payload["round_number"] == 4
    assert payload["utterance"]["actor_name"] == "莱拉"
    assert instance.action_queue == []
    assert private_channels.utterances(instance)[-1]["text"] == "这扇门我见过。"
    assert registry.save_calls == 1


@pytest.mark.asyncio
async def test_speech_during_a_round_is_kept_in_memory_not_on_disk() -> None:
    # A round in flight must not be dragged onto disk mid-judgment. The line is
    # still recorded, and that round's own commit persists it.
    #
    # The predicate is "a round task is in flight", not "the lock is taken": a
    # save or another line also takes that lock, and neither of them will ever
    # publish what was said while they held it.
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)

    started = asyncio.Event()
    release = asyncio.Event()

    async def generating() -> None:
        async with instance.track_round_processing():
            started.set()
            await release.wait()

    round_task = asyncio.create_task(generating())
    try:
        await started.wait()
        result = await service.say("game", "p1", "等等，先别扣血。")
    finally:
        release.set()
        await round_task

    assert result["status"] == 200
    assert registry.save_calls == 0
    assert private_channels.utterances(instance)[-1]["text"] == "等等，先别扣血。"


@pytest.mark.asyncio
async def test_a_line_spoken_as_the_round_lands_is_still_saved() -> None:
    # The other half of that decision, and the reason it is made *after* the
    # append: a round that finished while this request was queued has already
    # committed, so its commit did not carry this line and nothing else will.
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)

    async with instance.track_round_processing():
        pass  # a round arrives and commits before the line is spoken

    result = await service.say("game", "p1", "门已经开了。")

    assert result["status"] == 200
    assert registry.save_calls == 1

@pytest.mark.asyncio
async def test_a_finished_run_accepts_no_speech() -> None:
    instance = _instance()
    instance.state = GameState.ENDED
    registry = _Registry(instance)
    result = await _service(instance, registry).say("game", "p1", "还有人在吗？")

    assert result["status"] == 409
    assert result["payload"]["error_code"] == "table_speech_run_read_only"
    assert registry.save_calls == 0
    assert private_channels.utterances(instance) == []


@pytest.mark.asyncio
async def test_a_too_long_line_says_how_long_it_may_be() -> None:
    # The limit is part of the wording, so an unformatted placeholder would show
    # up verbatim in front of the player.
    instance = _instance()
    registry = _Registry(instance)
    result = await _service(instance, registry).say(
        "game", "p1", "字" * (table_speech.MAX_SPEECH_CHARS + 1),
    )

    assert result["status"] == 400
    assert result["payload"]["error_code"] == "table_speech_speech_too_long"
    message = result["payload"]["error"]
    assert "%{" not in message
    assert str(table_speech.MAX_SPEECH_CHARS) in message


@pytest.mark.asyncio
async def test_a_failed_save_takes_the_line_back_out() -> None:
    # A line that never reached disk must not linger in memory as if it had, or
    # the next commit would publish a message the player was told failed.
    instance = _instance()
    registry = _Registry(instance)
    registry.fail_save = True
    service = _service(instance, registry)
    entries = private_channels.utterances(instance)

    result = await service.say("game", "p1", "我把信交给他。")

    assert result["status"] == 500
    assert result["payload"]["error_code"] == "table_speech_save_failed"
    assert private_channels.utterances(instance) == []
    # The live list object is reused, so nothing else can hold a stale alias.
    assert private_channels.utterances(instance) is entries
    # And the write gate was released rather than left held by the failure.
    assert not instance._lock.locked()


@pytest.mark.asyncio
async def test_a_player_outside_the_game_cannot_speak() -> None:
    instance = _instance()
    registry = _Registry(instance)
    result = await _service(instance, registry).say("game", "p9", "我也在。")

    assert result["status"] == 403
    assert result["payload"]["error_code"] == "table_speech_player_not_in_game"
    assert private_channels.utterances(instance) == []


@pytest.mark.asyncio
async def test_saying_a_missing_target_writes_nothing() -> None:
    instance = _instance()
    registry = _Registry(instance)
    result = await _service(instance, registry).say(
        "game", "p1", "只告诉你。", "out_of_character", "player:p9",
    )

    assert result["status"] == 400
    assert result["payload"]["error_code"] == "table_speech_unknown_audience_player"
    assert private_channels.utterances(instance) == []
    assert registry.save_calls == 0


# --------------------------------------------------------------- service read

@pytest.mark.asyncio
async def test_reading_speech_filters_by_audience_not_by_round() -> None:
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    await service.say("game", "p1", "公开的一句。")
    await service.say("game", "p1", "只对张恕轩说的。", "out_of_character", "player:p2")
    await service.say("game", "p1", "只问 GM。", "out_of_character", "gm")

    as_p2 = (await service.list_speech("game", "p2"))["payload"]["utterances"]
    as_gm = (await service.list_speech("game", "gm", is_gm=True))["payload"]["utterances"]

    assert [item["text"] for item in as_p2] == ["公开的一句。", "只对张恕轩说的。"]
    assert [item["text"] for item in as_gm] == ["公开的一句。", "只问 GM。"]


# --------------------------------------------------------------- timeline cursor


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, (0, "")),
        ("", (0, "")),
        ("   ", (0, "")),
        ("0", (0, "")),
        ("7", (7, "")),
        (" 12 ", (12, "")),
    ],
)
def test_a_cursor_is_read_leniently_about_whitespace_only(value, expected) -> None:
    assert table_speech.parse_cursor(value) == expected


@pytest.mark.parametrize("value", ["later", "-1", "1.5", "--3", "12abc"])
def test_a_cursor_that_is_not_a_non_negative_integer_is_refused(value) -> None:
    assert table_speech.parse_cursor(value) == (0, table_speech.ERR_INVALID_SINCE)


@pytest.mark.asyncio
async def test_every_line_is_numbered_and_the_cursor_follows_the_last_one() -> None:
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)

    first = await service.say("game", "p1", "一。")
    second = await service.say("game", "p2", "二。")

    assert first["payload"]["utterance"]["seq"] == 1
    assert second["payload"]["utterance"]["seq"] == 2
    read = (await service.list_speech("game", "p1"))["payload"]
    assert read["cursor"] == 2
    assert read["oldest_seq"] == 1
    assert read["truncated"] is False


@pytest.mark.asyncio
async def test_an_increment_returns_only_what_follows_the_cursor() -> None:
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    for text in ("一。", "二。", "三。"):
        await service.say("game", "p1", text)

    read = (await service.list_speech("game", "p1", since="1"))["payload"]

    assert [item["seq"] for item in read["utterances"]] == [2, 3]
    assert read["cursor"] == 3
    assert read["truncated"] is False


@pytest.mark.asyncio
async def test_a_cursor_ahead_of_the_server_is_told_to_reset() -> None:
    # The counter did not reach disk (hard kill between a spoken line and that
    # round's commit), or a new run started at zero. Either way this client's
    # timeline belongs to something the server no longer has, so appending to
    # it would keep last run's lines forever.
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    await service.say("game", "p1", "一。")
    await service.say("game", "p1", "二。")

    read = (await service.list_speech("game", "p1", since="99"))["payload"]

    assert read["truncated"] is True
    assert read["cursor"] == 2
    # The window comes back so the client can rebuild from it rather than from
    # nothing.
    assert [item["seq"] for item in read["utterances"]] == [1, 2]


@pytest.mark.asyncio
async def test_an_empty_window_is_not_reported_as_truncated() -> None:
    # Two failed saves advance the counter but leave no line behind. A reader
    # must not be told to wipe a timeline that never existed.
    instance = _instance()
    registry = _Registry(instance)
    registry.fail_save = True
    service = _service(instance, registry)
    assert (await service.say("game", "p1", "一。"))["status"] == 500
    assert (await service.say("game", "p1", "二。"))["status"] == 500

    read = (await service.list_speech("game", "p1", since="0"))["payload"]

    assert read["utterances"] == []
    assert read["truncated"] is False
    assert read["cursor"] == 2
    assert read["oldest_seq"] == 2


@pytest.mark.asyncio
async def test_a_cursor_older_than_the_window_is_flagged_not_silently_shortened() -> None:
    # Once the window rolls over, a client that asks from 1 would get a timeline
    # with a hole in the middle. It is told so and gets the whole window — not
    # "everything after 1", which is what a naive filter would return.
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    for index in range(private_channels.MAX_UTTERANCES + 3):
        await service.say("game", "p1", f"第{index}句。")

    read = (await service.list_speech("game", "p1", since="1"))["payload"]

    assert read["truncated"] is True
    assert read["oldest_seq"] == 4
    assert len(read["utterances"]) == private_channels.MAX_UTTERANCES
    assert read["cursor"] == private_channels.MAX_UTTERANCES + 3


@pytest.mark.asyncio
async def test_a_line_the_viewer_cannot_read_still_moves_the_cursor() -> None:
    # The cursor is about the timeline, not about what this viewer may see. If a
    # hidden line did not advance it, every read would rescan the same range.
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    await service.say("game", "p1", "公开的一句。")
    await service.say("game", "p1", "只问 GM。", "out_of_character", "gm")

    read = (await service.list_speech("game", "p2", since="1"))["payload"]

    assert read["utterances"] == []
    assert read["cursor"] == 2


@pytest.mark.asyncio
async def test_a_cursor_that_is_not_a_number_is_refused() -> None:
    # Coercing it to 0 would replay the whole table on a typo.
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    await service.say("game", "p1", "一。")

    bad = await service.list_speech("game", "p1", since="later")
    negative = await service.list_speech("game", "p1", since="-1")

    assert bad["status"] == 400
    assert bad["payload"]["error_code"] == "table_speech_invalid_since"
    assert negative["status"] == 400


@pytest.mark.asyncio
async def test_the_cursor_survives_a_save_and_load() -> None:
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    for text in ("一。", "二。", "三。"):
        await service.say("game", "p1", text)

    # The counter itself has to be in the save: the surviving lines can only say
    # "up to 3", not "4 was handed out and then dropped".
    saved = instance.to_dict()["modules"]["private_channels"]
    assert saved["next_seq"] == 4

    restored = GameInstance.from_dict(instance.to_dict())
    read = (
        await _service(restored, _Registry(restored)).list_speech("game", "p1", since="2")
    )["payload"]

    assert [item["seq"] for item in read["utterances"]] == [3]
    assert read["cursor"] == 3


# --------------------------------------------------------------- module store


def test_the_store_keeps_a_bounded_window() -> None:
    instance = _instance()
    for index in range(private_channels.MAX_UTTERANCES + 5):
        private_channels.append_utterance(instance, _line(id=f"u{index}"))
    entries = private_channels.utterances(instance)
    assert len(entries) == private_channels.MAX_UTTERANCES
    assert entries[0]["id"] == "u5"
    assert entries[-1]["id"] == f"u{private_channels.MAX_UTTERANCES + 4}"


def test_an_older_save_gains_speech_without_a_schema_bump() -> None:
    # Additive key: bumping SCHEMA_VERSION would make ``ensure`` hand the old
    # slot back untouched, which is exactly how an additive field gets lost.
    old = {"schema_version": private_channels.SCHEMA_VERSION, "private_log": {}, "table_talk": []}
    repaired = private_channels.ensure(old)
    assert repaired["utterances"] == []
    assert repaired["schema_version"] == private_channels.SCHEMA_VERSION


def test_resetting_the_instance_clears_speech() -> None:
    instance = _instance()
    private_channels.append_utterance(instance, _line())
    private_channels.reset(instance)
    assert private_channels.utterances(instance) == []


def test_spoken_lines_survive_a_save_and_load() -> None:
    # The whole point of the slot is that speech outlives the request. A line
    # that only lives in memory would be lost on every server restart.
    instance = _instance()
    private_channels.append_utterance(instance, _line())
    restored = GameInstance.from_dict(instance.to_dict())
    assert [item["text"] for item in private_channels.utterances(restored)] == ["别碰那扇门。"]
    assert private_channels.utterances(restored)[0]["mode"] == table_speech.MODE_IN_CHARACTER


@pytest.mark.asyncio
async def test_a_host_without_a_seat_can_still_read_the_table() -> None:
    # Human GMs often hold no character. They host the table, so they must be
    # able to read it, while still unable to speak as nobody.
    instance = _instance()
    instance.gm_uid = "host"
    registry = _Registry(instance)
    service = _service(instance, registry)
    await service.say("game", "p1", "门后有脚步声。")

    read = await service.list_speech("game", "host", is_gm=True)
    assert read["status"] == 200
    assert [item["text"] for item in read["payload"]["utterances"]] == ["门后有脚步声。"]

    speak = await service.say("game", "host", "我看一眼。")
    assert speak["status"] == 403


@pytest.mark.asyncio
async def test_a_stranger_cannot_read_the_table() -> None:
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    await service.say("game", "p1", "门后有脚步声。")

    read = await service.list_speech("game", "p9")
    assert read["status"] == 403
    assert read["payload"]["error_code"] == "table_speech_player_not_in_game"
    assert "utterances" not in read["payload"]


@pytest.mark.asyncio
async def test_a_stale_cursor_against_an_empty_reset_table_is_truncated() -> None:
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    await service.say("game", "p1", "上一局的话。")
    private_channels.reset(instance)

    read = (await service.list_speech("game", "p1", since="5"))["payload"]

    assert read["utterances"] == []
    assert read["cursor"] == 0
    assert read["truncated"] is True


@pytest.mark.asyncio
async def test_initial_read_after_failed_first_save_is_not_truncated() -> None:
    instance = _instance()
    registry = _Registry(instance)
    service = _service(instance, registry)
    registry.fail_save = True
    assert (await service.say("game", "p1", "失败的一句。"))["status"] == 500
    registry.fail_save = False
    assert (await service.say("game", "p1", "成功的一句。"))["status"] == 200

    read = (await service.list_speech("game", "p1"))["payload"]

    assert [item["seq"] for item in read["utterances"]] == [2]
    assert read["oldest_seq"] == 2
    assert read["truncated"] is False


