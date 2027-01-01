from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleError, RulesetBundleLoader


ROOT = Path(__file__).resolve().parents[2]


def _write(path: Path, value: dict | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def _bundle(tmp_path: Path) -> Path:
    root = tmp_path / "bundles" / "test_bundle"
    _write(root / "legal" / "ATTRIBUTION.md", "Attribution")
    _write(root / "manifest.json", {
        "schema_version": 1,
        "bundle_id": "test:bundle",
        "runtime_id": "test:runtime",
        "ruleset_version": "0.1.0",
        "content_version": "test+r1",
        "default_locale": "zh-CN",
        "supported_locales": ["zh-CN", "en"],
        "license": {"id": "CC-BY-4.0", "attribution": "legal/ATTRIBUTION.md"},
    })
    _write(root / "content" / "abilities" / "str.json", {
        "schema_version": 1,
        "kind": "ability",
        "id": "str",
        "source_ref": "test:abilities/str",
        "automation_level": "deterministic",
        "score": 10,
    })
    _write(root / "content" / "classes" / "fighter.json", {
        "schema_version": 1,
        "kind": "class",
        "id": "fighter",
        "source_ref": "test:classes/fighter",
        "automation_level": "guided",
        "primary_ability_ref": "ability:str",
        "effects": [{"op": "grant_proficiency", "target": "save:str"}],
    })
    _write(root / "locales" / "zh-CN" / "abilities" / "str.json", {
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": "ability", "id": "str"},
        "fields": {"name": "力量", "description": "衡量身体力量。"},
    })
    _write(root / "locales" / "en" / "abilities" / "str.json", {
        "locale_schema_version": 1,
        "locale": "en",
        "target": {"kind": "ability", "id": "str"},
        "fields": {"name": "Strength"},
    })
    return root


def test_loads_canonical_entities_and_materializes_locale(tmp_path: Path) -> None:
    _bundle(tmp_path)
    loader = RulesetBundleLoader(tmp_path / "bundles")

    zh = loader.load("test_bundle", "zh-CN")
    en = loader.load("test_bundle", "en")

    assert zh.manifest.runtime_id == "test:runtime"
    assert zh.get("ability", "str")["name"] == "力量"
    assert en.get("ability", "str")["name"] == "Strength"
    assert en.get("ability", "str")["description"] == "衡量身体力量。"
    assert zh.get("ability", "str")["score"] == en.get("ability", "str")["score"] == 10
    assert zh.get("class", "fighter")["primary_ability_ref"] == "ability:str"


def test_returns_copies_instead_of_mutable_authority(tmp_path: Path) -> None:
    _bundle(tmp_path)
    bundle = RulesetBundleLoader(tmp_path / "bundles").load("test_bundle")

    first = bundle.get("ability", "str")
    first["score"] = 99

    assert bundle.get("ability", "str")["score"] == 10


def test_loads_presets_with_the_same_validation_and_reference_rules(tmp_path: Path) -> None:
    root = _bundle(tmp_path)
    _write(root / "presets" / "characters" / "fighter.json", {
        "schema_version": 1,
        "kind": "quick_character_preset",
        "id": "fighter",
        "source_ref": "test:original-preset",
        "automation_level": "deterministic",
        "draft": {"class_ref": "class:fighter"},
    })

    bundle = RulesetBundleLoader(tmp_path / "bundles").load("test_bundle")

    assert bundle.get("quick_character_preset", "fighter")["draft"]["class_ref"] == (
        "class:fighter"
    )

    preset_path = root / "presets" / "characters" / "fighter.json"
    preset = json.loads(preset_path.read_text(encoding="utf-8"))
    preset["draft"]["class_ref"] = "class:missing"
    _write(preset_path, preset)
    with pytest.raises(RulesetBundleError, match="unresolved reference"):
        RulesetBundleLoader(tmp_path / "bundles").load("test_bundle")


def test_locale_overlay_localizes_a_guided_choice_without_touching_mechanics(
    tmp_path: Path,
) -> None:
    """``guided_choice`` 是展示文本，可由语言层覆盖；同调与稀有度仍是机制。

    IT-8：物品 JSON 保留英文 guided_choice 作为 fallback，中文文案住在
    ``locales/zh-CN/items/<id>.json`` 的 ``fields.guided_choice``。
    """

    root = _bundle(tmp_path)
    _write(root / "content" / "items" / "probe_item.json", {
        "schema_version": 1,
        "kind": "item",
        "id": "probe_item",
        "source_ref": "test:items/probe_item",
        "automation_level": "guided",
        "item_type": "wondrous",
        "rarity": "rare",
        "requires_attunement": True,
        "guided_choice": "player: track the remainder by hand",
    })
    _write(root / "locales" / "zh-CN" / "items" / "probe_item.json", {
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": "item", "id": "probe_item"},
        "fields": {"name": "探针物品", "guided_choice": "玩家：手工记录余项"},
    })

    bundle = RulesetBundleLoader(tmp_path / "bundles").load("test_bundle", "zh-CN")
    item = bundle.get("item", "probe_item")

    assert item["guided_choice"] == "玩家：手工记录余项"
    assert item["name"] == "探针物品"
    assert item["rarity"] == "rare"
    assert item["requires_attunement"] is True


def test_rejects_locale_mechanics_override(tmp_path: Path) -> None:
    root = _bundle(tmp_path)
    overlay = json.loads(
        (root / "locales" / "en" / "abilities" / "str.json").read_text(encoding="utf-8")
    )
    overlay["fields"]["score"] = 20
    _write(root / "locales" / "en" / "abilities" / "str.json", overlay)

    with pytest.raises(RulesetBundleError, match="cannot override mechanics"):
        RulesetBundleLoader(tmp_path / "bundles").load("test_bundle", "en")


def test_rejects_unknown_effect_operation(tmp_path: Path) -> None:
    root = _bundle(tmp_path)
    fighter_path = root / "content" / "classes" / "fighter.json"
    fighter = json.loads(fighter_path.read_text(encoding="utf-8"))
    fighter["effects"] = [{"op": "teleport_world"}]
    _write(fighter_path, fighter)

    with pytest.raises(RulesetBundleError, match="unknown effect operation"):
        RulesetBundleLoader(tmp_path / "bundles").load("test_bundle")


def test_rejects_executable_content_keys_at_any_depth(tmp_path: Path) -> None:
    root = _bundle(tmp_path)
    fighter_path = root / "content" / "classes" / "fighter.json"
    fighter = json.loads(fighter_path.read_text(encoding="utf-8"))
    fighter["choices"] = [{"script": "danger"}]
    _write(fighter_path, fighter)

    with pytest.raises(RulesetBundleError, match="executable content key is forbidden"):
        RulesetBundleLoader(tmp_path / "bundles").load("test_bundle")


def test_rejects_duplicate_entity_and_unresolved_reference(tmp_path: Path) -> None:
    root = _bundle(tmp_path)
    duplicate = json.loads(
        (root / "content" / "abilities" / "str.json").read_text(encoding="utf-8")
    )
    _write(root / "content" / "duplicates" / "str.json", duplicate)
    with pytest.raises(RulesetBundleError, match="duplicate entity"):
        RulesetBundleLoader(tmp_path / "bundles").load("test_bundle")

    (root / "content" / "duplicates" / "str.json").unlink()
    fighter_path = root / "content" / "classes" / "fighter.json"
    fighter = json.loads(fighter_path.read_text(encoding="utf-8"))
    fighter["primary_ability_ref"] = "ability:missing"
    _write(fighter_path, fighter)
    with pytest.raises(RulesetBundleError, match="unresolved reference"):
        RulesetBundleLoader(tmp_path / "bundles").load("test_bundle")


def test_rejects_attribution_path_traversal(tmp_path: Path) -> None:
    root = _bundle(tmp_path)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["license"]["attribution"] = "../outside.md"
    _write(root / "manifest.json", manifest)
    _write(root.parent / "outside.md", "outside")

    with pytest.raises(RulesetBundleError, match="inside the bundle"):
        RulesetBundleLoader(tmp_path / "bundles").load("test_bundle")


def test_builtin_dnd2024_bundle_skeleton_is_valid_and_localized() -> None:
    loader = RulesetBundleLoader(ROOT / "templates" / "rulesets")

    zh = loader.load("dnd2024_srd", "zh-CN")
    en = loader.load("dnd2024_srd", "en")

    assert zh.manifest.bundle_id == "core:dnd2024-srd"
    assert zh.manifest.runtime_id == "core:dnd2024"
    assert len(zh.list("ability")) == 6
    assert zh.get("ability", "str")["name"] == "力量"
    assert en.get("ability", "str")["name"] == "Strength"


def test_builtin_dnd2024_inventory_and_locale_presentation_are_complete() -> None:
    root = ROOT / "templates" / "rulesets" / "dnd2024_srd"
    bundle = RulesetBundleLoader(ROOT / "templates" / "rulesets").load(
        "dnd2024_srd", "en",
    )

    assert {kind: len(bundle.list(kind)) for kind in (
        "ability", "skill", "language", "class", "species", "background",
        "feat", "equipment_package", "item", "tool", "quick_character_preset",
    )} == {
        "ability": 6,
        "skill": 18,
        "language": 19,
        "class": 12,
        "species": 9,
        "background": 4,
        # 21 = 7 个起源专长 + 13 个拆出的成长专长 + 双持客
        "feat": 21,
        "equipment_package": 33,
        # 115 件凡俗物品 + 10 件魔法物品（IT-1 的 +1 护甲/盾牌/武器载体，
        # IT-2 的防护斗篷/抗性戒指/辟毒护符，IT-3a 的食人魔力量护手，
        # IT-3b 的战法师魔杖 +1，IT-4a 的治疗药水——第一件带 activation 的
        # 打包物品，此前 123 件里一件都没有——以及 IT-4b 的英勇药水）
        # + IT-4c 的火焰抗性药水（第一件限时效果）+ IT-5 的魔法飞弹魔杖
        # （第一件带充能、且"物品代替角色施放法术"的物品）
        # + I0-A 的 32 件 deterministic SRD 魔法物品（健康护符、智力头带、
        # 防护戒指、六档巨人力量腰带、四档治疗药水余下三档、十种抗性药水
        # 余下九种、十种抗性戒指余下九种、+2/+3 盾牌）
        # + IT-9 的 16 个通用附魔层条目（护甲 +1/+2/+3、武器 +1/+2/+3、
        # 十种抗性护甲——只声明附魔层，实例以 base_item_ref 指向基础物品）
        # + IT-10 的 6 本手册/宝典（强身/健身/迅捷行动手册、明晰思维/统御
        # 影响力/洞察宝典，永久属性 +2 上限 30，研读 48 小时）
        # + I0-B 的 97 件 guided SRD 魔法物品（C 类 102 个拟定 id 中除已落的
        # 4 个与暂缓的 dwarven_thrower 之外的全部；含 10 色龙鳞甲、3 种易伤
        # 护甲、战法师魔杖 +2/+3）
        # + I0-C 的 3 件 deterministic 物品（爆破头环 +5 命中、魅惑之眼 DC 13
        # 三档升环、束缚魔杖 DC 17 两法术；首批使用 activation.cast_fixed）
        # + IT-12 的 4 件 worn advantage 物品（精灵靴、鹰之眼、法术抗性披风、
        # 哨兵盾牌；首批使用 worn.advantage）
        # + IT-13 的 4 件限时状态物品（隐形斗篷、隐形药水、无敌药水、隐形戒指）
        # + IT-14 的 6 件限时属性设定物品（力量药水六型）
        # + IT-16 的 1 件武器作用域加值/熟练物品（射手护腕）
        # + IT-19 的 54 件 D 类 reference 魔法物品
        # + IT-26 的 1 件状态附伤魔法武器（flame_tongue）
        # IT-31 adds gloves_of_thievery and goggles_of_night.
        # IT-32 adds adamantine_armor.
        # IT-33 adds elixir_of_health.
        # IT-34 adds horn_of_blasting.
        # IT-35 adds mace_of_terror and pipes_of_haunting.
        "item": 375,
        "tool": 32,
        "quick_character_preset": 6,
    }

    zh_root = root / "locales" / "zh-CN"
    en_root = root / "locales" / "en"
    for zh_path in zh_root.rglob("*.json"):
        relative = zh_path.relative_to(zh_root)
        en_path = en_root / relative
        assert en_path.is_file(), relative
        zh_fields = json.loads(zh_path.read_text(encoding="utf-8"))["fields"]
        en_fields = json.loads(en_path.read_text(encoding="utf-8"))["fields"]
        assert set(zh_fields).issubset(en_fields), relative
