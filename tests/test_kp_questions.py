from __future__ import annotations

from src.engine.modules import game_config

import copy
from types import SimpleNamespace

import pytest

from src.engine.modules import narrative_notes
from src.bots.bridge_core.commands import kp_question
from src.commands.kp_questions import KPQuestionResponder, build_kp_question_prompt
from src.engine.game_instance import GameInstance
from src.llm.context_builder import build_player_safe_context
from src.webui.services.kp_questions import (
    KPQuestionDependencies,
    KPQuestionService,
)
from src.engine.modules import private_channels


def _instance() -> GameInstance:
    instance = GameInstance(
        game_key=("web", "questions", "bot"),
        world_id="",
        world_name="阿卡姆疑云",
        gm_uid="gm",
    )
    game_config.replace_solo_mode(instance, False)
    instance.players = {
        "p1": {
            "user_id": "p1",
            "character_name": "莱拉",
            "character_sheet": {"hp": 10, "max_hp": 10},
        },
        "p2": {
            "user_id": "p2",
            "character_name": "张恕轩",
            "character_sheet": {"hp": 12, "max_hp": 12},
        },
    }
    instance.round_number = 3
    instance.action_queue = [{"user_id": "p2", "text": "检查门锁"}]
    return instance


def test_kp_question_requires_an_explicit_separator() -> None:
    assert kp_question("询问 这个检定怎么判？") == "这个检定怎么判？"
    assert kp_question("询问：我知道教授的住址吗？") == "我知道教授的住址吗？"
    assert kp_question("ask: what can my character see?") == "what can my character see?"
    assert kp_question("ask kp what can my character see?") == "what can my character see?"
    assert kp_question("ask kp: is this a bonus action?") == "is this a bonus action?"
    assert kp_question("询问") == ""
    assert kp_question("询问：") == ""
    assert kp_question("ask:") == ""
    assert kp_question("ask kp:") == ""
    assert kp_question("询问守卫后门在哪里") is None
    assert kp_question("ask the guard where the cellar is") is None
    assert kp_question("ask") is None


class _Registry:
    def __init__(self, instance: GameInstance | None) -> None:
        self.instance = instance
        self.save_calls = 0

    def get(self, _key):
        return self.instance

    async def save(self, _instance) -> None:
        self.save_calls += 1


class _QuestionHandler:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.instances: list[GameInstance] = []

    async def answer_kp_question(
        self, instance, actor_uid: str, question: str, visibility: str = "private",
    ) -> dict:
        self.calls.append((actor_uid, question, visibility))
        self.instances.append(instance)
        return {"answer": "你见过门上的密斯卡托尼克大学徽记。", "total_tokens": 42}


class _Api:
    def __init__(self, instance: GameInstance | None) -> None:
        self._reg = _Registry(instance)
        self._handler = _QuestionHandler()
        self.questions = KPQuestionService(KPQuestionDependencies(
            registry=self._reg,
            parse_game_key=lambda _game_key: ("web", "questions", "bot"),
            answer_question=self._handler.answer_kp_question,
        ))


@pytest.mark.asyncio
async def test_question_service_is_read_only_and_does_not_consume_action() -> None:
    instance = _instance()
    api = _Api(instance)
    before = copy.deepcopy(instance.to_dict())

    result = await api.questions.ask("game", "p1", "我认识门上的徽记吗？")

    assert result["status"] == 200
    assert result["payload"]["kind"] == "kp_table_talk"
    assert result["payload"]["advanced"] is False
    assert result["payload"]["action_consumed"] is False
    assert result["payload"]["round_number"] == 3
    assert api._handler.calls == [("p1", "我认识门上的徽记吗？", "private")]
    assert api._handler.instances[0] is not instance
    assert api._reg.save_calls == 0
    assert instance.to_dict() == before


@pytest.mark.asyncio
async def test_party_question_persists_only_the_separate_table_talk_exchange() -> None:
    instance = _instance()
    api = _Api(instance)

    result = await api.questions.ask(
        "game", "p1", "大家都知道这是什么吗？", "party",
    )

    assert result["status"] == 200
    assert result["payload"]["visibility"] == "party"
    assert result["payload"]["exchange"]["question"] == "大家都知道这是什么吗？"
    assert api._handler.calls == [("p1", "大家都知道这是什么吗？", "party")]
    assert api._reg.save_calls == 1
    assert private_channels.table_talk(instance)[-1]["answer"].startswith("你见过")
    assert instance.action_queue == [{"user_id": "p2", "text": "检查门锁"}]
    assert instance.round_number == 3
    assert "table_talk" not in instance.to_llm_view()


