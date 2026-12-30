"""IT-29: B-bucket armor small axes -- Bracers of Defense & Mithral Armor.

Two orthogonal, geometry-free axes landed as full ``deterministic`` items:

* ``worn`` ``unarmored_ac_bonus`` (``value`` 1..3) consumed by the single AC
  formula ``derive_armor_class``: +2 AC only while wearing no armor and using
  no Shield, gated by attunement, stacking on top of Unarmored Defense.
* Generic armor layer ``armor_overrides`` (``composition.py``): removes only
  the base's armor-training penalties (``strength_minimum`` and
  ``stealth_disadvantage``) and restricts legal bases to Medium/Heavy armor
  except Hide Armor, keeping proficiency gating and AC/weight on the base.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.derivation import (
    derive_armor_class,
    derive_armor_training_state,
)
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_enchantment_layer_declaration,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.composition import (
    ARMOR_PROPERTY_REMOVALS,
    is_enchantment_layer,
    resolve_item,
    validate_armor_overrides_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    WORN_MODES,
    WORN_MODE_KEYS,
    worn_effects,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, grant_hide_footing
from test_dnd2024_magic_items_i0b import I0B_IDS
from test_dnd2024_magic_items_it27a import _combat, _equip, _reconciled
from test_dnd2024_magic_items_it9 import _Game

BRACERS_ID = "bracers_of_defense"
MITHRAL_ID = "mithral_armor"
BRACERS = f"item:{BRACERS_ID}"
MITHRAL = f"item:{MITHRAL_ID}"
SHIELD = "item:shield"
CHAIN_MAIL = "item:chain_mail"
PLATE = "item:plate"
HIDE = "item:hide"
LEATHER = "item:leather_armor"

ABILITIES = {"str": 10, "dex": 16, "con": 14, "int": 10, "wis": 10, "cha": 10}
HEAVY_PROF = ["armor_category:heavy"]
ALL_PROF = [
    "armor_category:light", "armor_category:medium",
    "armor_category:heavy", "armor_category:shield",
]

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
ITEM_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd"
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    path = ITEM_DIR / "content" / "items" / f"{item_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _locale_fields(locale: str, item_id: str) -> dict[str, Any]:
    path = ITEM_DIR / "locales" / locale / "items" / f"{item_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))["fields"]


def _layer_row(base_ref: str = CHAIN_MAIL, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "item_ref": MITHRAL, "base_item_ref": base_ref, "qty": 1,
    }
    row.update(extra)
    return row


class _PatchedBundle:
    """Delegate to the real bundle with item patches on both ``get`` and ``list``."""

    def __init__(self, bundle: Any, patches: dict[str, dict[str, Any]]) -> None:
        self._bundle = bundle
        self._patches = patches

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item" and entity_id in self._patches:
            return self._patches[entity_id]
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        rows = self._bundle.list(kind)
        if kind != "item":
            return rows
        return [self._patches.get(str(r.get("id") or ""), r) for r in rows]

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _with_item_patches(bundle, **patches):
    return _PatchedBundle(bundle, patches)


# --------------------------------------------------------------------------
# A. 数据、文案、分层计数
# --------------------------------------------------------------------------

def test_bracers_item_data_is_complete_deterministic(bundle) -> None:
    raw = _raw_item(BRACERS_ID)
    loaded = bundle.get("item", BRACERS_ID)
    assert all(loaded[k] == v for k, v in raw.items())
    assert raw["automation_level"] == "deterministic"
    assert raw["item_type"] == "wondrous"
    assert raw["rarity"] == "rare"
    assert raw["requires_attunement"] is True
    assert raw["srd_scope"] == "srd-5.2.1:p214:magic-item:30"
    assert raw["source_ref"] == "dmg-2024:treasure:bracers-of-defense"
    assert raw["worn"] == [{"mode": "unarmored_ac_bonus", "value": 2}]
    assert "ac_bonus" not in raw
    assert "guided_choice" not in raw
    assert "activation" not in raw


def test_mithral_layer_data_is_complete_deterministic(bundle) -> None:
    raw = _raw_item(MITHRAL_ID)
    loaded = bundle.get("item", MITHRAL_ID)
    assert all(loaded[k] == v for k, v in raw.items())
    assert raw["automation_level"] == "deterministic"
    assert raw["item_type"] == "armor"
    assert raw["base_kind"] == "armor"
    assert is_enchantment_layer(raw)
    assert raw["rarity"] == "uncommon"
    assert raw["requires_attunement"] is False
    assert raw["srd_scope"] == "srd-5.2.1:p231:magic-item:125"
    assert raw["source_ref"] == "dmg-2024:treasure:mithral-armor"
    assert raw["armor_overrides"] == {
        "remove_properties": ["strength_minimum", "stealth_disadvantage"],
        "base_categories": ["medium", "heavy"],
        "exclude_bases": ["hide"],
    }
    for base_owned in ("category", "ac_base", "strength_minimum", "stealth_disadvantage", "weight_lb"):
        assert base_owned not in raw
    assert "guided_choice" not in raw


@pytest.mark.parametrize("item_id", [BRACERS_ID, MITHRAL_ID])
def test_locales_have_full_bilingual_descriptions(item_id: str) -> None:
    en = _locale_fields("en", item_id)
    zh = _locale_fields("zh-CN", item_id)
    assert en["name"] and zh["name"]
    assert en["description"] and zh["description"]
    assert not CJK_RE.search(en["name"] + en["description"])
    assert CJK_RE.search(zh["name"]) and CJK_RE.search(zh["description"])
    assert en["description"] != zh["description"]
    for forbidden in ("by hand", "manual", "guided", "手工"):
        assert forbidden not in en["description"].lower()
        assert forbidden not in zh["description"]


def test_layer_names_template_resolves_in_both_locales(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    en_res = resolve_item(en, MITHRAL, CHAIN_MAIL)
    zh_res = resolve_item(zh, MITHRAL, CHAIN_MAIL)
    assert en_res is not None and en_res["name"] == "Mithral Chain Mail"
    assert zh_res is not None and zh_res["name"] == "秘银链甲"
    # 原始层定义不被 resolve 改写
    assert bundle_name(en, MITHRAL_ID) == "Mithral {base}"


def bundle_name(bundle, item_id: str) -> str:
    return str(bundle.get("item", item_id).get("name") or "")


def test_catalog_counts_and_srd_coverage_after_it29(bundle) -> None:
    validate_item_declarations(bundle)
    items = list(bundle.list("item"))
    magic = [i for i in items if i.get("rarity") != "none"]
    tiers: dict[str, int] = {}
    for item in items:
        tier = str(item["automation_level"])
        tiers[tier] = tiers.get(tier, 0) + 1
    assert len(items) == 368
    assert len(magic) == 253
    assert tiers == {"deterministic": 168, "guided": 96, "reference": 104}
    scoped = [
        i for i in items
        if str(i.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    assert len(scoped) == 253
    covered = {
        int(str(i["srd_scope"]).rsplit(":", 1)[1])
        for i in items if ":magic-item:" in str(i.get("srd_scope") or "")
    }
    assert len(covered) == 192
    assert {30, 125} <= covered
    assert BRACERS_ID not in I0B_IDS and MITHRAL_ID not in I0B_IDS


# --------------------------------------------------------------------------
# B. worn unarmored_ac_bonus 声明正反与运行期 fail closed
# --------------------------------------------------------------------------

@pytest.mark.parametrize("value", [1, 2, 3])
def test_unarmored_ac_bonus_accepts_values_one_to_three(value: int) -> None:
    item = {
        "id": "test_bracers", "item_type": "wondrous",
        "worn": [{"mode": "unarmored_ac_bonus", "value": value}],
    }
    validate_worn_declaration(item)
    assert "unarmored_ac_bonus" in WORN_MODES
    assert WORN_MODE_KEYS["unarmored_ac_bonus"] == frozenset({"mode", "value"})


@pytest.mark.parametrize("value", [0, 4, -1, True, False, 2.0, "2", None])
def test_unarmored_ac_bonus_rejects_bad_values(value: Any) -> None:
    item = {
        "id": "bad", "item_type": "wondrous",
        "worn": [{"mode": "unarmored_ac_bonus", "value": value}],
    }
    with pytest.raises(ItemActivationError, match="unarmored_ac_bonus value"):
        validate_worn_declaration(item)


@pytest.mark.parametrize("item_type", ["armor", "shield"])
def test_unarmored_ac_bonus_rejected_on_armor_and_shield(item_type: str) -> None:
    item = {
        "id": "bad", "item_type": item_type,
        "worn": [{"mode": "unarmored_ac_bonus", "value": 2}],
    }
    with pytest.raises(ItemActivationError, match="non-armor items"):
        validate_worn_declaration(item)


@pytest.mark.parametrize("row", [
    {"mode": "unarmored_ac_bonus"},
    {"mode": "unarmored_ac_bonus", "value": 2, "applies_to": "self"},
])
def test_unarmored_ac_bonus_rejects_key_shape_drift(row: dict[str, Any]) -> None:
    item = {"id": "bad", "item_type": "wondrous", "worn": [row]}
    with pytest.raises(ItemActivationError):
        validate_worn_declaration(item)


def test_unarmored_ac_bonus_rejects_duplicate_row_and_does_not_touch_save_bonus() -> None:
    item = {
        "id": "bad", "item_type": "wondrous",
        "worn": [
            {"mode": "unarmored_ac_bonus", "value": 2},
            {"mode": "unarmored_ac_bonus", "value": 1},
        ],
    }
    with pytest.raises(ItemActivationError, match="duplicate worn mode"):
        validate_worn_declaration(item)
    # 不得落入 VALUE_MODES 的 save_bonus else 分支（幸运石 IT-27a 同一陷阱）
    effects = worn_effects(
        {"equipment_refs": [BRACERS], "attuned_refs": [BRACERS]}, _MiniBundle({BRACERS_ID: {
            "id": BRACERS_ID, "item_type": "wondrous", "requires_attunement": True,
            "worn": [{"mode": "unarmored_ac_bonus", "value": 2}],
        }}),
    )
    assert effects.save_bonus == 0


class _MiniBundle:
    def __init__(self, items: dict[str, dict[str, Any]]) -> None:
        self._items = items

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item":
            return self._items.get(entity_id)
        return None

    def list(self, kind: str):
        return list(self._items.values()) if kind == "item" else []


def test_load_boundary_rejects_bad_worn_and_bad_armor_overrides(bundle) -> None:
    bad_bracers = copy.deepcopy(bundle.get("item", BRACERS_ID))
    bad_bracers["worn"] = [{"mode": "unarmored_ac_bonus", "value": 9}]
    with pytest.raises(ItemActivationError, match="unarmored_ac_bonus value"):
        validate_item_declarations(_with_item_patches(bundle, **{BRACERS_ID: bad_bracers}))

    bad_layer = copy.deepcopy(bundle.get("item", MITHRAL_ID))
    bad_layer["armor_overrides"]["base_categories"] = ["shield"]
    with pytest.raises(ItemActivationError, match="base_categories"):
        validate_item_declarations(_with_item_patches(bundle, **{MITHRAL_ID: bad_layer}))


def test_completeness_has_channel_recognizes_armor_overrides(bundle) -> None:
    layer = copy.deepcopy(bundle.get("item", MITHRAL_ID))
    # Mithral 层没有 worn/activation/ac_bonus/permanent_effect/weapon_riders，
    # 完整声明 armor_overrides 即构成机制通道。
    validate_item_declarations(_with_item_patches(bundle, **{MITHRAL_ID: layer}))
    # 剥掉 armor_overrides 后 strict 完整性门立刻报「没有任何机制通道」
    layer.pop("armor_overrides")
    with pytest.raises(ItemActivationError, match="magic item declares no worn"):
        validate_item_declarations(_with_item_patches(bundle, **{MITHRAL_ID: layer}))


# --------------------------------------------------------------------------
# C. Bracers of Defense：derive_armor_class 唯一公式与派生链
# --------------------------------------------------------------------------

def _ac(equipped, *, attuned=(BRACERS,), prof=ALL_PROF, abilities=ABILITIES, **kw) -> int:
    bundle = kw.pop("bundle", None)
    return derive_armor_class(
        abilities, equipped, bundle, armor_category_refs=prof,
        attuned_refs=attuned, **kw,
    )


@pytest.fixture(scope="module")
def real_bundle(runtime):
    return runtime.load_bundle("en")


def test_bracers_grant_plus_two_when_unarmored_and_no_shield(real_bundle) -> None:
    # Dex 16 (+3)：裸 10 + 3 + 2 = 15
    assert _ac([BRACERS], bundle=real_bundle) == 15
    # 裸手对照：同一函数不带护腕就是 13
    assert _ac([], bundle=real_bundle) == 13


def test_bracers_require_attunement(real_bundle) -> None:
    assert _ac([BRACERS], attuned=(), bundle=real_bundle) == 13
    assert _ac([BRACERS], attuned=(BRACERS,), bundle=real_bundle) == 15


@pytest.mark.parametrize("armor_ref,expected", [
    (CHAIN_MAIL, 16),          # 重甲不吃 dex：16，护腕不加
    ("item:leather_armor", 14),  # 轻甲 11 + 3 = 14，护腕不加
    ("item:studded_leather_armor", 15),  # 轻甲 12 + 3 = 15，护腕不加
])
def test_bracers_never_stack_with_armor(real_bundle, armor_ref: str, expected: int) -> None:
    assert _ac([armor_ref, BRACERS], bundle=real_bundle) == expected
    assert _ac([armor_ref], bundle=real_bundle) == expected


def test_bracers_never_stack_with_trained_shield(real_bundle) -> None:
    # 无甲 + 受训盾：10 + 3 + 2(盾) = 15（护腕不加）
    assert _ac([SHIELD, BRACERS], bundle=real_bundle) == 15
    assert _ac([SHIELD, BRACERS], prof=ALL_PROF, bundle=real_bundle) == 15


def test_bracers_never_stack_with_untrained_shield(real_bundle) -> None:
    # 关键边界：未受训盾在 derive_armor_class 里给 0 加值，但它仍是一面被使用的盾。
    prof_no_shield = ["armor_category:light"]
    assert _ac([SHIELD, BRACERS], prof=prof_no_shield, bundle=real_bundle) == 13


def test_bracers_stack_with_unarmored_defense_and_ring_ac(real_bundle) -> None:
    # 武僧式无甲防御：10 + 3(dex) + 2(con) = 15，护腕再 +2 = 17
    assert _ac(
        [BRACERS], bundle=real_bundle, unarmored_ability_bonuses=("con",),
    ) == 17
    # 无甲 + 护腕 + 守护戒指（顶层 ac_bonus: 1 走 extra_bonus）：15 + 1 = 16
    ring = "item:ring_of_protection"
    assert _ac([BRACERS, ring], attuned=(BRACERS, ring), bundle=real_bundle) == 16
    # Defense 专长 requires_armor：有甲才 +1；无甲护腕不吃 Defense 专长
    assert _ac([BRACERS], bundle=real_bundle, feat_refs=("feat:defense",)) == 15
    assert _ac([CHAIN_MAIL], bundle=real_bundle, feat_refs=("feat:defense",)) == 17


def test_runtime_malformed_worn_ac_values_fail_closed(real_bundle) -> None:
    for bad in (0, 4, True, "2", 2.5):
        item = {
            "id": "fake_bracers", "item_type": "wondrous",
            "requires_attunement": False,
            "worn": [{"mode": "unarmored_ac_bonus", "value": bad}],
        }
        mini = _MiniBundle({"fake_bracers": item})
        assert _ac(["item:fake_bracers"], bundle=mini, attuned=()) == 13


def test_effective_armor_class_layers_condition_bonuses_on_bracers(real_bundle) -> None:
    base = _ac([BRACERS], bundle=real_bundle)
    target = {
        "armor_class": base,
        "conditions": {"shield_of_faith": {"armor_class_bonus": 2}},
    }
    assert effective_armor_class(target) == base + 2


def test_bracers_derived_chain_end_to_end_and_swap_updates(runtime, bundle) -> None:
    # lucky_scout：无甲、Dex 17（+3）
    bracers_row = _equip(BRACERS, "wondrous")
    sheet = _reconciled(
        runtime, bundle, "lucky_scout",
        equipment=(bracers_row,), attuned=(BRACERS,),
    )
    derived = sheet["ruleset_character"]["derived"]
    assert derived["armor_class"] == 15
    engine, _ = _combat(runtime, bundle, sheet)
    view = engine._player_view("gm", sheet["ruleset_character"])
    assert view["armor_class"] == 15

    # 同穿链甲（同一 body 槽换入；这里直接给装备行再 reconcile）后护腕不再贡献
    sheet2 = _reconciled(
        runtime, bundle, "lucky_scout",
        equipment=(
            {"name": "Chain Mail", "item_ref": CHAIN_MAIL, "type": "armor", "qty": 1},
            bracers_row,
        ),
        attuned=(BRACERS,),
    )
    view2 = engine._player_view("gm", sheet2["ruleset_character"])
    assert view2["armor_class"] == 16

    # 脱掉护腕且不穿甲：回到无甲裸值 13
    sheet3 = _reconciled(runtime, bundle, "lucky_scout", equipment=(), attuned=())
    view3 = engine._player_view("gm", sheet3["ruleset_character"])
    assert view3["armor_class"] == 13


# --------------------------------------------------------------------------
# D. Mithral armor_overrides 声明正反与层解析
# --------------------------------------------------------------------------

def _valid_layer_item() -> dict[str, Any]:
    return {
        "id": "mithral_test", "item_type": "armor", "base_kind": "armor",
        "rarity": "uncommon", "requires_attunement": False,
        "armor_overrides": {
            "remove_properties": ["strength_minimum", "stealth_disadvantage"],
            "base_categories": ["medium", "heavy"],
            "exclude_bases": ["hide"],
        },
    }


def test_mithral_overrides_validator_accepts_canonical_shape() -> None:
    item = _valid_layer_item()
    validate_armor_overrides_declaration(item)
    validate_enchantment_layer_declaration(item)
    assert "strength_minimum" in ARMOR_PROPERTY_REMOVALS
    # 非 armor 字段一件不写也通过
    item["armor_overrides"]["exclude_bases"] = []
    validate_armor_overrides_declaration(item)


@pytest.mark.parametrize("mutate,match", [
    (lambda o: o.update(unknown_key=True), "unknown armor_overrides field"),
    (lambda o: o.pop("exclude_bases"), "must declare"),
    (lambda o: o.update(remove_properties=[]), "remove_properties"),
    (lambda o: o.update(remove_properties=["ac_base"]), "remove_properties"),
    (lambda o: o.update(remove_properties=["strength_minimum", "strength_minimum"]), "remove_properties"),
    (lambda o: o.update(remove_properties="strength_minimum"), "remove_properties"),
    (lambda o: o.update(base_categories=[]), "base_categories"),
    (lambda o: o.update(base_categories=["shield"]), "base_categories"),
    (lambda o: o.update(base_categories=["heavy", "heavy"]), "base_categories"),
    (lambda o: o.update(exclude_bases="hide"), "exclude_bases"),
    (lambda o: o.update(exclude_bases=["Hide"]), "exclude_bases"),
    (lambda o: o.update(exclude_bases=["hide", "hide"]), "exclude_bases"),
])
def test_mithral_overrides_validator_rejects_malformed_shapes(mutate, match: str) -> None:
    item = _valid_layer_item()
    mutate(item["armor_overrides"])
    with pytest.raises(ItemActivationError, match=match):
        validate_armor_overrides_declaration(item)


@pytest.mark.parametrize("bad", [None, [], "override", 3])
def test_mithral_overrides_non_mapping_rejected(bad: Any) -> None:
    item = _valid_layer_item()
    item["armor_overrides"] = bad
    with pytest.raises(ItemActivationError, match="armor_overrides must be an object"):
        validate_armor_overrides_declaration(item)


def test_armor_overrides_refused_on_weapon_layer() -> None:
    item = _valid_layer_item()
    item["item_type"] = "weapon"
    item["base_kind"] = "weapon"
    with pytest.raises(ItemActivationError, match="only allowed on an armor layer"):
        validate_armor_overrides_declaration(item)


def test_resolve_item_keeps_ac_category_weight_and_drops_penalties(bundle) -> None:
    resolved = resolve_item(bundle, MITHRAL, CHAIN_MAIL)
    assert resolved is not None
    assert "strength_minimum" not in resolved
    assert "stealth_disadvantage" not in resolved
    assert "armor_overrides" not in resolved
    assert resolved["ac_base"] == 16
    assert resolved["use_dex"] is False
    assert resolved["category"] == "heavy"
    assert resolved["weight_lb"] == 55
    assert resolved["rarity"] == "uncommon"
    assert resolved["requires_attunement"] is False
    assert resolved["base_item_ref"] == CHAIN_MAIL
    # 未改造的基座目录不被污染
    base = bundle.get("item", "chain_mail")
    assert base["strength_minimum"] == 13 and base["stealth_disadvantage"] is True


@pytest.mark.parametrize("base_id,expected_ac", [
    ("plate", 18), ("half_plate", 15), ("scale_mail", 14),
    ("ring_mail", 14), ("breastplate", 14), ("chain_shirt", 13),
])
def test_mithral_accepts_all_medium_heavy_except_hide_bases(bundle, base_id: str, expected_ac: int) -> None:
    resolved = resolve_item(bundle, MITHRAL, f"item:{base_id}")
    assert resolved is not None
    assert resolved["ac_base"] == expected_ac
    assert "strength_minimum" not in resolved
    assert not resolved.get("stealth_disadvantage")


@pytest.mark.parametrize("bad_base", [
    HIDE,                  # 中甲但被原文排除
    LEATHER,               # 轻甲
    "item:studded_leather_armor",  # 轻甲
    "item:longsword",      # 非护甲
    "item:armor_plus_1",   # 叠另一层
    "item:missing_armor",  # 不存在
    None, "", "item:plate@inst-2",
])
def test_mithral_rejects_disallowed_or_missing_bases_fail_closed(bundle, bad_base) -> None:
    assert resolve_item(bundle, MITHRAL, bad_base) is None
    # derive_armor_class 不把失败层当作一件无基座的护甲，也不误加
    entry = {"item_ref": MITHRAL, "base_item_ref": bad_base} if bad_base else MITHRAL
    warnings: list[str] = []
    assert derive_armor_class(
        ABILITIES, [entry], bundle, armor_category_refs=ALL_PROF, warnings=warnings,
    ) == 13  # 裸 10 + Dex 3
    assert warnings


def test_runtime_malformed_overrides_never_raise_and_return_none(bundle) -> None:
    for bad in (
        {"remove_properties": ["ac_base"], "base_categories": ["heavy"], "exclude_bases": []},
        {"remove_properties": ["strength_minimum"]},
        "bad",
    ):
        layer = _valid_layer_item()
        layer["armor_overrides"] = bad
        mini = _MiniBundle({"mithral_armor": layer, "chain_mail": copy.deepcopy(bundle.get("item", "chain_mail"))})
        assert resolve_item(mini, MITHRAL, CHAIN_MAIL) is None


def test_armor_training_state_for_mithral_keeps_proficiency_gate(bundle) -> None:
    entry = _layer_row()
    # 受训、力量 10：三项惩罚全无，AC 16
    assert derive_armor_training_state(ABILITIES, [entry], HEAVY_PROF, bundle) == {
        "untrained_armor_worn": False, "speed_penalty": 0, "stealth_disadvantage": False,
    }
    # 未受训：仍然判未受训（秘银不改变护甲类别受训），但属性惩罚消失
    assert derive_armor_training_state(ABILITIES, [entry], [], bundle) == {
        "untrained_armor_worn": True, "speed_penalty": 0, "stealth_disadvantage": False,
    }
    # 对照普通链甲：str 10 有 -10 尺与隐匿劣势
    assert derive_armor_training_state(ABILITIES, [CHAIN_MAIL], HEAVY_PROF, bundle) == {
        "untrained_armor_worn": False, "speed_penalty": 10, "stealth_disadvantage": True,
    }
    # 秘银链甲 AC 与普通链甲一致（不受 Dex 影响）
    assert derive_armor_class(
        ABILITIES, [entry], bundle, armor_category_refs=HEAVY_PROF,
    ) == 16


# --------------------------------------------------------------------------
# E. 真实入口端到端：奖励发放/装备 → 协调 → 战斗 Hide 意图
# --------------------------------------------------------------------------

def test_mithral_grant_and_equip_end_to_end(runtime) -> None:
    game = _Game(runtime)
    game.strip()
    base_unarmored = game.armor_class
    assert base_unarmored != 16
    game.grant("Mithral Chain Mail", MITHRAL, CHAIN_MAIL)
    instance_id = game.equip("Mithral Chain Mail")
    canonical = game.canonical
    training = canonical["derived"]["armor_training"]
    # _Game 是 fighter（重甲受训）：穿秘银链甲仍受训，但无力量减速与隐匿劣势
    assert training["untrained_armor_worn"] is False
    assert training["speed_penalty"] == 0
    assert training["stealth_disadvantage"] is False
    assert canonical["derived"]["armor_class"] == 16
    equipped_rows = canonical["equipment"]["items"]
    row = next(r for r in equipped_rows if r.get("instance_id") == instance_id)
    assert row["item_ref"] == MITHRAL and row["base_item_ref"] == CHAIN_MAIL
    actor = game.combat_actor()
    assert actor["armor_class"] == 16
    assert actor["armor_training"]["stealth_disadvantage"] is False


def test_illegal_base_on_mithral_row_is_stripped_by_reconciliation(runtime) -> None:
    game = _Game(runtime)
    game.strip()
    # 秘银轻甲（轻甲不在秘银允许类别内）：reconciliation 标注/投影时剥离 base_item_ref，
    # 解析不到基座的层不会变成一件护甲生效。
    game.grant("Broken Mithral Leather", MITHRAL, LEATHER)
    instance_id = game.equip("Broken Mithral Leather")
    equipped = game.canonical["equipment"]["items"]
    row = next(r for r in equipped if r.get("instance_id") == instance_id)
    assert "base_item_ref" not in row
    actor = game.combat_actor()
    # fighter 裸穿失败层：层没解析出基础 AC，回落到无甲 10 + Dex
    dex = int(game.canonical["abilities"]["dex"])
    assert actor["armor_class"] == 10 + (dex - 10) // 2


def test_mithral_speed_penalty_removed_end_to_end_str10(runtime, bundle) -> None:
    plain_row = {"name": "Chain Mail", "item_ref": CHAIN_MAIL, "type": "armor", "qty": 1}
    mithral_row = {
        "name": "Mithral Chain Mail", "item_ref": MITHRAL,
        "base_item_ref": CHAIN_MAIL, "type": "armor", "qty": 1,
    }
    plain = _reconciled(
        runtime, bundle, "stalwart_guardian", equipment=(plain_row,), str_value=10,
    )["ruleset_character"]
    mithral = _reconciled(
        runtime, bundle, "stalwart_guardian", equipment=(mithral_row,), str_value=10,
    )["ruleset_character"]
    assert plain["derived"]["speed"] == 20
    assert plain["derived"]["armor_training"]["speed_penalty"] == 10
    assert mithral["derived"]["speed"] == 30
    assert mithral["derived"]["armor_training"] == {
        "untrained_armor_worn": False, "speed_penalty": 0, "stealth_disadvantage": False,
    }
    assert plain["derived"]["armor_class"] == mithral["derived"]["armor_class"]


def _run_hide(runtime, bundle, equipment, *, rng_values=(5, 9)) -> dict[str, Any]:
    sheet = _reconciled(
        runtime, bundle, "stalwart_guardian",
        equipment=(equipment,), str_value=10,
    )
    engine, instance = _combat(runtime, bundle, sheet)
    grant_hide_footing(engine, instance)
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "hide-1", "type": "hide", "expected_version": version,
        "submitted_by": "gm", "actor_id": "player:gm",
    }, SequenceRng(list(rng_values)))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    return next(
        e for e in events
        if e.get("type") == "check.resolved" and e.get("kind") == "hide"
    )


def test_hide_intent_plain_chain_mail_has_stealth_disadvantage(runtime, bundle) -> None:
    check = _run_hide(runtime, bundle, {
        "name": "Chain Mail", "item_ref": CHAIN_MAIL, "type": "armor", "qty": 1,
    })
    assert check["rolls"] == [5, 9]
    assert check["natural"] == 5
    assert check["advantage_mode"] == "disadvantage"
    assert {"code": "stealth_disadvantage", "mode": "disadvantage"} in check["advantage_sources"]


def test_hide_intent_mithral_chain_mail_has_single_die_no_disadvantage(runtime, bundle) -> None:
    check = _run_hide(runtime, bundle, {
        "name": "Mithral Chain Mail", "item_ref": MITHRAL,
        "base_item_ref": CHAIN_MAIL, "type": "armor", "qty": 1,
    })
    assert check["rolls"] == [5]
    assert check.get("advantage_mode") != "disadvantage"
    assert "advantage_sources" not in check or not check["advantage_sources"]


def test_rogue_mithral_untrained_but_penalty_free(runtime, bundle) -> None:
    mithral_row = {
        "name": "Mithral Chain Mail", "item_ref": MITHRAL,
        "base_item_ref": CHAIN_MAIL, "type": "armor", "qty": 1,
    }
    sheet = _reconciled(
        runtime, bundle, "lucky_scout", equipment=(mithral_row,), str_value=10,
    )
    training = sheet["ruleset_character"]["derived"]["armor_training"]
    assert training == {
        "untrained_armor_worn": True, "speed_penalty": 0, "stealth_disadvantage": False,
    }
    # 未受训护甲惩罚不影响 secret 之外的速度：速度已是 30（无 -10）
    assert sheet["ruleset_character"]["derived"]["speed"] == 30


def test_bracers_stack_with_mage_armor_without_swallowing_bonus(runtime, bundle) -> None:
    from src.rulesets.dnd2024.character.derivation import derive_armor_class_parts

    dex16 = {**ABILITIES, "dex": 16}
    parts = derive_armor_class_parts(
        dex16, [BRACERS], bundle, armor_category_refs=ALL_PROF, attuned_refs=(BRACERS,),
    )
    assert parts["base"] == 13
    assert parts["unarmored_ac_bonus"] == 2
    assert parts["total"] == 15

    # Mage Armor 将基础无甲 AC 替换为 13+3=16，再叠加防御护腕 +2 => 18
    target = {
        "armor_class": parts["total"],
        "unarmored_ac_bonus": parts["unarmored_ac_bonus"],
        "conditions": {"mage_armor": {"armor_class_base_min": 16}},
    }
    assert effective_armor_class(target) == 18

    # 再叠护盾术 +5 => 23
    target["conditions"]["shield"] = {"armor_class_bonus": 5}
    assert effective_armor_class(target) == 23

    # 树肤术仍是最终下限（15 -> 17）
    barkskin_target = {
        "armor_class": parts["total"],
        "unarmored_ac_bonus": parts["unarmored_ac_bonus"],
        "conditions": {"barkskin": {"armor_class_min": 17}},
    }
    assert effective_armor_class(barkskin_target) == 17

    # 端到端战斗视图投影携带 unarmored_ac_bonus
    sheet = _reconciled(
        runtime, bundle, "lucky_scout",
        equipment=(_equip(BRACERS, "wondrous"),), attuned=(BRACERS,),
    )
    engine, instance = _combat(runtime, bundle, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, "player:gm")
    assert view["armor_class"] == 15
    assert view["unarmored_ac_bonus"] == 2
    view["conditions"]["mage_armor"] = {"armor_class_base_min": 16}
    assert effective_armor_class(view) == 18


def test_duplicate_bracers_of_defense_do_not_stack(real_bundle) -> None:
    from src.rulesets.dnd2024.character.derivation import derive_armor_class_parts

    parts = derive_armor_class_parts(
        ABILITIES, [BRACERS, f"{BRACERS}@inst-2"], real_bundle,
        armor_category_refs=ALL_PROF, attuned_refs=(BRACERS,),
    )
    assert parts["unarmored_ac_bonus"] == 2
    assert parts["total"] == 15


def test_armor_overrides_fail_closed_without_base_kind_and_rejects_unknown_exclude_base(
    bundle,
) -> None:
    from src.rulesets.dnd2024.items.activation import validate_enchantment_layer_declaration

    non_layer = {
        "id": "bad_non_layer",
        "item_type": "wondrous",
        "rarity": "uncommon",
        "armor_overrides": {
            "remove_properties": ["stealth_disadvantage"],
            "base_categories": ["medium"],
            "exclude_bases": [],
        },
    }
    with pytest.raises(ItemActivationError, match="armor layer"):
        validate_enchantment_layer_declaration(non_layer)
    patched_non_layer = dict(non_layer, id=MITHRAL_ID)
    with pytest.raises(ItemActivationError, match="armor layer"):
        validate_item_declarations(_with_item_patches(bundle, **{MITHRAL_ID: patched_non_layer}))

    bad_layer = copy.deepcopy(bundle.get("item", MITHRAL_ID))
    bad_layer["armor_overrides"]["exclude_bases"] = ["nonexistent_armor"]
    with pytest.raises(ItemActivationError, match="unknown armor: nonexistent_armor"):
        validate_item_declarations(_with_item_patches(bundle, **{MITHRAL_ID: bad_layer}))
