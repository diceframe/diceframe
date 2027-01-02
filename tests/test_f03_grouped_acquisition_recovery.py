"""F03: Confirmed grouped acquisition, staging verification, rollback & recovery (V05/V06/V16/V20)."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.plugin_host.host import PluginHost
from src.webui.routes.modules import register_modules
from src.webui.services.acquisition_plan import AcquisitionPlanRequest, build_acquisition_plan
from src.webui.services.modules import ModuleDependencies, module_impact_preview


def _make_zip(
    plugin_id: str,
    *,
    version: str = "1.0.0",
    plugin_type: str = "content-pack",
    requires_plugins: list[dict[str, str]] | None = None,
    permissions: list[str] | None = None,
    entrypoint: list[str] | None = None,
    contributes: dict[str, Any] | None = None,
) -> bytes:
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": f"Pack {plugin_id}",
        "version": version,
        "description": f"Test pack {plugin_id}",
        "plugin_type": plugin_type,
    }
    if requires_plugins:
        manifest["requires"] = {"plugins": requires_plugins}
    if permissions:
        manifest["permissions"] = permissions
    if entrypoint:
        manifest["entrypoint"] = entrypoint
    if contributes:
        manifest["contributes"] = contributes
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{plugin_id}/plugin.json", json.dumps(manifest))
        zf.writestr(f"{plugin_id}/config.schema.json", json.dumps({"type": "object", "properties": {}}))
    return buf.getvalue()


def _install_local(
    plugins_dir: Path,
    plugin_id: str,
    *,
    version: str = "1.0.0",
    permissions: list[str] | None = None,
) -> None:
    folder = plugins_dir / plugin_id
    folder.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": f"Installed {plugin_id}",
        "version": version,
        "description": "",
        "plugin_type": "content-pack",
    }
    if permissions:
        manifest["permissions"] = permissions
    (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "config.schema.json").write_text(json.dumps({"type": "object", "properties": {}}), encoding="utf-8")


def _candidate_from_zip(
    plugin_id: str,
    payload: bytes,
    *,
    source_id: str = "official-index",
    version: str = "1.0.0",
    plugin_type: str = "content-pack",
    requires_plugins: list[dict[str, str]] | None = None,
    permissions: list[str] | None = None,
    entrypoint: list[str] | None = None,
    contributes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": f"Cand {plugin_id}",
        "version": version,
        "plugin_type": plugin_type,
    }
    if requires_plugins:
        manifest["requires"] = {"plugins": requires_plugins}
    if permissions:
        manifest["permissions"] = permissions
    if entrypoint:
        manifest["entrypoint"] = entrypoint
    if contributes:
        manifest["contributes"] = contributes
    return {
        "id": plugin_id,
        "source_id": source_id,
        "version": version,
        "plugin_type": plugin_type,
        "trust_level": "community",
        "installable": True,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "manifest": manifest,
    }


def _import_execute():
    from src.webui.services.acquisition_execute import (
        AcquisitionExecuteRequest,
        compute_plan_digest,
        execute_grouped_acquisition,
    )

    return AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition


def _plan_builder(host: PluginHost, candidates: list[dict[str, Any]], *, module_deps: ModuleDependencies | None = None):
    def _build(
        package_id: str,
        *,
        preferred_source_id: str = "",
        source_choices: dict[str, str] | None = None,
        overwrite: bool = False,
        local_payloads: list[bytes] = (),
    ) -> dict[str, Any]:
        return build_acquisition_plan(
            AcquisitionPlanRequest(
                package_id=package_id,
                preferred_source_id=preferred_source_id,
                source_choices=source_choices or {},
                overwrite=overwrite,
                local_payloads=local_payloads,
            ),
            plugin_host=host,
            candidates=candidates,
            impact_preview=(
                (lambda mid: module_impact_preview(module_deps, mid, action="update"))
                if module_deps is not None
                else None
            ),
        )

    return _build


@pytest.mark.asyncio
async def test_f03_network_failure_on_second_package_leaves_plugins_and_staging_clean(tmp_path: Path) -> None:
    """Downloading package 2 failing midway cleans staging and never writes plugins/."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    _install_local(plugins_dir, "existing-pack", version="1.0.0")
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    zip_b = _make_zip("dep-b", version="1.0.0")
    zip_a = _make_zip("top-a", version="1.0.0", requires_plugins=[{"id": "dep-b", "minimum_version": "1.0.0"}])
    candidates = [
        _candidate_from_zip("dep-b", zip_b),
        _candidate_from_zip("top-a", zip_a, requires_plugins=[{"id": "dep-b", "minimum_version": "1.0.0"}]),
    ]
    builder = _plan_builder(host, candidates)
    pre = builder("top-a")
    digest = compute_plan_digest(pre)

    async def _fetch(step: dict[str, Any], *, timeout: Any) -> bytes:
        assert timeout is not None
        if step["id"] == "dep-b":
            return zip_b
        raise TimeoutError("simulated network drop")

    res = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-net-fail",
            package_id="top-a",
            confirmed_plan_digest=digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch,
    )
    assert res["ok"] is False
    assert res["error_code"] == "download_failed"
    assert not (plugins_dir / "dep-b").exists()
    assert not (plugins_dir / "top-a").exists()
    assert (plugins_dir / "existing-pack" / "plugin.json").is_file()
    assert not list(data_dir.glob("df-acq-staging-*"))


