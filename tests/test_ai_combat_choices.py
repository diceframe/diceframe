"""Real D&D authority with model-selected intents and in-flight isolation."""
from __future__ import annotations
from src.engine.modules import adventure_runtime_state, combat_transcript, ruleset_runtime

import asyncio
import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.engine.game_instance import GameState
from src.engine.player_control import set_control
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.services.ai_seats import AISeatRuntime
from src.webui.services.ruleset_gameplay import RulesetGameplayDependencies, resume_authoritative_combat, submit_intent
from tests.test_ai_player_combat import SequenceRng, _setup, _start, _set_turn, _goblin
from tests.test_ai_seat_settings import config


def setup(*, choose="dodge", during=None, failure=None, save_failure=False, raw_output=None,
          content_reply=False, line=None):
    runtime, engine, inst = _setup()
    inst.state = GameState.ACTIVE_ACTION
    adventure_runtime_state.replace_play_mode(inst, 'free')
    _start(engine, inst, rolls=[18, 10, 1], enemy_hp=200)
    _set_turn(engine, inst, "player:ai1")
    inst.players["gm"]["character_sheet"]["private_note"] = "OTHER-SEAT-SECRET"
    inst.npcs["hidden"] = {"secret": "GM-SECRET"}
    state, calls, clients, saved = config(), [], [], []

    class Client:
        def __init__(self, **_kwargs):
            self.closed = False
            self.system = ""
            self.context = ""
            clients.append(self)

        async def call(self, system, context, **_kwargs):
            assert not inst._lock.locked()
            assert not inst._authority_lock.locked()
            assert not inst._process_lock.locked()
            assert "GM-SECRET" not in context
            assert "OTHER-SEAT-SECRET" not in context
            self.system = system
            self.context = context
            calls.append(context)
            if during:
                await during(inst, state)
            if failure:
                raise failure
            choices = json.loads(context.split("LEGAL_CHOICES\n", 1)[1])
            row = next((row for row in choices if row["type"] == choose), choices[0])
            payload = {"choice_id": row["choice_id"]}
            if line is not None:
                payload["line"] = line
            text = raw_output if raw_output is not None else json.dumps(payload)
            if content_reply:
                # Real LLMResponse keeps raw text in content and leaves narration empty for bare JSON.
                return SimpleNamespace(content=text, narration="")
            return SimpleNamespace(narration=text)

        async def close(self):
            self.closed = True

    async def save(instance):
        if save_failure:
            raise OSError("save unavailable")
        saved.append(deepcopy(instance.to_dict()))

    deps = RulesetGameplayDependencies(
        get_instance=lambda _key: inst, parse_game_key=lambda _key: inst.game_key,
        load_rule_for_game=lambda _inst: SimpleNamespace(rule_id="dnd2024_srd", template={
            "runtime": {"id": runtime.runtime_id, "minimum_version": runtime.runtime_version}}),
        ruleset_registry=RulesetRuntimeRegistry([runtime]), resolve_adventure_binding=lambda *_: {},
        save_instance=save, apply_memory_delta=None,
        seat_runtime=AISeatRuntime(config_state=lambda: state, client_factory=Client),
    )
    return runtime, inst, deps, calls, clients, saved


def test_combat_choices_are_validated_own_seat_operations():
    runtime, engine, inst = _setup()
    _start(engine, inst, rolls=[18, 10, 1])
    _set_turn(engine, inst, "player:ai1")
    choices = runtime.hosted_intent_choices(inst, "ai1")
    assert {row["type"] for row in choices} >= {"attack", "dodge", "end_turn"}
    assert all(row["actor_id"] == "player:ai1" for row in choices)
    assert all(row["submitted_by"] == "gm" for row in choices)
    assert all(runtime.validate_intent(inst, row)["ok"] for row in choices)
    assert runtime.hosted_intent_choices(inst, "gm") == []
    set_control(inst, "ai1", "human")
    assert runtime.hosted_intent_choices(inst, "ai1") == []


@pytest.mark.asyncio
async def test_model_can_choose_dodge_and_server_resolves_and_persists():
    _runtime, inst, deps, calls, clients, saved = setup()
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"] and result["resumed"]
    assert result["automatic_event_batches"][0]["intent_type"] == "dodge"
    assert calls and all(c.closed for c in clients)
    assert saved
    assert inst.modules["ai_seats"]["outcomes"]["ai1"]["status"] == "added"
    assert deps.seat_runtime.project(inst)["seats"]["ai1"]["last_outcome"]["round"] == 1


