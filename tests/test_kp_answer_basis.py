"""Basis for a rules answer: say when there is nothing behind it.

The score has no rules corpus. ``rule_appendix`` is a settlement constraint
("do not change HP"), not rules text, but it used to sit under a heading that
read like a rulebook — so the model was free to answer with invented clause
numbers and a temperature of 0.2 to sound certain about them.

These tests fix the two halves of the fix: the prompt must say what the appendix
is not, and the answer must carry where it could have come from.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.commands.kp_questions import KPQuestionResponder, build_kp_question_prompt
from src.engine.game_instance import GameInstance
from src.webui.services.kp_questions import (
    KPQuestionDependencies,
    KPQuestionService,
)


def _instance() -> GameInstance:
    instance = GameInstance(
        game_key=("web", "speech", "table"),
        world_id="",
        world_name="渡鸦港",
        gm_uid="gm",
    )
    instance.players = {
        "p1": {"user_id": "p1", "character_name": "莱拉", "character_sheet": {"hp": 10}},
        "gm": {"user_id": "gm", "character_name": "主持人", "character_sheet": {}},
    }
    instance.round_number = 4
    return instance


class _Registry:
    def __init__(self, instance: GameInstance | None) -> None:
        self.instance = instance
        self.save_calls = 0

    def get(self, _key):
        return self.instance

    async def save(self, _instance) -> None:
        self.save_calls += 1


class _PromptComposer:
    def load_rule_context(self, _instance, _loader):
        return SimpleNamespace(rule_appendix="规则附录", world_data=None)

    async def build_player_safe_context(self, *_args, **_kwargs) -> str:
        return "只读上下文"


class _LLM:
    default = "test"

    async def call(self, *_args, **_kwargs):
        return SimpleNamespace(
            narration="可以，但不能在擒抱状态下施法。",
            content="",
            total_tokens=12,
            provider_used="test",
        )


class _Retriever:
    def __init__(self, matches: list[dict]) -> None:
        self.matches = matches

    async def retrieve(self, *_args, **_kwargs) -> list[dict]:
        return list(self.matches)


def test_the_rule_reference_says_it_is_not_rules_text() -> None:
    # The appendix is "do not change HP", not a clause of the rulebook. Without
    # this the heading hands the model a rulebook it does not have.
    prompt = build_kp_question_prompt(_instance(), "莱拉", "## 附录：不得修改 HP", "private")
    assert "结算约束" in prompt
    assert "不要编造条款编号" in prompt


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("matches", "expected"),
    [
        ([], "none"),
        ([{"id": "pub-1", "name": "渡鸦港", "content": "公开", "visible_to": ["public"]}], "lore"),
    ],
)
async def test_an_answer_reports_what_it_could_be_grounded_in(matches, expected) -> None:
    # "none" is computed from the retrieved evidence, not guessed by the model —
    # otherwise the badge would be worth nothing.
    responder = KPQuestionResponder(
        _LLM(), object(), _PromptComposer(),
        lambda *_args: None, lambda *_args: None,
        lore_retriever=_Retriever(matches),
    )
    answer = await responder.answer(_instance(), "p1", "擒抱时还能施法吗？", "private")
    assert answer["basis"] == expected


@pytest.mark.asyncio
async def test_the_service_carries_the_basis_to_the_caller() -> None:
    # The field has to survive the service layer, or no client can show it.
    async def answerer(*_args, **_kwargs):
        return {"answer": "我不确定这条规则。", "basis": "none"}

    service = KPQuestionService(KPQuestionDependencies(
        registry=_Registry(_instance()),
        parse_game_key=lambda _game_key: ("web", "speech", "table"),
        answer_question=answerer,
    ))
    result = await service.ask("game", "p1", "擒抱时还能施法吗？")
    assert result["payload"]["basis"] == "none"
