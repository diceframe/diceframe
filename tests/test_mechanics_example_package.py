"""Static checks for the synthetic ``mechanics-demo`` example pack (L3c2)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.plugin_host.contributions import (
    declared_trust_tier,
    has_explicit_mechanics,
    validate_manifest_contributions,
)
from src.plugin_host.mechanics.runtime import wasmtime_available
from src.plugin_host.policy import (
    contribution_permission_blockers,
    plugin_risk_level,
    plugin_update_policy,
)
from src.webui.services.module_validation import validate_module_package

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "plugins" / "examples" / "mechanics-demo"
PLUGIN_ID = "mechanics-demo"
CONTRIBUTION_ID = "demo-mechanics"
HAVE_WASMTIME = wasmtime_available()
requires_wasmtime = pytest.mark.skipif(
    not HAVE_WASMTIME, reason="optional wasmtime dependency is not installed",
)


def _manifest() -> dict:
    return json.loads((PACK / "plugin.json").read_text(encoding="utf-8"))


def _mechanics_entry(manifest: dict | None = None) -> dict:
    manifest = manifest if manifest is not None else _manifest()
    entries = [
        item for item in manifest["declared_contributions"]
        if isinstance(item, dict) and item.get("kind") == "mechanics"
    ]
    assert len(entries) == 1
    return entries[0]


def test_example_manifest_declares_one_mechanics_contribution() -> None:
    manifest = _manifest()
    assert manifest["id"] == PLUGIN_ID
    assert manifest["plugin_type"] == "content-pack"
    assert manifest["config_schema"] == "config.schema.json"
    assert manifest["permissions"] == ["mechanics.execute"]
    entry = _mechanics_entry(manifest)
    assert entry["contribution_id"] == CONTRIBUTION_ID
    assert entry["entry"] == "mechanics/demo.wasm"
    assert entry["api_version"] == 1
    assert entry["hooks"] == ["derive", "available_actions", "resolve", "on_event"]
    assert entry["capabilities"] == ["rng", "state"]
    assert entry["state_schema_version"] == 1
    assert entry["limits"] == {"fuel_per_call": 1_000_000, "timeout_ms": 250}


def test_example_pack_passes_structure_validation_and_sandbox_policy() -> None:
    manifest = _manifest()
    validation = validate_manifest_contributions(manifest, directory=PACK)
    assert validation.blockers == ()
    assert contribution_permission_blockers(manifest) == ()
    assert has_explicit_mechanics(manifest)
    assert declared_trust_tier(manifest) == "sandbox"
    assert plugin_risk_level(manifest) == "sandbox"
    assert plugin_update_policy(manifest) == "notify"
    module_validation = validate_module_package(
        manifest, directory=PACK, require_content_pack=True,
    )
    assert module_validation.blockers == ()
    config_schema = json.loads((PACK / "config.schema.json").read_text(encoding="utf-8"))
    enabled = config_schema["properties"]["enabled"]
    assert enabled["type"] == "boolean"
    assert enabled["default"] is False


def test_manifest_sha256_matches_the_committed_guest_bytes() -> None:
    entry = _mechanics_entry()
    wasm = (PACK / entry["entry"]).read_bytes()
    assert wasm.startswith(b"\x00asm")
    assert entry["sha256"] == "sha256:" + hashlib.sha256(wasm).hexdigest()
    wat = (PACK / "mechanics" / "src" / "demo.wat").read_text(encoding="utf-8")
    assert "(export \"df_dispatch\")" in wat
    assert "(export \"df_free\")" in wat
    for hook in ("derive", "available_actions", "resolve", "on_event"):
        assert hook in wat


@requires_wasmtime
def test_build_script_reproduces_the_committed_wasm_and_digest() -> None:
    build_script = PACK / "mechanics" / "build.py"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(ROOT / "src"), str(ROOT)] + [item for item in env.get("PYTHONPATH", "").split(os.pathsep) if item]
    )
    result = subprocess.run(
        [sys.executable, str(build_script)],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    entry = _mechanics_entry()
    assert entry["sha256"] in result.stdout
