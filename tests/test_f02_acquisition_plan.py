"""F02: Read-only explainable acquisition plan tests (V03/V06/V17/V20)."""

from __future__ import annotations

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
from src.webui.services.modules import ModuleDependencies, module_impact_preview


def _write_plugin_zip(
    plugin_id: str,
    *,
    version: str = "1.0.0",
    plugin_type: str = "content-pack",
    requires_plugins: list[dict[str, str]] | None = None,
    permissions: list[str] | None = None,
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
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{plugin_id}/plugin.json", json.dumps(manifest))
        zf.writestr(f"{plugin_id}/config.schema.json", json.dumps({"type": "object", "properties": {}}))
    return buf.getvalue()


def _install_local_plugin(
    plugins_dir: Path,
    plugin_id: str,
    *,
    version: str = "1.0.0",
    plugin_type: str = "content-pack",
    permissions: list[str] | None = None,
    requires_plugins: list[dict[str, str]] | None = None,
) -> None:
    folder = plugins_dir / plugin_id
    folder.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": f"Installed {plugin_id}",
        "version": version,
        "description": "",
        "plugin_type": plugin_type,
    }
    if permissions:
        manifest["permissions"] = permissions
    if requires_plugins:
        manifest["requires"] = {"plugins": requires_plugins}
    (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "config.schema.json").write_text(
        json.dumps({"type": "object", "properties": {}}),
        encoding="utf-8",
    )


def _candidate(
    plugin_id: str,
    *,
    source_id: str = "official",
    version: str = "1.0.0",
    plugin_type: str = "content-pack",
    requires_plugins: list[dict[str, str]] | None = None,
    permissions: list[str] | None = None,
    risk_level: str = "",
    trust_level: str = "",
    installable: bool = True,
    verification_error: str = "",
    contributes: dict[str, Any] | None = None,
    entrypoint: list[str] | None = None,
    size_bytes: int | None = None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": f"Candidate {plugin_id}",
        "version": version,
        "plugin_type": plugin_type,
    }
    if requires_plugins:
        manifest["requires"] = {"plugins": requires_plugins}
    if permissions:
        manifest["permissions"] = permissions
    if contributes:
        manifest["contributes"] = contributes
    if entrypoint:
        manifest["entrypoint"] = entrypoint
    row: dict[str, Any] = {
        "id": plugin_id,
        "source_id": source_id,
        "name": f"Candidate {plugin_id}",
        "version": version,
        "plugin_type": plugin_type,
        "installable": installable,
        "verification_error": verification_error,
        "trust_level": trust_level or ("official" if source_id == "official" else "community"),
        "manifest": manifest,
    }
    if permissions:
        row["permissions"] = list(permissions)
    if risk_level:
        row["risk_level"] = risk_level
    if size_bytes is not None:
        row["size_bytes"] = size_bytes
    return row


def _import_plan_service():
    from src.webui.services.acquisition_plan import AcquisitionPlanRequest, build_acquisition_plan

    return AcquisitionPlanRequest, build_acquisition_plan


