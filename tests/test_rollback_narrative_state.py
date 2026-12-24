"""回滚 / 重摇 / 中止必须还原回合结算写入的叙事记忆。

回合结算在 ``finish_judgment`` 之前写入叙事笔记（已确认事项 / 场景 / 摘要 / 关键事实 /
时间）、剧情追踪与谜题状态。它们曾经不在任何快照里：回滚只删掉日志条目，模型下一轮
仍从【已确认事项】【近期经历】【当前任务】【游戏状态】和【私密感知】读到被丢弃分支。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from src.commands.round_effects import apply_puzzle_updates
from src.engine import module_hooks, round_snapshots
from src.engine.game_instance import GameInstance, GameRegistry, GameState
from src.engine.module_state import ModuleStateError
from src.engine.modules import narrative_notes, private_channels
from src.engine.plot_tracker import PlotTracker
from src.engine.puzzle import PuzzleInstance, PuzzleManager, PuzzleState
from src.llm.client import LLMResponse
from src.memory.summarizer import _SUMMARY_SYSTEM_PROMPT, summarize

from webapi_harness import web_api  # noqa: F401


# ---------- helpers ---------------------------------------------------------


def _instance() -> GameInstance:
    instance = GameInstance(("web", "rollback-narrative", "bot"), gm_uid="gm")
    instance.players["p1"] = {
        "character_name": "调查员",
        "character_sheet": {"hp": 10, "max_hp": 10},
    }
    return instance


def _begin_judgment(instance: GameInstance) -> None:
    """Judgment entry as ``turn_state.do_advance_locked`` leaves it."""
    instance.state = GameState.ACTIVE_JUDGMENT
    instance.ensure_round_managers()
    instance.capture_round_entity_snapshot()


@pytest.mark.asyncio
async def test_rollback_restores_narrative_notes_plot_tracker_and_puzzles() -> None:
    instance = _instance()
    instance.set_scene("试炼大厅")
    instance.add_confirmed_items(["大门已经打开"])
    instance.plot_tracker = PlotTracker()
    instance.plot_tracker.apply_update(
        {"decisions": ["调查员接下了委托"], "quests": [{"title": "灰烬之约", "status": "active"}]}, 1,
    )
    instance.puzzle_manager = PuzzleManager()
    instance.puzzle_manager.add_puzzle(
        PuzzleInstance(puzzle_id="gate", name="石门", state=PuzzleState.ACTIVE),
    )
    _begin_judgment(instance)

    # What the round's settlement writes before finish_judgment.
    instance.set_scene("灰烬港·码头")
    instance.add_confirmed_items(["薇拉交出了潮汐罗盘"])
    instance.set_summary_narrative("调查员在码头见到薇拉。")
    instance.set_key_facts([{"type": "item_acquired", "content": "获得潮汐罗盘"}])
    instance.plot_tracker.apply_update(
        {"decisions": ["调查员答应了薇拉的委托"], "quests": [{"title": "潮汐之约", "status": "active"}]}, 2,
    )
    apply_puzzle_updates(instance, {"puzzle_updates": {"gate": "solved"}})
    await instance.finish_judgment("薇拉交出了潮汐罗盘。")

    snapshot = instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]
    assert snapshot["schema_version"] == round_snapshots.NARRATIVE_SNAPSHOT_SCHEMA
    assert snapshot["narrative_notes"]["scene"] == "试炼大厅"
    assert snapshot["narrative_notes"]["confirmed_items"] == ["大门已经打开"]
    assert [d["description"] for d in snapshot["plot_tracker"]["decisions"]] == ["调查员接下了委托"]
    assert snapshot["puzzles"]["gate"]["state"] == "active"
    # The entry snapshot is a copy, not a view of the live state.
    instance.plot_tracker.quests.clear()
    assert snapshot["plot_tracker"]["quests"]

    await instance.rollback_last_round()

    assert instance.log == []
    assert narrative_notes.scene(instance) == "试炼大厅"
    assert narrative_notes.confirmed_items(instance) == ["大门已经打开"]
    assert narrative_notes.summary(instance) == {}
    assert narrative_notes.key_facts(instance) == []
    assert [d.description for d in instance.plot_tracker.decisions] == ["调查员接下了委托"]
    assert [q.title for q in instance.plot_tracker.quests.values()] == ["灰烬之约"]
    assert instance.puzzle_manager.get_puzzle("gate").state == PuzzleState.ACTIVE


@pytest.mark.asyncio
async def test_rollback_restores_absent_plot_tracker_and_puzzles_to_absent() -> None:
    """首轮判定入口可能还没有追踪器 / 谜题管理器：本轮新建的不能留在回滚之后。"""
    instance = _instance()
    instance.state = GameState.ACTIVE_JUDGMENT
    assert instance.plot_tracker is None and instance.puzzle_manager is None
    instance.capture_round_entity_snapshot()

    instance.ensure_round_managers()
    instance.plot_tracker.apply_update({"decisions": ["本轮新决策"]}, 1)
    instance.add_confirmed_items(["本轮新线索"])
    await instance.finish_judgment("本轮叙事。")
    assert instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]["plot_tracker"] is None
    assert instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]["puzzles"] is None

    await instance.rollback_last_round()

    assert instance.plot_tracker is None
    assert instance.puzzle_manager is None
    assert narrative_notes.confirmed_items(instance) == []


@pytest.mark.asyncio
async def test_abort_restores_narrative_state_written_during_judgment() -> None:
    instance = _instance()
    instance.set_scene("试炼大厅")
    _begin_judgment(instance)
    instance.set_scene("灰烬港·码头")
    instance.add_confirmed_items(["薇拉交出了潮汐罗盘"])

    assert await instance.abort_round_processing() is True

    assert narrative_notes.scene(instance) == "试炼大厅"
    assert narrative_notes.confirmed_items(instance) == []


@pytest.mark.asyncio
async def test_legacy_entry_without_narrative_snapshot_keeps_memory_as_is() -> None:
    instance = _instance()
    _begin_judgment(instance)
    instance.set_scene("灰烬港·码头")
    instance.add_confirmed_items(["薇拉交出了潮汐罗盘"])
    await instance.finish_judgment("薇拉交出了潮汐罗盘。")
    del instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]  # entry written by an older version

    assert await instance.rollback_last_round() is not None

    assert instance.log == []
    assert narrative_notes.scene(instance) == "灰烬港·码头"
    assert narrative_notes.confirmed_items(instance) == ["薇拉交出了潮汐罗盘"]


@pytest.mark.asyncio
async def test_rewind_refuses_unknown_narrative_snapshot_schema_before_changing_anything() -> None:
    instance = _instance()
    _begin_judgment(instance)
    instance.set_scene("灰烬港·码头")
    instance.add_confirmed_items(["薇拉交出了潮汐罗盘"])
    await instance.finish_judgment("薇拉交出了潮汐罗盘。")
    instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]["schema_version"] = 99
    state_before = instance.state

    with pytest.raises(ModuleStateError):
        await instance.rollback_last_round()

    assert len(instance.log) == 1
    assert instance.state == state_before
    assert narrative_notes.scene(instance) == "灰烬港·码头"
    assert narrative_notes.confirmed_items(instance) == ["薇拉交出了潮汐罗盘"]


@pytest.mark.asyncio
async def test_rewind_refuses_a_narrative_notes_slot_of_another_schema() -> None:
    instance = _instance()
    _begin_judgment(instance)
    instance.add_confirmed_items(["薇拉交出了潮汐罗盘"])
    await instance.finish_judgment("薇拉交出了潮汐罗盘。")
    instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]["narrative_notes"]["schema_version"] = 99

    with pytest.raises(ModuleStateError):
        await instance.rollback_last_round()

    assert len(instance.log) == 1
    assert narrative_notes.confirmed_items(instance) == ["薇拉交出了潮汐罗盘"]


@pytest.mark.asyncio
async def test_rewind_refuses_a_malformed_snapshot_part_before_changing_anything() -> None:
    instance = _instance()
    _begin_judgment(instance)
    await instance.finish_judgment("本轮叙事。")
    instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]["plot_tracker"] = {"quests": "not-a-mapping"}

    with pytest.raises(ModuleStateError):
        await instance.rollback_last_round()

    assert len(instance.log) == 1


@pytest.mark.asyncio
async def test_pre_narrative_state_round_trips_through_save_and_load(tmp_path) -> None:
    registry = GameRegistry(tmp_path / "saves")
    instance = _instance()
    instance.set_scene("试炼大厅")
    _begin_judgment(instance)
    instance.set_scene("灰烬港·码头")
    instance.add_confirmed_items(["薇拉交出了潮汐罗盘"])
    await instance.finish_judgment("薇拉交出了潮汐罗盘。")
    await registry.save(instance)

    loaded = await GameRegistry(tmp_path / "saves").load(("web", "rollback-narrative", "bot"))

    assert loaded is not None
    assert round_snapshots.entry_restores_narrative_state(loaded.log[-1])
    assert await loaded.rollback_last_round() is not None
    assert narrative_notes.scene(loaded) == "试炼大厅"
    assert narrative_notes.confirmed_items(loaded) == []


# ---------- private messages delivered by a discarded branch ----------------


def test_rollback_drops_private_messages_from_the_rolled_back_round_on() -> None:
    instance = _instance()
    instance.append_private_message("p1", {"round": 1, "text": "上一轮的感知"})
    instance.append_private_message("p1", {"round": 2, "text": "你注意到银匕首"})
    instance.append_private_message("p1", {
        "round": 2, "text": "结算已确认", "kind": "economy_resolution",
    })
    instance.append_private_message("p1", {"round": 2, "text": "GM 的悄悄话", "source": "gm"})
    instance.append_private_message("p1", {"round": 3, "text": "之后轮次的感知"})

    module_hooks.run(
        module_hooks.ROUND_REWIND_RESTORE, instance, {"round": 2}, 2,
        module_hooks.REWIND_SOURCE_ROLLBACK,
    )

    assert [m["text"] for m in private_channels.private_log(instance)["p1"]] == [
        "上一轮的感知", "GM 的悄悄话",
    ]


def test_rollback_removes_a_player_entry_that_only_held_discarded_messages() -> None:
    instance = _instance()
    instance.append_private_message("p1", {"round": 2, "text": "你注意到银匕首"})

    module_hooks.run(
        module_hooks.ROUND_REWIND_RESTORE, instance, {"round": 2}, 2,
        module_hooks.REWIND_SOURCE_ROLLBACK,
    )

    assert "p1" not in private_channels.private_log(instance)


def test_swipe_keeps_the_rewritten_rounds_messages_but_drops_later_rounds() -> None:
    instance = _instance()
    instance.append_private_message("p1", {"round": 2, "text": "被改写轮次的感知"})
    instance.append_private_message("p1", {"round": 3, "text": "被切掉的后续轮次"})

    module_hooks.run(
        module_hooks.ROUND_REWIND_RESTORE, instance, {"round": 2}, 2,
        module_hooks.REWIND_SOURCE_SWIPE,
    )

    assert [m["text"] for m in private_channels.private_log(instance)["p1"]] == [
        "被改写轮次的感知",
    ]


# ---------- background summary fence ----------------------------------------


def _summary_response(narrative: str) -> LLMResponse:
    return LLMResponse(
        content=json.dumps(
            {"narrative": narrative, "key_facts": [{"type": "decision_made", "content": narrative}]},
            ensure_ascii=False,
        ),
        narration="",
        state_update=None,
        memory_delta=None,
        info_asymmetry=None,
        plot_update=None,
        total_tokens=5,
        is_narration_only=True,
        provider_used="fake",
    )


def _two_round_log() -> GameInstance:
    instance = _instance()
    instance.append_log_entry({"round": 1, "actions": [], "gm_response": "队伍抵达营地。", "state_changes": []})
    instance.append_log_entry({"round": 2, "actions": [], "gm_response": "营地遭到袭击。", "state_changes": []})
    return instance


@pytest.mark.asyncio
async def test_summary_generated_while_the_timeline_is_rewound_is_not_written() -> None:
    instance = _two_round_log()

    class RewindingLLM:
        async def call(self, **kwargs):
            # GM rolls back the round while the background summary is in flight.
            instance.log.pop()
            return _summary_response("营地遭到袭击。")

    await summarize(instance, RewindingLLM())

    assert narrative_notes.summary(instance) == {}
    assert narrative_notes.key_facts(instance) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("rewritten_round", [1, 2])
async def test_summary_drops_a_round_rewritten_in_place(rewritten_round: int) -> None:
    instance = _two_round_log()

    class RewritingLLM:
        async def call(self, **kwargs):
            entry = instance.log[rewritten_round - 1]
            await instance.finish_judgment_with_swipe("他们改道去了村庄。", rewritten_round)
            assert instance.log[rewritten_round - 1] is entry
            assert entry["gm_response"] == "他们改道去了村庄。"
            return _summary_response("营地遭到袭击。")

    await summarize(instance, RewritingLLM())

    assert narrative_notes.summary(instance) == {}
    assert narrative_notes.key_facts(instance) == []


@pytest.mark.asyncio
async def test_summary_still_writes_when_new_rounds_extend_the_timeline() -> None:
    instance = _two_round_log()

    class ExtendingLLM:
        async def call(self, **kwargs):
            # A new round commits while the summary is in flight: same timeline.
            instance.append_log_entry(
                {"round": 3, "actions": [], "gm_response": "队伍击退了袭击者。", "state_changes": []},
            )
            return _summary_response("营地遭到袭击。")

    await summarize(instance, ExtendingLLM())

    assert narrative_notes.summary(instance) == {"narrative": "营地遭到袭击。"}
    assert narrative_notes.key_facts(instance) == [
        {"type": "decision_made", "content": "营地遭到袭击。"},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("rolling", [False, True])
async def test_summary_without_a_native_prompt_keeps_the_game_language(rolling: bool) -> None:
    instance = _two_round_log()
    instance.language = "ru"
    if rolling:
        instance.set_summary_narrative("Предыдущие события.")
    prompts = []

    class RecordingLLM:
        async def call(self, **kwargs):
            prompts.append(kwargs["user_message"])
            return _summary_response("Нападение на лагерь.")

    await summarize(instance, RecordingLLM())

    assert len(prompts) == 1
    assert "Русский" in prompts[0]
    assert "in English" not in prompts[0]


# ---------- end-to-end: the prompt sent to the model ------------------------


def _gm_reply(narration: str, tags: list[str]) -> LLMResponse:
    content = narration + "\n---\n" + ("\n".join(tags) if tags else "NONE")
    return LLMResponse(
        content=content,
        narration=narration,
        state_update=None,
        memory_delta=None,
        info_asymmetry=None,
        plot_update=None,
        total_tokens=12,
        is_narration_only=False,
        provider_used="fake",
    )


class _ScriptedGM:
    """One scripted GM reply per round; the summarizer echoes the newest log line."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.current: tuple[str, list[str]] = ("", [])

    def next_round(self, narration: str, tags: list[str]) -> None:
        self.current = (narration, tags)

    async def call(self, *, system_prompt: str, user_message: str, **kwargs) -> LLMResponse:
        if "session log summarizer" in system_prompt:
            newest = user_message.rstrip().split("\n\n")[-1]
            gm_line = next(
                (line for line in reversed(newest.splitlines()) if line.startswith("GM: ")), "",
            )
            fact = gm_line[4:]
            return LLMResponse(
                content=json.dumps(
                    {"narrative": f"摘要：{fact}", "key_facts": [{"type": "decision_made", "content": fact}]},
                    ensure_ascii=False,
                ),
                narration="",
                state_update=None,
                memory_delta=None,
                info_asymmetry=None,
                plot_update=None,
                total_tokens=5,
                is_narration_only=True,
                provider_used="fake",
            )
        if "你是测试 GM" in system_prompt:
            self.prompts.append(user_message)
            narration, tags = self.current
            return _gm_reply(narration, tags)
        return _gm_reply("（非 GM 调用的占位回复）", [])


