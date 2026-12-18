"""I0-A：32 件 A 类 deterministic SRD 5.2.1 魔法物品。

I0 分诊把 15 行 A 类展开为 56 个物品 id。落地时分三段：黄金集已含 8 个；
3 个通用条目族（#9 护甲 +N、#11 抗性护甲、#253 武器 +N）按「真通用条目」
留到 IT-9；本片落盘余下 32 个 id（属性设定 8、抗性戒指 9、抗性药水 9、
治疗药水 3、防护戒指 1、盾牌 +2/+3 2）。

断言分两层，避免把 JSON 再抄一遍：

1. 加载期：整包过 ``validate_item_declarations``，每个新 id 都有真实来源书
   （``dmg-2024:treasure:*``）与 SRD 5.2.1 页号引文（``srd_scope``），并且
   en / zh-CN 两个内容包都给出显示名；
2. 机制层：从权威出口读结果——``worn_effects``（属性设定、抗性、豁免加值）、
   ``derive_armor_class``（盾牌与防护戒指的 AC）以及
   ``validate_activation_declaration``（药水的限时抗性与治疗骰）。
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.character.derivation import derive_armor_class
from src.rulesets.dnd2024.items.activation import (
    SRD_SCOPE_RE,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.worn import effective_abilities, worn_effects
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

GIANTS = ("hill", "frost", "stone", "fire", "cloud", "storm")
GIANT_SCORES = {
    "hill": 21, "frost": 23, "stone": 23, "fire": 25, "cloud": 27, "storm": 29,
}
DAMAGE_TYPES = (
    "acid", "cold", "fire", "force", "lightning",
    "necrotic", "poison", "psychic", "radiant", "thunder",
)
ABILITY_ITEMS = {
    "amulet_of_health": ("con", 19),
    "headband_of_intellect": ("int", 19),
    **{
        f"belt_of_giant_strength_{kind}": ("str", score)
        for kind, score in GIANT_SCORES.items()
    },
}
HEALING_TIERS = (
    ("potion_of_healing", "2d4+2", "common"),
    ("potion_of_healing_greater", "4d4+4", "uncommon"),
    ("potion_of_healing_superior", "8d4+8", "rare"),
    ("potion_of_healing_supreme", "10d4+20", "very_rare"),
)
#: I0-A 新落盘的 32 个 id → （SRD 5.2.1 页码, 分诊行号）。
#: 行号必须与 ``magic_items_258.json`` 的 ``n`` 一致；页号是 PDF 印刷页码。
PROVENANCE = {
    "amulet_of_health": (209, 4),
    **{f"belt_of_giant_strength_{kind}": (213, 21) for kind in GIANTS},
    "headband_of_intellect": (225, 96),
    **{
        f"potion_of_healing_{tier}": (236, 152)
        for tier in ("greater", "superior", "supreme")
    },
    **{
        f"potion_of_{kind}_resistance": (236, 159)
        for kind in DAMAGE_TYPES if kind != "fire"
    },
    "ring_of_protection": (238, 173),
    **{
        f"ring_of_{kind}_resistance": (238, 175)
        for kind in DAMAGE_TYPES if kind != "fire"
    },
    "shield_plus_2": (243, 203),
    "shield_plus_3": (243, 203),
}
ABILITIES = {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _ac(bundle, refs, armor_category_refs=(), attuned_refs=()) -> int:
    return derive_armor_class(
        ABILITIES, refs, bundle,
        armor_category_refs=armor_category_refs,
        attuned_refs=attuned_refs,
    )


# --------------------------------------------------------------------------
# 1. 加载期：整包 + 来源双语义 + 本地化显示名
# --------------------------------------------------------------------------

def test_the_i0a_batch_is_thirty_two_ids_with_book_source_and_srd_scope(bundle) -> None:
    assert len(PROVENANCE) == 32
    validate_item_declarations(bundle)
    for item_id, (page, row) in PROVENANCE.items():
        item = bundle.get("item", item_id)
        assert item is not None, item_id
        assert item["automation_level"] == "deterministic", item_id
        assert str(item["source_ref"]).startswith("dmg-2024:treasure:"), item_id
        assert item["srd_scope"] == f"srd-5.2.1:p{page}:magic-item:{row}", item_id
        assert SRD_SCOPE_RE.fullmatch(item["srd_scope"]), item_id


def test_every_new_item_has_a_name_in_both_packaged_locales(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    for item_id in PROVENANCE:
        en_name = en.get("item", item_id).get("name")
        zh_name = zh.get("item", item_id).get("name")
        assert isinstance(en_name, str) and en_name.strip(), item_id
        assert isinstance(zh_name, str) and zh_name.strip(), item_id
        assert any("\u4e00" <= char <= "\u9fff" for char in zh_name), (item_id, zh_name)
        assert zh_name != en_name, item_id


# --------------------------------------------------------------------------
# 2. 机制：属性设定（Amulet / Headband / 六档腰带）
# --------------------------------------------------------------------------

def test_the_ability_items_set_their_score_only_while_attuned(bundle) -> None:
    for item_id, (ability, score) in ABILITY_ITEMS.items():
        ref = f"item:{item_id}"
        assert worn_effects(
            {"equipment_refs": [ref], "attuned_refs": [ref]}, bundle,
        ).set_ability == {ability: score}, item_id
        assert worn_effects({"equipment_refs": [ref]}, bundle).set_ability == {}, item_id


def test_the_six_belts_collapse_to_the_highest_strength(bundle) -> None:
    refs = [f"item:belt_of_giant_strength_{kind}" for kind in GIANTS]
    effects = worn_effects(
        {"equipment_refs": refs, "attuned_refs": refs}, bundle,
    )

    assert effects.set_ability == {"str": 29}


def test_a_belt_outranks_the_gauntlets_it_lives_beside(bundle) -> None:
    refs = ["item:belt_of_giant_strength_hill", "item:gauntlets_of_ogre_power"]
    effects = worn_effects(
        {"equipment_refs": refs, "attuned_refs": refs}, bundle,
    )

    assert effects.set_ability == {"str": 21}
    assert effective_abilities({"str": 8}, effects.set_ability)["str"] == 21


# --------------------------------------------------------------------------
# 3. 机制：抗性戒指与抗性药水（各 10 种伤害类型）
# --------------------------------------------------------------------------

def test_each_resistance_ring_grants_its_own_damage_type(bundle) -> None:
    """SRD 5.2.1 p238 的 Ring of Resistance 是 "Ring, Rare"，不需同调。"""

    for kind in DAMAGE_TYPES:
        item_id = f"ring_of_{kind}_resistance"
        ref = f"item:{item_id}"
        assert worn_effects({"equipment_refs": [ref]}, bundle).resistance == {
            kind: ref,
        }, item_id
        assert bundle.get("item", item_id).get("requires_attunement") is not True, item_id


@pytest.mark.parametrize("kind", DAMAGE_TYPES)
def test_each_resistance_potion_declares_a_one_hour_resistance(bundle, kind: str) -> None:
    item_id = f"potion_of_{kind}_resistance"
    item = bundle.get("item", item_id)
    assert item["rarity"] == "uncommon"
    assert item["consumable"] is True
    activation = validate_activation_declaration(item)
    assert activation["cost"] == "bonus_action"
    assert activation["target"] == "self"
    assert activation["effect"] == {
        "mode": "resistance", "resistance": kind, "duration_minutes": 60,
    }


# --------------------------------------------------------------------------
# 4. 机制：治疗药水四档
# --------------------------------------------------------------------------

@pytest.mark.parametrize(("item_id", "dice", "rarity"), HEALING_TIERS)
def test_healing_potions_keep_their_tier_dice_and_rarity(
    bundle, item_id: str, dice: str, rarity: str,
) -> None:
    item = bundle.get("item", item_id)
    assert item["rarity"] == rarity
    assert item["consumable"] is True
    activation = validate_activation_declaration(item)
    assert activation["cost"] == "bonus_action"
    assert activation["target"] == "ally"
    assert activation["effect"] == {"mode": "healing", "healing": dice}


# --------------------------------------------------------------------------
# 5. 机制：盾牌 +2/+3 与防护戒指
# --------------------------------------------------------------------------

def test_shields_plus_two_and_three_add_their_own_bonus_while_proficient(bundle) -> None:
    shield = ["armor_category:shield"]
    unarmored = _ac(bundle, [], shield)

    # SRD 5.2.1 p243 标题行：Uncommon (+1), Rare (+2), or Very Rare (+3)。
    for item_id, bonus, rarity in (
        ("shield_plus_1", 3, "uncommon"),
        ("shield_plus_2", 4, "rare"),
        ("shield_plus_3", 5, "very_rare"),
    ):
        assert bundle.get("item", item_id)["rarity"] == rarity, item_id
        assert _ac(bundle, [f"item:{item_id}"], shield) == unarmored + bonus, item_id
    # 未受训：再高的魔法加值也救不回来。
    assert _ac(bundle, ["item:shield_plus_3"], ()) == _ac(bundle, [], ())


def test_ring_of_protection_adds_ac_and_saves_only_while_attuned(bundle) -> None:
    ref = "item:ring_of_protection"
    unarmored = _ac(bundle, [])

    assert _ac(bundle, [ref], attuned_refs=[ref]) == unarmored + 1
    assert _ac(bundle, [ref]) == unarmored
    assert worn_effects(
        {"equipment_refs": [ref], "attuned_refs": [ref]}, bundle,
    ).save_bonus == 1
    assert worn_effects({"equipment_refs": [ref]}, bundle).save_bonus == 0