@pytest.mark.asyncio
async def test_bare_json_in_response_content_selects_the_listed_choice():
    _runtime, inst, deps, calls, _clients, _saved = setup(choose="dodge", content_reply=True)
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"] and result["resumed"]
    assert result["automatic_event_batches"][0]["intent_type"] == "dodge"
    assert calls
    assert inst.modules["ai_seats"]["outcomes"]["ai1"]["status"] == "added"


@pytest.mark.asyncio
async def test_model_failure_uses_legal_rules_fallback_with_visible_reason():
    _runtime, inst, deps, calls, clients, saved = setup(failure=TimeoutError("secret URL"))
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"] and result["resumed"]
    assert result["automatic_event_batches"][0]["intent_type"] == "attack"
    outcome = inst.modules["ai_seats"]["outcomes"]["ai1"]
    assert outcome["status"] == "fallback" and outcome["reason"] == "provider_timeout"
    assert "secret URL" not in json.dumps(saved)
    assert calls and all(c.closed for c in clients)


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["control", "config", "reset", "join"])
async def test_inflight_change_discards_entire_plan_without_overwriting_live_state(mutation):
    async def during(inst, state):
        if mutation == "control":
            set_control(inst, "ai1", "human")
        elif mutation == "config":
            state["ai_providers"].clear()
        elif mutation == "reset":
            inst.run_id = "new-run"
        else:
            inst.put_player("late", {"character_name": "New arrival"})
    _runtime, inst, deps, _calls, clients, saved = setup(during=during)
    before = deepcopy(ruleset_runtime.state(inst))
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert not result["ok"] and not result["resumed"]
    assert ruleset_runtime.state(inst) == before
    assert not saved and all(c.closed for c in clients)
    if mutation == "join":
        assert "late" in inst.players


@pytest.mark.asyncio
async def test_failed_save_restores_state_and_outcomes():
    _runtime, inst, deps, _calls, clients, _saved = setup(save_failure=True)
    before = deepcopy(inst.to_dict())
    with pytest.raises(OSError):
        await resume_authoritative_combat(deps, "game", "ai1")
    assert inst.to_dict() == before
    assert all(c.closed for c in clients)


@pytest.mark.asyncio
async def test_cancelled_model_does_not_publish_partial_ladder():
    async def during(_inst, _state):
        raise asyncio.CancelledError()
    _runtime, inst, deps, _calls, clients, saved = setup(during=during)
    before = deepcopy(inst.to_dict())
    with pytest.raises(asyncio.CancelledError):
        await resume_authoritative_combat(deps, "game", "ai1")
    assert inst.to_dict() == before and not saved
    assert all(c.closed for c in clients)


@pytest.mark.asyncio
async def test_human_submission_enters_same_model_automation_boundary():
    runtime, inst, deps, calls, _clients, _saved = setup()
    engine = runtime._combat_engine(inst, locale="en")
    _set_turn(engine, inst, "player:gm")
    # GM -> AI -> enemy -> GM in this controlled initiative order.
    combat = ruleset_runtime.state(inst)["combat"]
    combat["initiative"] = ["player:gm", "player:ai1", "enemy:goblin-1"]
    # 顺序必须同时写进 ``turn_slots``：S0-F20 之后它才是权威（一个行动者可以
    # 有两个槽），只改 initiative 会让 turn_index 指向另一位行动者。
    combat["turn_slots"] = [
        {
            "slot_id": f"{actor}#1", "actor_id": actor,
            "initiative_total": 20 - index, "kind": "normal",
        }
        for index, actor in enumerate(combat["initiative"])
    ]
    _set_turn(engine, inst, "player:gm")
    result = await submit_intent(deps, "game", "gm", True, {
        "type": "end_turn", "intent_id": "human-end", "actor_id": "player:gm",
        "expected_version": ruleset_runtime.state(inst)["version"],
    })
    assert result["ok"] and calls
    assert result["result"]["automatic_event_batches"][0]["intent_type"] == "dodge"