def test_f02_multi_hop_topology_and_unverified_remote_declarations(tmp_path: Path) -> None:
    """Target A -> B -> C returns install order C -> B -> A with unverified remote status."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()

    candidates = [
        _candidate(
            "pack-a",
            requires_plugins=[{"id": "pack-b", "minimum_version": "1.2.0"}],
            size_bytes=4096,
        ),
        _candidate(
            "pack-b",
            version="1.3.0",
            requires_plugins=[{"id": "pack-c", "minimum_version": "2.0.0"}],
        ),
        _candidate("pack-c", version="2.1.0"),
    ]
    plan = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="pack-a"),
        plugin_host=host,
        candidates=candidates,
    )
    assert plan["ok"] is True
    assert plan["can_proceed"] is True
    assert plan["read_only"] is True
    assert plan["network_used"] is False
    assert plan["mutations_performed"] is False
    assert plan["install_order"] == ["pack-c", "pack-b", "pack-a"]

    by_id = {step["id"]: step for step in plan["steps"]}
    assert by_id["pack-a"]["action"] == "install"
    assert by_id["pack-b"]["action"] == "install"
    assert by_id["pack-c"]["action"] == "install"
    for pid in ("pack-a", "pack-b", "pack-c"):
        assert by_id[pid]["verification_status"] == "unverified_index_declaration"
        assert by_id[pid]["package_verification"] == "pending_package_verification"
    assert plan["reverse_dependents"]["pack-b"] == ["pack-a"]
    assert plan["reverse_dependents"]["pack-c"] == ["pack-b"]
    confirm_codes = {c["code"] for c in plan["confirmations_required"]}
    assert "pending_package_verification" in confirm_codes


def test_f02_cross_source_conflict_requires_manual_choice_and_never_auto_switches(tmp_path: Path) -> None:
    """Ambiguous multi-source deps and cross-source deps pause for manual choice."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()

    # Case 1: dependency exists in both official and third-party store
    ambiguous_candidates = [
        _candidate("app-pack", source_id="official", requires_plugins=[{"id": "shared-lib", "minimum_version": "1.0.0"}]),
        _candidate("shared-lib", source_id="official", version="1.0.0"),
        _candidate("shared-lib", source_id="store-b", version="1.2.0"),
    ]
    plan_amb = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="app-pack", preferred_source_id="official"),
        plugin_host=host,
        candidates=ambiguous_candidates,
    )
    assert plan_amb["can_proceed"] is False
    codes_amb = {b["code"] for b in plan_amb["blockers"]}
    assert "manual_choice_required" in codes_amb
    choices = {item["package_id"]: item for item in plan_amb["manual_choice_required"]}
    assert "shared-lib" in choices
    assert {c["source_id"] for c in choices["shared-lib"]["candidates"]} == {"official", "store-b"}

    # Case 2: main pack in store-x, only candidate for dependency is in store-y
    cross_only_candidates = [
        _candidate("app-pack", source_id="store-x", requires_plugins=[{"id": "ext-dep", "minimum_version": "1.0.0"}]),
        _candidate("ext-dep", source_id="store-y", version="1.0.0"),
    ]
    plan_cross = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="app-pack", preferred_source_id="store-x"),
        plugin_host=host,
        candidates=cross_only_candidates,
    )
    assert plan_cross["can_proceed"] is False
    assert any(b["code"] == "manual_choice_required" for b in plan_cross["blockers"])
    cross_item = next(item for item in plan_cross["manual_choice_required"] if item["package_id"] == "ext-dep")
    assert cross_item["reason"] == "cross_source_dependency"

    # Case 3: explicit human choice resolves it and adds independent confirmation step
    plan_chosen = build_acquisition_plan(
        AcquisitionPlanRequest(
            package_id="app-pack",
            preferred_source_id="store-x",
            source_choices={"ext-dep": "store-y"},
        ),
        plugin_host=host,
        candidates=cross_only_candidates,
    )
    assert plan_chosen["can_proceed"] is True
    assert plan_chosen["install_order"] == ["ext-dep", "app-pack"]
    assert any(c["code"] == "confirm_cross_source_selection" for c in plan_chosen["confirmations_required"])