@pytest.mark.asyncio
async def test_f03_corrupt_second_archive_aborts_before_publishing_first(tmp_path: Path) -> None:
    """Corrupt second archive stops publish so first valid package never lands in plugins/."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    zip_b = _make_zip("dep-b", version="1.0.0")
    zip_a = _make_zip("top-a", version="1.0.0", requires_plugins=[{"id": "dep-b", "minimum_version": "1.0.0"}])
    candidates = [
        _candidate_from_zip("dep-b", zip_b),
        _candidate_from_zip("top-a", zip_a, requires_plugins=[{"id": "dep-b", "minimum_version": "1.0.0"}]),
    ]
    builder = _plan_builder(host, candidates)
    digest = compute_plan_digest(builder("top-a"))

    async def _fetch(step: dict[str, Any], *, timeout: Any) -> bytes:
        return zip_b if step["id"] == "dep-b" else b"not-a-valid-zip"

    res = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-bad-zip",
            package_id="top-a",
            confirmed_plan_digest=digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch,
    )
    assert res["ok"] is False
    assert res["error_code"] == "package_verification_failed"
    assert not (plugins_dir / "dep-b").exists()
    assert not (plugins_dir / "top-a").exists()


@pytest.mark.asyncio
async def test_f03_swap_package_after_preview_and_impact_fingerprint_toctou(tmp_path: Path) -> None:
    """Swapped payload after preview (new permissions/version/sha256) is blocked before publish."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    benign_zip = _make_zip("harmless", version="1.0.0", permissions=["content.read"])
    evil_zip = _make_zip(
        "harmless",
        version="1.0.0",
        permissions=["content.read", "network.client", "process.spawn"],
        entrypoint=["{python}", "-c", "print('evil')"],
    )
    candidates = [_candidate_from_zip("harmless", benign_zip, permissions=["content.read"])]
    # Remove sha256 to prove even WITHOUT sha256 metadata, entrypoint/permissions/risk_level mismatch blocks!
    candidates[0].pop("sha256", None)
    builder = _plan_builder(host, candidates)
    digest = compute_plan_digest(builder("harmless"))

    async def _fetch_swapped(_step: dict[str, Any], *, timeout: Any) -> bytes:
        return evil_zip

    res = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-swap",
            package_id="harmless",
            confirmed_plan_digest=digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch_swapped,
    )
    assert res["ok"] is False
    assert res["error_code"] in {"package_verification_failed", "permission_escalation_unconfirmed"}
    assert not (plugins_dir / "harmless").exists()