@pytest.mark.asyncio
async def test_question_service_requires_a_claimed_player() -> None:
    instance = _instance()
    api = _Api(instance)

    denied = await api.questions.ask("game", "stranger", "这里是哪？")
    empty = await api.questions.ask("game", "p1", "  ")

    assert denied["status"] == 403
    assert denied["payload"]["code"] == "PLAYER_NOT_IN_GAME"
    assert empty["status"] == 400
    assert empty["payload"]["code"] == "EMPTY_QUESTION"
    assert api._handler.calls == []


@pytest.mark.asyncio
async def test_question_service_rejects_while_the_game_is_processing() -> None:
    instance = _instance()
    api = _Api(instance)
    await instance._process_lock.acquire()
    try:
        result = await api.questions.ask("game", "p1", "现在是什么情况？")
    finally:
        instance._process_lock.release()

    assert result["status"] == 409
    assert result["payload"]["code"] == "GAME_PROCESSING"
    assert api._handler.calls == []


class _Matcher:
    def match_with_recursive(self, question: str, **_kwargs):
        # 检索文本现在是通用 LoreRetriever 的 lexical query：只有值，没有
        # [action]/[scene]/[location]/[present_npcs] 结构标签（否则标签本身会误触发关键词）。
        assert "[action]" not in question
        assert "[scene]" not in question
        assert "我知道这枚徽记吗？" in question
        _kwargs["timed_state"]["question-only"] = {"status": "active", "remaining": 2}
        return [
            {
                "name": "大学徽记",
                "content": "该角色在上一幕见过它。",
                "visible_to": ["p1"],
            },
            {
                "name": "地下室真相",
                "content": "不可泄露的隐藏世界书内容。",
                "visible_to": [],
            },
            {
                "name": "另一角色的秘密",
                "content": "只属于另一名角色。",
                "visible_to": ["p2"],
            },
            {
                "name": "全队知识",
                "content": "所有人都已经看过这个大厅。",
                "visible_to": ["party"],
            },
        ]


class _PromptComposer:
    def __init__(self) -> None:
        self.system_prompt = ""
        self.player_message = ""
        self.matches: list[dict] = []
        self.actor_uid = ""
        self.visibility = ""

    def load_rule_context(self, _instance, _loader):
        return SimpleNamespace(rule_appendix="规则附录", world_data=None)

    async def build_player_safe_context(
        self,
        _instance,
        system_prompt,
        matches,
        player_message,
        actor_uid,
        **_kwargs,
    ) -> str:
        self.system_prompt = system_prompt
        self.player_message = player_message
        self.matches = matches
        self.actor_uid = actor_uid
        self.visibility = str(_kwargs.get("visibility") or "")
        return "只读上下文"


class _LLM:
    default = "test"

    def __init__(self) -> None:
        self.call_args = None

    async def call(self, system_prompt, context, **kwargs):
        self.call_args = (system_prompt, context, kwargs)
        return SimpleNamespace(
            narration="你记得这是密斯卡托尼克大学的徽记。",
            content="你记得这是密斯卡托尼克大学的徽记。",
            total_tokens=33,
            provider_used="test",
        )


@pytest.mark.asyncio
async def test_responder_uses_a_non_mutating_table_talk_prompt() -> None:
    instance = _instance()
    prompt = _PromptComposer()
    llm = _LLM()
    responder = KPQuestionResponder(
        llm,
        _Matcher(),
        prompt,
        lambda *_args: None,
        lambda *_args: None,
    )
    before = copy.deepcopy(instance.to_dict())

    result = await responder.answer(instance, "p1", "我知道这枚徽记吗？")

    assert result["answer"].startswith("你记得")
    assert prompt.actor_uid == "p1"
    assert [entry["name"] for entry in prompt.matches] == ["大学徽记", "全队知识"]
    assert prompt.visibility == "private"
    assert "不可泄露" not in str(prompt.matches)
    assert instance.to_dict() == before


@pytest.mark.asyncio
async def test_party_responder_uses_only_public_lore() -> None:
    prompt = _PromptComposer()
    responder = KPQuestionResponder(
        _LLM(), _Matcher(), prompt, lambda *_args: None, lambda *_args: None,
    )

    await responder.answer(_instance(), "p1", "我知道这枚徽记吗？", "party")

    assert [entry["name"] for entry in prompt.matches] == ["全队知识"]
    assert prompt.visibility == "party"
    assert "共享给全队" in prompt.system_prompt


