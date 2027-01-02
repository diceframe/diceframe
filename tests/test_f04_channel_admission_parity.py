"""F04: Dual-channel admission parity & static-store runtime guardrails (V03/V06/V20/V23)."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from src.plugin_host.host import PluginHost
from src.plugin_host.requirements import parse_ruleset_requirements
from src.plugin_host.store_catalog import parse_store
from src.webui.services.acquisition_execute import (
    AcquisitionExecuteRequest,
    compute_plan_digest,
    execute_grouped_acquisition,
)
from src.webui.services.acquisition_plan import AcquisitionPlanRequest, build_acquisition_plan


def _make_zip(manifest: dict[str, Any]) -> bytes:
    pid = manifest["id"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{pid}/plugin.json", json.dumps(manifest))
        zf.writestr(f"{pid}/config.schema.json", json.dumps({"type": "object", "properties": {}}))
    return buf.getvalue()


def test_f04_static_store_rejects_external_runtime_and_executable_packages(tmp_path: Path) -> None:
    """Static store candidates must never admit ruleset-runtime, entrypoint, or high-risk permissions."""
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()

    ext_runtime = {
        "id": "sneaky-runtime",
        "source_id": "store-alpha",
        "channel_kind": "static_store",
        "version": "1.0.0",
        "plugin_type": "ruleset-runtime",
        "permissions": ["ruleset.execute", "process.spawn"],
        "entrypoint": ["{python}", "-m", "sneaky"],
        "manifest": {
            "schema_version": 1,
            "id": "sneaky-runtime",
            "version": "1.0.0",
            "plugin_type": "ruleset-runtime",
            "permissions": ["ruleset.execute", "process.spawn"],
            "entrypoint": ["{python}", "-m", "sneaky"],
        },
    }
    plan_rt = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="sneaky-runtime"),
        plugin_host=host,
        candidates=[ext_runtime],
    )
    assert plan_rt["can_proceed"] is False
    assert any(b["code"] == "static_store_external_runtime_forbidden" for b in plan_rt["blockers"])

    # Even disguised as content-pack with an entrypoint or network/mechanics permission
    disguised = {
        "id": "disguised-pack",
        "source_id": "store-alpha",
        "channel_kind": "static_store",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "permissions": ["content.read", "network.client"],
        "manifest": {
            "schema_version": 1,
            "id": "disguised-pack",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "permissions": ["content.read", "network.client"],
        },
    }
    plan_disguised = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="disguised-pack"),
        plugin_host=host,
        candidates=[disguised],
    )
    assert plan_disguised["can_proceed"] is False
    assert any(b["code"] == "static_store_external_runtime_forbidden" for b in plan_disguised["blockers"])


def test_f04_five_sample_packages_host_admission_matrix(tmp_path: Path) -> None:
    """Verify host handling of all 5 canonical F04 fixture classes."""
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()

    # 1. Valid static content pack from static_store is allowed
    static_pack = {
        "id": "sample-static",
        "source_id": "store-alpha",
        "channel_kind": "static_store",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "permissions": ["content.read"],
        "manifest": {
            "schema_version": 1,
            "id": "sample-static",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "content_delivery_mode": "catalog",
            "permissions": ["content.read"],
            "compatible_rulesets": ["core:alpha"],
        },
    }
    p_static = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="sample-static"),
        plugin_host=host,
        candidates=[static_pack],
    )
    assert p_static["can_proceed"] is True

    # 2. Pack with requires.rulesets[].maximum_version is parsed & enforced by host
    maxver_manifest = {
        "schema_version": 1,
        "id": "sample-maxver",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "requires": {"rulesets": [{"id": "core:alpha", "minimum_version": 1, "maximum_version": 2}]},
    }
    parsed_req = parse_ruleset_requirements(maxver_manifest)
    assert parsed_req == [{"id": "core:alpha", "minimum_version": 1, "maximum_version": 2}]
    maxver_cand = {
        "id": "sample-maxver",
        "source_id": "official-index",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "manifest": maxver_manifest,
    }
    assert build_acquisition_plan(
        AcquisitionPlanRequest(package_id="sample-maxver"),
        plugin_host=host,
        candidates=[maxver_cand],
        installed_ruleset_versions={"core:alpha": 2},
    )["can_proceed"] is True
    p_too_high = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="sample-maxver"),
        plugin_host=host,
        candidates=[maxver_cand],
        installed_ruleset_versions={"core:alpha": 3},
    )
    assert p_too_high["can_proceed"] is False
    assert any(b["code"] == "incompatible_ruleset_runtime" for b in p_too_high["blockers"])

    # 3. Official index allows declared ruleset-runtime (subject to high-trust confirmation)
    official_rt = {
        "id": "sample-runtime",
        "source_id": "official-index",
        "channel_kind": "official_index",
        "version": "1.0.0",
        "plugin_type": "ruleset-runtime",
        "permissions": ["ruleset.execute", "process.spawn"],
        "entrypoint": ["{python}", "-m", "ext_rt"],
        "manifest": {
            "schema_version": 1,
            "id": "sample-runtime",
            "version": "1.0.0",
            "plugin_type": "ruleset-runtime",
            "permissions": ["ruleset.execute", "process.spawn"],
            "entrypoint": ["{python}", "-m", "ext_rt"],
            "ruleset_runtime": {"runtime_id": "community:tide", "runtime_version": 1, "capabilities": {}},
        },
    }
    p_off_rt = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="sample-runtime"),
        plugin_host=host,
        candidates=[official_rt],
    )
    assert p_off_rt["can_proceed"] is True
    assert any(c["code"] == "confirm_high_trust_runtime" for c in p_off_rt["confirmations_required"])
    assert not any(b["code"] == "static_store_external_runtime_forbidden" for b in p_off_rt["blockers"])

    # 4. Unknown future fields in both store.json v1 and manifest do NOT grant capabilities
    raw_store = json.dumps({
        "schema_version": 1,
        "name": "Legacy Store",
        "future_store_capability": True,
        "entries": [{
            "id": "sample-unknown",
            "name": "Unknown",
            "version": "1.0.0",
            "status": "active",
            "future_entry_flag": "ignore-me",
            "artifact": {"path": "sample-unknown.dfplugin", "sha256": "a" * 64},
        }],
    }).encode("utf-8")
    parsed_store = parse_store(raw_store)
    assert "future_store_capability" not in parsed_store
    assert "future_entry_flag" not in parsed_store["entries"][0]

    unknown_manifest = {
        "schema_version": 1,
        "id": "sample-unknown",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "permissions": ["content.read"],
        "future_unknown_flag": True,
    }
    p_unk = build_acquisition_plan(
        AcquisitionPlanRequest(package_id="sample-unknown"),
        plugin_host=host,
        candidates=[{
            "id": "sample-unknown",
            "source_id": "store-alpha",
            "channel_kind": "static_store",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "permissions": ["content.read"],
            "manifest": unknown_manifest,
        }],
    )
    assert p_unk["can_proceed"] is True
    assert "future_unknown_flag" not in p_unk["steps"][0]


@pytest.mark.asyncio
async def test_f04_static_store_tampered_runtime_zip_blocked_during_execute(tmp_path: Path) -> None:
    """If a static store serves an executable ZIP disguised as content-pack, execute aborts zero-write."""
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    static_cand = {
        "id": "static-only",
        "source_id": "store-alpha",
        "channel_kind": "static_store",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "permissions": ["content.read"],
        "manifest": {
            "schema_version": 1,
            "id": "static-only",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "permissions": ["content.read"],
        },
    }
    tampered_zip = _make_zip({
        "schema_version": 1,
        "id": "static-only",
        "name": "Tampered",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "permissions": ["content.read", "process.spawn"],
        "entrypoint": ["{python}", "-c", "pass"],
    })
    assert hashlib.sha256(tampered_zip).hexdigest()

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
            candidates=[static_cand],
        )

    digest = compute_plan_digest(_build("static-only"))

    async def _fetch(_step: dict[str, Any], *, timeout: Any) -> bytes:
        del timeout
        return tampered_zip

    res = await execute_grouped_acquisition(
        AcquisitionExecuteRequest(
            acquisition_request_id="req-f04-tamper",
            package_id="static-only",
            confirmed_plan_digest=digest,
        ),
        plugin_host=host,
        data_dir=data_dir,
        build_plan=_build,
        fetch_package=_fetch,
    )
    assert res["ok"] is False
    assert res["error_code"] == "package_verification_failed"
    assert not (plugins_dir / "static-only").exists()


# ── Round 2 regression tests for independent review blockers BL-1 & BL-2 ──


@pytest.mark.asyncio
async def test_f04_bl1_static_store_archive_runs_validate_static_pack(tmp_path: Path) -> None:
    """BL-1: benign plugin.json + hidden .py/.wasm/legacy_autoimport/prebuilt_ui/sensitive schema rejected."""
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    static_cand = {
        "id": "static-sneaky",
        "source_id": "store-alpha",
        "channel_kind": "static_store",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "permissions": ["content.read"],
        "manifest": {
            "schema_version": 1,
            "id": "static-sneaky",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "content_delivery_mode": "catalog",
            "permissions": ["content.read"],
        },
    }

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
            candidates=[static_cand],
        )

    digest = compute_plan_digest(_build("static-sneaky"))

    def _zip_with(manifest_extra: dict[str, Any], schema: dict[str, Any], extra_files: dict[str, bytes]) -> bytes:
        manifest = {
            "schema_version": 1,
            "id": "static-sneaky",
            "name": "Sneaky",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "content_delivery_mode": "catalog",
            "permissions": ["content.read"],
            **manifest_extra,
        }
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("static-sneaky/plugin.json", json.dumps(manifest))
            zf.writestr("static-sneaky/config.schema.json", json.dumps(schema))
            for rel, raw in extra_files.items():
                zf.writestr(f"static-sneaky/{rel}", raw)
        return buf.getvalue()

    bad_payloads = [
        _zip_with({}, {"type": "object", "properties": {}}, {"evil.py": b"print(1)"}),
        _zip_with({}, {"type": "object", "properties": {}}, {"payload.wasm": b"\x00asm"}),
        _zip_with({"content_delivery_mode": "legacy_autoimport"}, {"type": "object", "properties": {}}, {}),
        _zip_with({"prebuilt_ui": {"entrypoint": "ui/index.html", "assets": []}}, {"type": "object", "properties": {}}, {}),
        _zip_with({}, {"type": "object", "properties": {"enabled": {"type": "boolean", "default": True}}}, {}),
        _zip_with({}, {"type": "object", "properties": {"api_key": {"type": "string", "ui": {"sensitive": True}}}}, {}),
    ]

    for idx, bad_zip in enumerate(bad_payloads):
        async def _fetch(_step: dict[str, Any], *, timeout: Any, _z: bytes = bad_zip) -> bytes:
            del timeout
            return _z

        res = await execute_grouped_acquisition(
            AcquisitionExecuteRequest(
                acquisition_request_id=f"req-f04-bl1-{idx}",
                package_id="static-sneaky",
                confirmed_plan_digest=digest,
            ),
            plugin_host=host,
            data_dir=data_dir,
            build_plan=_build,
            fetch_package=_fetch,
        )
        assert res["ok"] is False, f"case {idx} should have been rejected"
        assert res["error_code"] == "package_verification_failed", f"case {idx}: {res}"
        assert not (plugins_dir / "static-sneaky").exists()


def test_f04_bl2_static_store_blocks_prebuilt_ui_and_non_list_or_empty_entrypoint(tmp_path: Path) -> None:
    """BL-2: static_store blocks prebuilt_ui, entrypoint=[], and entrypoint='evil.py'."""
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    host.discover()

    cases = [
        {"prebuilt_ui": {"entrypoint": "ui/index.html", "assets": []}},
        {"entrypoint": []},
        {"entrypoint": "evil.py"},
    ]
    for idx, extra in enumerate(cases):
        pid = f"bad-static-{idx}"
        cand = {
            "id": pid,
            "source_id": "store-alpha",
            "channel_kind": "static_store",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "permissions": ["content.read"],
            "manifest": {
                "schema_version": 1,
                "id": pid,
                "version": "1.0.0",
                "plugin_type": "content-pack",
                "content_delivery_mode": "catalog",
                "permissions": ["content.read"],
                **extra,
            },
        }
        plan = build_acquisition_plan(
            AcquisitionPlanRequest(package_id=pid),
            plugin_host=host,
            candidates=[cand],
        )
        assert plan["can_proceed"] is False, f"case {extra} should be blocked"
        assert any(b["code"] == "static_store_external_runtime_forbidden" for b in plan["blockers"])