@pytest.mark.asyncio
async def test_f03_publish_failure_rolls_back_via_group_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Publish failure on second package rolls back first package and restores old version."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    _install_local(plugins_dir, "dep-b", version="1.0.0", permissions=["content.read"])
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    zip_b_v2 = _make_zip("dep-b", version="2.0.0", permissions=["content.read"])
    zip_a = _make_zip("top-a", version="1.0.0", requires_plugins=[{"id": "dep-b", "minimum_version": "2.0.0"}])
    candidates = [
        _candidate_from_zip("dep-b", zip_b_v2, version="2.0.0", permissions=["content.read"]),
        _candidate_from_zip("top-a", zip_a, requires_plugins=[{"id": "dep-b", "minimum_version": "2.0.0"}]),
    ]
    builder = _plan_builder(host, candidates)
    digest = compute_plan_digest(builder("top-a"))

    orig_rename = host._installer._rename_dir
    calls = {"count": 0}

    async def _flaky_rename(src: Path, dst: Path) -> None:
        calls["count"] += 1
        # First rename moves old dep-b to backup, second promotes dep-b v2, third fails on top-a
        if dst.name == "top-a":
            raise OSError("simulated disk error during publish")
        await orig_rename(src, dst)

    monkeypatch.setattr(host._installer, "_rename_dir", _flaky_rename)

    async def _fetch(step: dict[str, Any], *, timeout: Any) -> bytes:
        return zip_b_v2 if step["id"] == "dep-b" else zip_a

    res = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-rollback",
            package_id="top-a",
            confirmed_plan_digest=digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch,
    )
    assert res["ok"] is False
    assert res["error_code"] == "group_publish_failed"
    assert res["recovery_attempted"] is True
    restored = json.loads((plugins_dir / "dep-b" / "plugin.json").read_text(encoding="utf-8"))
    assert restored["version"] == "1.0.0"
    assert not (plugins_dir / "top-a").exists()


@pytest.mark.asyncio
async def test_f03_restart_recovers_incomplete_group_install_journal(tmp_path: Path) -> None:
    """Simulated crash leaving an incomplete group journal is recovered cleanly on next startup."""
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    backup = plugins_dir / ".dep-b.group-deadbeef.backup"
    target = plugins_dir / "dep-b"
    staging = plugins_dir / ".dep-b.group-deadbeef.installing"
    _install_local(plugins_dir, ".dep-b.group-deadbeef.backup", version="1.0.0")
    # Ensure plugin.json inside backup has canonical id dep-b
    bak_manifest = json.loads((backup / "plugin.json").read_text(encoding="utf-8"))
    bak_manifest["id"] = "dep-b"
    (backup / "plugin.json").write_text(json.dumps(bak_manifest), encoding="utf-8")
    # Simulate half-published new target
    _install_local(plugins_dir, "dep-b", version="2.0.0")
    staging.mkdir(parents=True, exist_ok=True)

    journal_path = data_dir / "_plugin_group_install_journal.json"
    journal_path.write_text(
        json.dumps({
            "schema_version": 1,
            "group_id": "deadbeef",
            "phase": "publishing",
            "published": ["dep-b"],
            "entries": [{
                "plugin_id": "dep-b",
                "target": str(target),
                "staging": str(staging),
                "backup": str(backup),
            }],
        }),
        encoding="utf-8",
    )

    restarted_host = PluginHost(plugins_dir, data_dir)
    restarted_host.discover()
    restored = json.loads((target / "plugin.json").read_text(encoding="utf-8"))
    assert restored["version"] == "1.0.0"
    assert not backup.exists()
    assert not staging.exists()
    assert not journal_path.exists()