async def _play(api, instance, uid: str, action: str, *, first: bool = False) -> None:
    if first:
        await instance.start_round()
    await instance.add_action(uid, action)
    assert await instance.try_advance() is True
    instance.complete_round_check_preparation()
    await api._handler.process_round(instance)


async def _drain_summaries(api) -> None:
    pending = set(getattr(api._handler._round_processor, "_pending_summary_tasks", ()) or ())
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def _start_scripted_game(web_api, monkeypatch, title: str):
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        title,
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    await instance.activate()
    gm = _ScriptedGM()
    monkeypatch.setattr(llm, "call", gm.call)
    return api, created, instance, uid, gm


@pytest.mark.asyncio
async def test_rollback_keeps_settled_narrative_memory_out_of_later_prompts(web_api, monkeypatch) -> None:
    api, created, instance, uid, gm = await _start_scripted_game(web_api, monkeypatch, "Rollback Leak")
    scene_before = narrative_notes.scene(instance)

    gm.next_round("薇拉把潮汐罗盘交给了Hero，两人一同前往走私者码头。", [
        "SCENE:灰烬港·走私者码头",
        "CONFIRMED:薇拉把潮汐罗盘交给了Hero",
        "DECISION:Hero答应了薇拉的走私委托",
        "QUEST:潮汐之约:active",
        f"PRIVATE:{uid}:你注意到薇拉的箱底藏着一把银匕首",
    ])
    await _play(api, instance, uid, "我接过罗盘", first=True)
    assert narrative_notes.scene(instance) == "灰烬港·走私者码头"
    assert narrative_notes.confirmed_items(instance) == ["薇拉把潮汐罗盘交给了Hero"]
    assert round_snapshots.entry_restores_narrative_state(instance.log[-1])
    assert instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]["narrative_notes"]["confirmed_items"] == []

    rolled = await api.rollback_round(created["game_key"])
    assert rolled["ok"] is True
    assert [e.get("round") for e in instance.log] == [0]  # only the opening entry is left
    assert narrative_notes.scene(instance) == scene_before
    assert narrative_notes.confirmed_items(instance) == []
    assert instance.plot_tracker is not None and instance.plot_tracker.to_dict()["decisions"] == []
    assert not private_channels.private_log(instance)
    # A snapshotted round rolls back cleanly: no "narrative memory kept" warning.
    codes = [e["code"] for e in api.game_health(created["game_key"])["events"]]
    assert codes == ["GM_ROLLBACK"]

    gm.next_round("你在酒馆里安静地休息。", [])
    gm.prompts.clear()
    await _play(api, instance, uid, "我在酒馆休息")
    replay_prompt = gm.prompts[-1]
    for marker in (
        "薇拉把潮汐罗盘交给了Hero", "灰烬港·走私者码头", "Hero答应了薇拉的走私委托",
        "潮汐之约", "银匕首", "两人一同前往走私者码头",
    ):
        assert marker not in replay_prompt, marker

    # The next round reads the same timeline: no stale perception, decision or scene.
    gm.next_round("酒馆的夜晚平安无事。", [])
    gm.prompts.clear()
    await _play(api, instance, uid, "我继续休息")
    next_prompt = gm.prompts[-1]
    for marker in (
        "薇拉把潮汐罗盘交给了Hero", "Hero答应了薇拉的走私委托", "银匕首", "灰烬港·走私者码头",
    ):
        assert marker not in next_prompt, marker


