from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.webui.routes.creator import register_creator
from src.webui.services import creator_playtest


class FakeCreatorApi:
    def preview_creator_project(self, owner_id, project_id):
        return {"ok": True, "owner": owner_id, "project_id": project_id, "preview": {"name": "Harbor"}}

    async def install_creator_project(self, owner_id, project_id, *, expected_revision):
        return {
            "ok": True, "owner": owner_id, "project_id": project_id,
            "revision": expected_revision,
            "install": {"ok": True, "id": "harbor", "version": "0.1.0"},
        }

    def prepare_creator_submission(self, owner_id, project_id, *, expected_revision):
        return {
            "ok": True,
            "owner": owner_id,
            "project_id": project_id,
            "submission": {"release_tag": "v1.0.0", "artifact_sha256": "abc"},
            "revision": expected_revision,
        }

    def undo_creator_project(self, owner_id, project_id, *, expected_revision, to_revision=None):
        return {
            "ok": True, "owner": owner_id, "project_id": project_id,
            "undone_to": to_revision, "revision": expected_revision + 1,
        }

    def compile_creator_project(self, owner_id, project_id):
        if project_id == 'missing':
            raise KeyError("Creator 工程不存在")
        return {
            "ok": True, "owner": owner_id, "project_id": project_id,
            "reference_counts": {"npc": 1},
            "references": [{"path": "manuscript/a.md", "kind": "npc", "id": "mara"}],
        }

    async def test_creator_tool(self, owner_id, project_id, *, expected_revision, tool, arguments):
        if project_id == "missing":
            raise KeyError("Creator 工程不存在")
        if not isinstance(tool, str) or not tool:
            raise ValueError("工具测试需要有效的工具名")
        if arguments is not None and not isinstance(arguments, dict):
            raise ValueError("工具测试参数必须是 JSON 对象")
        if tool == "slow":
            return {"ok": False, "project_id": project_id, "revision": expected_revision,
                    "tool": tool, "status": "timeout", "error": "工具测试超时"}
        return {"ok": True, "owner": owner_id, "project_id": project_id,
                "revision": expected_revision, "tool": tool,
                "result": {"echo": arguments or {}}, "sandbox": True}


@pytest.fixture
def creator_app():
    @web.middleware
    async def identity(request, handler):
        request["owner_authenticated"] = True
        request["user_id"] = "alice"
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app["api"] = FakeCreatorApi()
    register_creator(app)
    return app


@pytest.mark.asyncio
async def test_creator_preview_and_submission_routes_keep_owner_and_confirmation_boundaries(creator_app):
    async with TestClient(TestServer(creator_app)) as client:
        preview = await client.post("/api/creator/projects/project-harbor/preview")
        assert preview.status == 200
        assert (await preview.json())["owner"] == "alice"

        denied = await client.post(
            "/api/creator/projects/project-harbor/submission",
            json={"expected_revision": 2},
        )
        assert denied.status == 403

        submitted = await client.post(
            "/api/creator/projects/project-harbor/submission",
            json={"expected_revision": 2},
            headers={"X-TRPG-Confirm": "true"},
        )
        assert submitted.status == 200
        payload = await submitted.json()
        assert payload["submission"]["release_tag"] == "v1.0.0"
        assert payload["revision"] == 2


@pytest.mark.asyncio
async def test_creator_compile_route_is_owner_scoped_and_read_only(creator_app):
    async with TestClient(TestServer(creator_app)) as client:
        response = await client.post("/api/creator/projects/project-harbor/compile")
        assert response.status == 200
        body = await response.json()
        assert body["owner"] == "alice"
        assert body["reference_counts"] == {"npc": 1}
        assert body["references"][0]["id"] == "mara"


@pytest.mark.asyncio
async def test_creator_compile_reports_a_declared_error_code(creator_app):
    async with TestClient(TestServer(creator_app)) as client:
        response = await client.post("/api/creator/projects/missing/compile")
        assert response.status == 404
        body = await response.json()
        assert body["ok"] is False
        assert body["error_code"] == "route_creator_project_not_found"
        assert "Creator 工程不存在" in body["error"]