@pytest.mark.asyncio
async def test_no_injected_seat_runtime_keeps_existing_rules_automation():
    _runtime, _inst, deps, calls, _clients, _saved = setup()
    result = await resume_authoritative_combat(replace(deps, seat_runtime=None), "game", "ai1")
    assert result["ok"] and not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ['{"choice_id":"invented"}', '{"choice_id":"c0","damage":999}',
                                   'I attack another player.', '```json\n{"choice_id":"c0"}\n```'])
async def test_untrusted_output_cannot_author_mechanics(output):
    _runtime, inst, deps, calls, _clients, _saved = setup(raw_output=output)
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"]
    assert result["automatic_event_batches"][0]["intent_type"] == "attack"
    assert len(calls) == 1
    assert inst.modules["ai_seats"]["outcomes"]["ai1"]["reason"] == "unusable_output"


@pytest.mark.asyncio
async def test_concurrent_hosted_plans_publish_only_one_ladder():
    reached, release = 0, asyncio.Event()

    async def during(_inst, _state):
        nonlocal reached
        reached += 1
        if reached == 2:
            release.set()
        await release.wait()

    _runtime, _inst, deps, _calls, clients, saved = setup(choose="end_turn", during=during)
    results = await asyncio.gather(*(resume_authoritative_combat(deps, "game", "ai1") for _ in range(2)))
    assert sum(result["ok"] for result in results) == 1
    assert len(saved) == 1 and all(client.closed for client in clients)


def test_staging_preserves_new_seats_and_unbounded_live_history_with_independent_locks():
    from src.engine.staged_transaction import StagedGameTransaction
    _runtime, _engine, inst = _setup()
    inst.put_player("new", {"character_name": "Not in historical logs"})
    inst.log = [{"round": i, "gm_response": str(i), "actions": []} for i in range(130)]
    transaction = StagedGameTransaction(inst)
    assert "new" in transaction.staged.players
    assert len(transaction.staged.log) == 130
    assert transaction.staged._lock is not inst._lock
    assert transaction.staged._authority_lock is not inst._authority_lock
    assert transaction.matches(inst)
    inst.log[0]["gm_response"] = "edited old history"
    assert not transaction.matches(inst)


@pytest.mark.parametrize("schedule", ["legacy", "ordinary", "extra_turn"])
def test_combat_retry_uses_turn_authority_instead_of_narrative_human_gate(schedule):
    from src.webui.services.ai_seats import retry_block
    runtime, inst, deps, _calls, _clients, _saved = setup()
    combat = ruleset_runtime.state(inst)["combat"]
    if schedule == "legacy":
        del combat["turn_slots"]
    elif schedule == "extra_turn":
        slots = combat["turn_slots"]
        slots.append({"slot_id": "player:ai1#2", "actor_id": "player:ai1", "rounds": [1]})
        combat["turn_index"] = len(slots) - 1
    assert not inst.human_actions_ready()
    assert runtime.next_automatic_intent(inst)["actor_id"] == "player:ai1"
    assert retry_block(inst, "ai1") == ""
    assert deps.seat_runtime.project(inst)["seats"]["ai1"]["retry_reason"] == ""


def test_combat_retry_rejects_a_missing_authoritative_turn_slot():
    from src.webui.services.ai_seats import retry_block

    _runtime, inst, _deps, _calls, _clients, _saved = setup()
    combat = ruleset_runtime.state(inst)["combat"]
    combat["initiative"] = ["enemy:goblin", "player:ai1"]
    combat["turn_slots"] = [{"slot_id": "enemy:goblin#1", "actor_id": "enemy:goblin"}]
    combat["turn_index"] = 1

    assert retry_block(inst, "ai1") == "not_this_seat"


@pytest.mark.parametrize("preset", ["kindly_bulwark", "stalwart_guardian"])
def test_class_and_spell_choices_remain_real_validated_intents(preset):
    runtime, engine, inst = _setup(ai_preset=preset)
    _start(engine, inst, rolls=[18, 10, 1], enemy_hp=200)
    _set_turn(engine, inst, "player:ai1")
    choices = runtime.hosted_intent_choices(inst, "ai1")
    assert choices
    assert all(runtime.validate_intent(inst, choice)["ok"] for choice in choices)


