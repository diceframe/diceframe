"""Contract v1 draft conformance suite: independent runner + reference pack."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import zipfile

import pytest

from src.plugin_host.host import PluginHost
from src.plugin_host.requirements import parse_ruleset_runtime_declaration
from src.rulesets.plugin_runtime_source import PluginRulesetRuntimeSource
from src.rulesets.registry import RulesetRuntimeRegistry

ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE_DIR = ROOT / "tools" / "ruleset_conformance"
RUNNER = CONFORMANCE_DIR / "runner.py"
REFERENCE_PACK = CONFORMANCE_DIR / "reference_pack"


def _run_runner(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(RUNNER), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def test_reference_pack_manifest_declares_contract_version():
    manifest = json.loads((REFERENCE_PACK / "plugin.json").read_text(encoding="utf-8"))
    declaration = parse_ruleset_runtime_declaration(manifest)
    assert declaration["runtime_id"] == "reference:minimal"
    assert declaration["contract_version"] == 1
    assert declaration["capabilities"]["versioned_state"] is True


def test_reference_pack_passes_conformance_suite():
    completed = _run_runner("--manifest", str(REFERENCE_PACK / "plugin.json"), "--json")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report["ok"] is True
    assert report["failed"] == 0
    assert report["passed"] >= 10
    by_id = {item["id"]: item for item in report["checks"]}
    assert by_id["protocol.describe_experience"]["status"] == "passed"
    assert by_id["identity.game_binding"]["status"] == "passed"
    assert by_id["intent.event_batch_lifecycle"]["status"] == "passed"
    assert by_id["determinism.restart"]["status"] == "passed"
    # Undeclared optional capabilities are reported as skipped, never passed.
    assert by_id["capabilities.narrative_checks"]["status"] == "skipped"
    assert by_id["capabilities.automatic_intents"]["status"] == "skipped"
    assert by_id["capabilities.intent_result_projection"]["status"] == "passed"


def test_conformance_reports_identity_mismatch(tmp_path):
    pack = tmp_path / "broken_pack"
    shutil.copytree(REFERENCE_PACK, pack)
    server = pack / "runtime" / "server.py"
    text = server.read_text(encoding="utf-8")
    patched = text.replace('"runtime_id": RUNTIME_ID,', '"runtime_id": "wrong:runtime",', 1)
    assert patched != text
    server.write_text(patched, encoding="utf-8")

    completed = _run_runner("--manifest", str(pack / "plugin.json"), "--json")
    assert completed.returncode == 1, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report["ok"] is False
    failed = {item["id"]: item for item in report["checks"] if item["status"] == "failed"}
    assert "identity.game_binding" in failed
    assert "does not match manifest" in failed["identity.game_binding"]["detail"]


def test_conformance_reports_crashing_runtime_as_failure(tmp_path):
    crash = tmp_path / "crash.py"
    crash.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    command = shlex.join([sys.executable, str(crash)])

    completed = _run_runner("--command", command, "--json")
    assert completed.returncode == 1, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report["ok"] is False
    assert report["failed"] > 0
    first = report["checks"][0]
    assert first["status"] == "failed"
    assert "exited before answering" in first["detail"]


def test_conformance_tooling_is_stdlib_only():
    allowed = set(sys.stdlib_module_names) | {"__future__"}
    for path in sorted(CONFORMANCE_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                root = name.split(".")[0]
                assert root in allowed, f"{path.relative_to(ROOT)} imports non-stdlib module {name!r}"


@pytest.mark.asyncio
async def test_reference_pack_installs_and_registers_as_real_plugin(tmp_path):
    package_root = tmp_path / "pkgroot"
    package_dir = package_root / "reference-minimal-runtime"
    shutil.copytree(REFERENCE_PACK, package_dir)
    zip_path = tmp_path / "reference-minimal-runtime.dfplugin"
    with zipfile.ZipFile(zip_path, "w") as archive:
        for path in sorted(package_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(package_root))

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    registry = RulesetRuntimeRegistry([])
    source = PluginRulesetRuntimeSource(registry)
    host.set_ruleset_runtime_listener(lambda: source.sync(host))
    try:
        detail = await host.install_from_zip(zip_path.read_bytes())
        assert detail["id"] == "reference-minimal-runtime"
        await host.start("reference-minimal-runtime", require_enabled=False)
        runtime = registry.get("reference:minimal", minimum_version=1)
        assert runtime.contract_version == 1
        binding = runtime.game_binding({"rule_id": "reference_minimal"}, "en")
        assert binding["runtime_id"] == "reference:minimal"
        assert binding["contract_version"] == 1
        sheet = runtime.finalize_character({}, {"name": "Hero", "attributes": {"mig": 10, "wlp": 8}})
        assert sheet["finalized"] is True
        assert sheet["max_hp"] == 55
    finally:
        source.close()