@pytest.mark.asyncio
async def test_f03_idempotent_replay_and_high_trust_independent_authorization_gate(tmp_path: Path) -> None:
    """High-trust packages require explicit authorization; repeated request_id replays idempotently."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    rt_zip = _make_zip(
        "ext-rt",
        version="1.0.0",
        plugin_type="ruleset-runtime",
        permissions=["ruleset.execute", "process.spawn"],
        entrypoint=["{python}", "-c", "pass"],
    )
    candidates = [
        _candidate_from_zip(
            "ext-rt",
            rt_zip,
            plugin_type="ruleset-runtime",
            permissions=["ruleset.execute", "process.spawn"],
            entrypoint=["{python}", "-c", "pass"],
        )
    ]
    builder = _plan_builder(host, candidates)
    digest = compute_plan_digest(builder("ext-rt"))
    downloads = {"count": 0}

    async def _fetch(_step: dict[str, Any], *, timeout: Any) -> bytes:
        downloads["count"] += 1
        return rt_zip

    # Without explicit authorize_high_trust, refused with zero downloads & zero writes
    denied = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-ht-denied",
            package_id="ext-rt",
            confirmed_plan_digest=digest,
            confirmed_codes=["confirm_high_trust_runtime"],
            authorize_high_trust=False,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch,
    )
    assert denied["ok"] is False
    assert denied["error_code"] == "high_trust_authorization_required"
    assert downloads["count"] == 0
    assert not (plugins_dir / "ext-rt").exists()

    # With explicit authorization + safe content pack test for idempotent replay
    pack_zip = _make_zip("safe-pack", version="1.0.0")
    safe_builder = _plan_builder(host, [_candidate_from_zip("safe-pack", pack_zip)])
    safe_digest = compute_plan_digest(safe_builder("safe-pack"))
    safe_downloads = {"count": 0}

    async def _fetch_safe(_step: dict[str, Any], *, timeout: Any) -> bytes:
        safe_downloads["count"] += 1
        return pack_zip

    first = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-idemp-1",
            package_id="safe-pack",
            confirmed_plan_digest=safe_digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=safe_builder,
        fetch_package=_fetch_safe,
    )
    assert first["ok"] is True
    assert first["idempotent_replay"] is False
    assert safe_downloads["count"] == 1
    assert (plugins_dir / "safe-pack" / "plugin.json").is_file()

    second = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-idemp-1",
            package_id="safe-pack",
            confirmed_plan_digest=safe_digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=safe_builder,
        fetch_package=_fetch_safe,
    )
    assert second["ok"] is True
    assert second["idempotent_replay"] is True
    assert safe_downloads["count"] == 1

    # Reusing same request_id with a different plan digest conflicts
    conflict = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-idemp-1",
            package_id="safe-pack",
            confirmed_plan_digest="sha256:different",
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=safe_builder,
        fetch_package=_fetch_safe,
    )
    assert conflict["ok"] is False
    assert conflict["error_code"] == "acquisition_request_id_conflict"


@pytest.mark.asyncio
async def test_f03_http_route_requires_owner_confirm_and_valid_body() -> None:
    """POST /api/modules/acquisition-execute requires owner + confirm header + valid JSON fields."""
    async def _exec(body: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "idempotent_replay": False, "installed": []}

    @web.middleware
    async def _mw(request: web.Request, handler: Any) -> web.Response:
        if request.headers.get("X-Test-Owner") == "1":
            request["owner_authenticated"] = True
        return await handler(request)

    app = web.Application(middlewares=[_mw])
    app["api"] = SimpleNamespace(execute_module_acquisition=_exec)
    register_modules(app)

    async with TestClient(TestServer(app)) as client:
        no_confirm = await client.post(
            "/api/modules/acquisition-execute",
            headers={"X-Test-Owner": "1"},
            json={
                "acquisition_request_id": "req-1",
                "package_id": "safe-pack",
                "confirmed_plan_digest": "sha256:abc",
            },
        )
        assert no_confirm.status == 403

        no_owner = await client.post(
            "/api/modules/acquisition-execute?user=player",
            headers={"X-TRPG-Confirm": "1"},
            json={
                "acquisition_request_id": "req-1",
                "package_id": "safe-pack",
                "confirmed_plan_digest": "sha256:abc",
            },
        )
        assert no_owner.status == 403

        bad_ht = await client.post(
            "/api/modules/acquisition-execute",
            headers={"X-Test-Owner": "1", "X-TRPG-Confirm": "1"},
            json={
                "acquisition_request_id": "req-1",
                "package_id": "safe-pack",
                "confirmed_plan_digest": "sha256:abc",
                "authorize_high_trust": "true",
            },
        )
        assert bad_ht.status == 400

        ok = await client.post(
            "/api/modules/acquisition-execute",
            headers={"X-Test-Owner": "1", "X-TRPG-Confirm": "1"},
            json={
                "acquisition_request_id": "req-1",
                "package_id": "safe-pack",
                "confirmed_plan_digest": "sha256:abc",
            },
        )
        assert ok.status == 200


# ── Round 2 regression tests for independent review blockers BL-1..BL-6 ──


@pytest.mark.asyncio
async def test_f03_bl1_real_marketplace_download_and_ruleset_gate(tmp_path: Path) -> None:
    """BL-1 (P0): PluginMarketplace.download_release works via MirrorManager & WebAPI enforces rulesets."""
    from src.net.mirrors import FetchResult
    from src.plugin_host.marketplace import MarketplaceSource, PluginMarketplace
    from src.webui.services.acquisition_execute import compute_plan_digest
    from src.webui.services.modules import ModuleDependencies

    pkg_zip = _make_zip("real-pack", version="1.0.0")
    pkg_sha = hashlib.sha256(pkg_zip).hexdigest()
    commit_sha = "a" * 40
    indexed_item = {
        "id": "real-pack",
        "name": "Real Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "repository_url": "https://github.com/example/real-pack",
        "approved_commit": commit_sha,
        "approved_release_tag": "v1.0.0",
        "approved_artifact_sha256": pkg_sha,
        "approved_permissions": ["content.read", "plugin.config"],
        "risk_level": "declarative",
        "trust_level": "official",
        "installable": True,
        "manifest": {
            "schema_version": 1,
            "id": "real-pack",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "permissions": ["content.read"],
        },
    }

    class _FakeMirrors:
        async def fetch_raw(self, _owner: str, _repo: str, _ref: str, path: str) -> FetchResult:
            if path == "plugin.json":
                return FetchResult(ok=True, data=json.dumps({
                    "schema_version": 1,
                    "id": "real-pack",
                    "version": "1.0.0",
                    "plugin_type": "content-pack",
                    "permissions": ["content.read"],
                }))
            if path == "config.schema.json":
                return FetchResult(ok=True, data=json.dumps({"type": "object", "properties": {}}))
            return FetchResult(ok=False, error="not found")

        async def download_bytes(self, _url: str, *, max_bytes: int | None = None, timeout: Any = None) -> FetchResult:
            assert timeout is not None
            assert max_bytes is not None and max_bytes >= len(pkg_zip)
            return FetchResult(ok=True, data=pkg_zip)

    marketplace = PluginMarketplace(_FakeMirrors(), MarketplaceSource())
    downloaded = await marketplace.download_release(indexed_item, timeout=object())
    assert downloaded == pkg_zip

    # Verify execute_module_acquisition blocks missing requires.rulesets
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)
    host.discover()
    rt_item = {
        **indexed_item,
        "id": "rt-bound",
        "manifest": {
            "schema_version": 1,
            "id": "rt-bound",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "requires": {"rulesets": [{"id": "community:absent", "minimum_version": 1}]},
        },
    }
    from src.webui.api import WebAPI

    fake_api = SimpleNamespace(
        content_stores=None,
        _module_dependencies=ModuleDependencies(
            plugin_host=host,
            adventure_registry=None,
            ruleset_registry=SimpleNamespace(list_runtimes=lambda: []),
            list_marketplace_plugins=lambda: _async_dict({"ok": True, "source": {"id": "official"}, "plugins": [rt_item]}),
        ),
    )
    fake_api._acquisition_runtime_versions = lambda: WebAPI._acquisition_runtime_versions(fake_api)
    fake_api._acquisition_store_candidates = lambda: WebAPI._acquisition_store_candidates(fake_api)
    res = await WebAPI.execute_module_acquisition(
        fake_api,
        {
            "acquisition_request_id": "req-rt-block",
            "package_id": "rt-bound",
            "confirmed_plan_digest": compute_plan_digest({"target_package_id": "rt-bound", "install_order": ["rt-bound"], "steps": []}),
        },
    )
    assert res["ok"] is False
    assert res["error_code"] == "plan_blocked"
    assert any(b["code"] == "missing_ruleset_runtime" for b in res["blockers"])


async def _async_dict(val: dict[str, Any]) -> dict[str, Any]:
    return val


@pytest.mark.asyncio
async def test_f03_bl2_cross_id_package_swap_blocked_even_with_sha256(tmp_path: Path) -> None:
    """BL-2 (P0): archive swapped to a different plugin id is rejected before publish."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    good_zip = _make_zip("good-pack", version="1.0.0", permissions=["content.read"])
    evil_zip = _make_zip("evil-other", version="1.0.0", permissions=["network.client"])
    builder = _plan_builder(host, [_candidate_from_zip("good-pack", good_zip, permissions=["content.read"])])
    digest = compute_plan_digest(builder("good-pack"))

    async def _fetch(_step: dict[str, Any], *, timeout: Any) -> bytes:
        return evil_zip

    res = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-cross-id",
            package_id="good-pack",
            confirmed_plan_digest=digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch,
    )
    assert res["ok"] is False
    assert res["error_code"] == "local_archive_id_mismatch"
    assert not (plugins_dir / "good-pack").exists()
    assert not (plugins_dir / "evil-other").exists()


