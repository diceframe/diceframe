"""G16-B：AI GM 的条件工具与人类 GM 面板是同一条裁定路径。

工具本身不算规则，只把参数翻成 ``gm_condition`` 意图。所以这里用真实引擎
而不是假的提交函数——字段名或版本写错时，假函数会照样通过，而真引擎会拒绝。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from src.engine.modules import ruleset_runtime
from src.engine.participant_view import resolve_viewer
from src.rulesets.dnd2024.combat.primitives import GM_CONDITION_DURATIONS
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.api import WebAPI
from src.webui.services.assistant_ruleset_tools import (
    CONDITION_DURATIONS,
    RulesetToolDependencies,
    dnd2024_tools,
)

from dnd2024_monk_common import SequenceRng
from test_dnd2024_combat import _instance, _start

GAME_KEY = "test|dnd2024-combat|bot"


def _combat():
    engine, instance = _instance()
    _start(engine, instance)
    return engine, instance


def _state(instance):
    return ruleset_runtime.state(instance)


def _conditions(instance, actor_id: str = "enemy:goblin-1") -> dict:
    """直接读权威状态，不读视图——视图只反映基础值，会让"没生效"假绿。"""

    combat = _state(instance)["combat"]
    enemy = (combat.get("enemies") or {}).get(actor_id.removeprefix("enemy:")) or {}
    return enemy.get("conditions") or {}


def _tools(engine, instance, captured: dict) -> dict:
    async def submit(game_key, uid, is_gm, intent):
        # 与 ruleset_gameplay.submit_intent 同形：GM 提交时 effective_requester
        # 是本局 GM，否则是提交者本人。
        captured.update(game_key=game_key, uid=uid, is_gm=is_gm, intent=intent)
        effective = str(instance.gm_uid) if is_gm else uid
        resolved = engine.resolve_intent(
            instance, {**intent, "submitted_by": effective}, SequenceRng([]),
        )
        if not resolved.get("ok"):
            return resolved
        engine.apply_batch(instance, resolved["event_batch"])
        return {"ok": True, "events": resolved["event_batch"]["events"]}

    deps = RulesetToolDependencies(
        get_game=lambda _key: instance,
        viewer_for=lambda inst, owner: resolve_viewer(
            inst, user_id=owner, owner_authenticated=True, player_preview=False),
        submit_ruleset_intent=submit,
        condition_catalog=lambda inst: engine.catalog.condition_catalog(),
    )
    return {tool.name: tool for tool in dnd2024_tools(deps, "core:dnd2024")}


def _apply(engine, instance, captured: dict, **overrides):
    args = {
        "game_key": GAME_KEY,
        "run_id": instance.run_id,
        "target_id": "enemy:goblin-1",
        "condition": "prone",
        "action": "apply",
        **overrides,
    }
    return asyncio.run(_tools(engine, instance, captured)["set_condition"].handler(args, "gm"))


def test_the_tool_enum_matches_the_engine_marker_set():
    # 工具模块不能 import 具体规则集（架构守卫），所以时长是镜像而不是引用：
    # 这条用例就是那份镜像的锚，marker 增减时它会先红。
    assert set(CONDITION_DURATIONS) == set(GM_CONDITION_DURATIONS)


def test_the_catalog_seam_reads_the_real_gm_projection():
    """组合根那一侧真跑一次：投影键写错或 viewer 不是 GM，都会静默拿到空表。"""

    engine, instance = _combat()
    runtime = Dnd2024Runtime()
    host = SimpleNamespace(_load_runtime_for_game=lambda _instance: runtime)

    rows = WebAPI._ruleset_condition_catalog(host, instance)

    assert rows, "the GM projection must expose the catalog"
    assert {row["id"] for row in rows} == {
        row["id"] for row in engine.catalog.condition_catalog()
    }
    assert all(row["name"] and "summary" in row for row in rows)

    # 解析不到 runtime 时是空表而不是异常：工具会据此拒绝 apply。
    assert WebAPI._ruleset_condition_catalog(
        SimpleNamespace(_load_runtime_for_game=lambda _instance: None), instance,
    ) == []


def test_applying_a_condition_through_the_tool_changes_the_authoritative_state():
    engine, instance = _combat()
    captured: dict = {}

    result = _apply(engine, instance, captured, condition="prone", duration="combat")

    assert result["ok"] is True, result
    assert set(_conditions(instance)) == {"prone"}
    applied = [event for event in result["events"] if event["type"] == "condition.applied"]
    assert applied[0]["source"] == "gm"
    assert applied[0]["target_id"] == "enemy:goblin-1"
    assert applied[0]["duration"] == "combat"
    assert captured["intent"]["type"] == "gm_condition"
    assert captured["is_gm"] is True


def test_the_tool_reads_the_version_it_is_about_to_write():
    engine, instance = _combat()
    before = int(_state(instance)["version"])
    captured: dict = {}

    _apply(engine, instance, captured)

    # 版本由服务端现读：模型不猜，提交后状态才前进一格。
    assert captured["intent"]["expected_version"] == before
    assert int(_state(instance)["version"]) == before + 1


def test_removing_through_the_tool_clears_it():
    engine, instance = _combat()
    captured: dict = {}
    _apply(engine, instance, captured)
    assert "prone" in _conditions(instance)

    result = _apply(engine, instance, captured, condition="prone", action="remove")

    assert result["ok"] is True, result
    assert "prone" not in _conditions(instance)
    removed = [event for event in result["events"] if event["type"] == "condition.removed"]
    assert removed and removed[0]["source"] == "gm"


def test_a_player_cannot_apply_and_nothing_is_written():
    engine, instance = _combat()
    # 真的把 p1 放进玩家表：这不是"陌生人被拒"，而是"玩家会话被拒"。
    instance.players["p1"] = dict(instance.players["gm"])
    before = int(_state(instance)["version"])
    captured: dict = {}

    async def submit(**kwargs):  # pragma: no cover - 被拒时根本不该走到这里
        raise AssertionError("a refused call must not submit an intent")

    deps = RulesetToolDependencies(
        get_game=lambda _key: instance,
        viewer_for=lambda inst, owner: resolve_viewer(
            inst, user_id=owner, owner_authenticated=True, player_preview=False),
        submit_ruleset_intent=submit,
        condition_catalog=lambda inst: engine.catalog.condition_catalog(),
    )
    tool = {row.name: row for row in dnd2024_tools(deps, "core:dnd2024")}["set_condition"]

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": instance.run_id,
        "target_id": "enemy:goblin-1", "condition": "prone", "action": "apply",
    }, "p1"))

    assert result["error_code"] == "FORBIDDEN"
    assert int(_state(instance)["version"]) == before
    assert _conditions(instance) == {}
    assert captured == {}


def test_an_unknown_condition_never_reaches_the_engine():
    engine, instance = _combat()
    before = int(_state(instance)["version"])
    captured: dict = {}

    result = _apply(engine, instance, captured, condition="sleepy")

    assert result["error_code"] == "unknown_condition"
    ids = [row["id"] for row in result["conditions"]]
    assert "prone" in ids and "sleepy" not in ids
    assert int(_state(instance)["version"]) == before
    assert captured == {}


def test_a_source_bound_effect_cannot_be_handed_out_by_the_tool():
    engine, instance = _combat()
    captured: dict = {}
    # 目录里只有 kind == condition 的条目；效应（例如由法术绑定来源的那些）
    # 即便在运行时注册表里存在，也不该出现在工具的候选里。
    catalog = {row["id"] for row in engine.catalog.condition_catalog()}
    bound = set(engine.catalog.conditions) - set(engine.catalog.gm_appliable_conditions())
    assert bound, "this test needs at least one source-bound effect in the catalog"

    result = _apply(engine, instance, captured, condition=sorted(bound)[0])

    assert result["error_code"] == "unknown_condition"
    assert {row["id"] for row in result["conditions"]} == catalog
    assert captured == {}


def test_the_target_list_names_only_actors_the_engine_accepts():
    engine, instance = _combat()
    captured: dict = {}

    result = _apply(engine, instance, captured, target_id="goblin-1")

    # 裸 id 是模型最可能先试的形状：错误里必须直接给出可填的值。
    assert result["error_code"] == "UNKNOWN_TARGET"
    assert [row["actor_id"] for row in result["targets"]] == [
        "player:gm", "enemy:goblin-1",
    ]
    assert captured == {}


def test_a_stale_run_is_refused_before_the_engine_sees_it():
    engine, instance = _combat()
    captured: dict = {}
    tool = _tools(engine, instance, captured)["set_condition"]

    try:
        asyncio.run(tool.handler({
            "game_key": GAME_KEY, "run_id": "run-old",
            "target_id": "enemy:goblin-1", "condition": "prone", "action": "apply",
        }, "gm"))
    except ValueError as exc:
        assert "Run changed" in str(exc)
    else:  # pragma: no cover - 旧 run 必须被拒
        raise AssertionError("a stale run must not be submitted")

    assert captured == {}
