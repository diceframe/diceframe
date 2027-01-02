"""HTTP + persistence tests for the profile-driven adventure workbench (T11 PR-1).

Core-owned test: exercises builtin dispatch only through public host helpers and
never imports ``src.rulesets.dnd2024`` directly.  Also registers a synthetic
non-D&D runtime in an isolated ``ImportProfileRegistry`` to prove the workbench
renders and validates profiles without rule-specific branches.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import io
import json
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer

from df_import_fixture import sample_plan
from src.content_modules.import_profiles import (
    ImportProfileRegistry,
    ProfileDescriptor,
    ProfileSection,
    resolve_plan_adapter,
)
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.importer import register_importer
from src.webui.routes.workbench import register_workbench
from src.webui.services import adventure_workbench
from src.webui.services.adventure_workbench import (
    AdventureWorkbenchManager,
    WORKBENCH_SCHEMA_VERSION,
)
from src.content_modules.import_workspace_patch import plan_content_digest
from tools.df_import.plan import plan_digest
from tools.df_import.report import scan_report_payload, spoiler_tokens

_CONFIRM = {"X-TRPG-Confirm": "true"}
_SYNTHETIC_RUNTIME = "ext:synthetic-adventure"
_LEGACY_RUNTIME = "core:dnd2024"


def _synthetic_plan() -> dict[str, Any]:
    return {
        "plan_version": 2,
        "runtime": _SYNTHETIC_RUNTIME,
        "profile": "tactical",
        "module": {"plugin_id": "synthetic-tactical", "version": "0.1.0", "name": "Synthetic Tactical"},
        "story": {"title": "Opening"},
        "custom_rules": {"difficulty": "normal"},
    }


class _SyntheticAdapter:
    runtime = _SYNTHETIC_RUNTIME

    def descriptors(self) -> tuple[ProfileDescriptor, ...]:
        return (
            ProfileDescriptor(
                runtime=self.runtime,
                profile="tactical",
                plan_versions=(2,),
                label="Synthetic Tactical",
                description="Synthetic non-D&D tactical import profile",
                status="current",
                sections=(
                    ProfileSection("story", "Story", ("module", "story")),
                    ProfileSection("rules", "Rule knobs", ("custom_rules",)),
                ),
            ),
        )

    def plan_template(self, profile: str, version: int) -> dict[str, Any]:
        assert profile == "tactical" and version == 2
        return _synthetic_plan()

    def field_constraints(self, profile: str, version: int) -> dict[str, Any]:
        return {"difficulty": {"enum": ["easy", "normal", "hard"]}}

    def default_policy(self, profile: str, version: int) -> dict[str, Any]:
        return {"smoke": "optional", "profile": profile}

    def validate_plan(self, raw: dict[str, Any]) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        difficulty = (raw.get("custom_rules") or {}).get("difficulty")
        if difficulty not in {"easy", "normal", "hard"}:
            issues.append({
                "code": "difficulty_invalid",
                "severity": "blocker",
                "path": "custom_rules.difficulty",
                "message": "difficulty must be easy, normal or hard",
            })
        if not (raw.get("story") or {}).get("title"):
            issues.append({
                "code": "story_title_required",
                "severity": "blocker",
                "path": "story.title",
                "message": "story title is required",
            })
        return issues

    def normalize_plan(self, raw: dict[str, Any]) -> dict[str, Any]:
        return copy.deepcopy(dict(raw))

    def build(self, plan: dict[str, Any], out_dir: Path) -> dict[str, Any]:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "plugin.json").write_text(json.dumps({
            "id": plan["module"]["plugin_id"],
            "version": plan["module"]["version"],
        }), encoding="utf-8")
        return {"out_dir": str(out_dir)}

    def doctor(
        self, plan: dict[str, Any], build_dir: Path, *,
        work_root: Path, run_dir: Path, run_smoke_checks: bool = True,
    ) -> dict[str, Any]:
        return {
            "ok": True,
            "issues": [],
            "plan_digest": plan_digest(plan),
            "smoke": {"ok": True, "combat": []},
        }

    def smoke(self, plan: dict[str, Any], build_dir: Path, run_dir: Path) -> dict[str, Any]:
        return {"ok": True}


def _synthetic_registry() -> ImportProfileRegistry:
    registry = ImportProfileRegistry()
    registry.register(_SyntheticAdapter())
    return registry


class _FakeApi:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.import_calls: list[tuple[int, bool]] = []

    async def import_module(self, payload: bytes, overwrite: bool = False) -> dict[str, Any]:
        self.import_calls.append((len(payload), overwrite))
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            manifests = [n for n in archive.namelist() if n.endswith("plugin.json")]
            manifest = json.loads(archive.read(manifests[0]).decode("utf-8"))
            if manifest.get("plugin_type") != "content-pack":
                return {"ok": False, "error_code": "plugin_type_mismatch"}
        return {"ok": True, "plugin_id": manifest["id"], "version": manifest["version"]}


def _app(
    api: Any, *, password: bool = False, owner: bool = True, workbench: AdventureWorkbenchManager | None = None,
) -> web.Application:
    @web.middleware
    async def auth(request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = password
        request["owner_authenticated"] = owner
        return await handler(request)

    app = web.Application(middlewares=[auth])
    app["api"] = api
    register_importer(app, data_dir=api.data_dir)
    register_workbench(app, data_dir=api.data_dir, workbench=workbench)
    return app


def _patch_legacy_doctor(monkeypatch, fake) -> None:
    adapter = resolve_plan_adapter(
        {"plan_version": 1, "module": {"runtime": _LEGACY_RUNTIME}},
    )[1]
    monkeypatch.setattr(
        type(adapter),
        "doctor",
        lambda self, plan, build_dir, **kwargs: fake(plan, build_dir, **kwargs),
    )


def _fake_doctor(plan, build_dir, *, work_root=None, run_dir=None, run_smoke_checks=True):
    return {
        "ok": True,
        "issues": [],
        "checks": {"plan": True},
        "plan_digest": plan_digest(plan),
        "package_digest": "sha256:" + "0" * 64,
        "smoke": {"ok": True, "combat": []},
    }


async def _create_plan_draft(client: TestClient, plan: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(
        "/api/importer/workbench/drafts",
        json={"source": "plan", "plan": plan},
        headers=_CONFIRM,
    )
    assert response.status == 201, await response.text()
    return (await response.json())["draft"]


async def _wait_review(client: TestClient, draft_id: str, timeout: float = 20) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = await client.get(f"/api/importer/workbench/drafts/{draft_id}")
        assert response.status == 200
        draft = (await response.json())["draft"]
        if draft["status"] != "reviewing":
            return draft
        await asyncio.sleep(0.05)
    raise AssertionError(f"review for {draft_id} did not finish")


def _assert_no_db_files(root: Path) -> None:
    if root.exists():
        assert list(root.rglob("*.db")) == []
        assert list(root.rglob("*.db-wal")) == []
        assert list(root.rglob("*.db-shm")) == []


@pytest.mark.asyncio
async def test_profile_discovery_and_template_schema(tmp_path) -> None:
    api = _FakeApi(tmp_path / "data")
    async with TestClient(TestServer(_app(api))) as client:
        response = await client.get("/api/importer/profiles")
        assert response.status == 200
        profiles = (await response.json())["profiles"]
        legacy = [p for p in profiles if p["runtime"] == _LEGACY_RUNTIME and p["profile"] == "legacy"]
        assert len(legacy) == 1
        assert legacy[0]["sections"], "descriptor sections must be exposed"

        response = await client.get(
            "/api/importer/profiles/template",
            params={"runtime": _LEGACY_RUNTIME, "profile": "legacy", "version": "1"},
        )
        assert response.status == 200
        schema = await response.json()
        assert schema["identity"] == {"runtime": _LEGACY_RUNTIME, "profile": "legacy", "version": 1}
        assert schema["template_digest"] == plan_content_digest(schema["template"])
        assert schema["constraints"] and schema["policy"]
        assert [s["section_id"] for s in schema["descriptor"]["sections"]] == [
            s["section_id"] for s in legacy[0]["sections"]
        ]

        for query, code in (
            ({"runtime": "ext:missing-runtime"}, "runtime_not_registered"),
            ({"runtime": _LEGACY_RUNTIME, "profile": "nonexistent"}, "profile_not_registered"),
            ({"runtime": _LEGACY_RUNTIME, "profile": "legacy", "version": "99"}, "profile_version_unsupported"),
            ({"runtime": _LEGACY_RUNTIME, "profile": "legacy", "version": "abc"}, "version_invalid"),
        ):
            response = await client.get("/api/importer/profiles/template", params=query)
            assert response.status == 400
            assert (await response.json())["error_code"] == code

        response = await client.get("/api/importer/profiles/template")
        assert response.status == 400


@pytest.mark.asyncio
async def test_cross_rule_synthetic_profile_patch_and_protected_identity(tmp_path) -> None:
    data_dir = tmp_path / "data"
    workbench = AdventureWorkbenchManager(data_dir, registry=_synthetic_registry())
    api = _FakeApi(data_dir)
    async with TestClient(TestServer(_app(api, workbench=workbench))) as client:
        profiles = (await (await client.get("/api/importer/profiles")).json())["profiles"]
        assert [(p["runtime"], p["profile"]) for p in profiles] == [(_SYNTHETIC_RUNTIME, "tactical")]
        assert [s["section_id"] for s in profiles[0]["sections"]] == ["story", "rules"]

        response = await client.post(
            "/api/importer/workbench/drafts",
            json={"source": "template", "runtime": _SYNTHETIC_RUNTIME, "profile": "tactical", "version": 2},
            headers=_CONFIRM,
        )
        assert response.status == 201
        draft = (await response.json())["draft"]
        assert draft["status"] == "draft"
        assert draft["profile"] == "tactical"
        assert draft["base_digest"] == plan_content_digest(_synthetic_plan())

        # Immediate adapter.validate_plan feedback without blocking WIP write.
        response = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={
                "base_digest": draft["base_digest"],
                "ops": [{"op": "set", "path": ["custom_rules", "difficulty"], "value": "impossible"}],
            },
            headers=_CONFIRM,
        )
        assert response.status == 200
        patched = (await response.json())["draft"]
        assert patched["status"] == "needs_fix"
        assert patched["review"]["blockers"] == 1
        assert [i["code"] for i in patched["issues"]] == ["difficulty_invalid"]
        assert patched["base_digest"] != draft["base_digest"]

        # Protected identity fields refuse the whole batch with zero write.
        plan_file = workbench.root / draft["draft_id"] / "plan.json"
        before_bytes = plan_file.read_bytes()
        response = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={
                "base_digest": patched["base_digest"],
                "ops": [
                    {"op": "set", "path": ["story", "title"], "value": "Would Change"},
                    {"op": "set", "path": ["profile"], "value": "other"},
                ],
            },
            headers=_CONFIRM,
        )
        assert response.status == 400
        assert (await response.json())["error_code"] == "patch_path_protected"
        assert plan_file.read_bytes() == before_bytes

        # Stale optimistic-lock digest is 409 and writes nothing.
        response = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={
                "base_digest": draft["base_digest"],
                "ops": [{"op": "set", "path": ["story", "title"], "value": "Stale Write"}],
            },
            headers=_CONFIRM,
        )
        assert response.status == 409
        assert (await response.json())["error_code"] == "base_digest_mismatch"
        assert plan_file.read_bytes() == before_bytes

        # Unregistered rule runtime fails closed on upload too.
        response = await client.post(
            "/api/importer/workbench/drafts",
            json={"source": "plan", "plan": {**_synthetic_plan(), "runtime": "ext:unregistered"}},
            headers=_CONFIRM,
        )
        assert response.status == 400
        assert (await response.json())["error_code"] == "runtime_not_registered"
    _assert_no_db_files(data_dir)


@pytest.mark.asyncio
async def test_owner_confirm_guards_and_legacy_upload_mode_preserved(tmp_path, monkeypatch) -> None:
    _patch_legacy_doctor(monkeypatch, _fake_doctor)
    api = _FakeApi(tmp_path / "data")
    draft_id = "0" * 32
    get_paths = [
        "/api/importer/profiles",
        "/api/importer/profiles/template?runtime=core:dnd2024",
        "/api/importer/workbench/drafts",
        f"/api/importer/workbench/drafts/{draft_id}",
        f"/api/importer/workbench/drafts/{draft_id}/package",
    ]
    post_paths = [
        "/api/importer/workbench/drafts",
        f"/api/importer/workbench/drafts/{draft_id}/patch",
        f"/api/importer/workbench/drafts/{draft_id}/review",
        f"/api/importer/workbench/drafts/{draft_id}/install",
    ]
    async with TestClient(TestServer(_app(api, password=True, owner=False))) as client:
        for path in get_paths:
            assert (await client.get(path)).status == 403, path
        for path in post_paths:
            response = await client.post(path, json={}, headers=_CONFIRM)
            assert response.status == 403, path

    async with TestClient(TestServer(_app(api))) as client:
        for path in post_paths:
            assert (await client.post(path, json={})).status == 403, path

        # Existing one-shot plan.json wizard still works unchanged.
        from tools.df_import.dispatch import resolve_import_adapter

        _, importer_adapter = resolve_import_adapter(sample_plan())
        monkeypatch.setattr(
            type(importer_adapter), "doctor",
            lambda _self, plan, build_dir, **kwargs: _fake_doctor(plan, build_dir, **kwargs),
        )
        form = FormData()
        form.add_field("plan", json.dumps(sample_plan()).encode("utf-8"), filename="plan.json")
        response = await client.post("/api/importer/jobs", data=form, headers=_CONFIRM)
        assert response.status == 202
        job_id = (await response.json())["job"]["job_id"]
        # Daemon import workers open a LorebookStore during smoke; never let this
        # thread outlive the test and rebind process-global peewee connections.
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            status_resp = await client.get(f"/api/importer/jobs/{job_id}")
            assert status_resp.status == 200
            current = (await status_resp.json())["job"]
            if current["status"] in {"needs_fix", "succeeded", "failed"}:
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("one-shot importer job did not finish before test exit")


@pytest.mark.asyncio
async def test_create_draft_from_template_upload_and_raw_json(tmp_path) -> None:
    api = _FakeApi(tmp_path / "data")
    async with TestClient(TestServer(_app(api))) as client:
        # Legacy skeleton template creates an editable WIP draft with blockers.
        response = await client.post(
            "/api/importer/workbench/drafts",
            json={"source": "template", "runtime": _LEGACY_RUNTIME},
            headers=_CONFIRM,
        )
        assert response.status == 201
        skeleton = (await response.json())["draft"]
        assert skeleton["status"] == "needs_fix"
        assert skeleton["review"]["blockers"] > 0
        assert skeleton["profile"] == "legacy"

        valid = sample_plan()
        draft = await _create_plan_draft(client, valid)
        assert draft["status"] == "draft"
        assert draft["base_digest"] == plan_digest(valid)
        assert draft["review_plan_digest"] == ""

        # Raw plan object directly as JSON body (no wrapper).
        response = await client.post("/api/importer/workbench/drafts", json=valid, headers=_CONFIRM)
        assert response.status == 201
        assert (await response.json())["draft"]["base_digest"] == plan_digest(valid)

        # Multipart upload of plan.json.
        form = FormData()
        form.add_field("plan", json.dumps(valid).encode("utf-8"), filename="plan.json")
        response = await client.post("/api/importer/workbench/drafts", data=form, headers=_CONFIRM)
        assert response.status == 201
        assert (await response.json())["draft"]["base_digest"] == plan_digest(valid)

        form = FormData()
        form.add_field("plan", json.dumps(valid).encode("utf-8"), filename="plan.txt")
        response = await client.post("/api/importer/workbench/drafts", data=form, headers=_CONFIRM)
        assert response.status == 400
        assert (await response.json())["error_code"] == "file_not_json"

        form = FormData()
        form.add_field("plan", b"{broken", filename="plan.json")
        response = await client.post("/api/importer/workbench/drafts", data=form, headers=_CONFIRM)
        assert response.status == 400
        assert (await response.json())["error_code"] == "plan_invalid"

        blocking = sample_plan()
        blocking["open_questions"][0]["blocking"] = True
        blocked_draft = await _create_plan_draft(client, blocking)
        assert blocked_draft["status"] == "needs_fix"
        assert "open_question_blocking" in blocked_draft["review"]["codes"]

        listed = (await (await client.get("/api/importer/workbench/drafts")).json())["drafts"]
        assert len(listed) == 5
        assert all("plan" not in item for item in listed)
        assert (await client.get(f"/api/importer/workbench/drafts/{'f' * 32}")).status == 404
        assert (await client.get("/api/importer/workbench/drafts/not-a-hex-id")).status == 404


def test_manager_restart_recovery_and_no_db_files(tmp_path) -> None:
    data_dir = tmp_path / "data"
    first = AdventureWorkbenchManager(data_dir)
    draft = first.create_from_plan(sample_plan())
    patched = first.patch_draft(draft["draft_id"], {
        "base_digest": draft["base_digest"],
        "ops": [{"op": "set", "path": ["module", "description"], "value": "Persisted workbench edit."}],
    })

    # Simulate server restart with a fresh manager on the same data_dir.
    restarted = AdventureWorkbenchManager(data_dir)
    restored = restarted.get(draft["draft_id"])
    assert restored is not None
    assert restored["plan"]["module"]["description"] == "Persisted workbench edit."
    assert restored["base_digest"] == patched["base_digest"]
    assert restored["revision"] == patched["revision"]

    # Simulate crash mid-review: draft.json says reviewing, no live thread.
    state_path = restarted.root / draft["draft_id"] / "draft.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["schema_version"] == WORKBENCH_SCHEMA_VERSION
    state["status"] = "reviewing"
    state_path.write_text(json.dumps(state), encoding="utf-8")

    fresh = AdventureWorkbenchManager(data_dir)
    recovered = fresh.get(draft["draft_id"])
    assert recovered is not None
    assert recovered["status"] == "draft"
    assert recovered["interrupted"] is True
    assert recovered["review"]["stage"] == "interrupted"
    assert "review_interrupted" in recovered["review"]["codes"]
    on_disk = json.loads(state_path.read_text(encoding="utf-8"))
    assert on_disk["status"] == "draft" and on_disk["interrupted"] is True
    _assert_no_db_files(data_dir)


@pytest.mark.asyncio
async def test_review_package_download_install_and_patch_invalidation(tmp_path, monkeypatch) -> None:
    _patch_legacy_doctor(monkeypatch, _fake_doctor)
    data_dir = tmp_path / "data"
    api = _FakeApi(data_dir)
    async with TestClient(TestServer(_app(api))) as client:
        draft = await _create_plan_draft(client, sample_plan())
        response = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/review",
            json={"base_digest": draft["base_digest"]},
            headers=_CONFIRM,
        )
        assert response.status == 202
        ready = await _wait_review(client, draft["draft_id"])
        assert ready["status"] == "ready"
        assert ready["review_plan_digest"] == draft["base_digest"]
        assert ready["review"]["stage"] == "done"
        report = ready["report"]
        assert report["module"]["title"] == sample_plan()["module"]["name"]
        assert all("path" not in artifact for artifact in report["artifacts"])
        assert scan_report_payload(report, sample_plan()) == []

        package = await client.get(f"/api/importer/workbench/drafts/{draft['draft_id']}/package")
        assert package.status == 200
        package_bytes = await package.read()
        assert hashlib.sha256(package_bytes).hexdigest() == ready["package"]["sha256"]
        with zipfile.ZipFile(io.BytesIO(package_bytes)) as archive:
            names = archive.namelist()
            assert any(name.endswith("/plugin.json") for name in names)
            assert not any(name.endswith(".db") for name in names)
            assert not any("private/" in name for name in names)

        # Install with an empty JSON-less body and default overwrite=False.
        install = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/install", headers=_CONFIRM,
        )
        assert install.status == 200
        installed = await install.json()
        assert installed["ok"] is True
        assert installed["install"]["plugin_id"] == sample_plan()["module"]["plugin_id"]
        assert api.import_calls == [(len(package_bytes), False)]

        # Editing after review invalidates install readiness.
        response = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={
                "base_digest": ready["base_digest"],
                "ops": [{"op": "set", "path": ["module", "description"], "value": "Edited after review."}],
            },
            headers=_CONFIRM,
        )
        assert response.status == 200
        after_patch = (await response.json())["draft"]
        assert after_patch["status"] == "draft"
        assert after_patch["package"] is None
        assert after_patch["review_plan_digest"] == ""
        assert after_patch["install"] is None
        assert (await client.get(f"/api/importer/workbench/drafts/{draft['draft_id']}/package")).status == 404

        denied = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/install", headers=_CONFIRM,
        )
        assert denied.status == 409
        assert (await denied.json())["error_code"] == "draft_not_reviewed"
        assert len(api.import_calls) == 1

        # Stale base_digest on review is refused before running build.
        stale = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/review",
            json={"base_digest": draft["base_digest"]},
            headers=_CONFIRM,
        )
        assert stale.status == 409
    _assert_no_db_files(data_dir)


@pytest.mark.asyncio
async def test_review_failure_paths_and_spoiler_report_guard(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    api = _FakeApi(data_dir)
    manager = AdventureWorkbenchManager(data_dir)

    # 1) doctor failure -> needs_fix with doctor issues.
    def failing_doctor(plan, build_dir, **kwargs):
        report = _fake_doctor(plan, build_dir, **kwargs)
        report["ok"] = False
        report["issues"] = [{"code": "synthetic_doctor_blocker", "severity": "blocker", "path": "world"}]
        return report

    _patch_legacy_doctor(monkeypatch, failing_doctor)
    async with TestClient(TestServer(_app(api, workbench=manager))) as client:
        draft = await _create_plan_draft(client, sample_plan())
        response = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/review",
            json={},
            headers=_CONFIRM,
        )
        assert response.status == 202
        failed = await _wait_review(client, draft["draft_id"])
        assert failed["status"] == "needs_fix"
        assert failed["review"]["stage"] == "doctor"
        assert failed["package"] is None
        assert (await client.get(f"/api/importer/workbench/drafts/{draft['draft_id']}/package")).status == 404

        # Plan-level blocker short-circuits before build/doctor.
        bad = sample_plan()
        bad["open_questions"][0]["blocking"] = True
        blocked = await _create_plan_draft(client, bad)
        response = await client.post(
            f"/api/importer/workbench/drafts/{blocked['draft_id']}/review",
            json={},
            headers=_CONFIRM,
        )
        assert response.status == 202
        blocked_after = await _wait_review(client, blocked["draft_id"])
        assert blocked_after["status"] == "needs_fix"
        assert blocked_after["review"]["stage"] == "validate"

    # 2) Spoiler text in report is rejected and never written to report.json.
    _patch_legacy_doctor(monkeypatch, _fake_doctor)
    token = spoiler_tokens(sample_plan())[0]
    real_build_report = adventure_workbench.build_report

    def leaky_report(plan, **kwargs):
        report = real_build_report(plan, **kwargs)
        report["leak"] = token
        return report

    monkeypatch.setattr(adventure_workbench, "build_report", leaky_report)
    async with TestClient(TestServer(_app(api, workbench=manager))) as client:
        draft = await _create_plan_draft(client, sample_plan())
        await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/review", headers=_CONFIRM,
        )
        reviewed = await _wait_review(client, draft["draft_id"])
        assert reviewed["status"] == "needs_fix"
        assert reviewed["review"]["stage"] == "report"
        assert "report_contains_spoiler" in reviewed["review"]["codes"]
        assert reviewed["report"] is None
        assert not (manager.root / draft["draft_id"] / "report.json").exists()


@pytest.mark.asyncio
async def test_patch_and_second_review_rejected_while_reviewing(tmp_path, monkeypatch) -> None:
    gate = threading.Event()
    entered = threading.Event()

    def slow_doctor(plan, build_dir, **kwargs):
        entered.set()
        gate.wait(5)
        return _fake_doctor(plan, build_dir, **kwargs)

    _patch_legacy_doctor(monkeypatch, slow_doctor)
    data_dir = tmp_path / "data"
    api = _FakeApi(data_dir)
    async with TestClient(TestServer(_app(api))) as client:
        draft = await _create_plan_draft(client, sample_plan())
        response = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/review",
            json={"base_digest": draft["base_digest"]},
            headers=_CONFIRM,
        )
        assert response.status == 202
        assert await asyncio.to_thread(entered.wait, 2)

        patch = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={
                "base_digest": draft["base_digest"],
                "ops": [{"op": "set", "path": ["module", "description"], "value": "Concurrent edit"}],
            },
            headers=_CONFIRM,
        )
        assert patch.status == 409
        assert (await patch.json())["error_code"] == "draft_busy"
        assert (await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/review", headers=_CONFIRM,
        )).status == 409

        gate.set()
        ready = await _wait_review(client, draft["draft_id"])
        assert ready["status"] == "ready"
        assert ready["base_digest"] == draft["base_digest"]


@pytest.mark.asyncio
async def test_install_result_stays_with_reviewed_revision(tmp_path, monkeypatch):
    _patch_legacy_doctor(monkeypatch, _fake_doctor)
    api = _FakeApi(tmp_path / "data")
    async with TestClient(TestServer(_app(api))) as client:
        draft = await _create_plan_draft(client, sample_plan())
        url = f"/api/importer/workbench/drafts/{draft['draft_id']}"
        assert (await client.post(url + "/review", json={}, headers=_CONFIRM)).status == 202
        ready = await _wait_review(client, draft["draft_id"])
        original = api.import_module

        async def edit_during_install(payload, overwrite=False):
            response = await client.post(url + "/patch", headers=_CONFIRM, json={
                "base_digest": ready["base_digest"],
                "ops": [{"op": "set", "path": ["module", "description"], "value": "Later edit"}],
            })
            assert response.status == 200
            return await original(payload, overwrite=overwrite)

        monkeypatch.setattr(api, "import_module", edit_during_install)
        result = await (await client.post(url + "/install", headers=_CONFIRM)).json()
        assert result["ok"]
        assert result["draft"]["status"] == "draft"
        assert result["draft"]["install"] is None
        assert (await (await client.get(url)).json())["draft"]["install"] is None