@pytest.mark.asyncio
async def test_creator_undo_route_requires_confirmation_and_passes_the_target(creator_app):
    async with TestClient(TestServer(creator_app)) as client:
        denied = await client.post("/api/creator/projects/project-harbor/undo",
                                   json={"expected_revision": 3, "to_revision": 1})
        assert denied.status == 403
        result = await client.post("/api/creator/projects/project-harbor/undo",
                                   json={"expected_revision": 3, "to_revision": 1},
                                   headers={"X-TRPG-Confirm": "true"})
        assert result.status == 200
        body = await result.json()
        assert body["owner"] == "alice" and body["undone_to"] == 1 and body["revision"] == 4


def test_playtest_character_uses_the_rules_quick_preset():
    class Stub:
        def ruleset_builder_choices(self, rule_id, draft, language):
            assert (rule_id, draft, language) == ('dnd2024_srd', {}, 'zh-CN')
            return {"ok": True, "choices": {"quick_presets": [{"name": "游侠", "draft": {"class_ref": "class:ranger"}}]}}

        def ruleset_builder_finalize(self, rule_id, draft, language):
            assert draft == {"class_ref": "class:ranger", "name": "游侠"}
            return {"ok": True, "character": {"ruleset_character": {"build": {"level": 1}}}}

    result = creator_playtest.starter_character(Stub(), 'dnd2024_srd', 'zh-CN')
    assert result["ok"] is True
    assert result["player"]["character_name"] == "游侠"
    assert result["player"]["ruleset_character"] == {"build": {"level": 1}}


def test_playtest_character_reports_unsupported_without_a_preset():
    class Stub:
        def ruleset_builder_choices(self, rule_id, draft, language):
            return {"ok": True, "choices": {"quick_presets": []}}

    result = creator_playtest.starter_character(Stub(), 'custom_rule', 'zh-CN')
    assert result["ok"] is False
    assert result["error_code"] == "playtest_unsupported"


@pytest.mark.asyncio
async def test_playtest_requires_selection_and_uses_private_adventure_source():
    calls = {}

    class Host:
        def prepare_creator_playtest(self, owner_id, project_id, *, expected_revision, adventure_id, language):
            calls["prepare"] = (owner_id, project_id, expected_revision, adventure_id)
            rows = [{"adventure_id": "a1", "name": "First"}, {"adventure_id": "a2", "name": "Second"}]
            return {"ok": True, "adventures": rows, "source_id": "draft",
                    "manifest": {"id": "harbor"}, "revision": expected_revision}

        def read_creator_project(self, owner_id, project_id):
            return {"project": {"name": "Harbor", "files": {"plugin.json": '{"default_locale":"zh-CN"}'}}}

        def ruleset_builder_choices(self, rule_id, draft, language):
            return {"ok": True, "choices": {"quick_presets": [{"name": "游侠", "draft": {"a": 1}}]}}

        def ruleset_builder_finalize(self, rule_id, draft, language):
            return {"ok": True, "character": {"ruleset_character": {}}}

        async def create_game(self, world_id, **kwargs):
            calls["create"] = (world_id, kwargs)
            return {"ok": True, "game_key": "web_g1"}

    selection = await creator_playtest.playtest(
        Host(), "alice", "project-harbor", expected_revision=3,
        rule_id="dnd2024_srd", language="zh-CN",
    )
    assert selection["selection_required"] is True
    assert [row["adventure_id"] for row in selection["adventures"]] == ["a1", "a2"]
    assert "create" not in calls
    result = await creator_playtest.playtest(
        Host(), "alice", "project-harbor", expected_revision=3,
        rule_id="dnd2024_srd", language="zh-CN", adventure_id="a2",
    )
    assert result["ok"] is True and result["game_key"] == "web_g1"
    assert calls["prepare"] == ("alice", "project-harbor", 3, "a2")
    world_id, create = calls["create"]
    assert world_id.startswith("custom_")
    assert create["adventure_source_kind"] == "playtest"
    assert create["adventure_source_id"] == "draft"
    assert create["adventure_id"] == "a2"
    assert "control" not in create["players"][0]


