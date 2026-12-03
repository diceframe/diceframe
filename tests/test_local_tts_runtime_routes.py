"""HTTP contract for the optional offline TTS runtime installer (N09).

Covers the owner-only + confirmed-request gates and proves that the installation
is asynchronous: while a slow installer subprocess runs, health checks, normal
requests and SSE streams keep responding, concurrent installs collapse into one
run, and a cancelled HTTP wait neither starts a second installer nor breaks the
first one.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.tts import SpeechServiceError, runtime_install
from src.tts.runtime_install import (
    STATE_INSTALLING,
    STATE_MISSING,
    STATE_READY,
    InstallPlan,
    LocalTtsRuntimeOwner,
    ProbeOutcome,
)
from src.webui.routes import speech
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY


PACKAGE_SCRIPT = """
import pathlib, sys
target = pathlib.Path(sys.argv[1])
version = sys.argv[2]
(target / "sherpa_onnx").mkdir(parents=True, exist_ok=True)
(target / "sherpa_onnx" / "__init__.py").write_text("", encoding="utf-8")
for name in ("sherpa_onnx", "sherpa_onnx_core"):
    info = target / (name + "-" + version + ".dist-info")
    info.mkdir(parents=True, exist_ok=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\\nVersion: " + version + "\\n", encoding="utf-8")
"""


def _ok_probe(*_args) -> ProbeOutcome:
    return ProbeOutcome(True, "ok", version=runtime_install.PINNED_RUNTIME_VERSION, sample_rate=24000)


def _slow_plan(seconds: float, counter: Path):
    """Installer plan that takes ``seconds`` and records one spawn per run."""

    def build(root: Path, pinned: str) -> InstallPlan:
        staging = root / f".staging-route-{pinned}"
        script = (
            "import time, pathlib, sys\n"
            f"pathlib.Path({str(counter)!r}).open('a').write('x')\n"
            f"time.sleep({seconds})\n"
            + PACKAGE_SCRIPT
        )
        return InstallPlan((sys.executable, "-c", script, str(staging), pinned), staging, pinned, 30.0)

    return build


class _RuntimeApi:
    """Minimal WebAPI facade used by the real route handler.

    Mirrors ``SpeechService``: a runtime failure is re-raised as a speech service
    error so the route can answer 422 with an actionable message.
    """

    def __init__(self, owner: LocalTtsRuntimeOwner | None = None):
        self.owner = owner
        self.calls = 0
        self.status_delay = 0.0

    async def install_local_tts_runtime(self):
        self.calls += 1
        if self.owner is None:
            return {"ok": True, "runtime_state": STATE_READY, "runtime_available": True, "model": {}}
        try:
            result = await self.owner.install()
        except runtime_install.LocalTtsRuntimeError as exc:
            raise SpeechServiceError(str(exc)) from exc
        return {"ok": True, **result, "model": {}}

    def local_tts_status(self):
        # Stands in for ``verify_installed`` -> runtime probe, which is blocking.
        if self.status_delay:
            time.sleep(self.status_delay)
        state = self.owner.status().state if self.owner is not None else STATE_MISSING
        return {"ok": True, "model": {"runtime_state": state}}


@web.middleware
async def _flags(request: web.Request, handler):
    request["owner_authenticated"] = request.headers.get("X-Test-Owner") == "1"
    request[ACCESS_PASSWORD_CONFIGURED_KEY] = request.headers.get("X-Test-Password") == "1"
    return await handler(request)


def _build_app(api: _RuntimeApi) -> web.Application:
    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def game_state(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "game": request.match_info["game_key"]})

    async def stream(_request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(_request)
        for index in range(3):
            await response.write(f"data: {index}\n\n".encode("utf-8"))
            await asyncio.sleep(0.05)
        await response.write_eof()
        return response

    app = web.Application(middlewares=[_flags])
    app["api"] = api
    app.router.add_get("/health", health)
    app.router.add_get("/api/games/{game_key}/state", game_state)
    app.router.add_get("/api/stream", stream)
    speech.register_speech(app)
    return app


CONFIRM = {"X-TRPG-Confirm": "true"}
INSTALL_URL = "/api/tts/local/runtime/install"


async def _post(client: TestClient, url: str, headers: dict[str, str]) -> tuple[int, str]:
    """POST and read the body while the connection is still alive."""

    response = await client.post(url, headers=headers, data="{}")
    return response.status, await response.text()


async def _wait_installing(owner: LocalTtsRuntimeOwner, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if owner.installing:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("installer never started")


@pytest.fixture(autouse=True)
def _no_environment_runtime(monkeypatch):
    monkeypatch.setattr(runtime_install, "environment_runtime_present", lambda: False)


# ---------------------------------------------------------------- permissions


@pytest.mark.asyncio
async def test_shared_page_cannot_install_runtime():
    api = _RuntimeApi()
    async with TestClient(TestServer(_build_app(api))) as client:
        status, _body = await _post(client, f"{INSTALL_URL}?user=alice", CONFIRM)
    assert status == 403
    assert api.calls == 0


@pytest.mark.asyncio
async def test_missing_confirm_header_is_rejected():
    api = _RuntimeApi()
    async with TestClient(TestServer(_build_app(api))) as client:
        status, _body = await _post(client, INSTALL_URL, {"X-Test-Owner": "1"})
    assert status == 403
    assert api.calls == 0


@pytest.mark.asyncio
async def test_non_owner_with_access_password_is_rejected():
    api = _RuntimeApi()
    async with TestClient(TestServer(_build_app(api))) as client:
        status, _body = await _post(client, INSTALL_URL, {**CONFIRM, "X-Test-Password": "1"})
    assert status == 403
    assert api.calls == 0


@pytest.mark.asyncio
async def test_passwordless_local_deployment_keeps_existing_policy():
    api = _RuntimeApi()
    async with TestClient(TestServer(_build_app(api))) as client:
        status, body = await _post(client, INSTALL_URL, CONFIRM)
    assert status == 200
    assert json.loads(body)["ok"] is True
    assert api.calls == 1


# ------------------------------------------------------------ async lifecycle


@pytest.mark.asyncio
async def test_slow_install_keeps_health_requests_and_sse_responsive(tmp_path: Path):
    counter = tmp_path / "spawns.txt"
    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt", plan_builder=_slow_plan(2.0, counter), probe_fn=_ok_probe,
    )
    api = _RuntimeApi(owner)
    async with TestClient(TestServer(_build_app(api))) as client:
        install = asyncio.create_task(_post(client, INSTALL_URL, CONFIRM))
        await _wait_installing(owner)

        started = time.monotonic()
        health = await client.get("/health")
        state = await client.get("/api/games/web|room|bot/state")
        elapsed = time.monotonic() - started

        assert health.status == 200
        assert state.status == 200
        assert elapsed < 1.5, f"event loop blocked for {elapsed:.2f}s during install"

        started = time.monotonic()
        async with client.get("/api/stream") as stream:
            chunk = await stream.content.read(6)
        assert chunk.startswith(b"data: ")
        assert time.monotonic() - started < 1.5

        result_status, result_body = await asyncio.wait_for(install, timeout=30)
    assert result_status == 200
    assert json.loads(result_body)["runtime_state"] == "ready"
    assert counter.read_text(encoding="utf-8") == "x"


@pytest.mark.asyncio
async def test_two_concurrent_install_requests_start_one_installer(tmp_path: Path):
    counter = tmp_path / "spawns.txt"
    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt", plan_builder=_slow_plan(0.8, counter), probe_fn=_ok_probe,
    )
    api = _RuntimeApi(owner)
    async with TestClient(TestServer(_build_app(api))) as client:
        responses = await asyncio.gather(
            _post(client, INSTALL_URL, CONFIRM),
            _post(client, INSTALL_URL, CONFIRM),
        )
    assert [status for status, _body in responses] == [200, 200]
    assert api.calls == 2
    assert counter.read_text(encoding="utf-8") == "x"
    assert owner.status().state == STATE_READY


@pytest.mark.asyncio
async def test_cancelled_http_wait_does_not_start_a_second_installer(tmp_path: Path):
    counter = tmp_path / "spawns.txt"
    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt", plan_builder=_slow_plan(1.0, counter), probe_fn=_ok_probe,
    )
    api = _RuntimeApi(owner)
    async with TestClient(TestServer(_build_app(api))) as client:
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(_post(client, INSTALL_URL, CONFIRM), timeout=0.2)
        await _wait_installing(owner)

        # The dropped HTTP wait must not release the job: it keeps running with a
        # single installer subprocess until it finishes.
        assert owner.installing is True
        assert owner.status().state == STATE_INSTALLING

        async with TestClient(TestServer(_build_app(api))) as second_client:
            status, _body = await asyncio.wait_for(_post(second_client, INSTALL_URL, CONFIRM), timeout=30)

    assert status == 200
    assert counter.read_text(encoding="utf-8") == "x"
    assert api.calls == 2
    assert owner.status().state == STATE_READY


@pytest.mark.asyncio
async def test_install_failure_returns_actionable_error(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt",
        probe_fn=lambda *_: ProbeOutcome(False, "import", error="DLL load failed"),
        plan_builder=_slow_plan(0.0, tmp_path / "spawns.txt"),
    )
    api = _RuntimeApi(owner)
    async with TestClient(TestServer(_build_app(api))) as client:
        status, body = await _post(client, INSTALL_URL, CONFIRM)

    assert status == 422
    payload = json.loads(body)
    assert payload["error_code"] == "local_tts_runtime_install_failed"
    assert "DLL load failed" in payload["error"]
    # Nothing was published, and the failed attempt stays diagnosable.
    assert owner.status().state == "failed"
    assert "DLL load failed" in owner.status().error


@pytest.mark.asyncio
async def test_slow_status_probe_does_not_block_health_requests():
    api = _RuntimeApi()
    api.status_delay = 1.0
    async with TestClient(TestServer(_build_app(api))) as client:
        slow = asyncio.create_task(client.get("/api/tts/local/status"))
        await asyncio.sleep(0.15)

        started = time.monotonic()
        health = await client.get("/health")
        elapsed = time.monotonic() - started

        assert health.status == 200
        assert elapsed < 0.5, f"status probe blocked the event loop for {elapsed:.2f}s"
        status_response = await asyncio.wait_for(slow, timeout=10)
        assert status_response.status == 200
        assert json.loads(await status_response.text())["model"]["runtime_state"] == STATE_MISSING


def test_route_is_registered() -> None:
    app = _build_app(_RuntimeApi())
    paths = {(route.method, route.resource.canonical) for route in app.router.routes()}
    assert ("POST", INSTALL_URL) in paths