def test_prompt_treats_unknown_outcomes_as_future_actions() -> None:
    prompt = build_kp_question_prompt(_instance(), "莱拉")

    assert "游戏内行动" in prompt
    assert "不要替他执行或结算" in prompt
    assert "纯文本回答" in prompt


@pytest.mark.asyncio
async def test_player_safe_context_excludes_hidden_and_other_player_data() -> None:
    instance = _instance()
    instance.players["p1"]["character_sheet"].update({
        "background": "提问者自己的秘密背景",
        "inventory": ["提问者的银钥匙"],
    })
    instance.players["p2"]["character_sheet"].update({
        "class": "不应暴露的职业",
        "inventory": ["另一玩家的秘密道具"],
    })
    instance.log = [{
        "round": 2,
        "actions": [{"user_id": "p1", "text": "查看公开徽记"}],
        "gm_response": "所有人都看见了大学徽记。",
    }]
    narrative_notes.replace_summary(instance, {"narrative": "队伍公开进入了旧宅。"})
    narrative_notes.replace_key_facts(instance, [{"content": "旧宅正门已经锁上。"}])
    private_channels.replace_private_log(instance, {
        "p1": [{"round": 2, "text": "你独自闻到海水味。"}],
        "p2": [{"round": 2, "text": "另一玩家看见了密道。"}],
    })

    context = await build_player_safe_context(
        instance,
        "安全系统提示",
        [
            {"name": "公开授权知识", "content": "角色可知", "visible_to": ["public"]},
            {"name": "角色授权知识", "content": "只给莱拉", "visible_to": ["p1"]},
            {"name": "隐藏知识", "content": "地下室真正藏着王冠", "visible_to": []},
            {"name": "他人知识", "content": "另一角色的身世", "visible_to": ["p2"]},
        ],
        "询问地下室里有什么？",
        "p1",
        provider_name="test",
    )

    assert "提问者自己的秘密背景" in context
    assert "提问者的银钥匙" in context
    assert "另一玩家的秘密道具" not in context
    assert "不应暴露的职业" not in context
    assert "所有人都看见了大学徽记" in context
    assert "你独自闻到海水味" in context
    assert "另一玩家看见了密道" not in context
    assert "公开授权知识" in context
    assert "角色授权知识" in context
    assert "地下室真正藏着王冠" not in context
    assert "另一角色的身世" not in context


@pytest.mark.asyncio
async def test_party_safe_context_excludes_questioner_private_knowledge() -> None:
    instance = _instance()
    instance.players["p1"]["character_sheet"].update({
        "background": "提问者的秘密背景",
        "inventory": ["提问者私藏的银钥匙"],
    })
    private_channels.replace_private_log(instance, {
        "p1": [{"round": 2, "text": "只有你听见阁楼的脚步声。"}],
    })

    context = await build_player_safe_context(
        instance,
        "全队安全系统提示",
        [
            {"name": "全队知识", "content": "大家都看见了徽记", "visible_to": ["party"]},
            {"name": "角色知识", "content": "只有莱拉知道", "visible_to": ["p1"]},
        ],
        "大家知道这是什么吗？",
        "p1",
        provider_name="test",
        visibility="party",
    )

    assert "大家都看见了徽记" in context
    assert "只有莱拉知道" not in context
    assert "提问者的秘密背景" not in context
    assert "提问者私藏的银钥匙" not in context
    assert "只有你听见阁楼的脚步声" not in context


@pytest.mark.asyncio
async def test_party_question_is_not_written_into_a_run_frozen_during_the_answer() -> None:
    from src.engine.game_state import GameState

    instance = _instance()
    api = _Api(instance)
    answer = api._handler.answer_kp_question

    async def answer_then_end(*args, **kwargs):
        result = await answer(*args, **kwargs)
        instance.state = GameState.ENDED  # the finale is committed while the model answers
        return result

    api.questions = KPQuestionService(KPQuestionDependencies(
        registry=api._reg,
        parse_game_key=lambda _game_key: ("web", "questions", "bot"),
        answer_question=answer_then_end,
    ))

    result = await api.questions.ask("game", "p1", "大家都知道这是什么吗？", "party")

    assert result["status"] == 409
    assert result["payload"]["code"] == "RUN_READ_ONLY"
    assert private_channels.table_talk(instance) == []
    assert api._reg.save_calls == 0