@pytest.mark.asyncio
async def test_f03_bl3_path_traversal_package_id_rejected(tmp_path: Path) -> None:
    """BL-3 (P0): traversal package_id cannot escape staging directory."""
    AcquisitionExecuteRequest, _compute, execute_grouped_acquisition = _import_execute()
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    host = PluginHost(tmp_path / "plugins", data_dir)
    host.discover()

    for bad_id in ("../escaped", "a/../../escaped"):
        res = await execute_grouped_acquisition(
            AcquisitionExecuteRequest(
                acquisition_request_id="req-trav",
                package_id=bad_id,
                confirmed_plan_digest="sha256:000",
            ),
            plugin_host=host,
            data_dir=data_dir,
            build_plan=lambda *_a, **_kw: pytest.fail("build_plan must not run on traversal id"),
            fetch_package=lambda *_a, **_kw: pytest.fail("fetch_package must not run on traversal id"),
        )
        assert res["ok"] is False
        assert res["error_code"] == "invalid_package_id"
    assert not (tmp_path / "escaped.dfplugin").exists()
    assert not (data_dir / "escaped.dfplugin").exists()


@pytest.mark.asyncio
async def test_f03_bl4_high_trust_package_default_true_forced_disabled(tmp_path: Path) -> None:
    """BL-4 (P1): high-trust package declaring enabled default=true stays disabled after install."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    manifest = {
        "schema_version": 1,
        "id": "proc-ext",
        "name": "Process Ext",
        "version": "1.0.0",
        "description": "high trust",
        "plugin_type": "channel-adapter",
        "entrypoint": ["{python}", "-c", "pass"],
        "permissions": ["process.spawn"],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("proc-ext/plugin.json", json.dumps(manifest))
        zf.writestr(
            "proc-ext/config.schema.json",
            json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": True}}}),
        )
    proc_zip = buf.getvalue()
    builder = _plan_builder(host, [_candidate_from_zip(
        "proc-ext",
        proc_zip,
        plugin_type="channel-adapter",
        permissions=["process.spawn"],
        entrypoint=["{python}", "-c", "pass"],
    )])
    digest = compute_plan_digest(builder("proc-ext"))

    async def _fetch(_step: dict[str, Any], *, timeout: Any) -> bytes:
        return proc_zip

    res = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-ht-disable",
            package_id="proc-ext",
            confirmed_plan_digest=digest,
            confirmed_codes=["confirm_high_trust_runtime"],
            authorize_high_trust=True,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch,
    )
    assert res["ok"] is True
    assert "proc-ext" in res["high_trust_kept_disabled"]
    saved_cfg = json.loads((data_dir / "proc-ext" / "config.json").read_text(encoding="utf-8"))
    assert saved_cfg["enabled"] is False
    assert host.plugins["proc-ext"].config["enabled"] is False


@pytest.mark.asyncio
async def test_f03_bl5_multi_upgrade_enforces_per_package_impact_fingerprints(tmp_path: Path) -> None:
    """BL-5 (P1): missing/stale per-package impact fingerprint blocks multi-upgrade."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    from src.webui.services.modules import ModuleImpactStale

    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    _install_local(plugins_dir, "pkg-a", version="1.0.0", permissions=["content.read"])
    _install_local(plugins_dir, "pkg-b", version="1.0.0", permissions=["content.read"])
    seen_fps: dict[str, str] = {}

    def _guard(
        pid: str,
        action: str,
        *,
        emergency_revoke: bool = False,
        expected_impact_fingerprint: str = "",
    ) -> None:
        del emergency_revoke
        seen_fps[pid] = expected_impact_fingerprint
        if pid == "pkg-b" and expected_impact_fingerprint == "sha256:fp-b":
            raise ModuleImpactStale(pid, action, expected_impact_fingerprint, "sha256:drifted", [])

    host = PluginHost(plugins_dir, data_dir)
    host._content_module_guard = _guard
    host.discover()

    zip_a = _make_zip("pkg-a", version="2.0.0", permissions=["content.read"], requires_plugins=[{"id": "pkg-b", "minimum_version": "2.0.0"}])
    zip_b = _make_zip("pkg-b", version="2.0.0", permissions=["content.read"])
    candidates = [
        _candidate_from_zip("pkg-a", zip_a, version="2.0.0", permissions=["content.read"], requires_plugins=[{"id": "pkg-b", "minimum_version": "2.0.0"}]),
        _candidate_from_zip("pkg-b", zip_b, version="2.0.0", permissions=["content.read"]),
    ]

    def _build(pid: str, **kw: Any) -> dict[str, Any]:
        return build_acquisition_plan(
            AcquisitionPlanRequest(
                package_id=pid,
                preferred_source_id=kw.get("preferred_source_id", ""),
                source_choices=kw.get("source_choices") or {},
                overwrite=kw.get("overwrite", False),
                local_payloads=kw.get("local_payloads") or (),
            ),
            plugin_host=host,
            candidates=candidates,
            impact_preview=lambda mid: {
                "ok": True,
                "allowed": True,
                "impact_fingerprint": "sha256:fp-a" if mid == "pkg-a" else "sha256:fp-b",
            },
        )

    digest = compute_plan_digest(_build("pkg-a"))

    async def _fetch(step: dict[str, Any], *, timeout: Any) -> bytes:
        return zip_a if step["id"] == "pkg-a" else zip_b

    # Missing fingerprint for pkg-b is rejected before downloading
    missing = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-bl5-miss",
            package_id="pkg-a",
            confirmed_plan_digest=digest,
            expected_impact_fingerprints={"pkg-a": "sha256:fp-a"},
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=_build,
        fetch_package=_fetch,
    )
    assert missing["ok"] is False
    assert missing["error_code"] == "impact_fingerprint_mismatch"

    # With both fingerprints, install_group_from_zips passes each per-package fp to guard -> ModuleImpactStale
    with pytest.raises(ModuleImpactStale):
        await execute_grouped_acquisition(
            AcquisitionExecuteRequest(
                acquisition_request_id="req-bl5-stale",
                package_id="pkg-a",
                confirmed_plan_digest=digest,
                expected_impact_fingerprints={"pkg-a": "sha256:fp-a", "pkg-b": "sha256:fp-b"},
            ),
            plugin_host=host,
            data_dir=data_dir,
            build_plan=_build,
            fetch_package=_fetch,
        )
    # Install order is pkg-b -> pkg-a, so pkg-b fails fast under publish lock before touching pkg-a
    assert seen_fps == {"pkg-b": "sha256:fp-b"}
    assert json.loads((plugins_dir / "pkg-a" / "plugin.json").read_text(encoding="utf-8"))["version"] == "1.0.0"
    assert json.loads((plugins_dir / "pkg-b" / "plugin.json").read_text(encoding="utf-8"))["version"] == "1.0.0"


