from __future__ import annotations

import asyncio
import io
import json
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer

from df_import_fixture import sample_plan
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.importer import register_importer
from src.webui.services import adventure_importer
from src.webui.services.adventure_importer import (
    AdventureImporterManager,
    decode_plan,
    skill_archive,
)
from tools.df_import.plan import plan_digest


def _app(api, *, password: bool = False, owner: bool = True) -> web.Application:
    @web.middleware
    async def auth(request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = password
        request["owner_authenticated"] = owner
        return await handler(request)

    app = web.Application(middlewares=[auth])
    app["api"] = api
    register_importer(app, data_dir=api.data_dir)
    return app


async def _wait_job(client: TestClient, job_id: str, timeout: float = 20) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = await client.get(f"/api/importer/jobs/{job_id}")
        assert response.status == 200
        job = (await response.json())["job"]
        if job["status"] in {"needs_fix", "succeeded", "failed"}:
            return job
        await asyncio.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish in time")


def _patch_doctor(monkeypatch, fake) -> None:
    from src.content_modules.import_profiles import DEFAULT_REGISTRY, resolve_plan_adapter

    _identity, adapter = resolve_plan_adapter(
        {"plan_version": 1, "module": {"runtime": "core:dnd2024"}}, DEFAULT_REGISTRY,
    )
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
        "smoke": {
            "ok": True,
            "combat": [{
                "preset_id": "cellar_rats",
                "started": True,
                "outcome": "ended",
                "rounds": 2,
                "errors": [],
            }],
        },
    }


def test_skill_archive_contains_the_author_contract() -> None:
    filename, payload = skill_archive()
    assert filename == "df-import-skill.zip"
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = set(archive.namelist())
    assert "df-import-skill/SKILL.md" in names
    assert "df-import-skill/references/plan-fields.md" in names
    assert "df-import-skill/references/issue-codes.md" in names
    assert "df-import-skill/references/example-plan.json" in names


def test_decode_plan_rejects_bad_payloads() -> None:
    with pytest.raises(ValueError, match="empty"):
        decode_plan(b"")
    with pytest.raises(ValueError, match="UTF-8 JSON"):
        decode_plan(b"{bad")
    with pytest.raises(ValueError, match="JSON object"):
        decode_plan(b"[]")
    with pytest.raises(ValueError, match="too large"):
        decode_plan(b" " * (adventure_importer.MAX_PLAN_BYTES + 1))


def test_manager_reports_plan_blockers_without_building(tmp_path) -> None:
    plan = sample_plan()
    plan["open_questions"][0]["blocking"] = True
    manager = AdventureImporterManager(tmp_path / "data")
    job = manager.submit(json.dumps(plan).encode("utf-8"))
    for _ in range(100):
        current = manager.get(job["job_id"])
        assert current is not None
        if current["status"] in {"needs_fix", "failed"}:
            break
        time.sleep(0.05)
    assert current["status"] == "needs_fix"
    assert current["stage"] == "validating"
    assert current["blockers"] >= 1
    assert "open_question_blocking" in current["codes"]
    assert current["issues"]
    assert manager.package_path(job["job_id"]) is None


@pytest.mark.asyncio
async def test_http_importer_skill_upload_poll_and_package(tmp_path, monkeypatch) -> None:
    _patch_doctor(monkeypatch, _fake_doctor)
    api = SimpleNamespace(data_dir=tmp_path / "data")
    async with TestClient(TestServer(_app(api))) as client:
        skill = await client.get("/api/importer/skill.zip")
        assert skill.status == 200
        assert "df-import-skill.zip" in skill.headers["Content-Disposition"]
        with zipfile.ZipFile(io.BytesIO(await skill.read())) as archive:
            assert "df-import-skill/SKILL.md" in archive.namelist()

        form = FormData()
        form.add_field("plan", json.dumps(sample_plan()).encode("utf-8"), filename="plan.json")
        response = await client.post(
            "/api/importer/jobs", data=form, headers={"X-TRPG-Confirm": "true"},
        )
        assert response.status == 202
        created = await response.json()
        assert created["ok"] is True
        job = await _wait_job(client, created["job"]["job_id"])
        assert job["status"] == "succeeded"
        assert job["package"]["filename"] == "demo-isle-ch1-0.1.0.dfplugin"
        assert job["report"]["module"]["title"] == "Demo Isle Chapter One"
        assert job["report"]["doctor"]["smoke"]["combat_settled"] == 1
        assert job["report"]["artifacts"][0].get("path") is None

        package = await client.get(f"/api/importer/jobs/{created['job']['job_id']}/package")
        assert package.status == 200
        body = await package.read()
        assert len(body) == job["package"]["bytes"]
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            assert any(name.endswith("/plugin.json") for name in archive.namelist())


