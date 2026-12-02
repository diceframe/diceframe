"""G4：GM 发起的技能/属性检定，结算在规则集里。

通用服务（`manual_rolls`）只负责"存请求 / 转发 / 存结果"；d20 + 修正 + 比 DC
是 D&D 的事实，所以由 `Dnd2024Runtime.resolve_ability_check` 回答。修正直接读
角色卡已派生的 `proficiencies.skill_values`——它已含属性、熟练与专精。
"""

from __future__ import annotations

import asyncio

import pytest

from src.engine.participant_view import resolve_viewer
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services.assistant_gameplay_tools import GameplayToolDependencies, gameplay_tools
from src.webui.services.manual_rolls import ManualRollDependencies, ManualRollService

from dnd2024_monk_common import SequenceRng
from test_dnd2024_combat import _instance


def _resolve(instance, check, die=10):
    return Dnd2024Runtime().resolve_ability_check(
        instance, "gm", check, rng=SequenceRng([die]),
    )


def test_an_ability_check_uses_the_ability_modifier():
    _engine, instance = _instance()

    # stalwart_guardian 的 str 是 17 → +3。
    result = _resolve(instance, {"ability": "str", "dc": 13}, die=10)

    assert result["modifier"] == 3
    assert result["total"] == 13
    assert result["success"] is True
    assert result["natural"] == 10


def test_a_proficient_skill_carries_its_proficiency_bonus():
    _engine, instance = _instance()

    # athletics 在 skill_refs 里：str +3，熟练 +2。
    result = _resolve(instance, {"skill": "athletics", "dc": 15}, die=10)

    assert result["skill"] == "athletics"
    assert result["modifier"] == 5
    assert result["total"] == 15


def test_two_skills_on_the_same_ability_differ_by_proficiency():
    _engine, instance = _instance()

    # 同为 wis 10（+0）：perception 熟练 = +2，insight 不熟练 = +0。
    proficient = _resolve(instance, {"skill": "perception", "dc": 12}, die=10)
    plain = _resolve(instance, {"skill": "insight", "dc": 12}, die=10)

    assert proficient["modifier"] == 2 and proficient["success"] is True
    assert plain["modifier"] == 0 and plain["success"] is False


def test_an_unknown_skill_is_refused():
    _engine, instance = _instance()

    try:
        _resolve(instance, {"skill": "not_a_skill", "dc": 10})
    except ValueError as exc:
        assert "unknown skill" in str(exc)
    else:  # pragma: no cover - the call must fail
        raise AssertionError("unknown skill was accepted")


def test_an_invalid_ability_is_refused():
    _engine, instance = _instance()

    try:
        _resolve(instance, {"ability": "luck", "dc": 10})
    except ValueError as exc:
        assert "ability must be one of" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("invalid ability was accepted")


def _service(instance, resolve_check):
    async def save(_instance):
        return None

    return ManualRollService(ManualRollDependencies(
        lambda key: tuple(key.split("/")),
        lambda _key: instance,
        save,
        None,
        resolve_check=resolve_check,
    ))


def test_a_check_request_is_resolved_by_the_ruleset_and_stored():
    _engine, instance = _instance()
    runtime = Dnd2024Runtime()
    service = _service(
        instance,
        lambda inst, uid, check: runtime.resolve_ability_check(
            inst, uid, check, rng=SequenceRng([10]),
        ),
    )

    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-check", "run_id": instance.run_id,
        "purpose": "check", "target_uids": ["gm"], "label": "Perception",
        "check": {"skill": "perception", "dc": 12},
    }))
    assert created["ok"] is True, created
    request = created["request"]
    assert request["check"] == {"ability": "", "skill": "perception", "dc": 12}
    assert request["target"] == 12

    resolved = asyncio.run(service.resolve(
        "test/game", "gm", request["id"], {"run_id": instance.run_id},
    ))

    assert resolved["ok"] is True, resolved
    assert resolved["result"]["total"] == 12
    assert resolved["result"]["verdict"] == "success"
    assert resolved["result"]["modifier"] == 2


def test_a_check_block_without_purpose_check_is_refused():
    _engine, instance = _instance()
    service = _service(instance, lambda *_args: {"total": 0})

    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-free", "run_id": instance.run_id,
        "purpose": "free", "target_uids": ["gm"], "formula": "d20",
        "check": {"ability": "dex", "dc": 10},
    }))

    assert created["ok"] is False
    assert "purpose=check" in created["error"]


def test_a_ruleset_without_the_hook_refuses_the_request():
    _engine, instance = _instance()
    service = _service(instance, None)

    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-nohook", "run_id": instance.run_id,
        "purpose": "check", "target_uids": ["gm"],
        "check": {"ability": "dex", "dc": 10},
    }))

    assert created["ok"] is False
    assert created["error_code"] == "manual_roll_checks_unsupported"
    assert created["error"]


def test_a_check_cannot_choose_both_an_ability_and_a_skill():
    _engine, instance = _instance()
    service = _service(instance, lambda *_args: {"total": 0})

    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-both", "run_id": instance.run_id,
        "purpose": "check", "target_uids": ["gm"],
        "check": {"ability": "dex", "skill": "stealth", "dc": 10},
    }))

    assert created["ok"] is False
    assert created["error_code"] == "manual_roll_request_invalid"
    assert "同时" in created["error"] or "both" in created["error"]


