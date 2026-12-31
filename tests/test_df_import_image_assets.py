"""T04 PR-1: packaged image assets in df-import builds.

Covers the manifest registration, safe path / content checks and the package
digest guarantee (changing only image bytes changes the package digest).
"""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from df_import_fixture import sample_plan
from tools.df_import.build import build, packaged_assets, validate_packaged_image
from tools.df_import.doctor import doctor, package_digest
from tools.df_import.plan import PlanError, check_plan


def _image_bytes(size: tuple[int, int] = (640, 360), color: str = "navy", fmt: str = "PNG") -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, color).save(output, format=fmt)
    return output.getvalue()


def packaged_plan() -> dict:
    plan = sample_plan()
    plan["media"]["assets"] = [
        {
            "asset_id": "p01_1",
            "source_page": 1,
            "kind": "illustration",
            "handling": "packaged",
            "path": "media/p01_1.png",
            "role": "scene_image",
        },
        {
            "asset_id": "p02_1",
            "source_page": 2,
            "kind": "illustration",
            "handling": "packaged",
            "path": "media/p02_1.png",
            "role": "portrait",
        },
    ]
    return plan


def write_run(tmp_path: Path, plan: dict | None = None) -> tuple[Path, dict]:
    plan = copy.deepcopy(plan) if plan is not None else packaged_plan()
    run_dir = tmp_path / "run"
    media = run_dir / "media"
    media.mkdir(parents=True, exist_ok=True)
    (media / "p01_1.png").write_bytes(_image_bytes())
    (media / "p02_1.png").write_bytes(_image_bytes((256, 256), "teal"))
    return run_dir, plan


def build_packaged(tmp_path: Path, plan: dict | None = None) -> tuple[Path, Path, dict]:
    run_dir, plan = write_run(tmp_path, plan)
    build_dir = tmp_path / "build" / str(plan["module"]["plugin_id"])
    build(plan, build_dir, source_root=run_dir)
    return run_dir, build_dir, plan


def _codes(report: dict) -> set[str]:
    return {item["code"] for item in report["issues"]}


def _paths(report: dict, code: str) -> set[str]:
    return {item["path"] for item in report["issues"] if item["code"] == code}


