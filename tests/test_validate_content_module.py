"""Content module packaging validation 测试（LIFE-04，母方案 §127/§199）。

端到端跑校验脚本的主函数：合法 homebrew 模组 → ok 报告（含冒险与 catalog
清单）；坏 manifest → errors + 退出码语义；已打包的 .dfplugin / .zip 按安装时
同一套解压规则校验。
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

import pytest

from scripts.validate_content_module import main, validate_module, validate_package_archive


def _make_module(tmp_path: Path) -> Path:
    plugin_dir = tmp_path / "homebrew-module"
    (plugin_dir / "packs" / "dnd2024").mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(json.dumps({
        "schema_version": 1, "id": "homebrew-module", "name": "Homebrew",
        "version": "1.0.0", "plugin_type": "content-pack",
        "content_profile": "adventure-module", "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"], "contributes": {},
    }), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    (plugin_dir / "packs" / "dnd2024" / "monsters.json").write_text(json.dumps({
        "kind": "monster", "profile_id": "moss_golem", "name": "Moss Golem",
        "source_ref": "module:homebrew-module", "hp": 45, "armor_class": 14,
        "speed": 20,
        "abilities": {"str": 16, "dex": 8, "con": 16, "int": 5, "wis": 10, "cha": 5},
        "attacks": [{"id": "slam", "damage": "2d8+3", "attack_bonus": 5}],
    }), encoding="utf-8")
    return plugin_dir


def test_valid_module_report_is_ok(tmp_path: Path) -> None:
    report = validate_module(_make_module(tmp_path))
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["catalogs"] == [{"directory": "dnd2024", "records": 1}]
    assert report["definition_composition"] == {}
    assert "no adventure_packages declared" in report["warnings"]


def test_bad_catalog_record_fails_the_report(tmp_path: Path) -> None:
    plugin_dir = _make_module(tmp_path)
    (plugin_dir / "packs" / "dnd2024" / "broken.json").write_text(json.dumps({
        "kind": "monster", "profile_id": "broken", "name": "Broken",
        "source_ref": "module:homebrew-module", "hp": 0, "armor_class": 14,
        "speed": 20,
        "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
        "attacks": [{"id": "slam", "damage": "2d8+3", "attack_bonus": 5}],
    }), encoding="utf-8")
    report = validate_module(plugin_dir)
    assert report["ok"] is False
    assert any("catalog dnd2024" in error for error in report["errors"])


def test_missing_plugin_json_fails_closed(tmp_path: Path) -> None:
    empty = tmp_path / "empty-module"
    empty.mkdir()
    report = validate_module(empty)
    assert report["ok"] is False
    assert report["errors"] == ["missing plugin.json"]


@pytest.mark.parametrize("valid", [True, False])
def test_validation_does_not_write_to_the_authors_workspace(tmp_path: Path, valid: bool) -> None:
    plugin_dir = _make_module(tmp_path)
    if not valid:
        manifest = plugin_dir / "plugin.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["entrypoint"] = ["python", "forbidden.py"]
        manifest.write_text(json.dumps(data), encoding="utf-8")
    before = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    report = validate_module(plugin_dir)

    assert report["ok"] is valid, report
    after = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert after == before


def _zip_module(plugin_dir: Path, archive: Path, *, prefix: str | None = None) -> Path:
    """Zip ``plugin_dir`` under ``prefix/`` (default: the directory name, like package_plugin)."""

    top = plugin_dir.name if prefix is None else prefix
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as handle:
        for path in sorted(plugin_dir.rglob("*")):
            if path.is_file():
                relative = path.relative_to(plugin_dir).as_posix()
                handle.write(path, f"{top}/{relative}" if top else relative)
    return archive


def test_package_archive_is_validated_like_an_install(tmp_path: Path) -> None:
    plugin_dir = _make_module(tmp_path)
    (plugin_dir / "README.md").write_text("# Homebrew\n", encoding="utf-8")
    (plugin_dir / "LICENSE").write_text("MIT\n", encoding="utf-8")
    archive = _zip_module(plugin_dir, tmp_path / "homebrew-module-1.0.0.dfplugin")

    report = validate_package_archive(archive)

    assert report["ok"] is True, report
    assert report["module"] == str(archive)
    assert report["catalogs"] == [{"directory": "dnd2024", "records": 1}]
    assert report["definition_composition"] == {}
    package = report["package"]
    assert package["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert package["bytes"] == archive.stat().st_size
    assert (package["plugin_id"], package["version"], package["plugin_type"]) == (
        "homebrew-module", "1.0.0", "content-pack",
    )
    assert package["has_license"] is True and package["has_readme"] is True


def test_package_archive_reports_missing_license_and_readme(tmp_path: Path) -> None:
    archive = _zip_module(_make_module(tmp_path), tmp_path / "pack.zip")

    report = validate_package_archive(archive)

    assert report["ok"] is True, report
    assert report["package"]["has_license"] is False
    assert report["package"]["has_readme"] is False


def test_package_archive_accepts_manifest_at_archive_root(tmp_path: Path) -> None:
    archive = _zip_module(_make_module(tmp_path), tmp_path / "homebrew-module-1.0.0-src.zip", prefix="")

    report = validate_package_archive(archive)

    assert report["ok"] is True, report
    assert report["package"]["plugin_id"] == "homebrew-module"


def test_package_archive_rejects_top_level_directory_that_is_not_the_plugin_id(tmp_path: Path) -> None:
    archive = _zip_module(_make_module(tmp_path), tmp_path / "pack.zip", prefix="renamed")

    report = validate_package_archive(archive)

    assert report["ok"] is False
    assert report["errors"] == ["插件包顶层目录名必须与插件 ID 一致"]


@pytest.mark.parametrize("bad_name", ["../escape.json", "/absolute.json"])
def test_package_archive_rejects_unsafe_paths(tmp_path: Path, bad_name: str) -> None:
    archive = _zip_module(_make_module(tmp_path), tmp_path / "pack.zip")
    with zipfile.ZipFile(archive, "a") as handle:
        handle.writestr(bad_name, "{}")

    report = validate_package_archive(archive)

    assert report["ok"] is False
    # 绝对路径在 Windows 上没有盘符，会落到越界检查；两条都是安装时的拒绝理由。
    assert any("非法路径" in error or "路径越界" in error for error in report["errors"]), report


def test_package_archive_rejects_non_zip_payload(tmp_path: Path) -> None:
    archive = tmp_path / "pack.dfplugin"
    archive.write_bytes(b"not a zip")

    report = validate_package_archive(archive)

    assert report["ok"] is False
    assert any("zip" in error for error in report["errors"]), report


def test_package_archive_extracts_only_after_validation_passes(tmp_path: Path) -> None:
    plugin_dir = _make_module(tmp_path)
    good = _zip_module(plugin_dir, tmp_path / "good.zip")
    target = tmp_path / "out" / "homebrew-module"

    assert validate_package_archive(good, extract_to=target)["ok"] is True
    assert json.loads((target / "plugin.json").read_text(encoding="utf-8"))["id"] == "homebrew-module"

    again = validate_package_archive(good, extract_to=target)
    assert again["ok"] is False
    assert again["errors"] == [f"extract target already exists: {target}"]

    manifest = plugin_dir / "plugin.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["entrypoint"] = ["python", "forbidden.py"]
    manifest.write_text(json.dumps(data), encoding="utf-8")
    bad = _zip_module(plugin_dir, tmp_path / "bad.zip")
    rejected_target = tmp_path / "rejected" / "homebrew-module"
    assert validate_package_archive(bad, extract_to=rejected_target)["ok"] is False
    assert not rejected_target.exists()


def test_cli_validates_a_package_file(tmp_path: Path, monkeypatch, capsys) -> None:
    archive = _zip_module(_make_module(tmp_path), tmp_path / "pack.zip")
    monkeypatch.setattr(sys, "argv", ["validate_content_module.py", str(archive), "--json"])

    assert main() == 0
    assert json.loads(capsys.readouterr().out)["package"]["plugin_id"] == "homebrew-module"


def test_missing_supported_locales_only_warns(tmp_path: Path) -> None:
    """旧包没有语言标注也必须过校验——语言是为了被找到，不是为了拦人。"""

    report = validate_module(_make_module(tmp_path))
    assert report["ok"] is True
    assert any("supported_locales" in warning for warning in report["warnings"])


def test_invalid_supported_locales_fails_the_report(tmp_path: Path) -> None:
    plugin_dir = _make_module(tmp_path)
    manifest = plugin_dir / "plugin.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["supported_locales"] = ["zh-CN", "english!"]
    manifest.write_text(json.dumps(data), encoding="utf-8")

    report = validate_module(plugin_dir)
    assert report["ok"] is False
    assert any("supported_locales" in error for error in report["errors"])


def _module_with_ability_rules(tmp_path: Path, rules: list[dict]) -> Path:
    plugin_dir = _make_module(tmp_path)
    monsters = plugin_dir / "packs" / "dnd2024" / "monsters.json"
    record = json.loads(monsters.read_text(encoding="utf-8"))
    record["ability_rules"] = rules
    monsters.write_text(json.dumps(record), encoding="utf-8")
    return plugin_dir


def test_module_with_custom_ability_rules_is_valid(tmp_path: Path) -> None:
    plugin_dir = _module_with_ability_rules(tmp_path, [
        {
            "id": "moss_hide", "name": "Moss Hide",
            "text": "Damp moss shields the golem.", "trigger": "passive",
            "effects": [{"modifier": {"armor_class": 2}}],
        },
        {
            "id": "moss_lash", "name": "Moss Lash",
            "text": "A burning strand lashes the target.", "trigger": "on_hit",
            "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
        },
    ])
    report = validate_module(plugin_dir)
    assert report["ok"] is True, report["errors"]


@pytest.mark.parametrize(("rule", "needle"), [
    ({"id": "bad_trigger", "name": "Bad", "text": "Bad trigger.",
      "trigger": "on_cast",
      "effects": [{"modifier": {"armor_class": 1}}]},
     "ability_rules[0].trigger"),
    ({"id": "bad_effect", "name": "Bad", "text": "Unenabled payload.",
      "trigger": "on_hit",
      "effects": [{"grant": {"resource": "focus", "amount": 1}}]},
     "ability_rules[0]"),
    ({"id": "bad_trait", "trait_id": "legendary_resistance",
      "trigger": "passive",
      "effects": [{"modifier": {"armor_class": 1}}]},
     "ability_rules[0].trait_id"),
])
def test_module_rejects_unenabled_ability_rule_code(
    tmp_path: Path, rule: dict, needle: str,
) -> None:
    report = validate_module(_module_with_ability_rules(tmp_path, [rule]))
    assert report["ok"] is False
    assert any(needle in error for error in report["errors"]), report["errors"]


def test_composition_key_defaults_on_early_error_reports(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty-pack"
    empty_dir.mkdir()
    dir_report = validate_module(empty_dir)
    assert dir_report["ok"] is False and dir_report["definition_composition"] == {}
    missing_archive = validate_package_archive(tmp_path / "missing.zip")
    assert missing_archive["ok"] is False and missing_archive["definition_composition"] == {}


def test_self_contained_variant_and_patch_report_populates_composition(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "homebrew-module"
    (plugin_dir / "data" / "relics").mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(json.dumps({
        "schema_version": 1, "id": "homebrew-module", "name": "Variant Pack",
        "version": "1.0.0", "plugin_type": "content-pack",
        "content_profile": "content-pack", "content_delivery_mode": "catalog",
        "requires": {"rulesets": [{"id": "core:dnd2024", "minimum_version": 1}]},
        "declared_contributions": [
            {
                "kind": "content", "contribution_id": "relic_decl", "content_kind": "relic_seed",
                "record_id_field": "relic_id", "keys": ["relic_id", "tier", "base", "overrides"],
                "required_keys": ["relic_id", "tier"], "directory": "data/relics",
                "variant": {"allowed_keys": ["relic_id", "tier", "base", "overrides"], "override_keys": ["tier"]},
                "composition": {"patch_fields": ["tier"], "patch_operations": ["set"]},
            },
            {
                "kind": "definition_patch", "contribution_id": "tune_patch",
                "target": {"scope": "ruleset", "runtime_id": "core:dnd2024", "minimum_runtime_version": 1},
                "patches": [{
                    "patch_id": "raise_tier",
                    "target_ref": {"source_kind": "module", "source_id": "homebrew-module", "kind": "relic_seed", "id": "derived"},
                    "operations": [{"op": "set", "field": "tier", "value": 7}],
                    "expected": {"schema_version": 1},
                }],
            },
        ],
    }, ensure_ascii=False), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    (plugin_dir / "data" / "relics" / "a.json").write_text(
        json.dumps({"relic_id": "base_item", "tier": 1}), encoding="utf-8",
    )
    (plugin_dir / "data" / "relics" / "b.json").write_text(
        json.dumps({"relic_id": "derived", "tier": 2, "base": "relic_seed:base_item", "overrides": {"tier": 3}}),
        encoding="utf-8",
    )
    report = validate_module(plugin_dir)
    assert report["ok"] is True, report["errors"]
    comp = report["definition_composition"]
    assert comp["ok"] is True and comp["snapshot_digest"].startswith("sha256:")
    assert comp["targets"][0]["applied_patch_order"]

    archive = _zip_module(plugin_dir, tmp_path / "variant-pack.dfplugin")
    archive_report = validate_package_archive(archive)
    assert archive_report["ok"] is True, archive_report["errors"]
    assert archive_report["definition_composition"] == comp