def test_a_dnd_check_rejects_at_most_comparison():
    _engine, instance = _instance()
    service = _service(instance, lambda *_args: {"total": 0})

    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-at-most", "run_id": instance.run_id,
        "purpose": "check", "comparison": "at_most", "target_uids": ["gm"],
        "check": {"ability": "dex", "dc": 10},
    }))

    assert created["ok"] is False
    assert "at_least" in created["error"]


# ------------------------------------------- B 片：AI GM 的工具走同一条服务


def _tool_and_service(instance, runtime):
    """工具 + 真实的 `manual_rolls` 服务：不假造提交，走的是生产那条路。"""

    async def save(_instance):
        return None

    service = ManualRollService(ManualRollDependencies(
        lambda key: tuple(key.split("/")),
        lambda _key: instance,
        save,
        None,
        resolve_check=lambda inst, uid, check: runtime.resolve_ability_check(
            inst, uid, check, rng=SequenceRng([10]),
        ),
    ))
    deps = GameplayToolDependencies(
        get_game=lambda _key: instance,
        viewer_for=lambda inst, owner: resolve_viewer(
            inst, user_id=owner, owner_authenticated=True, player_preview=False),
        create_manual_roll=service.create,
        check_options=runtime.ability_check_options,
    )
    tools = {tool.name: tool for tool in gameplay_tools(deps)}
    return tools["request_ability_check"], service


CHECK_ARGS = {"game_key": "test/game", "target_uids": ["gm"],
              "skill": "perception", "dc": 12, "label": "你面前有一把锁"}


def test_the_options_list_is_the_set_the_resolver_accepts():
    _engine, instance = _instance()
    runtime = Dnd2024Runtime()

    options = runtime.ability_check_options(instance, "gm")

    assert options["abilities"] == ["str", "dex", "con", "int", "wis", "cha"]
    # 技能集合直接来自角色卡派生的 skill_values：结算认的就是这些键。
    assert len(options["skills"]) == 18
    assert "perception" in options["skills"]
    # 词表里的 id 结算真的认，取到的修正也与角色卡一致（不只是回声输入）。
    resolved = runtime.resolve_ability_check(
        instance, "gm", {"skill": "perception", "dc": 10}, rng=SequenceRng([10]),
    )
    assert resolved["skill"] == "perception"
    assert resolved["modifier"] == 2
    assert resolved["total"] == 12 and resolved["success"] is True
    with pytest.raises(ValueError, match="unknown skill"):
        runtime.resolve_ability_check(instance, "gm", {"skill": "not_a_skill", "dc": 10})


def test_the_tool_creates_a_pending_request_the_player_can_roll():
    _engine, instance = _instance()
    runtime = Dnd2024Runtime()
    tool, service = _tool_and_service(instance, runtime)

    result = asyncio.run(tool.handler(
        {**CHECK_ARGS, "run_id": instance.run_id}, "gm",
    ))

    assert result["ok"] is True, result
    request = result["request"]
    assert request["purpose"] == "check"
    assert request["check"] == {"ability": "", "skill": "perception", "dc": 12}
    assert request["status"] == "pending"
    # 走的是同一个存储：列表里查得到，玩家点一下就由规则集结算。
    assert [row["id"] for row in service.list("test/game", "gm")] == [request["id"]]
    resolved = asyncio.run(service.resolve(
        "test/game", "gm", request["id"], {"run_id": instance.run_id},
    ))
    assert resolved["ok"] is True, resolved
    assert resolved["result"]["modifier"] == 2  # perception 熟练
    assert resolved["result"]["verdict"] == "success"


def test_the_tool_can_ask_for_a_bare_ability_check():
    _engine, instance = _instance()
    runtime = Dnd2024Runtime()
    tool, service = _tool_and_service(instance, runtime)

    result = asyncio.run(tool.handler(
        {**CHECK_ARGS, "run_id": instance.run_id, "skill": "", "ability": "str"}, "gm",
    ))

    assert result["ok"] is True, result
    assert result["request"]["check"] == {"ability": "str", "skill": "", "dc": 12}
    resolved = asyncio.run(service.resolve(
        "test/game", "gm", result["request"]["id"], {"run_id": instance.run_id},
    ))
    assert resolved["ok"] is True, resolved
    assert resolved["result"]["modifier"] == 3  # str 17 → +3


def test_a_bad_skill_never_leaves_a_pending_request():
    _engine, instance = _instance()
    runtime = Dnd2024Runtime()
    tool, service = _tool_and_service(instance, runtime)

    result = asyncio.run(tool.handler(
        {**CHECK_ARGS, "run_id": instance.run_id, "skill": "not_a_skill"}, "gm",
    ))

    # 词表在规则集里，所以拒绝也由规则集给：工具把清单原样回给模型，
    # 而且一条待掷请求都不留（玩家不会看到一张掷不动的卡）。
    assert result["error_code"] == "unknown_skill"
    assert "perception" in result["skills"]
    assert service.list("test/game", "gm") == []


def test_a_player_cannot_ask_for_a_check_through_their_assistant():
    _engine, instance = _instance()
    runtime = Dnd2024Runtime()
    tool, service = _tool_and_service(instance, runtime)

    result = asyncio.run(tool.handler({**CHECK_ARGS, "run_id": instance.run_id}, "p1"))

    assert result["error_code"] == "forbidden"
    assert service.list("test/game", "gm") == []
