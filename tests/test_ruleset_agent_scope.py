# -*- coding: utf-8 -*-
"""规则域的 agent 作用域：发现、授权与工具接线。

这些用例锁住三件事：作用域内的会话看得到、作用域外的会话搜不到也 describe
不到（且统计里不出现），以及授权列表的既有语义不因规则域而改变。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from src.application_actions import ActionRegistry, ApplicationAction, visible_domain
from src.engine.modules import ruleset_runtime
from src.engine.participant_view import resolve_viewer
from src.llm.client import LLMToolResponse
from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime
from src.webui.api import WebAPI, _ruleset_tool_builders
from src.webui.services.assistant_authorization import make_authorization, permits
from src.webui.services.assistant_ruleset_tools import (
    RulesetToolDependencies,
    dnd2024_tools,
    ruleset_domain,
    ruleset_source_name,
)

RULESET_DOMAIN = "ruleset-core-dnd2024"
GAME_KEY = "web|room|bot"


def action(
    name: str, domain: str, *, handler=None,
    effect: str = "write", mutation: bool = True, automatic: bool = False,
) -> ApplicationAction:
    return ApplicationAction(
        name, name, {"type": "object", "properties": {}},
        handler or (lambda args, owner: {"ok": True}),
        domain=domain, effect=effect, mutation=mutation, automatic=automatic,
    )


def _registry() -> ActionRegistry:
    return ActionRegistry([
        action("set_cover", RULESET_DOMAIN),
        action("list_games", "games", effect="read", mutation=False),
        action("invoke_plugin_tool", "plugins"),
        action("set_obscurement", "ruleset-core-legacy"),
    ])


# --------------------------------------------------------------- 发现面


def test_a_ruleset_tool_is_invisible_outside_its_scope():
    scoped = _registry().search("", "", visible_domains=frozenset())

    assert {row["name"] for row in scoped["capabilities"]} == {
        "list_games", "invoke_plugin_tool",
    }
    # 统计必须与列表同源：只藏列表会把"存在哪些域、各有多少"照样报出去。
    assert scoped["total"] == 2
    assert {row["domain"] for row in scoped["domains"]} == {"games", "plugins"}


def test_a_scope_reveals_only_its_own_rule_and_never_hides_globals():
    scoped = _registry().search("", "", visible_domains=frozenset({RULESET_DOMAIN}))

    assert {row["name"] for row in scoped["capabilities"]} == {
        "set_cover", "list_games", "invoke_plugin_tool",
    }
    # 另一条规则的域仍然不可见。
    assert "set_obscurement" not in {row["name"] for row in scoped["capabilities"]}


def test_unscoped_callers_keep_every_domain():
    unscoped = _registry().search("")

    assert unscoped["total"] == 4
    assert {"ruleset-core-dnd2024", "ruleset-core-legacy"} <= {
        row["domain"] for row in unscoped["domains"]
    }


def test_describe_treats_an_invisible_tool_as_absent():
    registry = _registry()

    with pytest.raises(ValueError):
        registry.describe("set_cover", visible_domains=frozenset())
    with pytest.raises(ValueError):
        registry.describe("set_obscurement", visible_domains=frozenset({RULESET_DOMAIN}))

    assert registry.describe(
        "set_cover", visible_domains=frozenset({RULESET_DOMAIN}))["name"] == "set_cover"


def test_visible_domain_never_filters_a_product_domain():
    assert visible_domain("games", frozenset())
    assert visible_domain("plugins", frozenset())
    assert not visible_domain(RULESET_DOMAIN, frozenset())
    assert visible_domain(RULESET_DOMAIN, frozenset({RULESET_DOMAIN}))
    # None 是"没有作用域"，既有调用方因此一字不改。
    assert visible_domain(RULESET_DOMAIN, None)


# --------------------------------------------------------------- 授权面


def test_a_rule_domain_must_be_explicitly_granted():
    grant = make_authorization("task", {}, ["games"], 4, 100)

    assert not permits(grant, action("set_cover", RULESET_DOMAIN), {})
    explicit = make_authorization("task", {}, [RULESET_DOMAIN], 4, 100)
    assert permits(explicit, action("set_cover", RULESET_DOMAIN), {})
    assert not permits(grant, action("edit_lorebook", "lorebook"), {})


def test_an_empty_domain_list_still_means_every_domain():
    grant = make_authorization("task", {}, [], 4, 100)

    assert permits(grant, action("set_cover", RULESET_DOMAIN), {})
    assert permits(grant, action("edit_lorebook", "lorebook"), {})


# --------------------------------------------------------------- 对局核验


class _Registry:
    def __init__(self, instance):
        self.instance = instance

    def get(self, _key):
        return self.instance


class _Runtime:
    runtime_id = "core:dnd2024"


class _ScopeHost:
    """只带解析所需依赖的最小宿主；测试直接调用未绑定的 WebAPI 方法。"""

    _ruleset_agent_domains = {"core:dnd2024": RULESET_DOMAIN}

    def __init__(self, instance):
        self._reg = _Registry(instance)

    def _load_runtime_for_game(self, _instance):
        return _Runtime()


def _instance(gm_uid: str = "gm", players: tuple[str, ...] = ("p1",)):
    return SimpleNamespace(gm_uid=gm_uid, players={uid: {} for uid in players})


def _resolve(instance, owner: str, context: dict):
    return WebAPI._visible_ruleset_domains(_ScopeHost(instance), owner, context)


def test_the_gm_and_every_player_resolve_the_ruleset_scope():
    instance = _instance(players=("p1", "p2"))

    assert _resolve(instance, "gm", {"game_key": GAME_KEY}) == frozenset({RULESET_DOMAIN})
    assert _resolve(instance, "p1", {"game_key": GAME_KEY}) == frozenset({RULESET_DOMAIN})
    assert _resolve(instance, "p2", {"game_key": GAME_KEY}) == frozenset({RULESET_DOMAIN})


def test_an_owner_outside_the_game_gets_no_ruleset_scope():
    assert _resolve(_instance(), "stranger", {"game_key": GAME_KEY}) == frozenset()


def test_no_game_key_means_global_capabilities_only():
    assert _resolve(_instance(), "gm", {}) == frozenset()
    assert _resolve(_instance(), "gm", {"game_key": "   "}) == frozenset()


def test_an_unknown_game_gets_no_ruleset_scope():
    class _Missing(_ScopeHost):
        def __init__(self):
            super().__init__(None)

    assert WebAPI._visible_ruleset_domains(
        _Missing(), "gm", {"game_key": GAME_KEY}) == frozenset()


# --------------------------------------------------------------- 工具接线


def test_the_source_and_domain_fit_the_registry_contract():
    # runtime id 带冒号，source/domain 只允许 [a-z0-9_-]：名字必须规范化，
    # 归属由宿主记账而不是从名字反解。
    assert ruleset_source_name("core:dnd2024") == "ruleset_core_dnd2024"
    assert ruleset_domain("core:dnd2024") == RULESET_DOMAIN
    ActionRegistry().register_source(ruleset_source_name("core:dnd2024"), lambda: ())


def test_long_runtime_ids_keep_distinct_registry_identifiers():
    first = "core:" + "a" * 60
    second = "core:" + "a" * 59 + "b"

    assert ruleset_domain(first) != ruleset_domain(second)
    assert ruleset_source_name(first) != ruleset_source_name(second)


def _tool(
    deps: RulesetToolDependencies, name: str, runtime_id: str = "core:dnd2024",
):
    tools = {tool.name: tool for tool in dnd2024_tools(deps, runtime_id)}
    assert set(tools) == {"set_cover", "set_condition", "set_door", "set_surface", "set_death_time", "set_scene_fact", "clear_scene_fact", "resolve_spell_adjudication", "override_spell_cast", "set_world_effect", "clear_world_effect"}
    return tools[name]


#: The GM panel reads this list from `gameplay.combat.condition_catalog`; the
#: tool gets it through a seam so a fake never has to invent rulebook states.
CATALOG = [
    {"id": "prone", "name": "Prone", "summary": "Attack rolls against it have advantage.",
     "effects": {"speed_zero": False}},
    {"id": "poisoned", "name": "Poisoned", "summary": "Disadvantage on attack rolls.",
     "effects": {"attack_disadvantage": True}},
]


def _deps(game, viewer, captured: dict, *, catalog=CATALOG) -> RulesetToolDependencies:
    async def submit(game_key, uid, is_gm, intent):
        captured.update(game_key=game_key, uid=uid, is_gm=is_gm, intent=intent)
        return {"ok": True}

    return RulesetToolDependencies(
        get_game=lambda _key: game,
        viewer_for=lambda _instance, _owner: viewer,
        submit_ruleset_intent=submit,
        condition_catalog=lambda _game: list(catalog),
    )


def _battle_game(status: str = "active"):
    # 用模块自己的槽形状播种，不手搓 ``{"ruleset_runtime": {...}}``：
    # 槽是容器（state / event_ledger），手搓成"槽即状态"会让阶段检查永远
    # 读到"战斗未开始"，而测试照样绿。
    game = SimpleNamespace(
        run_id="run-1",
        gm_uid="gm",
        players={"p1": {"character_name": "Alice"}},
        modules={"ruleset_runtime": {
            "schema_version": 1,
            "binding": {"id": "core:dnd2024"},
            "state": {
                "version": 7,
                "combat": {"status": status, "enemies": {"goblin": {"name": "Goblin"}}},
            },
            "event_ledger": [],
        }},
    )
    ruleset_runtime.replace_state(game, {
        "version": 7,
        "combat": {
            "status": status,
            "enemies": {"goblin": {"name": "Goblin"}},
            # 同伴既不是玩家也不是敌人：GM 裁定的目标里不该出现它。
            "companions": {"mira": {"name": "Mira"}},
        },
    })
    return game


def test_set_cover_turns_one_call_into_the_table_intent():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured), "set_cover")

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "level": "half",
    }, "gm"))

    assert result == {"ok": True}
    intent = captured["intent"]
    assert intent["type"] == "combat.set_cover"
    assert intent["expected_version"] == 7
    assert intent["target_id"] == "enemy:goblin"
    assert intent["level"] == "half"
    assert intent["intent_id"]
    assert captured["uid"] == "gm" and captured["is_gm"] is True


def test_set_cover_refuses_a_stale_run():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured), "set_cover")

    with pytest.raises(ValueError):
        asyncio.run(tool.handler({
            "game_key": GAME_KEY, "run_id": "run-0",
            "target_id": "enemy:goblin", "level": "half",
        }, "gm"))
    assert captured == {}


def test_an_unknown_target_comes_back_with_the_current_list():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured), "set_cover")

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "goblin", "level": "half",
    }, "gm"))

    # 裸 id 是模型最可能先试的形状：错误里必须直接给出可填的值，
    # 否则它只能对着 "target actor does not exist" 猜第二次。
    assert result["error_code"] == "UNKNOWN_TARGET"
    assert [row["actor_id"] for row in result["targets"]] == [
        "player:p1", "enemy:goblin",
    ]
    assert [row["name"] for row in result["targets"]] == ["Alice", "Goblin"]
    assert captured == {}


def test_cover_is_refused_before_combat_starts():
    captured: dict = {}
    tool = _tool(_deps(_battle_game("idle"), SimpleNamespace(uid="gm", is_gm=True), captured), "set_cover")

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "level": "half",
    }, "gm"))

    assert result["error_code"] == "COMBAT_NOT_ACTIVE"
    assert captured == {}


def test_non_gm_cannot_probe_cover_targets_or_declare_cover():
    captured: dict = {}
    tool = _tool(
        _deps(_battle_game(), SimpleNamespace(uid="p1", is_gm=False), captured),
        "set_cover",
    )

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "unknown", "level": "half",
    }, "p1"))

    assert result["ok"] is False
    assert result["error_code"] == "FORBIDDEN"
    assert "targets" not in result
    assert captured == {}


def test_the_tool_tells_the_model_where_target_ids_come_from():
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), {}), "set_cover")

    # 取数路径属于工具自描述：不写进系统提示词，也不能悄悄丢。
    assert "get_ruleset_available_actions" in tool.instructions
    assert "player:<uid>" in tool.instructions


# ------------------------------------------------- 分派：谁拿得到工具


def test_every_opted_in_runtime_has_a_builder():
    # 两个清单必须同时改：只在 opt-in 表里出现、却没有 builder 的 runtime
    # 会静默地一个工具都没有（工具"消失"比"泄漏"更难发现）。
    assert set(_ruleset_tool_builders()) == set(WebAPI._agent_ruleset_runtime_ids(None))


def test_a_runtime_without_a_builder_offers_no_tools(monkeypatch):
    deps = _deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), {})

    # 作用域回答"你是哪个规则集"，分派表回答"这个规则集有哪些工具"。
    # 只有前者时，legacy 会话会继承 D&D 的工具——而 legacy 一个域覆盖全部
    # 非 D&D 规则，一旦漏出去就是全域泄漏。
    assert WebAPI._ruleset_agent_tools(None, deps, "core:legacy") == ()
    assert {
        tool.name for tool in WebAPI._ruleset_agent_tools(None, deps, "core:dnd2024")
    } == {"set_cover", "set_condition", "set_door", "set_surface", "set_death_time", "set_scene_fact", "clear_scene_fact", "resolve_spell_adjudication", "override_spell_cast", "set_world_effect", "clear_world_effect"}

    # 上面两条只证明输出；这条证明输出是查表来的——把表清空，同一个
    # runtime id 也必须变成"没有工具"，否则表只是摆设。
    monkeypatch.setattr("src.webui.api._ruleset_tool_builders", lambda: {})
    assert WebAPI._ruleset_agent_tools(None, deps, "core:dnd2024") == ()


# ------------------------------------------------- set_condition


def test_set_condition_turns_one_call_into_the_gm_intent():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured),
                 "set_condition")

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "condition": "prone",
        "action": "apply", "duration": "target_turn_end",
    }, "gm"))

    assert result == {"ok": True}
    intent = captured["intent"]
    assert intent["type"] == "gm_condition"
    assert intent["expected_version"] == 7
    assert intent["target_id"] == "enemy:goblin"
    assert intent["condition"] == "prone"
    assert intent["action"] == "apply"
    assert intent["duration"] == "target_turn_end"
    assert captured["uid"] == "gm" and captured["is_gm"] is True


def test_set_condition_omits_duration_when_the_gm_did_not_give_one():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured),
                 "set_condition")

    asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "player:p1", "condition": "poisoned", "action": "apply",
    }, "gm"))

    # 缺省是"不写这个键"，不是写 None：引擎按"没有时长标记"处理，
    # 而 null 会被校验当成一个存在的非法标记。
    assert "duration" not in captured["intent"]


def test_an_authenticated_viewer_looks_like_a_gm():
    # owner_authenticated 的 viewer 是"能看到全部"的投影：玩家会话的 kind
    # 同样是 gm。所以它不能当授权信号——这条用例把这个陷阱写下来，
    # 下面两条才是真正的授权断言。
    viewer = resolve_viewer(_battle_game(), user_id="p1",
                            owner_authenticated=True, player_preview=False)
    assert viewer.is_gm is True
    assert viewer.uid == "p1"


@pytest.mark.parametrize("tool_name", ["set_cover", "set_condition"])
def test_a_players_session_cannot_declare_anything(tool_name):
    captured: dict = {}
    viewer = resolve_viewer(_battle_game(), user_id="p1",
                            owner_authenticated=True, player_preview=False)
    tool = _tool(_deps(_battle_game(), viewer, captured), tool_name)

    args = {
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin",
    }
    args.update({"level": "half"} if tool_name == "set_cover" else {
        "condition": "prone", "action": "apply",
    })
    result = asyncio.run(tool.handler(args, "p1"))

    assert result["error_code"] == "FORBIDDEN"
    # 拒绝时也不把候选清单给出去：目录与目标列表都是 GM 视图的一部分。
    assert "targets" not in result and "conditions" not in result
    assert captured == {}


def test_set_condition_refuses_a_non_gm_without_touching_the_state():
    captured: dict = {}
    game = _battle_game()
    viewer = resolve_viewer(game, user_id="p1",
                            owner_authenticated=True, player_preview=False)
    tool = _tool(_deps(game, viewer, captured), "set_condition")

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "condition": "prone", "action": "apply",
    }, "p1"))

    assert result["error_code"] == "FORBIDDEN"
    assert "conditions" not in result, "目录属于 GM，拒绝时也不该顺手给出去"
    assert ruleset_runtime.state(game)["version"] == 7
    assert captured == {}


def test_an_unknown_condition_comes_back_with_the_catalog():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured),
                 "set_condition")

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "condition": "sleepy", "action": "apply",
    }, "gm"))

    assert result["error_code"] == "unknown_condition"
    # 目录只回模型能用来判断的三样：id、名字、规则摘要。
    assert result["conditions"] == [
        {"id": "prone", "name": "Prone",
         "summary": "Attack rolls against it have advantage."},
        {"id": "poisoned", "name": "Poisoned",
         "summary": "Disadvantage on attack rolls."},
    ]
    assert captured == {}


def test_apply_needs_a_catalog_but_removing_does_not():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True),
                       captured, catalog=[]), "set_condition")

    applied = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "condition": "prone", "action": "apply",
    }, "gm"))
    assert applied["error_code"] == "condition_catalog_unavailable"
    assert captured == {}

    # 移除是清理动作：法术贴上的效应不在目录里，照样能摘。
    removed = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "condition": "frightened", "action": "remove",
    }, "gm"))
    assert removed == {"ok": True}
    assert captured["intent"]["action"] == "remove"


def test_conditions_are_refused_before_combat_starts():
    captured: dict = {}
    tool = _tool(_deps(_battle_game("idle"), SimpleNamespace(uid="gm", is_gm=True), captured),
                 "set_condition")

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "condition": "prone", "action": "apply",
    }, "gm"))

    assert result["error_code"] == "COMBAT_NOT_ACTIVE"
    assert captured == {}


def test_the_condition_schema_carries_the_closed_sets():
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), {}),
                 "set_condition")
    props = tool.schema["properties"]

    # schema 是"调用前就能看见的合法值"：模型不必先用错一次再读报错。
    # 这里写死字面量而不是拿 CONDITION_DURATIONS 比——与本文件里的常量比
    # 是同义反复；与引擎相等的锚在
    # `tests/rulesets/test_dnd2024_gm_condition_tool.py`。
    assert props["action"]["enum"] == ["apply", "remove"]
    assert props["duration"]["enum"] == [
        "combat", "actor_turn_start", "target_turn_start", "target_turn_end",
    ]
    assert props["condition"]["minLength"] == 1
    assert tool.schema["required"] == [
        "game_key", "run_id", "target_id", "condition", "action",
    ]
    assert "get_ruleset_available_actions" in tool.instructions
    assert "condition_catalog" in tool.instructions


def test_set_condition_names_only_players_and_enemies_as_targets():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured),
                 "set_condition")

    result = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "companion:mira", "condition": "prone", "action": "apply",
    }, "gm"))

    # 校验器只认玩家/敌人，同伴既不能施加也不能被列出——把同伴加进候选
    # 只会让模型多失败一次。这条顺带锁住 instructions 的措辞。
    assert result["error_code"] == "UNKNOWN_TARGET"
    assert [row["actor_id"] for row in result["targets"]] == [
        "player:p1", "enemy:goblin",
    ]
    assert "companions are not covered" in tool.instructions
    assert captured == {}


def test_empty_or_unknown_answers_are_refused_before_submitting():
    captured: dict = {}
    tool = _tool(_deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured),
                 "set_condition")

    blank = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "condition": "", "action": "apply",
    }, "gm"))
    bogus = asyncio.run(tool.handler({
        "game_key": GAME_KEY, "run_id": "run-1",
        "target_id": "enemy:goblin", "condition": "prone", "action": "bogus",
    }, "gm"))

    # schema 是给模型看的，不是执行时校验；直接调用 handler 时也得在这里挡住。
    assert blank["error_code"] == "invalid_arguments"
    assert bogus["error_code"] == "invalid_arguments"
    assert captured == {}


# --------------------------------------------- 目录 seam（组合根那一侧）


class _CatalogHost:
    """只带目录读取所需依赖的最小宿主；直接调用未绑定的 WebAPI 方法。"""

    def __init__(self, runtime):
        self.runtime = runtime

    def _load_runtime_for_game(self, _instance):
        if isinstance(self.runtime, Exception):
            raise self.runtime
        return self.runtime


def _catalog(host, instance=None):
    return WebAPI._ruleset_condition_catalog(host, instance or SimpleNamespace())


def test_the_catalog_comes_from_the_gm_projection():
    seen: dict = {}

    def gameplay_view(instance, viewer_id="", viewer_is_gm=False):
        seen.update(viewer_id=viewer_id, viewer_is_gm=viewer_is_gm)
        return {"combat": {"condition_catalog": CATALOG}}

    rows = _catalog(_CatalogHost(SimpleNamespace(gameplay_view=gameplay_view)))

    assert [row["id"] for row in rows] == ["prone", "poisoned"]
    # 目录本身是 GM-only 投影：用玩家视图取会静默拿到空表，然后工具就
    # 一直说"没有可施加的状态"。
    assert seen == {"viewer_id": "", "viewer_is_gm": True}


def test_a_runtime_without_a_projection_yields_no_catalog():
    assert _catalog(_CatalogHost(SimpleNamespace())) == []
    assert _catalog(_CatalogHost(None)) == []


def test_a_failing_projection_yields_no_catalog():
    def boom(instance, viewer_id="", viewer_is_gm=False):
        raise RuntimeError("projection failed")

    assert _catalog(_CatalogHost(SimpleNamespace(gameplay_view=boom))) == []
    assert _catalog(_CatalogHost(RuntimeError("runtime missing"))) == []


# --------------------------------------------------------------- 端到端


class _RecordingPlanner:
    """按脚本出牌，并记下每一轮模型实际拿到了哪些工具、哪一段 payload。"""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.offered: list[set[str]] = []
        self.received: list[str] = []

    async def call_tools(self, system, user, **kwargs):
        self.offered.append({row["function"]["name"] for row in kwargs["tools"]})
        self.received.append(user)
        step = self.steps.pop(0)
        if step.get("tool") == "respond":
            return LLMToolResponse(
                tool_calls=[{"name": "final_result", "arguments": {"answer": step.get("answer", "")}}],
                total_tokens=0, provider_used="test")
        return LLMToolResponse(
            tool_calls=[{"name": step["tool"], "arguments": step.get("arguments", {})}],
            total_tokens=0, provider_used="test")


def _runtime(tmp_path, planner, scope, captured):
    registry = ActionRegistry()
    registry.register_source(
        ruleset_source_name("core:dnd2024"),
        lambda: dnd2024_tools(
            _deps(_battle_game(), SimpleNamespace(uid="gm", is_gm=True), captured),
            "core:dnd2024",
        ),
    )
    return AgentRuntime(AgentDependencies(
        llm_client=lambda: planner,
        configuration_error=lambda _lang: None,
        tools=(),
        registry=registry,
        storage_dir=tmp_path / "agent",
        ruleset_scope=lambda _owner, _context: frozenset(scope),
    ))


async def _run(agent, session_id=""):
    events = []
    async def emit(name, payload):
        events.append((name, payload))
    await agent.run("gm", [{"role": "user", "content": "给他半掩护"}], "zh-CN",
                    {"game_key": GAME_KEY}, session_id, emit)
    return events


@pytest.mark.asyncio
async def test_a_dnd_session_offers_and_executes_set_cover(tmp_path):
    captured: dict = {}
    planner = _RecordingPlanner(
        {"tool": "set_cover", "arguments": {
            "game_key": GAME_KEY, "run_id": "run-1",
            "target_id": "enemy:goblin", "level": "half"}},
        {"tool": "respond", "answer": "done"},
    )
    agent = _runtime(tmp_path, planner, {"ruleset-core-dnd2024"}, captured)
    grant = agent.authorize("gm", "", "task", {"game_key": GAME_KEY}, [], 8)

    await _run(agent, grant["session_id"])

    # 工具真的出现在模型的函数列表里，而且调用走到了同一条权威提交路径。
    assert "set_cover" in planner.offered[0]
    assert captured["intent"]["type"] == "combat.set_cover"
    assert captured["intent"]["target_id"] == "enemy:goblin"
    assert captured["intent"]["level"] == "half"
    assert RULESET_DOMAIN in planner.received[0]


@pytest.mark.asyncio
async def test_another_ruleset_session_never_offers_set_cover(tmp_path):
    captured: dict = {}
    planner = _RecordingPlanner({"tool": "respond", "answer": "not available"})
    agent = _runtime(tmp_path, planner, set(), captured)
    # 即使授权了 task 模式、给了完整域列表，不属于本会话的规则域仍然不出现。
    grant = agent.authorize("gm", "", "task", {"game_key": GAME_KEY}, [], 8)

    await _run(agent, grant["session_id"])

    assert "set_cover" not in planner.offered[0]
    assert captured == {}
    # 不可见与不存在是同一回事：整段初始 payload（包括 capability_domains）
    # 都不能把那个规则域的名字报给模型。
    assert RULESET_DOMAIN not in planner.received[0]