@pytest.mark.asyncio
async def test_creator_playtest_route_is_owner_and_confirmation_bound(creator_app, monkeypatch):
    """试玩：需要确认头，透传规则/语言并返回可直接进入的游戏键。"""
    async def fake_playtest(api, owner_id, project_id, *, expected_revision, rule_id="", language="", adventure_id=""):
        return {
            "ok": True, "owner": owner_id, "project_id": project_id,
            "game_key": "web_g1", "playtest": True,
            "rule_id": rule_id, "language": language, "adventure_id": adventure_id,
        }

    monkeypatch.setattr(creator_playtest, "playtest", fake_playtest)
    async with TestClient(TestServer(creator_app)) as client:
        denied = await client.post("/api/creator/projects/project-harbor/playtest",
                                   json={"expected_revision": 2})
        assert denied.status == 403
        result = await client.post("/api/creator/projects/project-harbor/playtest",
                                   json={"expected_revision": 2, "rule_id": "dnd2024_srd", "language": "zh-CN",
                                         "adventure_id": "a2"},
                                   headers={"X-TRPG-Confirm": "true"})
        assert result.status == 200
        body = await result.json()
        assert body["ok"] is True and body["owner"] == "alice"
        assert body["game_key"] == "web_g1" and body["playtest"] is True
        assert body["rule_id"] == "dnd2024_srd" and body["language"] == "zh-CN"
        assert body["adventure_id"] == "a2"


@pytest.mark.asyncio
async def test_creator_install_route_is_owner_and_confirmation_bound(creator_app):
    """安装到本机：需要确认头、绑定 owner、透传 install 结果。"""
    async with TestClient(TestServer(creator_app)) as client:
        denied = await client.post("/api/creator/projects/project-harbor/install",
                                   json={"expected_revision": 2})
        assert denied.status == 403
        result = await client.post("/api/creator/projects/project-harbor/install",
                                   json={"expected_revision": 2},
                                   headers={"X-TRPG-Confirm": "true"})
        assert result.status == 200
        body = await result.json()
        assert body["ok"] is True and body["owner"] == "alice"
        assert body["install"] == {"ok": True, "id": "harbor", "version": "0.1.0"}


@pytest.mark.asyncio
async def test_creator_tool_test_route_requires_confirmation_and_scopes_to_the_owner(creator_app):
    async with TestClient(TestServer(creator_app)) as client:
        denied = await client.post("/api/creator/projects/project-harbor/tool-test",
                                   json={"expected_revision": 2, "tool": "echo",
                                         "arguments": {"roll": 18}})
        assert denied.status == 403

        result = await client.post("/api/creator/projects/project-harbor/tool-test",
                                   json={"expected_revision": 2, "tool": "echo",
                                         "arguments": {"roll": 18}},
                                   headers={"X-TRPG-Confirm": "true"})
        assert result.status == 200
        body = await result.json()
        assert body["owner"] == "alice" and body["sandbox"] is True
        assert body["tool"] == "echo" and body["result"] == {"echo": {"roll": 18}}


@pytest.mark.asyncio
async def test_creator_tool_test_route_rejects_invalid_input_and_reports_failures(creator_app):
    async with TestClient(TestServer(creator_app)) as client:
        invalid = await client.post("/api/creator/projects/project-harbor/tool-test",
                                    json={"expected_revision": 2, "tool": "",
                                          "arguments": {"roll": 18}},
                                    headers={"X-TRPG-Confirm": "true"})
        assert invalid.status == 409
        assert "工具名" in (await invalid.json())["error"]

        bad_arguments = await client.post("/api/creator/projects/project-harbor/tool-test",
                                          json={"expected_revision": 2, "tool": "echo",
                                                "arguments": "not-an-object"},
                                          headers={"X-TRPG-Confirm": "true"})
        assert bad_arguments.status == 409

        timed_out = await client.post("/api/creator/projects/project-harbor/tool-test",
                                      json={"expected_revision": 2, "tool": "slow"},
                                      headers={"X-TRPG-Confirm": "true"})
        assert timed_out.status == 422
        assert (await timed_out.json())["status"] == "timeout"

        missing = await client.post("/api/creator/projects/missing/tool-test",
                                    json={"expected_revision": 2, "tool": "echo"},
                                    headers={"X-TRPG-Confirm": "true"})
        assert missing.status == 404