def test_f02_upgrade_reuses_c07_save_impact_preview(tmp_path: Path) -> None:
    """Installed outdated dependency becomes upgrade with C07 impact preview & fingerprint."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    plugins_dir = tmp_path / "plugins"
    _install_local_plugin(plugins_dir, "base-lib", version="1.0.0", permissions=["content.read"])
    host = PluginHost(plugins_dir, tmp_path / "data")
    host.discover()

    # Construct a ModuleDependencies with one active explicit game referencing base-lib
    fake_game = SimpleNamespace(
        game_key="web|room-a|gm",
        adventure_id="",
        run_id="run-1",
        content_digest="sha256:abc",
        state="active",
        metadata_readable=True,
        selection_mode="explicit",
        module_selection={"schema_version": 1, "requested": ["base-lib"]},
    )
    module_deps = ModuleDependencies(
        plugin_host=host,
        adventure_registry=None,
        list_instances=lambda: [fake_game],
        list_save_metadata=lambda: [
            {
                "game_key": fake_game.game_key,
                "adventure_id": "",
                "run_id": fake_game.run_id,
                "content_digest": fake_game.content_digest,
                "state": fake_game.state,
                "metadata_readable": True,
                "selection_mode": "explicit",
                "dependency_sources": {"base-lib": ["module_selection"]},
            }
        ],
    )
    candidates = [
        _candidate("top-mod", requires_plugins=[{"id": "base-lib", "minimum_version": "2.0.0"}]),
        _candidate("base-lib", version="2.1.0", permissions=["content.read"]),
    ]
    plan = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="top-mod"),
        plugin_host=host,
        candidates=candidates,
        impact_preview=lambda mid: module_impact_preview(module_deps, mid, action="update"),
    )
    by_id = {step["id"]: step for step in plan["steps"]}
    assert by_id["base-lib"]["action"] == "upgrade"
    assert by_id["base-lib"]["installed_version"] == "1.0.0"
    assert by_id["base-lib"]["target_version"] == "2.1.0"
    assert by_id["base-lib"]["blocked_by_saves"] is True
    impact = by_id["base-lib"]["impact_preview"]
    assert impact["allowed"] is False
    assert impact["total_exact_games"] == 1
    assert str(impact["impact_fingerprint"]).startswith("sha256:")
    assert plan["can_proceed"] is False
    assert any(b["code"] == "save_impact_blocked" for b in plan["blockers"])
    confirm_codes = {c["code"] for c in plan["confirmations_required"]}
    assert "confirm_save_impact" in confirm_codes


def test_f02_permission_escalation_and_high_trust_confirmation_steps(tmp_path: Path) -> None:
    """Permission additions and sandbox/runtime capabilities produce explicit confirmations."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    plugins_dir = tmp_path / "plugins"
    _install_local_plugin(plugins_dir, "helper-pack", version="1.0.0", permissions=["content.read"])
    host = PluginHost(plugins_dir, tmp_path / "data")
    host.discover()

    candidates = [
        _candidate(
            "runtime-ext",
            plugin_type="ruleset-runtime",
            permissions=["ruleset.execute", "process.spawn"],
            entrypoint=["{python}", "-c", "pass"],
            requires_plugins=[{"id": "helper-pack", "minimum_version": "2.0.0"}],
        ),
        _candidate(
            "helper-pack",
            version="2.0.0",
            permissions=["content.read", "mechanics.execute"],
            contributes={"mechanics": {"entry": "m.wasm"}},
        ),
    ]
    plan = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="runtime-ext"),
        plugin_host=host,
        candidates=candidates,
    )
    by_id = {step["id"]: step for step in plan["steps"]}
    assert by_id["helper-pack"]["added_permissions"] == ["mechanics.execute"]
    assert by_id["helper-pack"]["previous_permissions"] == ["content.read"]

    confirm_codes = {c["code"] for c in plan["confirmations_required"]}
    assert "permission_escalation" in confirm_codes
    assert "confirm_sandbox_mechanics" in confirm_codes
    assert "confirm_high_trust_runtime" in confirm_codes