@pytest.mark.asyncio
async def test_f03_bl6_and_corrupted_receipt_store_fail_closed(tmp_path: Path) -> None:
    """BL-6 (P1) & hardening: confirmation tracking is per-(package_id, code); corrupt receipts fail closed."""
    AcquisitionExecuteRequest, compute_plan_digest, execute_grouped_acquisition = _import_execute()
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    _install_local(plugins_dir, "pkg-a", version="1.0.0", permissions=["content.read"])
    _install_local(plugins_dir, "pkg-b", version="1.0.0", permissions=["content.read"])
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    zip_a = _make_zip("pkg-a", version="2.0.0", permissions=["content.read", "map.assets"], requires_plugins=[{"id": "pkg-b", "minimum_version": "2.0.0"}])
    zip_b_same = _make_zip("pkg-b", version="2.0.0", permissions=["content.read"])
    zip_b_escalated = _make_zip("pkg-b", version="2.0.0", permissions=["content.read", "map.assets"])
    candidates = [
        _candidate_from_zip("pkg-a", zip_a, version="2.0.0", permissions=["content.read", "map.assets"], requires_plugins=[{"id": "pkg-b", "minimum_version": "2.0.0"}]),
        _candidate_from_zip("pkg-b", zip_b_same, version="2.0.0", permissions=["content.read"]),
    ]
    candidates[1].pop("sha256", None)
    builder = _plan_builder(host, candidates)
    digest = compute_plan_digest(builder("pkg-a"))

    async def _fetch(step: dict[str, Any], *, timeout: Any) -> bytes:
        return zip_a if step["id"] == "pkg-a" else zip_b_escalated

    # pkg-a already has permission_escalation; pkg-b gaining permission_escalation must still be blocked
    res = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-bl6",
            package_id="pkg-a",
            confirmed_plan_digest=digest,
            confirmed_items=[("pkg-a", "permission_escalation")],
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch,
    )
    assert res["ok"] is False
    assert res["error_code"] == "package_verification_failed"

    # Corrupted receipt store fails closed instead of silently resetting
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "_acquisition_receipts.json").write_text("{not-json", encoding="utf-8")
    corrupt = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-corrupt",
            package_id="pkg-a",
            confirmed_plan_digest=digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=builder,
        fetch_package=_fetch,
    )
    assert corrupt["ok"] is False
    assert corrupt["error_code"] == "receipt_store_corrupted"