@pytest.mark.asyncio
async def test_round_completion_scheduler_waits_for_live_locks_before_model_request():
    from src.commands.hosted_combat import HostedCombatScheduler
    _runtime, inst, deps, calls, _clients, saved = setup()
    scheduler = HostedCombatScheduler(
        get_instance=deps.get_instance, seat_for=lambda _inst: "ai1",
        resume=lambda key, uid: resume_authoritative_combat(deps, key, uid),
    )
    async with inst.authoritative_write():
        async with inst._process_lock:
            scheduler.schedule(inst)
            scheduler.schedule(inst)
            await asyncio.sleep(0)
            assert not calls
    await scheduler.wait_idle()
    assert calls and len(saved) == 1
    await scheduler.close()


def test_director_defers_hosted_pc_to_model_boundary():
    from src.rulesets.automation import apply_director_automation
    runtime, engine, inst = _setup()
    original = runtime.director_automatic_intent
    runtime.director_automatic_intent = lambda *_: {
        "intent_id": "director-start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_goblin()],
    }
    try:
        from tests.test_ai_player_combat import SequenceRng
        # Force AI seat first, so Director must stop after starting combat.
        batches = apply_director_automation(runtime, inst, {"kind": "combat"}, SequenceRng([20, 2, 1]),
                                            defer_hosted_players=True)
    finally:
        runtime.director_automatic_intent = original
    assert len(batches) == 1
    assert runtime.next_automatic_intent(inst)["actor_id"] == "player:ai1"


@pytest.mark.asyncio
async def test_model_cannot_keep_combat_open_by_repeated_movement():
    runtime, inst, deps, calls, _clients, saved = setup(choose="move")
    canonical = inst.players["ai1"]["character_sheet"]["ruleset_character"]
    canonical["derived"]["speed"] = 300
    _set_turn(runtime._combat_engine(inst, locale="en"), inst, "player:ai1")
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"] and result["resumed"]
    assert len(calls) <= 8
    assert saved
    assert ruleset_runtime.state(inst)["combat"]["initiative"][ruleset_runtime.state(inst)["combat"]["turn_index"]] != "player:ai1"


def test_spent_enemy_reaction_does_not_create_an_unresolvable_movement_decision():
    runtime, engine, inst = _setup()
    _start(engine, inst, rolls=[18, 10, 1])
    _set_turn(engine, inst, "player:ai1")
    ruleset_runtime.state(inst)["combat"]["reactions"]["enemy:goblin-1"] = 0
    from tests.test_ai_player_combat import SequenceRng
    result = runtime.resolve_intent(inst, {
        "intent_id": "leave-spent-reaction", "type": "move", "actor_id": "player:ai1",
        "submitted_by": "gm", "expected_version": ruleset_runtime.state(inst)["version"], "distance": -10,
    }, SequenceRng([]))
    assert result["ok"] and result.get("pending_decision") is None
    assert runtime.apply_event_batch(inst, result["event_batch"])["applied"]


@pytest.mark.asyncio
async def test_preview_is_refused_for_anything_but_a_cast():
    """预览只对"覆盖谁"有意义；别的意图接受它会让客户端以为预览到了东西。"""

    _runtime, inst, deps, _calls, _clients, _saved = setup()
    before = deepcopy(ruleset_runtime.state(inst))
    result = await submit_intent(deps, "game", "gm", True, {
        "type": "end_turn", "intent_id": "preview-end", "actor_id": "player:gm",
        "expected_version": ruleset_runtime.state(inst)["version"], "preview": True,
    })
    assert result["ok"] is False
    assert result["code"] == "PREVIEW_UNSUPPORTED"
    assert ruleset_runtime.state(inst) == before


@pytest.mark.asyncio
async def test_preview_accepts_class_capability_intents():
    """S5: a breath capability previews its affected creatures like a cast."""

    _runtime, inst, deps, _calls, _clients, _saved = setup()
    before = deepcopy(ruleset_runtime.state(inst))
    result = await submit_intent(deps, "game", "gm", True, {
        "type": "class_capability", "intent_id": "preview-cap",
        "actor_id": "player:ai1", "capability_id": "not_a_real_capability",
        "expected_version": ruleset_runtime.state(inst)["version"],
        "preview": True,
    })
    assert result.get("code") != "PREVIEW_UNSUPPORTED"
    assert ruleset_runtime.state(inst) == before


