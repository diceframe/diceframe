"""IT-20：魔法武器的命中/暴击附伤（``weapon_riders``）。

武器物品可以在顶层声明 ``weapon_riders``：``on: "hit"`` 的条目在命中时作为
攻击的一部分追加一段独立抗性伤害（重击按规则翻倍骰数），可按/排除生物类型，
并可附带一次豁免挂状态；``on: "crit"`` 的条目只在攻击检定掷出自然 20 时触发
（原文 "roll a 20 on the d20"），支持额外伤害与攻击者等量临时 HP。

本片落盘/转换的纯行：

* ``dragon_slayer``、``giant_slayer``：guided → deterministic；
* ``vicious_weapon``、``sword_of_life_stealing``：新增物品 + 双语 locale +
  ``base_weapon: longsword`` 档案行。

其余已 guided 的魔法武器（``frost_brand`` / ``holy_avenger`` / ``sun_blade`` /
``mace_of_smiting`` / ``thunderous_greatclub``）只接管能自动的附伤/暴击部分，
``guided_choice`` 收窄到仍然手工的剩余能力。
"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.catalog import (
    DICE_RE,
    FLAT_DAMAGE_RE,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.features.equipment import Dnd2024EquipmentCatalog
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.weapon_riders import (
    WEAPON_RIDER_DAMAGE_TYPES,
    WEAPON_RIDER_DICE_RE,
    WEAPON_RIDER_FLAT_RE,
    WEAPON_RIDER_TRIGGERS,
    item_weapon_riders,
)

from src.rulesets.dnd2024.items.worn import (
    WORN_DAMAGE_TYPES,
    worn_effects,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


PLAYER = "player:gm"
GOBLIN = "enemy:goblin-1"

EXPECTED_RIDERS: dict[str, list[dict[str, Any]]] = {
    "dragon_slayer": [
        {
            "on": "hit", "dice": "3d6", "damage_type": "weapon",
            "vs_creature_types": ["dragon"],
        },
    ],
    "giant_slayer": [
        {
            "on": "hit", "dice": "2d6", "damage_type": "weapon",
            "vs_creature_types": ["giant"],
            "save": {
                "ability": "str", "dc": 15,
                "condition": "prone", "duration": "until_stand",
            },
        },
    ],
    "frost_brand": [
        {"on": "hit", "dice": "1d6", "damage_type": "cold"},
    ],
    "holy_avenger": [
        {
            "on": "hit", "dice": "2d10", "damage_type": "radiant",
            "vs_creature_types": ["fiend", "undead"],
        },
    ],
    "sun_blade": [
        {
            "on": "hit", "dice": "1d8", "damage_type": "radiant",
            "vs_creature_types": ["undead"],
        },
    ],
    "mace_of_smiting": [
        {
            "on": "crit", "dice": "7", "damage_type": "bludgeoning",
            "except_creature_types": ["construct"],
        },
        {
            "on": "crit", "dice": "14", "damage_type": "bludgeoning",
            "vs_creature_types": ["construct"],
        },
    ],
    "thunderous_greatclub": [
        {"on": "hit", "dice": "1d8", "damage_type": "thunder"},
    ],
    "vicious_weapon": [
        {"on": "hit", "dice": "2d6", "damage_type": "weapon"},
    ],
    "sword_of_life_stealing": [
        {
            "on": "crit", "dice": "15", "damage_type": "necrotic",
            "except_creature_types": ["construct", "undead"],
            "gain_temp_hp": True,
        },
    ],
    "dwarven_thrower": [
        {
            "on": "hit", "dice": "1d8", "damage_type": "force",
            "attack_kinds": ["ranged_weapon"],
            "except_creature_types": ["giant"],
        },
        {
            "on": "hit", "dice": "2d8", "damage_type": "force",
            "attack_kinds": ["ranged_weapon"],
            "vs_creature_types": ["giant"],
        },
    ],
    "mace_of_disruption": [
        {
            "on": "hit", "dice": "2d6", "damage_type": "radiant",
            "vs_creature_types": ["fiend", "undead"],
        },
    ],
    "sword_of_sharpness": [
        {"on": "crit", "dice": "14", "damage_type": "slashing"},
    ],
    "sword_of_wounding": [
        {
            "on": "hit", "dice": "2d6", "damage_type": "necrotic",
            "save": {
                "ability": "con", "dc": 15,
                "condition": "cannot_regain_hp", "duration": "1_hour",
                "repeat_save": "holder_turn_end",
            },
        },
    ],
    "staff_of_striking": [
        {
            "on": "hit", "dice": "1d6", "damage_type": "force",
            "attack_kinds": ["melee_weapon"],
            "charge_cost": {"min": 1, "max": 3},
        },
    ],
    "dagger_of_venom": [
        {
            "on": "hit", "dice": "2d10", "damage_type": "poison",
            "requires_state": "coated",
            "save": {
                "ability": "con", "dc": 15,
                "condition": "poisoned", "duration": "1_minute",
                "damage_on_success": "none",
            },
        },
    ],
    "flame_tongue": [
        {
            "on": "hit", "dice": "2d6", "damage_type": "fire",
            "requires_state": "lit",
        },
    ],
}


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum, f"{value} not in [{minimum}, {maximum}]"
        return value


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


class _PatchedItems:
    """只替换 ``get``/``list`` 的物品补丁包，其余委托给真 bundle。"""

    def __init__(self, bundle: Any, patches: dict[str, dict]) -> None:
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
        out = []
        for row in rows:
            item_id = str(row.get("id") or "")
            out.append(self._patches.get(item_id, row))
        return out

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _patched_item(bundle, item_id: str, mutate) -> Any:
    item = deepcopy(bundle.get("item", item_id))
    mutate(item)
    return _PatchedItems(bundle, {item_id: item})


# --------------------------------------------------------------------------
# 1. 数据与形状
# --------------------------------------------------------------------------

def test_raw_items_declare_expected_weapon_riders(bundle) -> None:
    declared = {
        item["id"]: item["weapon_riders"]
        for item in bundle.list("item")
        if item.get("weapon_riders") is not None
    }
    assert declared == EXPECTED_RIDERS


def test_weapon_rider_vocabulary_mirrors_the_catalog_and_worn_sets() -> None:
    assert WEAPON_RIDER_TRIGGERS == {"hit", "crit"}
    assert WEAPON_RIDER_DAMAGE_TYPES == WORN_DAMAGE_TYPES | {"weapon"}
    assert WEAPON_RIDER_DICE_RE.pattern == DICE_RE.pattern
    assert WEAPON_RIDER_FLAT_RE.pattern == FLAT_DAMAGE_RE.pattern


def test_new_magic_weapons_inherit_longsword_profiles(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    equipment = Dnd2024EquipmentCatalog.from_bundle(bundle)

    # IT-21 又加了一条 dwarven_thrower 档案（继承 warhammer）。
    assert len(catalog.weapons) == 68
    assert len(equipment.weapons) == 68
    for weapon_id in ("vicious_weapon", "sword_of_life_stealing"):
        profile = catalog.weapons[weapon_id]
        assert profile["base_weapon"] == "longsword"
        assert profile["damage"] == "1d8"
        assert profile["damage_type"] == "slashing"
        assert profile["mastery"] == "sap"
        assert equipment.weapons[weapon_id]["category"] == "martial"


def test_new_items_and_counts_after_it20(runtime, bundle) -> None:
    items = list(bundle.list("item"))
    magic = [item for item in items if item["rarity"] != "none"]
    tiers: dict[str, int] = {}
    for item in items:
        tiers[item["automation_level"]] = tiers.get(item["automation_level"], 0) + 1
    scoped = [
        item for item in items
        if str(item.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]

    # IT-21 新落的两件矮人魔法物品均为 guided。
    assert len(items) == 362
    assert len(magic) == 247
    assert len(scoped) == 247
    assert tiers == {"deterministic": 156, "guided": 102, "reference": 104}

    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    expected_locales = {
        "vicious_weapon": ("Vicious Weapon", "恶毒武器",
                           "dmg-2024:treasure:vicious-weapon",
                           "srd-5.2.1:p250:magic-item:238"),
        "sword_of_life_stealing": ("Sword of Life Stealing", "窃命剑",
                                   "dmg-2024:treasure:sword-of-life-stealing",
                                   "srd-5.2.1:p248:magic-item:226"),
    }
    for item_id, (en_name, zh_name, source_ref, scope) in expected_locales.items():
        item = en.get("item", item_id)
        zh_item = zh.get("item", item_id)
        assert item["automation_level"] == "deterministic"
        assert "guided_choice" not in item
        assert item["source_ref"] == source_ref
        assert item["srd_scope"] == scope
        assert item["requires_attunement"] is (item_id == "sword_of_life_stealing")
        assert item["name"] == en_name and zh_item["name"] == zh_name
        assert item["description"].startswith(en_name + ":")
        assert zh_item["description"].startswith(zh_name + "：")


def test_converted_weapons_become_deterministic_without_guided_choice(
    runtime,
) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    for item_id in ("dragon_slayer", "giant_slayer"):
        item = en.get("item", item_id)
        zh_item = zh.get("item", item_id)
        assert item["automation_level"] == "deterministic"
        assert "guided_choice" not in item
        assert "guided_choice" not in zh_item
        assert "handled by hand" not in item["description"]
        assert "需手工" not in zh_item["description"]


def test_narrowed_guided_weapons_localize_remaining_manual_work(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    expected = {
        "frost_brand": (
            "player: track the flame-extinguishing property by hand",
            "玩家：手工处理熄灭火焰特性",
        ),
        "holy_avenger": (
            "player: track the 10/30-foot aura by hand",
            "玩家：手工处理 10/30 尺光环",
        ),
        "sun_blade": (
            "player: track the blade form and the sunlight property by hand",
            "玩家：手工记录光刃形态与阳光特性",
        ),
        "mace_of_smiting": (
            "player: use +3 attack/damage against Constructs and the destroy check by hand",
            "玩家：手工处理对构装体的 +3 攻击/伤害与摧毁检定",
        ),
        "thunderous_greatclub": (
            "player: apply the extra 3d8 Thunder damage to objects, "
            "Clap of Thunder, and Earthquake by hand",
            "玩家：手工处理对物件的额外 3d8 雷鸣伤害、雷霆霹雳与地震术",
        ),
    }
    for item_id, (en_choice, zh_choice) in expected.items():
        en_item = en.get("item", item_id)
        zh_item = zh.get("item", item_id)
        assert en_item["automation_level"] == "guided"
        assert en_item["guided_choice"] == en_choice, item_id
        assert zh_item["guided_choice"] == zh_choice, item_id
        assert zh_item["description"] != en_item["description"], item_id

    assert "handled by hand" not in en.get("item", "dragon_slayer")["description"]
    assert "extra 1d6 Cold damage" in en.get("item", "frost_brand")["description"]
    assert "extra 2d10 Radiant damage" in en.get("item", "holy_avenger")["description"]
    assert "extra 1d8 Radiant damage" in en.get("item", "sun_blade")["description"]


# --------------------------------------------------------------------------
# 2. 加载期校验：形状错误 fail closed
# --------------------------------------------------------------------------

def test_weapon_riders_only_allowed_on_a_weapon(bundle) -> None:
    patched = _patched_item(
        bundle, "bracers_of_archery",
        lambda item: item.__setitem__("weapon_riders", [
            {"on": "hit", "dice": "1d6", "damage_type": "cold"},
        ]),
    )
    with pytest.raises(ItemActivationError, match="only allowed on a weapon"):
        validate_item_declarations(patched)


@pytest.mark.parametrize("mutate,match", [
    (lambda item: item.__setitem__("weapon_riders", []),
     "must be a non-empty array"),
    (lambda item: item.__setitem__("weapon_riders", "hit"),
     "must be a non-empty array"),
    (lambda item: item["weapon_riders"].append(
        {"on": "miss", "dice": "1d6", "damage_type": "cold"}),
     "unknown weapon_rider trigger"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "3d7", "damage_type": "cold"}),
     "dice must be a dice formula or flat amount"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "0d6", "damage_type": "cold"}),
     "dice must be a dice formula or flat amount"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "sonic"}),
     "unknown weapon_rider damage type"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold", "vice": True}),
     "unknown weapon_rider field"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "vs_creature_types": ["giant"], "except_creature_types": ["undead"]}),
     "cannot declare both"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "vs_creature_types": []}),
     "non-empty array"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "vs_creature_types": ["goblin"]}),
     "unknown creature type"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "vs_creature_types": ["giant", "giant"]}),
     "duplicate creature type"),
    (lambda item: item["weapon_riders"].append(
        {"on": "crit", "dice": "1d6", "damage_type": "cold",
         "save": {"ability": "str", "dc": 15, "condition": "prone"}}),
     "only allowed on a hit rider"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "save": {"ability": "str", "dc": 15, "condition": "prone", "bonus": 1}}),
     "unknown weapon_rider save field"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "save": {"ability": "luck", "dc": 15, "condition": "prone"}}),
     "unknown saving throw ability"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "save": {"ability": "str", "dc": 0, "condition": "prone"}}),
     "save.dc must be an integer between 1 and 30"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "save": {"ability": "str", "dc": 31, "condition": "prone"}}),
     "save.dc must be an integer between 1 and 30"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "save": {"ability": "str", "dc": 15, "condition": "asleep"}}),
     "unknown condition"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "save": {"ability": "str", "dc": 15, "condition": "prone",
                  "duration": "rounds"}}),
     "save.duration is invalid"),
    (lambda item: item["weapon_riders"].append(
        {"on": "hit", "dice": "1d6", "damage_type": "cold",
         "gain_temp_hp": True}),
     "gain_temp_hp is only allowed on a crit rider"),
    (lambda item: item["weapon_riders"].append(
        {"on": "crit", "dice": "1d6", "damage_type": "cold",
         "gain_temp_hp": False}),
     "gain_temp_hp must be true"),
])
def test_malformed_weapon_riders_fail_closed_at_load(
    bundle, mutate, match: str,
) -> None:
    patched = _patched_item(bundle, "dragon_slayer", mutate)
    with pytest.raises(ItemActivationError, match=match):
        validate_item_declarations(patched)


# --------------------------------------------------------------------------
# 3. 聚合投影：按物品 ref 分桶、同调门控
# --------------------------------------------------------------------------

def test_worn_effects_projects_riders_by_item_ref_and_attunement(bundle) -> None:
    unattuned = worn_effects(
        {"equipment_refs": ["item:frost_brand"], "attuned_refs": []}, bundle,
    )
    assert unattuned.weapon_riders == {}

    attuned = worn_effects(
        {"equipment_refs": ["item:frost_brand"], "attuned_refs": ["item:frost_brand"]},
        bundle,
    )
    payload = attuned.as_payload()
    assert payload["weapon_riders"] == {
        "item:frost_brand": [
            {"on": "hit", "dice": "1d6", "damage_type": "cold"},
        ],
    }
    assert item_weapon_riders(
        payload, {"weapon_ref": "item:frost_brand@inst-1"},
    ) == [("item:frost_brand", {"on": "hit", "dice": "1d6", "damage_type": "cold"})]
    assert item_weapon_riders(payload, {"weapon_ref": "item:longsword"}) == []

    no_attunement_needed = worn_effects(
        {"equipment_refs": ["item:dragon_slayer"], "attuned_refs": []}, bundle,
    )
    assert no_attunement_needed.weapon_riders["item:dragon_slayer"] == (
        EXPECTED_RIDERS["dragon_slayer"]
    )


# --------------------------------------------------------------------------
# 4. 战斗结算：条件附伤、重击翻倍、自然 20 与临时 HP
# --------------------------------------------------------------------------

def _combat_with(
    runtime: Dnd2024Runtime, weapon_ref: str, *,
    creature_type: str = "humanoid", attuned: bool = True,
    hp: int = 100, distance: int = 5, abilities: dict[str, int] | None = None,
    resist_damage_types: list[str] | None = None,
    immune_damage_types: list[str] | None = None,
    worn_refs: list[str] | None = None,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Weapon Rider Hero"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [{
        "name": weapon_ref, "type": "weapon", "slot": "main_hand",
        "item_ref": weapon_ref,
    }]
    for worn_ref in worn_refs or []:
        sheet["equipment"].append({
            "name": worn_ref, "type": "wondrous", "slot": "accessory",
            "item_ref": worn_ref,
        })
    sheet["inventory"] = []
    attuned_refs = [weapon_ref] if attuned else []
    attuned_refs.extend(worn_refs or [])
    sheet["ruleset_character"]["attunement"] = {"refs": attuned_refs}
    reconciler = Dnd2024CharacterStateReconciler(runtime.load_bundle("en"))
    reconciler.reconcile(sheet, frozenset({"equipment"}))
    if abilities is not None:
        sheet["ruleset_character"]["abilities"].update(abilities)
        reconciler.reconcile(sheet, frozenset())
    instance = GameInstance(
        game_key=("test", "dnd2024-it20", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Weapon Rider Hero", "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    enemy: dict[str, Any] = {
        "id": "goblin-1", "name": "Target", "hp": hp, "armor_class": 5,
        "speed": 30, "position": distance, "initiative_modifier": 2,
        "creature_type": creature_type,
        "abilities": {
            "str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8,
        },
        "saving_throws": {"str": -1, "dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }
    if resist_damage_types is not None:
        enemy["resist_damage_types"] = list(resist_damage_types)
    if immune_damage_types is not None:
        enemy["immune_damage_types"] = list(immune_damage_types)
    start = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    resolved = engine.resolve_intent(instance, start, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _attack_events(
    engine: Dnd2024CombatEngine, instance: GameInstance,
    weapon_ref: str, rng: SequenceRng,
) -> dict[str, Any]:
    version = ruleset_runtime.state(instance)["version"]
    resolved = engine.resolve_intent(instance, {
        "intent_id": "it20-attack", "type": "attack", "expected_version": version,
        "submitted_by": "gm", "actor_id": PLAYER, "target_id": GOBLIN,
        "weapon_ref": weapon_ref,
    }, rng)
    assert resolved["ok"] is True, resolved
    return resolved


def _hp_events(resolved: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
    ]


def _rider_damage_events(resolved: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        event for event in _hp_events(resolved)
        if event.get("feature_id") == "weapon_rider"
    ]


def _temp_hp_events(resolved: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed"
        and event.get("resource") == "temp_hp"
    ]


def test_dragon_slayer_deals_extra_weapon_type_damage_to_dragons_only(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(
        runtime, "item:dragon_slayer", creature_type="dragon",
    )
    resolved = _attack_events(
        engine, instance, "item:dragon_slayer", SequenceRng([15, 4, 3, 3, 3]),
    )
    riders = _rider_damage_events(resolved)
    assert len(riders) == 1
    rider = riders[0]
    assert rider["amount"] == 9 and rider["rolls"] == [3, 3, 3]
    assert rider["damage_type"] == "slashing"
    assert rider["critical"] is False
    assert rider["owner_ref"] == "item:dragon_slayer"
    assert rider["source_actor_id"] == PLAYER

    plain_engine, plain_instance = _combat_with(
        runtime, "item:dragon_slayer", creature_type="humanoid",
    )
    plain = _attack_events(
        plain_engine, plain_instance, "item:dragon_slayer", SequenceRng([15, 4]),
    )
    assert _rider_damage_events(plain) == []


def test_hit_rider_dice_double_on_a_critical_hit(runtime: Dnd2024Runtime) -> None:
    engine, instance = _combat_with(
        runtime, "item:dragon_slayer", creature_type="dragon",
    )
    resolved = _attack_events(
        engine, instance, "item:dragon_slayer",
        SequenceRng([20, 4, 4, 3, 3, 3, 3, 3, 3]),
    )
    riders = _rider_damage_events(resolved)
    assert len(riders) == 1
    rider = riders[0]
    assert rider["critical"] is True
    assert rider["rolls"] == [3, 3, 3, 3, 3, 3]
    assert rider["amount"] == 18


def test_giant_slayer_extra_damage_and_prone_save(runtime: Dnd2024Runtime) -> None:
    engine, instance = _combat_with(
        runtime, "item:giant_slayer", creature_type="giant",
    )
    failed = _attack_events(
        engine, instance, "item:giant_slayer", SequenceRng([15, 4, 3, 3, 1]),
    )
    riders = _rider_damage_events(failed)
    assert len(riders) == 1
    assert riders[0]["amount"] == 6 and riders[0]["damage_type"] == "slashing"
    saves = [
        event for event in failed["event_batch"]["events"]
        if event["type"] == "check.resolved" and event.get("kind") == "saving_throw"
    ]
    assert len(saves) == 1
    assert saves[0]["ability"] == "str" and saves[0]["target"] == 15
    assert saves[0]["success"] is False
    prone = [
        event for event in failed["event_batch"]["events"]
        if event["type"] == "condition.applied" and event.get("condition") == "prone"
    ]
    assert len(prone) == 1
    assert prone[0]["duration"] == "until_stand"
    assert prone[0]["source_rider"] == "weapon_rider"
    assert prone[0]["feature_id"] == "item:giant_slayer"

    passed_engine, passed_instance = _combat_with(
        runtime, "item:giant_slayer", creature_type="giant",
    )
    passed = _attack_events(
        passed_engine, passed_instance, "item:giant_slayer",
        SequenceRng([15, 4, 3, 3, 20]),
    )
    assert len(_rider_damage_events(passed)) == 1
    assert not any(
        event["type"] == "condition.applied" and event.get("condition") == "prone"
        for event in passed["event_batch"]["events"]
    )

    plain_engine, plain_instance = _combat_with(
        runtime, "item:giant_slayer", creature_type="humanoid",
    )
    plain = _attack_events(
        plain_engine, plain_instance, "item:giant_slayer", SequenceRng([15, 4]),
    )
    assert _rider_damage_events(plain) == []
    assert not any(
        event["type"] == "check.resolved" and event.get("kind") == "saving_throw"
        for event in plain["event_batch"]["events"]
    )


def test_weapon_rider_save_respects_condition_immunity(
    runtime: Dnd2024Runtime,
) -> None:
    """A failed rider save still cannot apply a condition the target is immune to.

    The worn periapt grants ``poisoned`` immunity; the rider save fails but the
    save event carries the blocker instead of a ``condition.applied``.
    """

    periapt = "item:periapt_of_proof_against_poison"
    engine, instance = _combat_with(
        runtime, "item:giant_slayer", worn_refs=[periapt],
    )
    combat = ruleset_runtime.state(instance)["combat"]
    target = engine._actor_view(instance, combat, PLAYER)
    damage_event = {"weapon_rider_saves": [{
        "owner": "item:giant_slayer",
        "save": {
            "ability": "str", "dc": 15, "condition": "poisoned",
            "duration": "combat",
        },
    }]}

    events, damage = engine._weapon_rider_save_events(
        instance, combat, "enemy:goblin-1", target, damage_event,
        SequenceRng([1]), events=[],
    )
    assert damage == 0

    check = next(
        event for event in events
        if event["type"] == "check.resolved" and event.get("kind") == "saving_throw"
    )
    assert check["success"] is False
    assert check["blocked_condition"] == "poisoned"
    assert check["blocked_by_feature"]["feature_id"] == periapt
    assert not any(event["type"] == "condition.applied" for event in events)


def test_sword_of_life_stealing_natural_20_grants_equal_temp_hp(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(runtime, "item:sword_of_life_stealing")
    resolved = _attack_events(
        engine, instance, "item:sword_of_life_stealing", SequenceRng([20, 4, 4]),
    )
    riders = _rider_damage_events(resolved)
    assert len(riders) == 1
    assert riders[0]["damage_type"] == "necrotic"
    assert riders[0]["amount"] == 15 and riders[0]["critical"] is False
    assert riders[0]["owner_ref"] == "item:sword_of_life_stealing"
    temp = _temp_hp_events(resolved)
    assert len(temp) == 1
    assert temp[0]["target_id"] == PLAYER
    assert temp[0]["amount"] == 15 and temp[0]["delta"] == 15
    assert temp[0]["owner_ref"] == "item:sword_of_life_stealing"

    resisted_engine, resisted_instance = _combat_with(
        runtime, "item:sword_of_life_stealing",
        resist_damage_types=["necrotic"],
    )
    resisted = _attack_events(
        resisted_engine, resisted_instance, "item:sword_of_life_stealing",
        SequenceRng([20, 4, 4]),
    )
    resisted_riders = _rider_damage_events(resisted)
    assert len(resisted_riders) == 1 and resisted_riders[0]["amount"] == 7
    resisted_temp = _temp_hp_events(resisted)
    assert len(resisted_temp) == 1 and resisted_temp[0]["amount"] == 7

    construct_engine, construct_instance = _combat_with(
        runtime, "item:sword_of_life_stealing", creature_type="construct",
    )
    construct = _attack_events(
        construct_engine, construct_instance, "item:sword_of_life_stealing",
        SequenceRng([20, 4, 4]),
    )
    assert _rider_damage_events(construct) == []
    assert _temp_hp_events(construct) == []

    normal_engine, normal_instance = _combat_with(
        runtime, "item:sword_of_life_stealing",
    )
    normal = _attack_events(
        normal_engine, normal_instance, "item:sword_of_life_stealing",
        SequenceRng([15, 4]),
    )
    assert _rider_damage_events(normal) == []
    assert _temp_hp_events(normal) == []

    unattuned_engine, unattuned_instance = _combat_with(
        runtime, "item:sword_of_life_stealing", attuned=False,
    )
    unattuned = _attack_events(
        unattuned_engine, unattuned_instance, "item:sword_of_life_stealing",
        SequenceRng([20, 4, 4]),
    )
    assert _rider_damage_events(unattuned) == []
    assert _temp_hp_events(unattuned) == []


def test_vicious_weapon_adds_weapon_type_damage_to_any_creature(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(runtime, "item:vicious_weapon")
    normal = _attack_events(
        engine, instance, "item:vicious_weapon", SequenceRng([15, 4, 3, 3]),
    )
    riders = _rider_damage_events(normal)
    assert len(riders) == 1
    assert riders[0]["amount"] == 6 and riders[0]["damage_type"] == "slashing"
    assert riders[0]["critical"] is False

    crit_engine, crit_instance = _combat_with(runtime, "item:vicious_weapon")
    crit = _attack_events(
        crit_engine, crit_instance, "item:vicious_weapon",
        SequenceRng([20, 4, 4, 3, 3, 3, 3]),
    )
    crit_riders = _rider_damage_events(crit)
    assert len(crit_riders) == 1
    assert crit_riders[0]["critical"] is True
    assert crit_riders[0]["rolls"] == [3, 3, 3, 3]
    assert crit_riders[0]["amount"] == 12


def test_natural_20_crit_riders_ignore_expanded_or_auto_crit(
    bundle,
) -> None:
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    worn = worn_effects(
        {
            "equipment_refs": ["item:sword_of_life_stealing"],
            "attuned_refs": ["item:sword_of_life_stealing"],
        },
        bundle,
    ).as_payload()
    actor = {"actor_id": PLAYER, "worn": worn}
    weapon = {"weapon_ref": "item:sword_of_life_stealing"}
    target = {"creature_type": "humanoid"}

    hit_natural = engine._weapon_rider_declarations(
        actor, weapon, target, {"natural": 19, "critical": True},
        damage_type="slashing", combat={},
    )
    assert hit_natural[1] == []
    natural_20 = engine._weapon_rider_declarations(
        actor, weapon, target, {"natural": 20, "critical": True},
        damage_type="slashing", combat={},
    )
    assert len(natural_20[1]) == 1
    assert natural_20[1][0]["dice"] == "15"
    assert natural_20[1][0]["gain_temp_hp"] is True


def test_mace_of_smiting_crit_rider_is_7_or_14_against_constructs(
    runtime: Dnd2024Runtime,
) -> None:
    construct_engine, construct_instance = _combat_with(
        runtime, "item:mace_of_smiting", creature_type="construct",
    )
    construct = _attack_events(
        construct_engine, construct_instance, "item:mace_of_smiting",
        SequenceRng([20, 4, 4]),
    )
    construct_riders = _rider_damage_events(construct)
    assert len(construct_riders) == 1
    assert construct_riders[0]["amount"] == 14
    assert construct_riders[0]["damage_type"] == "bludgeoning"
    assert construct_riders[0]["critical"] is False

    humanoid_engine, humanoid_instance = _combat_with(
        runtime, "item:mace_of_smiting", creature_type="humanoid",
    )
    humanoid = _attack_events(
        humanoid_engine, humanoid_instance, "item:mace_of_smiting",
        SequenceRng([20, 4, 4]),
    )
    humanoid_riders = _rider_damage_events(humanoid)
    assert len(humanoid_riders) == 1 and humanoid_riders[0]["amount"] == 7

    normal_engine, normal_instance = _combat_with(
        runtime, "item:mace_of_smiting", creature_type="construct",
    )
    normal = _attack_events(
        normal_engine, normal_instance, "item:mace_of_smiting",
        SequenceRng([15, 4]),
    )
    assert _rider_damage_events(normal) == []


@pytest.mark.parametrize("weapon_ref,creature_type,dice_count,damage_type", [
    ("item:frost_brand", "humanoid", 1, "cold"),
    ("item:holy_avenger", "fiend", 2, "radiant"),
    ("item:holy_avenger", "undead", 2, "radiant"),
    ("item:sun_blade", "undead", 1, "radiant"),
    ("item:thunderous_greatclub", "humanoid", 1, "thunder"),
])
def test_narrowed_guided_weapons_automate_their_hit_rider(
    runtime: Dnd2024Runtime, weapon_ref: str, creature_type: str,
    dice_count: int, damage_type: str,
) -> None:
    engine, instance = _combat_with(
        runtime, weapon_ref, creature_type=creature_type,
    )
    resolved = _attack_events(
        engine, instance, weapon_ref,
        SequenceRng([15, 4, *([5] * dice_count)]),
    )
    riders = _rider_damage_events(resolved)
    assert len(riders) == 1
    assert riders[0]["owner_ref"] == weapon_ref
    assert riders[0]["damage_type"] == damage_type
    assert riders[0]["rolls"] == [5] * dice_count
    assert riders[0]["amount"] == 5 * dice_count


@pytest.mark.parametrize("weapon_ref,creature_type", [
    ("item:frost_brand", "humanoid"),
    ("item:holy_avenger", "humanoid"),
    ("item:sun_blade", "humanoid"),
])
def test_attuned_hit_riders_still_need_attunement(
    runtime: Dnd2024Runtime, weapon_ref: str, creature_type: str,
) -> None:
    engine, instance = _combat_with(
        runtime, weapon_ref, creature_type=creature_type, attuned=False,
    )
    resolved = _attack_events(
        engine, instance, weapon_ref, SequenceRng([15, 4, 3, 3]),
    )
    assert _rider_damage_events(resolved) == []