@pytest.mark.asyncio
async def test_http_importer_needs_fix_and_owner_guards(tmp_path) -> None:
    api = SimpleNamespace(data_dir=tmp_path / "data")
    async with TestClient(TestServer(_app(api))) as client:
        plan = sample_plan()
        plan["open_questions"][0]["blocking"] = True
        form = FormData()
        form.add_field("plan", json.dumps(plan).encode("utf-8"), filename="plan.json")
        response = await client.post(
            "/api/importer/jobs", data=form, headers={"X-TRPG-Confirm": "true"},
        )
        assert response.status == 202
        job = await _wait_job(client, (await response.json())["job"]["job_id"])
        assert job["status"] == "needs_fix"
        assert "open_question_blocking" in job["codes"]
        assert job["report"] is None
        assert (await client.get(f"/api/importer/jobs/{job['job_id']}/package")).status == 404

        missing = await client.get("/api/importer/jobs/" + "0" * 32)
        assert missing.status == 404
        form = FormData()
        form.add_field("plan", b"{bad", filename="plan.json")
        response = await client.post(
            "/api/importer/jobs", data=form, headers={"X-TRPG-Confirm": "true"},
        )
        assert response.status == 400
        form = FormData()
        form.add_field("plan", b"{}", filename="plan.txt")
        response = await client.post(
            "/api/importer/jobs", data=form, headers={"X-TRPG-Confirm": "true"},
        )
        assert response.status == 400
        response = await client.post("/api/importer/jobs", json={})
        assert response.status == 403
        response = await client.post("/api/importer/jobs", json={}, headers={"X-TRPG-Confirm": "true"})
        assert response.status == 400

    async with TestClient(TestServer(_app(api, password=True, owner=False))) as client:
        assert (await client.get("/api/importer/skill.zip")).status == 403
        assert (await client.post("/api/importer/jobs", json={})).status == 403
        assert (await client.get("/api/importer/jobs/" + "0" * 32)).status == 403
        assert (await client.get("/api/importer/jobs/" + "0" * 32 + "/package")).status == 403

def test_manager_rejects_jobs_when_active_limit_is_reached(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(adventure_importer, "MAX_ACTIVE_JOBS", 1)
    manager = AdventureImporterManager(tmp_path / "data")
    gate = threading.Event()
    started = threading.Event()

    def fake_run(job_id, raw, files):
        started.set()
        gate.wait(2)

    monkeypatch.setattr(manager, "_run", fake_run)
    first = manager.submit(json.dumps(sample_plan()).encode("utf-8"))
    assert first["status"] == "queued"
    assert started.wait(1)
    with pytest.raises(adventure_importer.ImportQueueFullError):
        manager.submit(json.dumps(sample_plan()).encode("utf-8"))
    gate.set()


def test_manager_prunes_excess_finished_jobs_and_artifacts(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(adventure_importer, "MAX_RETAINED_JOBS", 1)
    manager = AdventureImporterManager(tmp_path / "data")
    now = time.time()
    with manager._lock:
        for index in range(3):
            job_id = f"{index + 1:032x}"
            job_dir = manager.root / job_id
            job_dir.mkdir(parents=True, exist_ok=True)
            (job_dir / "artifact.txt").write_text("x", encoding="utf-8")
            manager._jobs[job_id] = {
                "job_id": job_id,
                "status": "succeeded",
                "created_ts": now + index,
                "finished_ts": now + index,
            }
        manager._prune_locked()
    remaining = [job_id for job_id in manager._jobs]
    assert remaining == [f"{3:032x}"]
    assert not (manager.root / f"{1:032x}").exists()
    assert not (manager.root / f"{2:032x}").exists()


def test_manager_hides_raw_exception_details_from_job_message(tmp_path, monkeypatch) -> None:
    def broken_doctor(*args, **kwargs):
        raise RuntimeError("cannot read C:/secret/plan.json")

    _patch_doctor(monkeypatch, broken_doctor)
    manager = AdventureImporterManager(tmp_path / "data")
    job = manager.submit(json.dumps(sample_plan()).encode("utf-8"))
    current = None
    for _ in range(200):
        current = manager.get(job["job_id"])
        assert current is not None
        if current["status"] in {"failed", "needs_fix", "succeeded"}:
            break
        time.sleep(0.05)
    assert current is not None and current["status"] == "failed"
    assert current["error_code"] == "import_failed"
    assert current["message"]
    assert "secret" not in current["message"]


@pytest.mark.parametrize("member", ["other.png", "media/extra.png", "media/../extra.png", "media/CON.png"])
def test_archive_rejects_invalid_or_undeclared_files(tmp_path, member):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        assets = [] if member == "media/extra.png" else [{"handling": "packaged", "path": member}]
        archive.writestr("plan.json", json.dumps({"media": {"assets": assets}}))
        archive.writestr(member, b"image")
    with pytest.raises(ValueError):
        AdventureImporterManager(tmp_path).submit(buf.getvalue(), archive=True)
    assert not (tmp_path / "adventure_imports").exists()


@pytest.mark.parametrize("case", ["missing", "duplicate", "size", "count", "corrupt"])
def test_plan_archive_requires_complete_bounded_media(monkeypatch, case):
    names = ["media/a.png"]
    if case == "duplicate":
        names.append("media/A.png")
    assets = [{"handling": "packaged", "path": name} for name in names]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("plan.json", json.dumps({"media": {"assets": assets}}))
        if case != "missing":
            for name in names:
                archive.writestr(name, b"x" * 2048)
    if case == "size":
        assert len(buf.getvalue()) < 1024
        monkeypatch.setattr(adventure_importer, "MAX_ARCHIVE_BYTES", 1024)
    if case == "count":
        monkeypatch.setattr(adventure_importer, "MAX_ARCHIVE_ENTRIES", 1)
    with pytest.raises(ValueError):
        adventure_importer.decode_plan_archive(b"invalid" if case == "corrupt" else buf.getvalue())