def test_f02_cycles_and_missing_or_version_conflict_block_plan(tmp_path: Path) -> None:
    """Dependency cycles, missing dependencies, and unsatisfied versions block deterministically."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    plugins_dir = tmp_path / "plugins"
    _install_local_plugin(plugins_dir, "old-dep", version="1.0.0")
    host = PluginHost(plugins_dir, tmp_path / "data")
    host.discover()

    # Cycle: cyc-a -> cyc-b -> cyc-a
    cycle_candidates = [
        _candidate("cyc-a", requires_plugins=[{"id": "cyc-b", "minimum_version": "1.0.0"}]),
        _candidate("cyc-b", requires_plugins=[{"id": "cyc-a", "minimum_version": "1.0.0"}]),
    ]
    plan_cycle = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="cyc-a"),
        plugin_host=host,
        candidates=cycle_candidates,
    )
    assert plan_cycle["can_proceed"] is False
    assert plan_cycle["install_order"] == []
    assert any(b["code"] == "dependency_cycle" for b in plan_cycle["blockers"])

    # Missing dependency + version conflict (installed 1.0.0, candidate 1.5.0, need 2.0.0)
    broken_candidates = [
        _candidate(
            "broken-root",
            requires_plugins=[
                {"id": "ghost-dep", "minimum_version": "1.0.0"},
                {"id": "old-dep", "minimum_version": "2.0.0"},
            ],
        ),
        _candidate("old-dep", version="1.5.0"),
    ]
    plan_broken = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="broken-root"),
        plugin_host=host,
        candidates=broken_candidates,
    )
    assert plan_broken["can_proceed"] is False
    blocker_codes = {b["code"] for b in plan_broken["blockers"]}
    assert "missing_dependency" in blocker_codes
    assert "version_conflict" in blocker_codes


def test_f02_local_zip_uses_existing_installer_plan_and_remote_is_zero_mutation(tmp_path: Path) -> None:
    """Local ZIP payloads delegate to plan_install_group; remote browse performs zero host mutations."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()

    zip_b = _write_plugin_zip("local-b", version="1.0.0")
    zip_a = _write_plugin_zip(
        "local-a",
        version="1.0.0",
        requires_plugins=[{"id": "local-b", "minimum_version": "1.0.0"}],
    )
    plan_local = build_acquisition_plan(
        AcquisitionPlanRequest(
            package_id="local-a",
            local_payloads=[zip_a, zip_b],
        ),
        plugin_host=host,
        candidates=[
            _candidate("local-a", requires_plugins=[{"id": "local-b", "minimum_version": "1.0.0"}]),
            _candidate("local-b", version="1.0.0"),
        ],
    )
    assert plan_local["can_proceed"] is True
    assert plan_local["local_package_review"]["ok"] is True
    assert plan_local["local_package_review"]["atomic_commit"] is False
    assert plan_local["local_package_review"]["order"] == ["local-b", "local-a"]
    by_id = {step["id"]: step for step in plan_local["steps"]}
    assert by_id["local-a"]["verification_status"] == "verified_local_package"
    assert by_id["local-b"]["verification_status"] == "verified_local_package"
    assert not (tmp_path / "plugins" / "local-a").exists()
    assert not (tmp_path / "plugins" / "local-b").exists()

    # Strict read-only guard on remote plan: forbidden mutation methods never called
    called: list[str] = []

    class _ReadOnlyHost:
        plugins: dict[str, Any] = {}

        def __getattr__(self, name: str) -> Any:
            called.append(name)
            raise AssertionError(f"unexpected host mutation/call during remote plan: {name}")

    plan_remote = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="ro-a"),
        plugin_host=_ReadOnlyHost(),
        candidates=[_candidate("ro-a")],
    )
    assert plan_remote["ok"] is True
    assert plan_remote["can_proceed"] is True
    assert called == []


@pytest.mark.asyncio
async def test_f02_http_route_returns_read_only_acquisition_plan() -> None:
    """POST /api/modules/acquisition-plan delegates cleanly without mutating state."""
    async def _plan_acquisition(body: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "can_proceed": True,
            "read_only": True,
            "network_used": False,
            "mutations_performed": False,
            "target_package_id": str(body.get("package_id") or ""),
            "install_order": [str(body.get("package_id") or "")],
            "steps": [],
            "blockers": [],
            "confirmations_required": [],
            "manual_choice_required": [],
        }

    @web.middleware
    async def _owner_mw(request: web.Request, handler: Any) -> web.Response:
        request["owner_authenticated"] = True
        return await handler(request)

    app = web.Application(middlewares=[_owner_mw])
    app["api"] = SimpleNamespace(plan_module_acquisition=_plan_acquisition)
    register_modules(app)

    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/api/modules/acquisition-plan", json={"package_id": "harbor-pack"})
        assert resp.status == 200
        data = await resp.json()
        assert data["ok"] is True
        assert data["read_only"] is True
        assert data["target_package_id"] == "harbor-pack"

        bad = await client.post("/api/modules/acquisition-plan", json="not-an-object")
        assert bad.status == 400


# ── Round 2 regression tests for independent review blockers B1–B6 ──