@pytest.mark.asyncio
async def test_rolling_summary_built_from_a_rolled_back_round_is_dropped(web_api, monkeypatch) -> None:
    api, created, instance, uid, gm = await _start_scripted_game(web_api, monkeypatch, "Rollback Summary")

    summarized_at = None
    for n in range(1, 13):
        gm.next_round(f"第{n}轮纪事：队伍抵达第{n}号营地。", [])
        await _play(api, instance, uid, f"前往第{n}号营地", first=(n == 1))
        await _drain_summaries(api)
        if narrative_notes.summary(instance).get("narrative"):
            summarized_at = n
            break
    assert summarized_at is not None, "background summary never fired in 12 rounds"
    stale_marker = f"第{summarized_at}轮纪事"
    assert stale_marker in narrative_notes.summary(instance)["narrative"]
    last_round = instance.log[-1]["round"]

    rolled = await api.rollback_round(created["game_key"])
    assert rolled["ok"] is True
    assert instance.log[-1]["round"] == last_round - 1
    assert narrative_notes.summary(instance) == {}
    assert narrative_notes.key_facts(instance) == []

    gm.next_round("队伍原路返回了城镇。", [])
    gm.prompts.clear()
    await _play(api, instance, uid, "原路返回城镇")
    await _drain_summaries(api)  # the replay re-arms the summary; it summarizes the replay only

    assert stale_marker not in gm.prompts[-1]
    assert all(stale_marker not in (e.get("gm_response") or "") for e in instance.log)
    assert stale_marker not in json.dumps(narrative_notes.summary(instance), ensure_ascii=False)
    assert stale_marker not in json.dumps(narrative_notes.key_facts(instance), ensure_ascii=False)