@pytest.mark.asyncio
async def test_negotiate_banter_turn_limits_and_adopt_ruling_into_next_round() -> None:
    import json
    from src.commands.kp_questions import MAX_NEGOTIATION_TURNS, _parse_negotiation_payload
    from src.engine import module_hooks

    parsed = _parse_negotiation_payload(
        json.dumps({
            "reply": "你角色卡里确实写过三年水手经历，下回合可以改用航海/攀爬类技能，或消耗灵感走规则重掷。",
            "stance": "rule_path",
            "ruling_memo": "下回合允许用航海/攀爬背景改用相关技能检定。",
            "condition": "需在常规行动中正常掷骰或按规则消耗灵感/幸运。",
        })
    )
    assert parsed["stance"] == "rule_path"
    assert "航海" in parsed["ruling_memo"]
    assert "规则" in parsed["condition"]

    # Legacy alias normalization & ruling_stands strips ruling_memo
    legacy_declined = _parse_negotiation_payload(
        json.dumps({
            "reply": "已掷出的骰果不能重算，维持原判。",
            "stance": "declined",
            "ruling_memo": "不应该被保留的备忘",
            "condition": "不应保留",
        })
    )
    assert legacy_declined["stance"] == "ruling_stands"
    assert legacy_declined["ruling_memo"] == ""
    assert legacy_declined["condition"] == ""

    # Final turn cannot remain open
    closed = _parse_negotiation_payload(
        json.dumps({"reply": "本次裁定维持原判。", "stance": "open", "ruling_memo": "", "condition": ""}),
        is_final_turn=True,
    )
    assert closed["stance"] == "ruling_stands"

    instance = _instance()
    api = _Api(instance)

    class _NegotiateLLM:
        default = "test"

        def __init__(self) -> None:
            self.next_stance = "rule_path"

        async def call(self, system_prompt, context, **kwargs):
            if self.next_stance == "ruling_stands":
                payload = json.dumps({
                    "reply": "已结算结果不能更改，本次裁定维持原判。",
                    "stance": "ruling_stands",
                    "ruling_memo": "",
                    "condition": "",
                })
            else:
                payload = json.dumps({
                    "reply": "水手履历成立，下回合可改用替代技能，但仍按规则结算。",
                    "stance": "rule_path",
                    "ruling_memo": "下回合攀爬绳梯允许改用航海相关技能检定。",
                    "condition": "需正常检定或消耗规则资源，不附赠额外数值加值。",
                })
            return SimpleNamespace(narration=payload, content=payload, total_tokens=45, provider_used="test")

    class _NegotiateMatcher:
        def match_with_recursive(self, *_args, **_kwargs):
            return [
                {"id": "pub-1", "name": "全队知识", "content": "公开信息", "visible_to": ["public"]},
                {"id": "sec-1", "name": "不可泄露", "content": "秘密真相", "visible_to": []},
            ]

    llm = _NegotiateLLM()
    responder = KPQuestionResponder(
        llm, _NegotiateMatcher(), _PromptComposer(), lambda *_args: None, lambda *_args: None,
    )
    service = KPQuestionService(KPQuestionDependencies(
        registry=api._reg,
        parse_game_key=lambda _game_key: ("web", "questions", "bot"),
        answer_question=responder.answer,
        negotiate_question=responder.negotiate,
    ))

    # Appeal #1 (multiplayer: len(players) == 2 -> auto-published to party table_talk)
    neg = await service.negotiate("game", "p1", "我以前当过水手，下回合能否改用相关技能？", [], topic="alternate_skill")
    assert neg["status"] == 200
    assert neg["payload"]["stance"] == "rule_path"
    assert neg["payload"]["turn_number"] == 1
    assert neg["payload"]["turns_remaining"] == MAX_NEGOTIATION_TURNS - 1
    assert neg["payload"]["appeals_used"] == 1
    assert neg["payload"]["max_appeals"] == 2
    assert neg["payload"]["is_multiplayer"] is True
    assert neg["payload"]["visibility"] == "party"
    talk_after_first = private_channels.table_talk(instance)
    assert len(talk_after_first) == 1
    assert talk_after_first[0]["kind"] == "ruling_appeal"
    assert talk_after_first[0]["visibility"] == "party"

    # Follow-up turn in the same appeal does NOT consume another appeal slot
    follow_up = await service.negotiate(
        "game",
        "p1",
        "好的，那具体怎么判定？",
        [{"role": "player", "text": "我以前当过水手"}, {"role": "gm", "text": "可以"}],
        topic="alternate_skill",
    )
    assert follow_up["status"] == 200
    assert follow_up["payload"]["appeals_used"] == 1
    assert follow_up["payload"]["turn_number"] == 2

    # Exceeding MAX_NEGOTIATION_TURNS within an appeal is cleanly rejected
    over_history = [{"role": "player", "text": f"turn {i}"} for i in range(MAX_NEGOTIATION_TURNS)]
    blocked = await service.negotiate("game", "p1", "再多说一句", over_history)
    assert blocked["status"] == 400
    assert blocked["payload"]["code"] == "NEGOTIATION_LIMIT_REACHED"

    # Appeal #2 (even ruling_stands is published in multiplayer)
    llm.next_stance = "ruling_stands"
    neg2 = await service.negotiate("game", "p1", "上次骰子能不能重算？", [], topic="explain_ruling")
    assert neg2["status"] == 200
    assert neg2["payload"]["stance"] == "ruling_stands"
    assert neg2["payload"]["appeals_used"] == 2
    assert neg2["payload"]["visibility"] == "party"
    assert len(private_channels.table_talk(instance)) == 3

    # Appeal #3 in the same round is hard-blocked on the server
    neg3 = await service.negotiate("game", "p1", "我想再开第三次申诉", [], topic="explain_ruling")
    assert neg3["status"] == 400
    assert neg3["payload"]["code"] == "APPEAL_ROUND_LIMIT_REACHED"

    # Adopting writes BOTH a one-shot gm_directive AND a transparent party table_talk entry
    adopted = await service.adopt_ruling(
        "game",
        "p1",
        neg["payload"]["ruling_memo"],
        condition=neg["payload"]["condition"],
        summary="水手背景申请替代技能",
    )
    assert adopted["status"] == 200
    assert adopted["payload"]["visibility"] == "party"
    directives = module_hooks.read(instance, module_hooks.GM_DIRECTIVES)
    assert len(directives) == 1
    assert "航海" in directives[0]["text"]
    assert "规则" in directives[0]["text"]
    talk = private_channels.table_talk(instance)
    assert talk[-1]["visibility"] == "party" and talk[-1]["kind"] == "negotiation_ruling"

    # Per-round adoption cap (max 2 per player per round)
    second = await service.adopt_ruling("game", "p1", "第二条裁决备忘")
    assert second["status"] == 200
    third = await service.adopt_ruling("game", "p1", "第三条超限")
    assert third["status"] == 400
    assert third["payload"]["code"] == "RULING_ROUND_LIMIT_REACHED"