def test_build_packages_declared_media_assets_and_doctor_passes(tmp_path) -> None:
    run_dir, build_dir, plan = build_packaged(tmp_path)

    scene = build_dir / "assets" / "scenes" / "p01_1.png"
    portrait = build_dir / "assets" / "portraits" / "p02_1.png"
    assert scene.read_bytes() == (run_dir / "media" / "p01_1.png").read_bytes()
    assert portrait.read_bytes() == (run_dir / "media" / "p02_1.png").read_bytes()

    manifest = json.loads((build_dir / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["contributes"]["scene_images"] == ["assets/scenes/*"]
    assert manifest["contributes"]["portraits"] == ["assets/portraits/*"]
    assert "content.scene-image" in manifest["capabilities"]
    world = json.loads((build_dir / "content" / "worlds" / "demo_isle.json").read_text(encoding="utf-8"))
    assert world["scene_image"] == {"kind": "asset", "path": "assets/scenes/p01_1.png"}
    assert "scene_images" not in world

    report = doctor(
        plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False,
    )
    assert report["ok"] is True, report["issues"]
    assert report["issues"] == []
    assert report["checks"]["media"] is True
    assert report["checks"]["packaged_assets"] is True


def test_built_package_registers_image_assets_and_exposes_scene_reference(tmp_path) -> None:
    from scripts.validate_content_module import validate_module
    from src.plugin_host.host import PluginHost

    _, build_dir, plan = build_packaged(tmp_path)
    report = validate_module(build_dir)
    assert report["ok"] is True, report["errors"]

    plugin_id = str(plan["module"]["plugin_id"])
    data_dir = tmp_path / "host-data"
    config_dir = data_dir / plugin_id
    config_dir.mkdir(parents=True)
    (config_dir / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(build_dir.parent, data_dir)
    host.discover()
    kinds = {item.kind for item in host.contributions.list()}
    assert {"scene_image_asset", "portrait_asset"} <= kinds
    world = host.load_world_template("demo_isle")
    assert world["scene_image"] == {
        "kind": "plugin",
        "plugin_id": plugin_id,
        "path": "assets/scenes/p01_1.png",
    }
    assert host.public_asset_path(plugin_id, "assets/portraits/p02_1.png").is_file()
    with pytest.raises(KeyError):
        host.public_asset_path(plugin_id, "assets/scenes/not_declared.png")


def test_only_image_bytes_change_changes_package_digest(tmp_path) -> None:
    run_dir, build_dir, plan = build_packaged(tmp_path)
    first_doctor = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert first_doctor["ok"] is True
    first_digest = package_digest(build_dir)

    # Same dimensions/format, different pixels: only the image bytes change.
    (run_dir / "media" / "p01_1.png").write_bytes(_image_bytes(color="crimson"))
    build(plan, build_dir, source_root=run_dir)
    second_digest = package_digest(build_dir)
    assert second_digest != first_digest

    second_doctor = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert second_doctor["ok"] is True, second_doctor["issues"]
    assert second_doctor["package_digest"] == second_digest


def test_multiple_scene_images_are_written_as_ordered_pool(tmp_path) -> None:
    plan = packaged_plan()
    plan["media"]["assets"].append({
        "asset_id": "p01_2",
        "source_page": 3,
        "kind": "illustration",
        "handling": "packaged",
        "path": "media/p01_2.png",
        "role": "scene_image",
    })
    run_dir, plan = write_run(tmp_path, plan)
    (run_dir / "media" / "p01_2.png").write_bytes(_image_bytes(color="olive"))
    build_dir = tmp_path / "build" / str(plan["module"]["plugin_id"])
    build(plan, build_dir, source_root=run_dir)
    world = json.loads((build_dir / "content" / "worlds" / "demo_isle.json").read_text(encoding="utf-8"))
    refs = [
        {"kind": "asset", "path": "assets/scenes/p01_1.png"},
        {"kind": "asset", "path": "assets/scenes/p01_2.png"},
    ]
    assert world["scene_image"] == refs[0]
    assert world["scene_images"] == refs
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]


def test_unpacked_media_still_stays_out_of_the_package(tmp_path) -> None:
    plan = packaged_plan()
    plan["media"]["assets"].append({
        "asset_id": "p03_1",
        "source_page": 3,
        "kind": "map",
        "handling": "reference_only",
        "path": "media/p03_1.png",
    })
    run_dir, build_dir, plan = build_packaged(tmp_path, plan)
    assert not (build_dir / "assets" / "scenes" / "p03_1.png").exists()
    assert [spec["asset_id"] for spec in packaged_assets(plan)] == ["p01_1", "p02_1"]
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]


@pytest.mark.parametrize(
    ("mutate", "expected_path"),
    [
        (lambda plan: plan["media"]["assets"][0].pop("role"), "media.assets[0].role"),
        (lambda plan: plan["media"]["assets"][0].update({"role": "token"}), "media.assets[0].role"),
        (
            lambda plan: plan["media"]["assets"][0].update({"handling": "skipped"}),
            "media.assets[0].role",
        ),
        (
            lambda plan: plan["media"]["assets"][0].update({"path": "media/p01_1.pdf"}),
            "media.assets[0].path",
        ),
        (
            lambda plan: plan["media"]["assets"][0].update({"path": "assets/scenes/p01_1.png"}),
            "media.assets[0].path",
        ),
        (
            lambda plan: plan["media"]["assets"][0].update({"asset_id": "Bad Id"}),
            "media.assets[0].asset_id",
        ),
    ],
)
def test_plan_check_rejects_invalid_packaged_media(mutate, expected_path: str) -> None:
    plan = packaged_plan()
    mutate(plan)
    issues = check_plan(plan)
    assert any(
        item["code"] == "plan_field_invalid" and item["path"] == expected_path
        for item in issues
    ), issues


def test_plan_check_requires_world_for_scene_image_role() -> None:
    plan = packaged_plan()
    plan["module"]["world_policy"] = "portable"
    plan.pop("world")
    issues = check_plan(plan)
    assert any(
        item["code"] == "plan_field_invalid" and item["path"] == "media.assets[0].role"
        for item in issues
    ), issues


def test_build_requires_source_root_and_valid_source_media(tmp_path) -> None:
    plan = packaged_plan()
    with pytest.raises(PlanError, match="source_root"):
        build(plan, tmp_path / "build" / "demo-isle-ch1")

    run_dir, plan = write_run(tmp_path)
    target = tmp_path / "build" / "demo-isle-ch1"
    (run_dir / "media" / "p01_1.png").unlink()
    with pytest.raises(PlanError, match="missing"):
        build(plan, target, source_root=run_dir)

    (run_dir / "media" / "p01_1.png").write_bytes(_image_bytes())
    (run_dir / "media" / "p02_1.png").write_bytes(_image_bytes(fmt="JPEG"))
    with pytest.raises(PlanError, match="does not match its extension"):
        build(plan, target, source_root=run_dir)

    (run_dir / "media" / "p02_1.png").write_bytes(b"x" * (3 * 1024 * 1024 + 1))
    with pytest.raises(PlanError, match="too large"):
        build(plan, target, source_root=run_dir)

    (run_dir / "media" / "p02_1.png").write_bytes(b"not-an-image")
    with pytest.raises(PlanError, match="not a readable image"):
        build(plan, target, source_root=run_dir)

    (run_dir / "media" / "p01_1.png").write_bytes(_image_bytes((200, 100)))
    (run_dir / "media" / "p02_1.png").write_bytes(_image_bytes((256, 256), "teal"))
    with pytest.raises(PlanError, match="at least 320x180"):
        build(plan, target, source_root=run_dir)


def test_validate_packaged_image_rejects_unsafe_paths() -> None:
    payload = _image_bytes()
    for bad in (
        "assets/portraits/../scenes/p01_1.png",
        "/assets/scenes/p01_1.png",
        "assets/portraits/p01_1.png",
        "assets/scenes/p01_1.gif",
    ):
        with pytest.raises(PlanError):
            validate_packaged_image("scene_image", bad, payload)


@pytest.mark.integration
def test_packaged_assets_pass_full_doctor_with_smoke(tmp_path) -> None:
    run_dir, build_dir, plan = build_packaged(tmp_path)
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=True)
    assert report["ok"] is True, report["issues"]
    assert report["smoke"]["ok"] is True


