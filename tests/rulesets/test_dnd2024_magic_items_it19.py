"""IT-19: D-bucket narrative magic items landed as ``reference`` rows.

The 54 items in the SRD 5.2.1 magic-item inventory that were triaged as
"reference" (summoning, planar travel, extradimensional storage, random
tables, world objects, artifacts) are loaded as data-only items: they declare
``automation_level: reference`` and no worn / activation / charges channel, so
the engine never claims to automate a narrative effect.  Names and concise
descriptions are localized in both packaged locales.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src.rulesets.dnd2024.items.activation import (
    SRD_SCOPE_RE,
    validate_item_declarations,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

#: (SRD row, id, srd_scope, rarity, item_type, requires_attunement,
#:  English name, zh-CN name)
D_ITEMS = (
    (5, "amulet_of_proof_against_detection_and_location", "srd-5.2.1:p209:magic-item:5", "uncommon", "wondrous", True, "Amulet of Proof against Detection and Location", "反侦护符"),
    (6, "amulet_of_the_planes", "srd-5.2.1:p209:magic-item:6", "very_rare", "wondrous", True, "Amulet of the Planes", "位面护符"),
    (8, "apparatus_of_the_crab", "srd-5.2.1:p210:magic-item:8", "legendary", "wondrous", False, "Apparatus of the Crab", "巨蟹装置"),
    (14, "bag_of_beans", "srd-5.2.1:p211:magic-item:14", "rare", "wondrous", False, "Bag of Beans", "魔豆之袋"),
    (15, "bag_of_devouring", "srd-5.2.1:p212:magic-item:15", "very_rare", "wondrous", False, "Bag of Devouring", "吞噬袋"),
    (16, "bag_of_holding", "srd-5.2.1:p212:magic-item:16", "uncommon", "wondrous", False, "Bag of Holding", "次元袋"),
    (17, "bag_of_tricks", "srd-5.2.1:p212:magic-item:17", "uncommon", "wondrous", False, "Bag of Tricks", "魔术袋"),
    (19, "bead_of_nourishment", "srd-5.2.1:p213:magic-item:19", "common", "wondrous", False, "Bead of Nourishment", "营养珠"),
    (28, "bowl_of_commanding_water_elementals", "srd-5.2.1:p214:magic-item:28", "rare", "wondrous", False, "Bowl of Commanding Water Elementals", "命令水元素水钵"),
    (31, "brazier_of_commanding_fire_elementals", "srd-5.2.1:p214:magic-item:31", "rare", "wondrous", False, "Brazier of Commanding Fire Elementals", "命令火元素火盆"),
    (36, "carpet_of_flying", "srd-5.2.1:p215:magic-item:36", "very_rare", "wondrous", False, "Carpet of Flying", "飞毯"),
    (37, "censer_of_controlling_air_elementals", "srd-5.2.1:p215:magic-item:37", "rare", "wondrous", False, "Censer of Controlling Air Elementals", "命令气元素香炉"),
    (55, "decanter_of_endless_water", "srd-5.2.1:p217:magic-item:55", "uncommon", "wondrous", False, "Decanter of Endless Water", "无尽水瓶"),
    (56, "deck_of_illusions", "srd-5.2.1:p217:magic-item:56", "uncommon", "wondrous", False, "Deck of Illusions", "幻象牌组"),
    (59, "dimensional_shackles", "srd-5.2.1:p218:magic-item:59", "rare", "wondrous", False, "Dimensional Shackles", "次元镣铐"),
    (60, "dragon_orb", "srd-5.2.1:p218:magic-item:60", "artifact", "wondrous", True, "Dragon Orb", "龙珠"),
    (64, "dust_of_dryness", "srd-5.2.1:p219:magic-item:64", "uncommon", "wondrous", False, "Dust of Dryness", "干燥粉"),
    (68, "efficient_quiver", "srd-5.2.1:p219:magic-item:68", "uncommon", "wondrous", False, "Efficient Quiver", "高效箭袋"),
    (69, "efreeti_bottle", "srd-5.2.1:p220:magic-item:69", "very_rare", "wondrous", False, "Efreeti Bottle", "火巨灵囚瓶"),
    (70, "elemental_gem", "srd-5.2.1:p220:magic-item:70", "uncommon", "wondrous", False, "Elemental Gem", "元素宝石"),
    (74, "eversmoking_bottle", "srd-5.2.1:p220:magic-item:74", "uncommon", "wondrous", False, "Eversmoking Bottle", "无尽烟壶"),
    (78, "feather_token", "srd-5.2.1:p221:magic-item:78", "varies", "wondrous", False, "Feather Token", "羽符"),
    (79, "figurine_of_wondrous_power", "srd-5.2.1:p221:magic-item:79", "varies", "wondrous", False, "Figurine of Wondrous Power", "异能塑像"),
    (81, "folding_boat", "srd-5.2.1:p223:magic-item:81", "rare", "wondrous", False, "Folding Boat", "折叠船"),
    (93, "handy_haversack", "srd-5.2.1:p224:magic-item:93", "rare", "wondrous", False, "Handy Haversack", "便利背包"),
    (95, "hat_of_many_spells", "srd-5.2.1:p224:magic-item:95", "very_rare", "wondrous", True, "Hat of Many Spells", "万法无常帽"),
    (103, "horn_of_valhalla", "srd-5.2.1:p226:magic-item:103", "rare", "wondrous", False, "Horn of Valhalla", "瓦尔哈拉号角"),
    (104, "horseshoes_of_a_zephyr", "srd-5.2.1:p226:magic-item:104", "very_rare", "wondrous", False, "Horseshoes of a Zephyr", "西风马蹄铁"),
    (106, "immovable_rod", "srd-5.2.1:p227:magic-item:106", "uncommon", "rod", False, "Immovable Rod", "不动权杖"),
    (107, "instant_fortress", "srd-5.2.1:p227:magic-item:107", "rare", "wondrous", True, "Instant Fortress", "即时堡垒"),
    (110, "iron_flask", "srd-5.2.1:p228:magic-item:110", "legendary", "wondrous", False, "Iron Flask", "收妖瓶"),
    (112, "lantern_of_revealing", "srd-5.2.1:p228:magic-item:112", "uncommon", "wondrous", False, "Lantern of Revealing", "显像提灯"),
    (120, "manual_of_golems", "srd-5.2.1:p229:magic-item:120", "very_rare", "wondrous", False, "Manual of Golems", "魔像手册"),
    (122, "marvelous_pigments", "srd-5.2.1:p230:magic-item:122", "very_rare", "wondrous", False, "Marvelous Pigments", "神奇颜料"),
    (124, "mirror_of_life_trapping", "srd-5.2.1:p230:magic-item:124", "very_rare", "wondrous", False, "Mirror of Life Trapping", "摄心镜"),
    (126, "mysterious_deck", "srd-5.2.1:p231:magic-item:126", "legendary", "wondrous", False, "Mysterious Deck", "神秘牌组"),
    (141, "pipes_of_the_sewers", "srd-5.2.1:p234:magic-item:141", "uncommon", "wondrous", True, "Pipes of the Sewers", "唤鼠乐笙"),
    (143, "portable_hole", "srd-5.2.1:p234:magic-item:143", "rare", "wondrous", False, "Portable Hole", "次元洞"),
    (156, "potion_of_longevity", "srd-5.2.1:p236:magic-item:156", "very_rare", "potion", False, "Potion of Longevity", "延寿药水"),
    (165, "ring_of_djinni_summoning", "srd-5.2.1:p237:magic-item:165", "legendary", "ring", True, "Ring of Djinni Summoning", "召唤气巨灵戒指"),
    (172, "ring_of_mind_shielding", "srd-5.2.1:p238:magic-item:172", "uncommon", "ring", True, "Ring of Mind Shielding", "心灵护盾戒指"),
    (177, "ring_of_spell_storing", "srd-5.2.1:p239:magic-item:177", "rare", "ring", True, "Ring of Spell Storing", "储法戒指"),
    (190, "robe_of_useful_items", "srd-5.2.1:p240:magic-item:190", "uncommon", "wondrous", False, "Robe of Useful Items", "杂货法袍"),
    (191, "rod_of_absorption", "srd-5.2.1:p241:magic-item:191", "very_rare", "rod", True, "Rod of Absorption", "吸收权杖"),
    (196, "rod_of_security", "srd-5.2.1:p242:magic-item:196", "very_rare", "rod", False, "Rod of Security", "庇护权杖"),
    (197, "rope_of_climbing", "srd-5.2.1:p242:magic-item:197", "uncommon", "wondrous", False, "Rope of Climbing", "攀爬绳"),
    (207, "sovereign_glue", "srd-5.2.1:p244:magic-item:207", "legendary", "wondrous", False, "Sovereign Glue", "至尊胶"),
    (210, "sphere_of_annihilation", "srd-5.2.1:p244:magic-item:210", "legendary", "wondrous", False, "Sphere of Annihilation", "湮灭法球"),
    (219, "staff_of_the_python", "srd-5.2.1:p247:magic-item:219", "uncommon", "staff", True, "Staff of the Python", "蟒蛇法杖"),
    (223, "stone_of_controlling_earth_elementals", "srd-5.2.1:p248:magic-item:223", "rare", "wondrous", False, "Stone of Controlling Earth Elementals", "命令土元素石核"),
    (230, "talisman_of_the_sphere", "srd-5.2.1:p249:magic-item:230", "legendary", "wondrous", True, "Talisman of the Sphere", "法球护符"),
    (237, "universal_solvent", "srd-5.2.1:p250:magic-item:237", "legendary", "wondrous", False, "Universal Solvent", "万溶剂"),
    (252, "wand_of_wonder", "srd-5.2.1:p251:magic-item:252", "rare", "wand", True, "Wand of Wonder", "惊异魔杖"),
    (255, "well_of_many_worlds", "srd-5.2.1:p253:magic-item:255", "legendary", "wondrous", False, "Well of Many Worlds", "诸界之井"),
)

_REFERENCE_ONLY_KEYS = {
    "schema_version", "kind", "id", "source_ref", "srd_scope",
    "automation_level", "item_type", "rarity", "requires_attunement",
}
_ITEMS_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "content" / "items"
)


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


def test_54_reference_magic_items_are_landed_with_exact_fields(bundle) -> None:
    assert len(D_ITEMS) == 54
    assert len({row[1] for row in D_ITEMS}) == 54
    assert len({row[2] for row in D_ITEMS}) == 54
    for n, item_id, scope, rarity, item_type, attuned, _en_name, _zh_name in D_ITEMS:
        item = bundle.get("item", item_id)
        assert item["automation_level"] == "reference", item_id
        assert item["source_ref"] == f"dmg-2024:treasure:{item_id.replace('_', '-')}", item_id
        assert item["srd_scope"] == scope, item_id
        assert SRD_SCOPE_RE.fullmatch(scope), item_id
        assert item["rarity"] == rarity, item_id
        assert item["item_type"] == item_type, item_id
        assert item["requires_attunement"] is attuned, item_id
        expected_keys = set(_REFERENCE_ONLY_KEYS)
        if item_id == "hat_of_many_spells":
            expected_keys.add("attunement_requirement")
        raw = json.loads((_ITEMS_DIR / f"{item_id}.json").read_text(encoding="utf-8"))
        assert set(raw) == expected_keys, (item_id, sorted(raw))
        assert set(item) == expected_keys | {"name", "description", "content_pack"}, (
            item_id, sorted(item),
        )
        assert f":magic-item:{n}" in item["srd_scope"], item_id
        for channel in (
            "worn", "activation", "charges", "recharge", "guided_choice",
            "ac_bonus", "permanent_effect", "damage", "consumable",
            "destroy_on_empty",
        ):
            assert channel not in item, (item_id, channel)


def test_hat_of_many_spells_declares_wizard_attunement() -> None:
    bundle = Dnd2024Runtime().load_bundle("en")
    item = bundle.get("item", "hat_of_many_spells")
    assert item["attunement_requirement"] == {
        "any_of": [{"kind": "class", "id": "wizard"}],
    }


def test_bilingual_locales_cover_all_54_reference_items() -> None:
    bundles = {
        locale: Dnd2024Runtime().load_bundle(locale)
        for locale in ("en", "zh-CN")
    }
    for _n, item_id, _scope, _rarity, _item_type, _attuned, en_name, zh_name in D_ITEMS:
        en_item = bundles["en"].get("item", item_id)
        zh_item = bundles["zh-CN"].get("item", item_id)
        assert en_item["name"] == en_name, item_id
        assert zh_item["name"] == zh_name, item_id
        en_desc = en_item["description"]
        zh_desc = zh_item["description"]
        assert isinstance(en_desc, str) and en_desc.strip(), item_id
        assert isinstance(zh_desc, str) and zh_desc.strip(), item_id
        assert not CJK_RE.search(en_name), item_id
        assert not CJK_RE.search(en_desc), item_id
        assert CJK_RE.search(zh_name), item_id
        assert CJK_RE.search(zh_desc), item_id
        assert en_desc != zh_desc, item_id
        assert en_desc.startswith(en_name + ":"), (item_id, "English description must start with the item name")
        assert zh_desc.startswith(zh_name + "："), (item_id, "Chinese description must start with the item name")


def test_reference_drop_leaves_guided_and_mechanics_counts_unchanged(bundle) -> None:
    validate_item_declarations(bundle)
    items = list(bundle.list("item"))
    magic = [item for item in items if item["rarity"] != "none"]
    tiers: dict[str, int] = {}
    for item in items:
        tiers[item["automation_level"]] = tiers.get(item["automation_level"], 0) + 1
    assert len(items) == 368
    assert len(magic) == 253
    assert tiers == {"deterministic": 168, "guided": 96, "reference": 104}
    scoped = [
        item for item in items
        if str(item.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    assert len(scoped) == 253
    reference_magic = [
        item for item in magic if item["automation_level"] == "reference"
    ]
    assert len(reference_magic) == 54
    assert {item["id"] for item in reference_magic} == {row[1] for row in D_ITEMS}


def test_all_d_bucket_rows_are_now_covered(bundle) -> None:
    covered = {
        int(item["srd_scope"].rsplit(":", 1)[1])
        for item in bundle.list("item")
        if ":magic-item:" in str(item.get("srd_scope") or "")
    }
    assert {row[0] for row in D_ITEMS} <= covered
    # + IT-20 的 2 件附伤魔法武器（vicious_weapon #238、sword_of_life_stealing #226）
    # + IT-21 的 2 件矮人魔法物品（belt_of_dwarvenkind #20、dwarven_thrower #67）
    # + IT-23 的 3 件附伤魔法武器（mace_of_disruption #114、sword_of_sharpness #227、
    #   sword_of_wounding #228）
    # + IT-26 的 1 件状态附伤魔法武器（flame_tongue #80）
    # + IT-28 的 2 件豁免激活物品（potion_of_poison #158、wand_of_paralysis #247）
    # + IT-29 的 2 件护甲小轴物品（bracers_of_defense #30、mithral_armor #125）
     # + IT-30 的 2 件守方劣势物品（cloak_of_elvenkind #42、spellguard_shield #208）   assert len(covered) == 124 + 54 + 14