@pytest.mark.asyncio
async def test_solo_ruling_appeal_stays_private_until_adopted() -> None:
    import json

    instance = _instance()
    # Keep only a single player to simulate solo play
    instance.players = {"p1": instance.players["p1"]}
    api = _Api(instance)

    class _SoloLLM:
        default = "test"

        async def call(self, system_prompt, context, **kwargs):
            payload = json.dumps({
                "reply": "已按角色卡站位澄清，你在门廊外侧。",
                "stance": "clarified",
                "ruling_memo": "澄清：莱拉当前位于门廊外侧而非屋内。",
                "condition": "",
            })
            return SimpleNamespace(narration=payload, content=payload, total_tokens=20, provider_used="test")

    class _MatcherAny:
        def match_with_recursive(self, *_args, **_kwargs):
            return []

    responder = KPQuestionResponder(
        _SoloLLM(), _MatcherAny(), _PromptComposer(), lambda *_args: None, lambda *_args: None,
    )
    service = KPQuestionService(KPQuestionDependencies(
        registry=api._reg,
        parse_game_key=lambda _game_key: ("web", "questions", "bot"),
        answer_question=responder.answer,
        negotiate_question=responder.negotiate,
    ))

    res = await service.negotiate("game", "p1", "我上一轮明明没进门", [], topic="clarify_fact")
    assert res["status"] == 200
    assert res["payload"]["is_multiplayer"] is False
    assert res["payload"]["visibility"] == "private"
    assert res["payload"]["stance"] == "clarified"
    assert private_channels.table_talk(instance) == []
