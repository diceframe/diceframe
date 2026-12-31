"""T02 PR-2: D&D legacy import adapter and shared dispatch entry.

The adapter wraps the existing Plan v1 pipeline; the CLI and the in-product
importer both resolve ``runtime/profile`` through the same neutral dispatch
entry.  Unknown runtime/profile/version must fail closed.
"""

from __future__ import annotations

import json
import time

import pytest

from df_import_fixture import sample_plan
from src.content_modules.import_profiles import (
    DEFAULT_REGISTRY,
    ImportProfileError,
    PlanIdentity,
    list_import_descriptors,
    resolve_plan_adapter,
)
from src.rulesets.dnd2024.import_adapter import (
    ADAPTER,
    PLAN_VERSIONS,
    PROFILE_ID,
    RUNTIME_ID,
    TACTICAL_PLAN_VERSIONS,
    TACTICAL_PROFILE_ID,
    Dnd2024ImportAdapter,
    Dnd2024LegacyImportAdapter,
)
from tools.df_import import cli
from tools.df_import.dispatch import resolve_import_adapter
from tools.df_import.plan import check_plan, normalize_plan


def _write_plan(path, plan) -> None:
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")


def _unknown_runtime(plan) -> None:
    plan["module"]["runtime"] = "core:unknown"


def _missing_runtime(plan) -> None:
    plan["module"].pop("runtime")


def _unknown_profile(plan) -> None:
    # "tactical" is a real registered profile now; use an unregistered id here.
    plan["profile"] = "unknown-profile"


def _unsupported_version(plan) -> None:
    plan["plan_version"] = 2


def test_dnd2024_package_registers_legacy_and_tactical_profiles() -> None:
    descriptors = list_import_descriptors(RUNTIME_ID)
    assert [
        (item.runtime, item.profile, item.status, item.plan_versions)
        for item in descriptors
    ] == [
        (RUNTIME_ID, PROFILE_ID, "legacy", PLAN_VERSIONS),
        (RUNTIME_ID, TACTICAL_PROFILE_ID, "current", TACTICAL_PLAN_VERSIONS),
    ]
    identity, adapter = resolve_plan_adapter(
        {"plan_version": 1, "module": {"runtime": RUNTIME_ID}}, DEFAULT_REGISTRY,
    )
    assert identity == PlanIdentity(RUNTIME_ID, PROFILE_ID, 1)
    assert adapter is ADAPTER


def test_dispatch_resolves_legacy_identity_for_v1_plan() -> None:
    identity, adapter = resolve_import_adapter(sample_plan())
    assert identity == PlanIdentity(RUNTIME_ID, PROFILE_ID, 1)
    assert isinstance(adapter, Dnd2024ImportAdapter)
    assert adapter.runtime == RUNTIME_ID


def test_adapter_wraps_legacy_pipeline() -> None:
    plan = sample_plan()
    assert ADAPTER.validate_plan(plan) == check_plan(plan)
    assert ADAPTER.normalize_plan(plan) == normalize_plan(plan)

    template = ADAPTER.plan_template(PROFILE_ID, 1)
    assert template["plan_version"] == 1
    assert template["module"]["runtime"] == RUNTIME_ID

    constraints = ADAPTER.field_constraints(PROFILE_ID, 1)
    assert constraints["runtime"] == RUNTIME_ID
    assert constraints["profile"] == PROFILE_ID

    policy = ADAPTER.default_policy(PROFILE_ID, 1)
    assert policy["catalog_kinds"] == ("monsters", "encounters", "npcs")
    assert "scene_ref" in policy["unsupported_references"]

    with pytest.raises(ImportProfileError) as caught:
        ADAPTER.plan_template("modern", 1)
    assert caught.value.code == "profile_not_registered"
    assert caught.value.path == "profile"
    with pytest.raises(ImportProfileError) as caught:
        ADAPTER.plan_template(PROFILE_ID, 2)
    assert caught.value.code == "profile_version_unsupported"


@pytest.mark.parametrize(
    ("mutate", "code", "path"),
    [
        (_unknown_runtime, "runtime_not_registered", "runtime"),
        (_missing_runtime, "plan_identity_invalid", "runtime"),
        (_unknown_profile, "profile_not_registered", "profile"),
        (_unsupported_version, "profile_version_unsupported", "plan_version"),
    ],
    ids=["unknown-runtime", "missing-runtime", "unknown-profile", "unsupported-version"],
)
def test_cli_plan_check_fails_closed_on_unregistered_identity(
    tmp_path, capsys, mutate, code, path,
) -> None:
    plan = sample_plan()
    mutate(plan)
    plan_path = tmp_path / "plan.json"
    _write_plan(plan_path, plan)
    normalized = tmp_path / "normalized.json"

    exit_code = cli.main(["plan-check", str(plan_path), "--out", str(normalized)])
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["error"] == code
    assert payload["issues"][0]["code"] == code
    assert payload["issues"][0]["path"] == path
    assert payload["issues"][0]["severity"] == "blocker"
    assert not normalized.exists()


def test_cli_pipeline_commands_fail_closed_for_unregistered_runtime(tmp_path, capsys) -> None:
    plan = sample_plan()
    plan["module"]["runtime"] = "core:unknown"
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    plan_path = run_dir / "plan.json"
    _write_plan(plan_path, plan)

    for argv in (
        ["build", str(plan_path), "--out", str(tmp_path / "out")],
        ["doctor", str(run_dir), "--no-smoke"],
        ["smoke", str(run_dir)],
    ):
        exit_code = cli.main(argv)
        payload = json.loads(capsys.readouterr().out)
        assert exit_code == 1, argv
        assert payload["error"] == "runtime_not_registered", argv
        assert payload["issues"][0]["path"] == "runtime"


def test_cli_build_goes_through_resolved_adapter(tmp_path, capsys, monkeypatch) -> None:
    calls: dict = {}

    def fake_build(self, plan, out_dir, *, source_root=None):
        calls.update({
            "runtime": self.runtime,
            "plan_version": plan["plan_version"],
            "source_root": source_root,
        })
        return {"ok": True, "out_dir": str(out_dir)}

    monkeypatch.setattr(Dnd2024LegacyImportAdapter, "build", fake_build)
    plan_path = tmp_path / "plan.json"
    _write_plan(plan_path, sample_plan())

    exit_code = cli.main(["build", str(plan_path), "--out", str(tmp_path / "out")])
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert calls == {
        "runtime": RUNTIME_ID,
        "plan_version": 1,
        "source_root": str(plan_path.resolve().parent),
    }
    assert payload["ok"] is True


def test_importer_reports_unregistered_runtime_as_needs_fix(tmp_path) -> None:
    from src.webui.services.adventure_importer import AdventureImporterManager

    plan = sample_plan()
    plan["module"]["runtime"] = "core:unknown"
    manager = AdventureImporterManager(tmp_path / "data")
    submitted = manager.submit(json.dumps(plan).encode("utf-8"))

    current = None
    for _ in range(100):
        current = manager.get(submitted["job_id"])
        assert current is not None
        if current["status"] in {"needs_fix", "failed", "succeeded"}:
            break
        time.sleep(0.05)

    assert current is not None
    assert current["status"] == "needs_fix"
    assert current["stage"] == "validating"
    assert "runtime_not_registered" in current["codes"]
    assert current["issues"][0]["path"] == "runtime"
    assert manager.package_path(submitted["job_id"]) is None
