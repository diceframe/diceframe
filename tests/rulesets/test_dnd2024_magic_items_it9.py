"""IT-9：通用附魔条目（护甲 +1/+2/+3、抗性护甲 ×10、武器 +1/+2/+3）。

真通用条目只声明附魔层（rarity / 同调 / ``ac_bonus`` / ``worn`` / 来源），绝不
重抄基础物品字段；实例在 ``item_ref`` 旁挂 ``base_item_ref``，由
:func:`src.rulesets.dnd2024.items.composition.resolve_item` 唯一解析成一件完整
物品。断言分四层：

1. 加载期：16 个 id 过整包校验、都带来源书与 SRD 范围、双 locale 有显示名；
   层声明基础字段 / ``item_type`` 与 ``base_kind`` 不一致 / 非法 ``base_kind``
   一律在加载期拒绝；
2. 解析：``resolve_item`` 合并基础字段、层字段覆盖、``worn`` 拼接、名字占位符
   ``{base}`` 替换；缺基座 / 错类型 / 层叠层 / 未知物品 fail closed；
3. 机制：AC 派生（含同调门控与无基座跳过）、护甲训练、``worn`` 抗性与武器
   加值都从解析结果读；
4. 端到端：``grant_reward_to_sheet`` → 装备 → reconcile，``base_item_ref`` 随
   行与 canonical 实例往返，战斗攻击档案与双手持握按基座武器解析。
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.commands.state_update_applier import StateUpdateApplier
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.derivation import (
    derive_armor_class,
    derive_armor_training_state,
)
from src.rulesets.dnd2024.character.item_targets import owned_item_instances
from src.rulesets.dnd2024.combat.engine import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.primitives import two_handed_weapon_refs
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.composition import (
    BASE_NAME_PLACEHOLDER,
    resolve_item,
)
from src.rulesets.dnd2024.items.worn import worn_effects
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services.characters import grant_reward_to_sheet

from dnd2024_monk_common import SequenceRng, monk_instance, start_combat

DAMAGE_TYPES = (
    "acid", "cold", "fire", "force", "lightning",
    "necrotic", "poison", "psychic", "radiant", "thunder",
)
ZH_DAMAGE_TYPES = {
    "acid": "强酸", "cold": "寒冷", "fire": "火焰", "force": "力场",
    "lightning": "闪电", "necrotic": "黯蚀", "poison": "毒素",
    "psychic": "心灵", "radiant": "光耀", "thunder": "雷鸣",
}
EN_ARMOR_RARITY = {
    "armor_plus_1": ("rare", 1),
    "armor_plus_2": ("very_rare", 2),
    "armor_plus_3": ("legendary", 3),
}
EN_WEAPON_RARITY = {
    "weapon_plus_1": "uncommon",
    "weapon_plus_2": "rare",
    "weapon_plus_3": "very_rare",
}
LAYER_IDS = (
    *EN_ARMOR_RARITY,
    *EN_WEAPON_RARITY,
    *(f"armor_of_{kind}_resistance" for kind in DAMAGE_TYPES),
)
ABILITIES = {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


class _PatchedBundle:
    """Patch one item row of the real bundle while keeping its manifest."""

    def __init__(self, bundle, patches: dict[str, dict]) -> None:
        self._bundle = bundle
        self._patches = patches

    def get(self, kind: str, entity_id: str = ""):
        patched = self._patches.get(entity_id) if kind == "item" else None
        if patched is not None:
            return patched
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        rows = self._bundle.list(kind)
        if kind != "item":
            return rows
        return [self._patches.get(str(row.get("id") or ""), row) for row in rows]

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _patched_item(bundle, item_id: str, mutate) -> _PatchedBundle:
    item = deepcopy(bundle.get("item", item_id))
    mutate(item)
    return _PatchedBundle(bundle, {item_id: item})


# --------------------------------------------------------------------------
# 1. 加载期
# --------------------------------------------------------------------------

def test_all_sixteen_generic_layers_are_srd_scoped(bundle) -> None:
    for item_id in LAYER_IDS:
        item = bundle.get("item", item_id)
        assert isinstance(item, dict), item_id
        assert item.get("source_ref", "").startswith("dmg-2024:treasure:"), item_id
        assert item.get("srd_scope", "").startswith("srd-5.2.1:p"), item_id
        assert item.get("base_kind") in {"armor", "weapon"}, item_id
        assert item.get("automation_level") == "deterministic", item_id


def test_generic_layer_rarity_attunement_and_srd_pages(bundle) -> None:
    for item_id, (rarity, bonus) in EN_ARMOR_RARITY.items():
        item = bundle.get("item", item_id)
        assert item["rarity"] == rarity, item_id
        assert item["ac_bonus"] == bonus, item_id
        assert item["requires_attunement"] is False, item_id
        assert item["srd_scope"] == "srd-5.2.1:p210:magic-item:9", item_id
        assert item["base_kind"] == "armor" and item["item_type"] == "armor"
    for item_id, rarity in EN_WEAPON_RARITY.items():
        item = bundle.get("item", item_id)
        assert item["rarity"] == rarity, item_id
        assert item["requires_attunement"] is False, item_id
        assert item["srd_scope"] == "srd-5.2.1:p253:magic-item:253", item_id
        assert item["base_kind"] == "weapon" and item["item_type"] == "weapon"
        assert [row["mode"] for row in item["worn"]] == ["attack_bonus", "damage_bonus"]
    for kind in DAMAGE_TYPES:
        item_id = f"armor_of_{kind}_resistance"
        item = bundle.get("item", item_id)
        assert item["rarity"] == "rare", item_id
        assert item["requires_attunement"] is True, item_id
        assert item["srd_scope"] == "srd-5.2.1:p210:magic-item:11", item_id
        assert item["worn"] == [{"mode": "resistance", "damage_type": kind}], item_id


def test_generic_layers_have_display_names_in_both_locales(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    for item_id in LAYER_IDS:
        en_name = str(en.get("item", item_id).get("name") or "")
        zh_name = str(zh.get("item", item_id).get("name") or "")
        assert en_name and zh_name, item_id
        if item_id.startswith("weapon_plus") or item_id.startswith("armor_plus"):
            assert en_name == zh_name == f"{BASE_NAME_PLACEHOLDER} +{item_id[-1]}"
        elif item_id.startswith("armor_of_"):
            kind = item_id.removeprefix("armor_of_").removesuffix("_resistance")
            assert en_name == f"Armor of {kind.title()} Resistance", item_id
            assert zh_name == f"{ZH_DAMAGE_TYPES[kind]}抗性护甲", item_id


def test_both_locale_bundles_pass_item_declaration_validation(runtime) -> None:
    for locale in ("en", "zh-CN"):
        validate_item_declarations(runtime.load_bundle(locale))


def test_enchantment_layer_must_not_declare_base_item_fields(bundle) -> None:
    for item_id, field, value in (
        ("armor_plus_1", "ac_base", 12),
        ("armor_of_fire_resistance", "category", "heavy"),
        ("weapon_plus_1", "damage", "1d8"),
        ("weapon_plus_2", "damage_dice", "1d8"),
    ):
        patched = _patched_item(bundle, item_id, lambda item: item.__setitem__(field, value))
        with pytest.raises(ItemActivationError, match=f"must not declare base item field: {field}"):
            validate_item_declarations(patched)


def test_enchantment_layer_item_type_must_match_base_kind(bundle) -> None:
    patched = _patched_item(
        bundle, "armor_of_fire_resistance",
        lambda item: item.__setitem__("item_type", "weapon"),
    )
    with pytest.raises(ItemActivationError, match="item_type must match base_kind"):
        validate_item_declarations(patched)


def test_unknown_base_kind_is_rejected(bundle) -> None:
    patched = _patched_item(
        bundle, "armor_plus_1", lambda item: item.__setitem__("base_kind", "shield"),
    )
    with pytest.raises(ItemActivationError, match="base_kind must be armor or weapon"):
        validate_item_declarations(patched)


# --------------------------------------------------------------------------
# 2. resolve_item：唯一解析入口
# --------------------------------------------------------------------------

def test_resolve_armor_layer_merges_base_and_bonus(bundle) -> None:
    resolved = resolve_item(bundle, "item:armor_plus_2", "item:plate")
    assert resolved is not None
    assert resolved["name"] == "Plate Armor +2"
    assert resolved["item_type"] == "armor"
    assert resolved["ac_base"] == 18
    assert resolved["ac_bonus"] == 2
    assert resolved["category"] == "heavy"
    assert resolved["strength_minimum"] == 15
    assert resolved["stealth_disadvantage"] is True
    assert resolved["rarity"] == "very_rare"
    assert resolved["requires_attunement"] is False
    assert resolved["base_item_ref"] == "item:plate"
    # 解析不写回定义：基础物品本身没有附魔字段。
    assert "ac_bonus" not in bundle.get("item", "plate")
    assert "base_item_ref" not in bundle.get("item", "plate")


def test_resolve_weapon_layer_keeps_base_stats_and_appends_worn(bundle) -> None:
    resolved = resolve_item(bundle, "item:weapon_plus_1", "item:longsword")
    assert resolved is not None
    assert resolved["name"] == "Longsword +1"
    assert resolved["damage"] == "1d8"
    assert resolved["item_type"] == "weapon"
    assert resolved["rarity"] == "uncommon"
    assert resolved["worn"] == [
        {"mode": "attack_bonus", "value": 1, "applies_to": "this_weapon"},
        {"mode": "damage_bonus", "value": 1, "applies_to": "this_weapon"},
    ]
    assert resolved["base_item_ref"] == "item:longsword"


def test_resolve_resistance_armor_uses_fixed_layer_name(bundle) -> None:
    resolved = resolve_item(bundle, "item:armor_of_fire_resistance", "item:chain_mail")
    assert resolved is not None
    assert resolved["name"] == "Armor of Fire Resistance"
    assert resolved["ac_base"] == 16
    assert resolved["category"] == "heavy"
    assert resolved["requires_attunement"] is True
    assert resolved["worn"] == [{"mode": "resistance", "damage_type": "fire"}]


def test_resolve_localizes_composite_names(runtime) -> None:
    zh = runtime.load_bundle("zh-CN")
    armor = resolve_item(zh, "item:armor_plus_1", "item:chain_mail")
    weapon = resolve_item(zh, "item:weapon_plus_3", "item:longsword")
    resistance = resolve_item(zh, "item:armor_of_thunder_resistance", "item:chain_mail")
    assert armor is not None and armor["name"] == "链甲 +1"
    assert weapon is not None and weapon["name"] == "长剑 +3"
    assert resistance is not None and resistance["name"] == "雷鸣抗性护甲"


def test_resolve_plain_item_returns_copy_without_layer_fields(bundle) -> None:
    resolved = resolve_item(bundle, "item:chain_mail", "item:armor_plus_1")
    assert resolved is not None
    assert resolved["ac_base"] == 16
    assert "base_item_ref" not in resolved
    assert "ac_bonus" not in resolved
    resolved["ac_base"] = 99
    assert bundle.get("item", "chain_mail")["ac_base"] == 16


@pytest.mark.parametrize(
    ("item_ref", "base_item_ref"),
    [
        ("item:armor_plus_1", None),
        ("item:armor_plus_1", ""),
        ("item:armor_plus_1", "item:missing_base"),
        ("item:armor_plus_1", "item:longsword"),
        ("item:weapon_plus_1", "item:chain_mail"),
        ("item:armor_plus_1", "item:armor_plus_2"),
        ("item:weapon_plus_1", "item:weapon_plus_2"),
        ("item:armor_plus_1", "armor_plus_1@inst-1"),
        ("item:missing_item", "item:chain_mail"),
        ("", "item:chain_mail"),
    ],
)
def test_resolve_fails_closed(bundle, item_ref, base_item_ref) -> None:
    assert resolve_item(bundle, item_ref, base_item_ref) is None


# --------------------------------------------------------------------------
# 3. 机制读者经解析入口读基础字段
# --------------------------------------------------------------------------

def test_armor_class_resolves_armor_layers(bundle) -> None:
    chain = {"item_ref": "item:armor_plus_1", "base_item_ref": "item:chain_mail"}
    plate = {"item_ref": "item:armor_plus_3", "base_item_ref": "item:plate"}
    leather = {"item_ref": "item:armor_plus_1", "base_item_ref": "item:leather_armor"}
    harness = [
        "armor_category:light", "armor_category:medium", "armor_category:heavy",
    ]
    assert derive_armor_class(
        ABILITIES, [chain], bundle, armor_category_refs=harness,
    ) == 17
    assert derive_armor_class(
        ABILITIES, [plate], bundle, armor_category_refs=harness,
    ) == 21
    # 轻型护甲仍吃敏捷加值（Dex 16 = +3）：11 + 3 + 1。
    dexed = {**ABILITIES, "dex": 16}
    assert derive_armor_class(
        dexed, [leather], bundle, armor_category_refs=harness,
    ) == 15


def test_armor_class_skips_layer_without_usable_base(bundle) -> None:
    warnings: list[str] = []
    # 只有层的裸 ref 没有 base：不能当作无基础 AC 的护甲，也不能猜基座。
    result = derive_armor_class(
        ABILITIES, ["item:armor_plus_1"], bundle,
        armor_category_refs=["armor_category:heavy"], warnings=warnings,
    )
    assert result == 10
    assert any("item:armor_plus_1" in warning for warning in warnings)


def test_armor_of_resistance_keeps_base_ac_and_gates_resistance(bundle) -> None:
    entry = {
        "item_ref": "item:armor_of_fire_resistance",
        "base_item_ref": "item:chain_mail",
    }
    assert derive_armor_class(
        ABILITIES, [entry], bundle, armor_category_refs=["armor_category:heavy"],
    ) == 16
    unbound = worn_effects(
        {"equipment_refs": ["item:armor_of_fire_resistance"], "attuned_refs": []},
        bundle,
    )
    assert "fire" not in unbound.resistance
    bound = worn_effects(
        {
            "equipment_refs": ["item:armor_of_fire_resistance"],
            "attuned_refs": ["item:armor_of_fire_resistance"],
        },
        bundle,
    )
    assert bound.resistance == {"fire": "item:armor_of_fire_resistance"}


@pytest.mark.parametrize("kind", DAMAGE_TYPES)
def test_each_resistance_armor_resolves_to_its_damage_type(bundle, kind) -> None:
    item_id = f"armor_of_{kind}_resistance"
    bound = worn_effects(
        {
            "equipment_refs": [f"item:{item_id}"],
            "attuned_refs": [f"item:{item_id}"],
        },
        bundle,
    )
    assert bound.resistance == {kind: f"item:{item_id}"}


def test_armor_training_resolves_layer_base_requirements(bundle) -> None:
    state = derive_armor_training_state(
        {"str": 10},
        [{"item_ref": "item:armor_plus_1", "base_item_ref": "item:plate"}],
        ["armor_category:heavy"],
        bundle,
    )
    assert state == {
        "untrained_armor_worn": False,
        "speed_penalty": 10,
        "stealth_disadvantage": True,
    }
    untrained = derive_armor_training_state(
        {"str": 15},
        [{"item_ref": "item:armor_plus_1", "base_item_ref": "item:plate"}],
        [],
        bundle,
    )
    assert untrained["untrained_armor_worn"] is True
    assert untrained["speed_penalty"] == 0
    # 只有层没有基座：读不出类别/需求，跳过而不是猜一件重甲。
    bare = derive_armor_training_state(
        {"str": 10}, ["item:armor_plus_1"], ["armor_category:heavy"], bundle,
    )
    assert bare == {
        "untrained_armor_worn": False,
        "speed_penalty": 0,
        "stealth_disadvantage": False,
    }


def test_weapon_layer_worn_bonus_is_keyed_by_layer_ref(bundle) -> None:
    worn = worn_effects(
        {"equipment_refs": ["item:weapon_plus_1"], "attuned_refs": []}, bundle,
    )
    assert worn.attack_bonus == {"item:weapon_plus_1": 1}
    assert worn.damage_bonus == {"item:weapon_plus_1": 1}
    assert worn_effects(
        {"equipment_refs": ["item:weapon_plus_1@inst-3"], "attuned_refs": []},
        bundle,
    ).damage_bonus == {"item:weapon_plus_1": 1}


# --------------------------------------------------------------------------
# 4. 端到端：授予 -> 装备 -> reconcile -> 战斗视图
# --------------------------------------------------------------------------

def _draft(runtime: Dnd2024Runtime) -> dict:
    choices = runtime.builder_choices(None, {
        "locale": "en",
        "class_ref": "class:fighter",
        "background_ref": "background:soldier",
        "species_ref": "species:human",
    })
    class_entity = runtime.load_bundle("en").get("class", "fighter")
    draft = {
        "locale": "en",
        "name": "IT9 Hero",
        "level": 1,
        "alignment": "neutral_good",
        "ability_method": "standard_array",
        "base_abilities": class_entity["recommended_standard_array"],
        "background_ability_bonuses": {"str": 2, "con": 1},
        "class_ref": "class:fighter",
        "species_ref": "species:human",
        "background_ref": "background:soldier",
        "class_skill_refs": [
            item["ref"] for item in choices["class_skills"][:choices["class_skill_count"]]
        ],
        "equipment_package_ref": choices["equipment_packages"][0]["ref"],
        "background_equipment_package_ref": choices["background_equipment_packages"][0]["ref"],
        "language_refs": ["language:common", "language:dwarvish", "language:elvish"],
    }
    draft["class_feature_feat_choices"] = {"fighting_style": "feat:archery"}
    choices = runtime.builder_choices(None, draft)
    if choices["species_sizes"]:
        draft["species_size"] = "medium"
    species_choices = {}
    for choice in choices["species_choices"]:
        options = choice.get("option_ids") or choice.get("option_refs") or []
        species_choices[choice["id"]] = options[0]
    if species_choices:
        draft["species_choice_answers"] = species_choices
    if choices["species_skill_count"]:
        draft["species_skill_refs"] = [choices["species_skills"][0]["ref"]]
    if choices["species_feat_count"]:
        draft["species_feat_refs"] = ["feat:alert"]
    if choices["class_tool_count"]:
        draft["class_tool_refs"] = [
            item["ref"] for item in choices["class_tools"][:choices["class_tool_count"]]
        ]
    return draft


class _Registry:
    def __init__(self, runtime) -> None:
        self._runtime = runtime

    def resolve(self, template):
        return self._runtime


class _Game:
    def __init__(self, runtime: Dnd2024Runtime) -> None:
        self.runtime = runtime
        sheet = runtime.finalize_character(None, _draft(runtime))
        self.instance = GameInstance(("web", "it9", "bot"))
        self.instance.state = GameState.ACTIVE_ACTION
        self.instance.round_number = 1
        self.instance.language = "en"
        self.instance.players["p1"] = {
            "character_name": "IT9 Hero", "character_sheet": sheet,
        }
        self._applier = StateUpdateApplier(
            Path("."), None, lambda *a, **k: {}, ruleset_registry=_Registry(runtime),
        )
        self._applier._load_rule = lambda instance: SimpleNamespace(
            rule_id="dnd2024_srd", template={},
        )

    def apply(self, update: dict) -> None:
        self._applier.apply_state_update(self.instance, update)

    @property
    def sheet(self) -> dict:
        return self.instance.get_character_sheet("p1")

    @property
    def canonical(self) -> dict:
        return self.sheet["ruleset_character"]

    @property
    def armor_class(self) -> int:
        return self.canonical["derived"]["armor_class"]

    def strip(self) -> None:
        while True:
            rows = list(self.sheet.get("equipment") or [])
            if not rows:
                break
            row = rows[0]
            self.apply({"players": {"p1": {"equipment_ops": [{
                "op": "unequip",
                "name": str(row.get("name") or ""),
                "instance_id": str(row.get("instance_id") or ""),
            }]}}})

    def grant(self, name: str, item_ref: str, base_item_ref: str) -> None:
        grant_reward_to_sheet(self.sheet, {
            "name": name,
            "category": "equipment",
            "item_ref": item_ref,
            "base_item_ref": base_item_ref,
        })

    def equip(self, name: str) -> str:
        rows = [
            row for row in self.sheet.get("inventory") or []
            if isinstance(row, dict) and row.get("name") == name
        ]
        assert len(rows) == 1, (name, rows)
        instance_id = str(rows[0].get("instance_id") or "")
        self.apply({"players": {"p1": {"equipment_ops": [{
            "op": "equip", "name": name, "instance_id": instance_id,
        }]}}})
        return instance_id

    def combat_actor(self) -> dict:
        engine = Dnd2024CombatEngine(bundle=self.runtime.load_bundle("en"))
        return engine._player_view("p1", self.canonical)

    def combat_attacks(self) -> list[dict]:
        engine = Dnd2024CombatEngine(bundle=self.runtime.load_bundle("en"))
        return engine._available_attacks(self.combat_actor())


def test_reward_grant_writes_base_item_ref_onto_the_row(runtime) -> None:
    game = _Game(runtime)
    game.grant("Chain Mail +1", "item:armor_plus_1", "item:chain_mail")
    rows = [
        row for row in game.sheet["inventory"]
        if row.get("name") == "Chain Mail +1"
    ]
    assert len(rows) == 1
    assert rows[0]["item_ref"] == "item:armor_plus_1"
    assert rows[0]["base_item_ref"] == "item:chain_mail"
    owned = [
        entry for entry in owned_item_instances(game.sheet, game.canonical)
        if entry["item_ref"] == "item:armor_plus_1"
    ]
    assert len(owned) == 1
    assert owned[0]["base_item_ref"] == "item:chain_mail"


def test_magic_armor_equipped_end_to_end_raises_ac_and_projects_base(runtime) -> None:
    game = _Game(runtime)
    game.strip()
    base_ac = game.armor_class
    game.grant("Chain Mail +1", "item:armor_plus_1", "item:chain_mail")
    assert game.armor_class == base_ac

    instance_id = game.equip("Chain Mail +1")
    assert game.armor_class == 17
    items = game.canonical["equipment"]["items"]
    assert items == [{
        "instance_id": instance_id,
        "item_ref": "item:armor_plus_1",
        "slot": "body",
        "base_item_ref": "item:chain_mail",
    }]
    live = next(
        row for row in game.sheet["equipment"]
        if row.get("instance_id") == instance_id
    )
    assert live["base_item_ref"] == "item:chain_mail"
    assert live["rarity"] == "rare"
    assert live["item_ref"] == "item:armor_plus_1"


def test_magic_weapon_equipped_end_to_end_borrows_base_profile(runtime) -> None:
    game = _Game(runtime)
    game.strip()
    game.grant("Longsword +1", "item:weapon_plus_1", "item:longsword")
    instance_id = game.equip("Longsword +1")
    actor = game.combat_actor()
    assert actor["worn"]["attack_bonus"] == {"item:weapon_plus_1": 1}
    assert actor["worn"]["damage_bonus"] == {"item:weapon_plus_1": 1}

    attacks = [
        attack for attack in game.combat_attacks()
        if not attack.get("unarmed")
    ]
    assert len(attacks) == 1
    profile = attacks[0]
    assert profile["weapon_ref"] == f"item:weapon_plus_1@{instance_id}"
    assert profile["item_ref"] == "item:weapon_plus_1"
    assert profile["id"] == "longsword"
    assert profile["name"] == "Longsword +1"
    assert profile["damage"] == "1d8"
    assert profile["mastery"] == "sap"
    assert profile["category"] == "martial"
    assert profile["two_handed"] is False


def test_two_handed_layer_weapon_uses_base_weapon_grip(runtime) -> None:
    game = _Game(runtime)
    game.strip()
    game.grant("Greatsword +1", "item:weapon_plus_1", "item:greatsword")
    instance_id = game.equip("Greatsword +1")
    engine = Dnd2024CombatEngine(bundle=runtime.load_bundle("en"))
    actor = game.combat_actor()
    addressed = f"item:weapon_plus_1@{instance_id}"
    assert two_handed_weapon_refs(actor, engine.catalog.weapons) == {
        "item:weapon_plus_1", addressed,
    }
    hands = engine._default_hands(actor)
    assert hands == {"left": addressed, "right": addressed}


def test_layer_without_base_is_not_projected_as_worn_armor(runtime) -> None:
    game = _Game(runtime)
    game.strip()
    unarmored = game.armor_class
    # 行上的基座与层不匹配（护甲层挂武器基座）：标注时剔除，不能算成护甲。
    game.grant("Broken Armor", "item:armor_plus_1", "item:longsword")
    game.equip("Broken Armor")
    assert game.armor_class == unarmored
    items = game.canonical["equipment"]["items"]
    assert len(items) == 1
    assert "base_item_ref" not in items[0]


def test_layer_weapons_on_different_bases_enable_the_light_extra_attack(runtime) -> None:
    """Light 的"另一把武器"按基座定义判：+1 短剑与 +1 弯刀是两把不同武器。

    两者共享附魔层 ``item:weapon_plus_1``；若按层定义 id 比较会被当成同一
    把，动作坞不列追加攻击、结算也拒绝。这里走真实链路验证两侧一致。
    """

    game = _Game(runtime)
    game.strip()
    game.grant("Shortsword +1", "item:weapon_plus_1", "item:shortsword")
    game.grant("Scimitar +1", "item:weapon_plus_1", "item:scimitar")
    game.equip("Shortsword +1")
    rows = [
        row for row in game.sheet.get("inventory") or []
        if isinstance(row, dict) and row.get("name") == "Scimitar +1"
    ]
    assert len(rows) == 1
    game.apply({"players": {"p1": {"equipment_ops": [{
        "op": "equip", "name": "Scimitar +1",
        "instance_id": str(rows[0].get("instance_id") or ""),
        "slot": "off_hand",
    }]}}})
    profiles = {
        str(attack["id"]): str(attack["weapon_ref"])
        for attack in game.combat_attacks()
        if not attack.get("unarmed")
    }
    assert set(profiles) == {"shortsword", "scimitar"}
    shortsword, scimitar = profiles["shortsword"], profiles["scimitar"]
    assert shortsword != scimitar
    # Savage Attacker's window would hold a pending decision over the attack.
    refs = game.canonical.setdefault("features", {}).setdefault("feat_refs", [])
    if "feat:savage_attacker" in refs:
        refs.remove("feat:savage_attacker")

    engine, instance = monk_instance(runtime, game.sheet, uid="gm")
    start_combat(engine, instance)
    version = ruleset_runtime.state(instance)["version"]
    first = engine.resolve_intent(instance, {
        "intent_id": f"layer-light-{version}", "type": "attack",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": "enemy:goblin-1",
        "weapon_ref": shortsword,
    }, SequenceRng([15, 4]))
    assert first["ok"] is True, first
    engine.apply_batch(instance, first["event_batch"])

    rows = [
        action for action in engine.available_intents(instance, instance.gm_uid)
        if action["type"] == "light_attack"
    ]
    offered = {
        str(weapon["weapon_ref"])
        for row in rows for weapon in row.get("weapons") or []
    }
    assert scimitar in offered, rows
    assert shortsword not in offered, rows

    version = ruleset_runtime.state(instance)["version"]
    extra = engine.resolve_intent(instance, {
        "intent_id": f"layer-light-extra-{version}", "type": "attack",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": "enemy:goblin-1",
        "weapon_ref": scimitar, "light_extra_attack": True,
    }, SequenceRng([15, 4]))
    assert extra["ok"] is True, extra