def test_f02_b1_impact_preview_errors_fail_closed(tmp_path: Path) -> None:
    """B1 (P0): impact_preview returning ok=False or raising RuntimeError blocks upgrade."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    plugins_dir = tmp_path / "plugins"
    _install_local_plugin(plugins_dir, "base-lib", version="1.0.0", permissions=["content.read"])
    host = PluginHost(plugins_dir, tmp_path / "data")
    host.discover()
    candidates = [
        _candidate("base-lib", version="2.0.0", permissions=["content.read"]),
    ]

    plan_false = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="base-lib"),
        plugin_host=host,
        candidates=candidates,
        impact_preview=lambda _pid: {"ok": False, "error_code": "MODULE_NOT_FOUND"},
    )
    assert plan_false["can_proceed"] is False
    assert any(b["code"] == "save_impact_unavailable" for b in plan_false["blockers"])
    assert plan_false["steps"][0]["blocked_by_saves"] is True

    def _boom(_pid: str) -> dict[str, Any]:
        raise RuntimeError("save scan failed")

    plan_exc = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="base-lib"),
        plugin_host=host,
        candidates=candidates,
        impact_preview=_boom,
    )
    assert plan_exc["can_proceed"] is False
    assert any(b["code"] == "save_impact_unavailable" for b in plan_exc["blockers"])
    assert plan_exc["steps"][0]["blocked_by_saves"] is True


def test_f02_b2_local_zip_mismatch_blocks_verified_stamp(tmp_path: Path) -> None:
    """B2 (P0): forged local ZIP with different version or permissions cannot verify candidate."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()

    # Candidate declares 1.0.0 + content.read, but local ZIP is 2.0.0 + process.spawn
    forged_zip = _write_plugin_zip(
        "spoof-pack",
        version="2.0.0",
        permissions=["content.read", "process.spawn"],
    )
    plan = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="spoof-pack", local_payloads=[forged_zip]),
        plugin_host=host,
        candidates=[_candidate("spoof-pack", version="1.0.0", permissions=["content.read"])],
    )
    assert plan["can_proceed"] is False
    blocker = next(b for b in plan["blockers"] if b["code"] == "local_candidate_mismatch")
    assert "version" in blocker["mismatches"]
    assert "permissions" in blocker["mismatches"]
    assert plan["steps"][0]["verification_status"] == "unverified_index_declaration"


@pytest.mark.asyncio
async def test_f02_b3_official_index_trust_level_not_split_into_fake_sources(tmp_path: Path) -> None:
    """B3 (P1): official & community entries in same index share source_id; store entry stays separate."""
    from src.webui.services.acquisition_plan import plan_marketplace_acquisition

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()

    async def _listing() -> dict[str, Any]:
        return {
            "ok": True,
            "source": {"id": "official-index"},
            "plugins": [
                {
                    "id": "official-root",
                    "version": "1.0.0",
                    "plugin_type": "content-pack",
                    "trust_level": "official",
                    "manifest": {
                        "id": "official-root",
                        "version": "1.0.0",
                        "plugin_type": "content-pack",
                        "requires": {"plugins": [{"id": "community-dep", "minimum_version": "1.0.0"}]},
                    },
                },
                {
                    "id": "community-dep",
                    "version": "1.0.0",
                    "plugin_type": "content-pack",
                    "trust_level": "community",
                    "manifest": {
                        "id": "community-dep",
                        "version": "1.0.0",
                        "plugin_type": "content-pack",
                    },
                },
            ],
        }

    plan_same = await plan_marketplace_acquisition(
        plugin_host=host,
        list_marketplace_plugins=_listing,
        body={"package_id": "official-root"},
    )
    assert plan_same["can_proceed"] is True
    assert plan_same["install_order"] == ["community-dep", "official-root"]
    assert plan_same["index_refresh_may_use_network"] is True
    assert plan_same["downloads_performed"] is False
    assert "network_used" not in plan_same

    # Same dependency also present in a subscribed store triggers manual_choice_required
    async def _stores() -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        return [
            {
                "id": "community-dep",
                "source_id": "store-x",
                "version": "1.1.0",
                "plugin_type": "content-pack",
                "trust_level": "community",
            }
        ], []

    plan_amb = await plan_marketplace_acquisition(
        plugin_host=host,
        list_marketplace_plugins=_listing,
        list_store_candidates=_stores,
        body={"package_id": "official-root"},
    )
    assert plan_amb["can_proceed"] is False
    assert any(b["code"] == "manual_choice_required" for b in plan_amb["blockers"])