def test_doctor_rejects_missing_tampered_and_undeclared_packaged_assets(tmp_path) -> None:
    run_dir, build_dir, plan = build_packaged(tmp_path)
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is True

    # 1) missing built image
    scene = build_dir / "assets" / "scenes" / "p01_1.png"
    saved = scene.read_bytes()
    scene.unlink()
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is False
    assert "packaged_asset_invalid" in _codes(report)
    assert "assets/scenes/p01_1.png" in _paths(report, "packaged_asset_invalid")
    scene.write_bytes(saved)

    # 2) built image no longer matches its source media (hand edited)
    scene.write_bytes(_image_bytes(color="black"))
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is False
    rejected = [item for item in report["issues"] if item["code"] == "packaged_asset_invalid"]
    assert any("differs from its source media" in item["message"] for item in rejected)

    # 3) rebuild, then tamper the manifest declaration
    build(plan, build_dir, source_root=run_dir)
    manifest_path = build_dir / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["contributes"].pop("portraits")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is False
    assert any(
        item["code"] == "packaged_asset_invalid" and item["path"] == "assets/portraits/p02_1.png"
        for item in report["issues"]
    )

    # 4) rebuild, then tamper the world scene_image reference
    build(plan, build_dir, source_root=run_dir)
    world_path = build_dir / "content" / "worlds" / "demo_isle.json"
    world = json.loads(world_path.read_text(encoding="utf-8"))
    world.pop("scene_image")
    world_path.write_text(json.dumps(world, ensure_ascii=False, indent=2), encoding="utf-8")
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is False
    assert "content/worlds/demo_isle.json.scene_image" in _paths(report, "packaged_asset_invalid")

    # 5) rebuild, then drop an undeclared non-JSON file into the package
    build(plan, build_dir, source_root=run_dir)
    (build_dir / "media").mkdir()
    (build_dir / "media" / "map.png").write_bytes(saved)
    report = doctor(plan, build_dir, work_root=tmp_path, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is False
    assert "media/map.png" in _paths(report, "media_in_package")