@pytest.mark.asyncio
async def test_a_preview_goes_through_the_seat_gate_like_a_write():
    """预览不是"反正只读所以更宽松"的入口（§7.4 的 S2）。

    写路径在事务之前跑 `_intent_write_error`（座位存在 + 不在判定中）。预览若在
    它之前分流，就会出现"判定窗口里预览成功、真实施放被拒"；而这两个门都是**读**
    语义的边界，不是"能不能写"。
    """

    from src.engine.action_gate import ROUND_PROCESSING

    _runtime, inst, deps, _calls, _clients, _saved = setup()
    before = deepcopy(ruleset_runtime.state(inst))
    version = ruleset_runtime.state(inst)["version"]

    # 判定窗口期间：写路径会拒，预览也拒（而不是先给一份名单）。
    inst.state = GameState.ACTIVE_JUDGMENT
    judging = await submit_intent(deps, "game", "gm", True, {
        "type": "cast_spell", "intent_id": "preview-judging", "actor_id": "player:gm",
        "spell_ref": "spell:fireball", "slot_level": 3,
        "expected_version": version, "preview": True,
    })

    assert judging["ok"] is False
    assert judging["preview"] is True
    assert judging["code"] == ROUND_PROCESSING
    assert ruleset_runtime.state(inst) == before


@pytest.mark.asyncio
async def test_a_preview_needs_the_same_envelope_a_write_does():
    """预览不是一条更宽松的入口：它仍然是一次意图提交。

    客户端若省掉 `intent_id` / `expected_version`，服务端回错而不是"替它补一个"。
    这条钉住前端的载荷形状（`提交的载荷 + preview`）——本片就是在这里踩过一次：
    预览请求少了 `intent_id`，界面上永远只有一句"这次会被拒绝"。
    """

    _runtime, inst, deps, _calls, _clients, _saved = setup()
    before = deepcopy(ruleset_runtime.state(inst))
    version = ruleset_runtime.state(inst)["version"]
    bodies = [
        {  # 少 intent_id
            "type": "cast_spell", "actor_id": "player:gm", "spell_ref": "spell:fireball",
            "slot_level": 3, "expected_version": version, "preview": True,
        },
        {  # 少 expected_version
            "type": "cast_spell", "intent_id": "preview-no-version", "actor_id": "player:gm",
            "spell_ref": "spell:fireball", "slot_level": 3, "preview": True,
        },
    ]
    for body in bodies:
        result = await submit_intent(deps, "game", "gm", True, body)
        assert result["ok"] is False, result
        assert result["preview"] is True
        assert ruleset_runtime.state(inst) == before


# --- S0-GEO5: a hosted seat is offered the cone it can aim ------------------
#
# `hosted_intent_choices` 只服务 AI 接管的**玩家**席位，所以这里用真实席位
# （法师预设 + `player:ai1`）而不是叙述型同伴：同伴不走这条函数，用同伴测等于
# 测另一条路。装运数据里还没有锥，因此把 `burning_hands` 的声明换成锥。

CONE_SPELL = "spell:burning_hands"


def _cone_board(engine, inst):
    """两个哥布林落在锥的 0° 方向，队友在背后 —— 只有安全性说了算的方向可挑。"""

    caster = "player:ai1"
    started = engine.resolve_intent(inst, {
        "intent_id": "start-cone", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**_goblin(position=5), "id": "goblin-1"},
            {**_goblin(position=6), "id": "goblin-2"},
        ],
    }, SequenceRng([20, 2, 1, 1, 1]))
    assert started["ok"] is True, started
    assert engine.apply_batch(inst, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(inst)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:cone", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    combat["spatial_position"] = {
        caster: {"x": 3, "y": 4, "footprint": {"w": 1, "h": 1}},
        "player:gm": {"x": 0, "y": 0, "footprint": {"w": 1, "h": 1}},
        "enemy:goblin-1": {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}},
        "enemy:goblin-2": {"x": 6, "y": 5, "footprint": {"w": 1, "h": 1}},
    }
    engine.catalog.spell_effects["burning_hands"] = {
        "mode": "area", "shape": "cone", "size_ft": 15, "range": 15,
        "range_kind": "self", "level": 1,
        "settlements": [{
            "at": "on_create", "subject": "others", "save": "dex",
            "effect_items": [{
                "damage": {"dice": "2d6", "type": "fire", "half_on_success": True},
            }],
        }],
    }
    _set_turn(engine, inst, caster)
    return caster