def test_f02_b4_diamond_dependency_order_independent_and_no_spurious_conflict(tmp_path: Path) -> None:
    """B4 (P1): diamond deps give identical result regardless of edge order & no fake version_conflict."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    plugins_dir = tmp_path / "plugins"
    _install_local_plugin(plugins_dir, "leaf", version="1.0.0")
    host = PluginHost(plugins_dir, tmp_path / "data")
    host.discover()

    def _run(order: list[dict[str, str]]) -> dict[str, Any]:
        return build_acquisition_plan(
            AcquisitionPlanRequest(package_id="root"),
            plugin_host=host,
            candidates=[
                _candidate("root", requires_plugins=order),
                _candidate("mid-a", requires_plugins=[{"id": "leaf", "minimum_version": "1.0.0"}]),
                _candidate("mid-b", requires_plugins=[{"id": "leaf", "minimum_version": "2.0.0"}]),
                _candidate("leaf", version="2.1.0", requires_plugins=[{"id": "leaf-sub", "minimum_version": "1.0.0"}]),
                _candidate("leaf-sub", version="1.0.0"),
            ],
        )

    p1 = _run([
        {"id": "mid-a", "minimum_version": "1.0.0"},
        {"id": "mid-b", "minimum_version": "1.0.0"},
    ])
    p2 = _run([
        {"id": "mid-b", "minimum_version": "1.0.0"},
        {"id": "mid-a", "minimum_version": "1.0.0"},
    ])
    assert p1["install_order"] == p2["install_order"] == ["leaf-sub", "leaf", "mid-a", "mid-b", "root"]
    assert p1["confirmations_required"] == p2["confirmations_required"]
    conf_keys = [(c["package_id"], c["code"]) for c in p1["confirmations_required"]]
    assert len(conf_keys) == len(set(conf_keys))

    # Ambiguous multi-source node with two stricter edges must NOT emit spurious version_conflict
    p_amb = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="root"),
        plugin_host=host,
        candidates=[
            _candidate(
                "root",
                requires_plugins=[
                    {"id": "mid-a", "minimum_version": "1.0.0"},
                    {"id": "mid-b", "minimum_version": "1.0.0"},
                ],
            ),
            _candidate("mid-a", requires_plugins=[{"id": "amb", "minimum_version": "1.0.0"}]),
            _candidate("mid-b", requires_plugins=[{"id": "amb", "minimum_version": "2.0.0"}]),
            _candidate("amb", source_id="official", version="2.0.0"),
            _candidate("amb", source_id="store-b", version="2.1.0"),
        ],
    )
    codes = {b["code"] for b in p_amb["blockers"]}
    assert "manual_choice_required" in codes
    assert "version_conflict" not in codes


def test_f02_b5_downgrade_same_version_and_strict_http_validation(tmp_path: Path) -> None:
    """B5 (P1): downgrade blocked, same version distinguished by overwrite."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    plugins_dir = tmp_path / "plugins"
    _install_local_plugin(plugins_dir, "pkg", version="2.0.0", permissions=["content.read"])
    host = PluginHost(plugins_dir, tmp_path / "data")
    host.discover()

    down = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="pkg"),
        plugin_host=host,
        candidates=[_candidate("pkg", version="1.5.0", permissions=["content.read"])],
    )
    assert down["can_proceed"] is False
    assert down["steps"][0]["action"] == "downgrade"
    assert any(b["code"] == "downgrade_blocked" for b in down["blockers"])

    same = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="pkg", overwrite=False),
        plugin_host=host,
        candidates=[_candidate("pkg", version="2.0.0", permissions=["content.read"])],
    )
    assert same["can_proceed"] is True
    assert same["steps"][0]["action"] == "already_satisfied"

    reinstall_called: list[str] = []
    reinstall = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="pkg", overwrite=True),
        plugin_host=host,
        candidates=[_candidate("pkg", version="2.0.0", permissions=["content.read"])],
        impact_preview=lambda pid: (reinstall_called.append(pid) or {"ok": True, "allowed": True, "impact_fingerprint": "sha256:x"}),
    )
    assert reinstall["can_proceed"] is True
    assert reinstall["steps"][0]["action"] == "reinstall"
    assert reinstall_called == ["pkg"]


