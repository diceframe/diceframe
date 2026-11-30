from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.webui.routes.creator import register_creator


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