def test_a_hosted_seat_is_offered_the_cone_it_can_aim():
    # 直接调模块函数并传入手里的引擎：`runtime.hosted_intent_choices` 只是一行
    # 委托（`hosted_intent_choices(self._combat_engine(...), ...)`），而这一刻要
    # 测的是"自定义的锥声明会不会出现在选项里"——runtime 每次新建引擎，改不到它
    # 那本目录。
    from src.rulesets.dnd2024.combat.hosted_choices import hosted_intent_choices

    _runtime, engine, inst = _setup(ai_preset="curious_arcanist")
    sheet = inst.players["ai1"]["character_sheet"]["ruleset_character"]
    sheet["spellcasting"]["class"]["prepared_spell_refs"] = [CONE_SPELL]
    _cone_board(engine, inst)

    choices = hosted_intent_choices(engine, inst, "ai1")

    casts = [row for row in choices if row["type"] == "cast_spell"]
    # 同一条 `cast_spell` 分支里还有不转的法术（戏法 `ray_of_frost` 就是），它们
    # 照旧按目标枚举，本来就不该有角度。所以只看锥的那几条。
    cone_casts = [row for row in casts if row["spell_ref"] == CONE_SPELL]
    assert cone_casts, [row.get("spell_ref") for row in casts]
    from src.rulesets.dnd2024.combat import apex, spatial

    legal_apexes = set(apex.footprint_apexes(
        {"x": 3, "y": 4, "footprint": {"w": 1, "h": 1}},
    ))
    for row in cone_casts:
        # 锥有两个自由度：方向与顶点（S0-GEO6）。顶点必须落在施法者 footprint
        # 的边中点或角上——那正是服务端会接受、几何上也不会罩住他自己的点。
        assert "direction_deg" in row, row
        assert "area_origin" in row, row
        assert (row["area_origin"]["x"], row["area_origin"]["y"]) in legal_apexes, row
        assert row["direction_deg"] in {0.0, 45.0, 90.0, 135.0, 180.0,
                                        225.0, 270.0, 315.0}, row
    # 两个哥布林就在 0° 上：这一档必须出现在选项里，否则模型永远看不到那记
    # 唯一能一次打中两个的施放。
    assert 0.0 in {row["direction_deg"] for row in cone_casts}, cone_casts


def _thunderwave_board(engine, inst):
    """同一块棋盘，但**不动目录**：雷鸣波用的是装运数据里那条声明。"""

    caster = "player:ai1"
    started = engine.resolve_intent(inst, {
        "intent_id": "start-tw", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**_goblin(position=5), "id": "goblin-1"},
            {**_goblin(position=6), "id": "goblin-2"},
        ],
    }, SequenceRng([20, 2, 1, 1, 1]))
    assert started["ok"] is True, started
    assert engine.apply_batch(inst, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(inst)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:thunderwave", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    combat["spatial_position"] = {
        caster: {"x": 3, "y": 4, "footprint": {"w": 1, "h": 1}},
        "player:gm": {"x": 0, "y": 0, "footprint": {"w": 1, "h": 1}},
        "enemy:goblin-1": {"x": 5, "y": 4, "footprint": {"w": 1, "h": 1}},
        "enemy:goblin-2": {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}},
    }
    _set_turn(engine, inst, caster)
    return caster


def test_the_shipped_face_cube_reaches_the_hosted_seat():
    # 上一条用的是改写过的锥声明，改的是手里的引擎；这条走**装运数据 + runtime 入口**
    # ——`runtime` 每次新建引擎、目录从 bundle 重读，所以它同时也是"托管链路真的会
    # 看到这一档"的证明。GEO4 时雷鸣波在这里被静默丢掉（退回按目标枚举，而贴面立方
    # 不接受目标），不是结算失败，是从来没有选项。
    runtime, engine, inst = _setup(ai_preset="curious_arcanist")
    sheet = inst.players["ai1"]["character_sheet"]["ruleset_character"]
    sheet["spellcasting"]["class"]["prepared_spell_refs"] = ["spell:thunderwave"]
    _thunderwave_board(engine, inst)

    choices = runtime.hosted_intent_choices(inst, "ai1")

    rows = [row for row in choices if row.get("spell_ref") == "spell:thunderwave"]
    assert rows, [row.get("spell_ref") for row in choices if row["type"] == "cast_spell"]
    for row in rows:
        assert "direction_deg" in row, row
        assert "area_origin" not in row, row
        assert row["direction_deg"] in {0.0, 45.0, 90.0, 135.0, 180.0,
                                        225.0, 270.0, 315.0}, row
    # 两个哥布林都在正东那一面：不给这条就等于把唯一一次打中两人的施放藏起来。
    assert 0.0 in {row["direction_deg"] for row in rows}, rows