@pytest.mark.asyncio
async def test_swipe_replaces_the_rewritten_takes_narrative_effects(web_api, monkeypatch) -> None:
    api, _created, instance, uid, gm = await _start_scripted_game(web_api, monkeypatch, "Swipe Narrative")

    gm.next_round("薇拉提出委托，Hero当场撕毁了委托书。", [
        "SCENE:灰烬港·酒馆",
        "CONFIRMED:Hero与薇拉决裂",
        "DECISION:Hero当场撕毁了薇拉的委托书",
    ])
    await _play(api, instance, uid, "我看完了委托书", first=True)
    round_num = instance.log[-1]["round"]

    gm.next_round("薇拉提出委托，Hero在契约上签下了名字。", [
        "SCENE:灰烬港·酒馆",
        "CONFIRMED:Hero与薇拉结盟",
        "DECISION:Hero在契约上签下了名字",
    ])
    gm.prompts.clear()
    narration = await api._handler.generate_swipe(instance, round_num)
    assert narration == "薇拉提出委托，Hero在契约上签下了名字。"
    generation_prompt = gm.prompts[-1]
    assert "Hero当场撕毁了薇拉的委托书" not in generation_prompt
    assert "Hero与薇拉决裂" not in generation_prompt

    # The rewrite's own effects replace the replaced take's; they do not stack.
    assert narrative_notes.confirmed_items(instance) == ["Hero与薇拉结盟"]
    assert [
        d["description"] for d in instance.plot_tracker.to_dict()["decisions"]
    ] == ["Hero在契约上签下了名字"]

    gm.next_round("夜色渐深。", [])
    gm.prompts.clear()
    await _play(api, instance, uid, "我去睡觉")
    next_prompt = gm.prompts[-1]
    assert "Hero在契约上签下了名字" in next_prompt
    assert "Hero与薇拉结盟" in next_prompt
    assert "Hero与薇拉决裂" not in next_prompt
    assert "Hero当场撕毁了薇拉的委托书" not in next_prompt


@pytest.mark.asyncio
async def test_legacy_round_rollback_reports_that_narrative_memory_was_kept(web_api, monkeypatch) -> None:
    api, created, instance, uid, gm = await _start_scripted_game(web_api, monkeypatch, "Legacy Rollback")

    gm.next_round("薇拉把潮汐罗盘交给了Hero。", ["CONFIRMED:薇拉把潮汐罗盘交给了Hero"])
    await _play(api, instance, uid, "我接过罗盘", first=True)
    del instance.log[-1][round_snapshots.NARRATIVE_LOG_FIELD]  # entry written by an older version

    rolled = await api.rollback_round(created["game_key"])

    assert rolled["ok"] is True
    assert instance.log[-1].get("round") == 0
    # No before-image: kept as it is instead of guessing, and the GM is told.
    assert narrative_notes.confirmed_items(instance) == ["薇拉把潮汐罗盘交给了Hero"]
    kept = [
        e for e in api.game_health(created["game_key"])["events"]
        if e["code"] == "GM_ROLLBACK_NARRATIVE_KEPT"
    ]
    assert len(kept) == 1
    assert kept[0]["component"] == "gm_control"
    assert kept[0]["severity"] == "warning"
    assert kept[0]["title"]