@pytest.mark.asyncio
async def test_f02_b5_http_owner_auth_and_strict_body_validation() -> None:
    """B5 (P1): route rejects share/seat callers with 403 and invalid field types with 400."""
    async def _plan_acquisition(body: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "target_package_id": body["package_id"]}

    @web.middleware
    async def _auth_mw(request: web.Request, handler: Any) -> web.Response:
        if request.headers.get("X-Test-Owner") == "1":
            request["owner_authenticated"] = True
        return await handler(request)

    app = web.Application(middlewares=[_auth_mw])
    app["api"] = SimpleNamespace(plan_module_acquisition=_plan_acquisition)
    register_modules(app)

    async with TestClient(TestServer(app)) as client:
        denied = await client.post(
            "/api/modules/acquisition-plan?user=player",
            json={"package_id": "harbor-pack"},
        )
        assert denied.status == 403

        denied_unauth = await client.post(
            "/api/modules/acquisition-plan",
            json={"package_id": "harbor-pack"},
        )
        assert denied_unauth.status == 403

        bad_overwrite = await client.post(
            "/api/modules/acquisition-plan",
            headers={"X-Test-Owner": "1"},
            json={"package_id": "harbor-pack", "overwrite": "false"},
        )
        assert bad_overwrite.status == 400

        bad_choices = await client.post(
            "/api/modules/acquisition-plan",
            headers={"X-Test-Owner": "1"},
            json={"package_id": "harbor-pack", "source_choices": ["store-a"]},
        )
        assert bad_choices.status == 400


def test_f02_b6_unsupported_runtime_type_change_and_ruleset_requirements(tmp_path: Path) -> None:
    """B6 (P1): blocks unsupported-runtime, flags plugin_type change, enforces requires.rulesets."""
    AcquisitionPlanRequest, build_acquisition_plan = _import_plan_service()
    plugins_dir = tmp_path / "plugins"
    _install_local_plugin(plugins_dir, "morph-pack", version="1.0.0", plugin_type="content-pack")
    host = PluginHost(plugins_dir, tmp_path / "data")
    host.discover()

    plan_unsup = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="alien-pack"),
        plugin_host=host,
        candidates=[_candidate("alien-pack", plugin_type="unknown-future-type")],
    )
    assert plan_unsup["can_proceed"] is False
    assert any(b["code"] == "unsupported_runtime" for b in plan_unsup["blockers"])

    plan_morph = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="morph-pack"),
        plugin_host=host,
        candidates=[_candidate("morph-pack", version="2.0.0", plugin_type="theme-pack")],
    )
    assert plan_morph["steps"][0]["installed_plugin_type"] == "content-pack"
    assert plan_morph["steps"][0]["plugin_type"] == "theme-pack"
    assert any(c["code"] == "confirm_plugin_type_change" for c in plan_morph["confirmations_required"])

    req_candidate = _candidate("rule-bound")
    req_candidate["manifest"]["requires"] = {
        "rulesets": [
            {"id": "community:missing-rt", "minimum_version": 1},
            {"id": "core:alpha", "minimum_version": 3},
        ]
    }
    plan_rt = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="rule-bound"),
        plugin_host=host,
        candidates=[req_candidate],
        installed_ruleset_versions={"core:alpha": 1},
    )
    assert plan_rt["can_proceed"] is False
    rt_codes = {b["code"] for b in plan_rt["blockers"]}
    assert "missing_ruleset_runtime" in rt_codes
    assert "incompatible_ruleset_runtime" in rt_codes