@pytest.mark.asyncio
async def test_hosted_seat_listens_speaks_with_voice_and_never_sees_profile_notes():
    _runtime, inst, deps, calls, clients, _saved = setup(choose="dodge", line="I will hold them back!", content_reply=True)
    sheet = inst.players["ai1"]["character_sheet"]
    sheet["roleplay_profile"] = {"speech_styles": ["terse"], "catchphrase": "Hold fast."}
    canonical = sheet["ruleset_character"]
    canonical["profile"] = {
        "personality": "Steady and watchful.",
        "ideals": "Protect the party.",
        "bonds": "Owes the captain a debt.",
        "flaws": "Slow to trust.",
        "notes": "NOTES-SECRET",
    }
    combat_transcript.append_line(
        inst, speaker_id="player:gm", speaker_name="GM", kind="speech",
        text="Heal the mage!", round_number=1, turn_index=0,
    )
    combat_transcript.append_line(
        inst, speaker_id="gm", speaker_name="GM", kind="gm_narration",
        text="The goblin snarls.", round_number=1, turn_index=0,
    )
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"] and result["resumed"]
    assert result["automatic_event_batches"][0]["intent_type"] == "dodge"
    context = calls[0]
    system = clients[-1].system
    assert "RECENT_DIALOGUE" in context and "Heal the mage!" in context
    assert "The goblin snarls." in context
    assert "ACTOR_PROFILE" in context and "Steady and watchful." in context
    assert "NOTES-SECRET" not in context and "NOTES-SECRET" not in system
    assert "SELF_STATUS" in context and "OTHERS" in context and "battlefield" in context
    assert "PUBLIC_COMBAT" not in context
    assert "Hold fast." in system and "Speaking tone & voice" in system
    lines = [row for row in combat_transcript.entries(inst) if row["kind"] == "ally_line"]
    assert len(lines) == 1
    assert lines[0]["speaker_id"] == "player:ai1" and lines[0]["speaker_name"] == "Aria"
    assert lines[0]["text"] == "I will hold them back!"
    assert inst.modules["ai_seats"]["outcomes"]["ai1"]["status"] == "added"


@pytest.mark.asyncio
async def test_hosted_seat_speaks_at_most_once_in_one_turn():
    _runtime, inst, deps, calls, clients, _saved = setup(choose="dodge", line="Again!")
    combat_transcript.append_line(
        inst, speaker_id="player:ai1", speaker_name="Aria", kind="ally_line",
        text="Already said my piece.", round_number=1, turn_index=0,
    )
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"] and result["resumed"]
    assert "already spoke this turn" in clients[-1].system
    lines = [row for row in combat_transcript.entries(inst) if row["kind"] == "ally_line"]
    assert len(lines) == 1 and lines[0]["text"] == "Already said my piece."
    assert calls


@pytest.mark.asyncio
async def test_line_is_sanitized_bounded_to_two_sentences_and_never_replaces_choice():
    _runtime, inst, deps, _calls, _clients, _saved = setup(
        choose="dodge", line="First! Second? Third. " + "x" * 300,
    )
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"] and result["automatic_event_batches"][0]["intent_type"] == "dodge"
    lines = [row for row in combat_transcript.entries(inst) if row["kind"] == "ally_line"]
    assert len(lines) == 1
    assert lines[0]["text"] == "First! Second?"
    assert len(lines[0]["text"]) <= combat_transcript.MAX_ALLY_LINE_CHARS


@pytest.mark.asyncio
async def test_non_string_line_keeps_choice_without_speaking():
    _runtime, inst, deps, _calls, _clients, _saved = setup(choose="dodge", line=7)
    result = await resume_authoritative_combat(deps, "game", "ai1")
    assert result["ok"] and result["automatic_event_batches"][0]["intent_type"] == "dodge"
    assert [row for row in combat_transcript.entries(inst) if row["kind"] == "ally_line"] == []
