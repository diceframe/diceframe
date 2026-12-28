"""IT-18：魔法武器档案（``base_weapon`` 继承基础武器 + 三件固定差异）。

DMG 的 22 件魔法武器此前在战斗目录里没有档案：装备后 ``attacks=[]``，攻击
意图被拒（``attack profile is not available to the actor``）。本片让目录行
可以声明 ``{"base_weapon": "<基础凡俗武器>"}``，加载期继承基础档案并叠加
覆盖；``null`` 删除继承字段。三件与基础武器有固定差异的写实：

* Energy Bow：``longbow`` + ``damage_type: force`` + 删除 ``ammunition_item_ref``；
* Sun Blade：``longsword`` + ``damage_type: radiant`` + ``finesse: true``；
* Quarterstaff of the Acrobat：``quarterstaff`` + ``thrown_range: 30`` /
  ``long_range: 120``（原文无 Light）。

其余 rider 仍由 ``guided_choice`` 手工处理；Pact of the Blade 的 conjure
候选与提交校验排除带 ``base_weapon`` 的具体魔法武器（只留 28 件基础近战
简易/军用武器）。
"""

from __future__ import annotations

import json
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
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.pact_conjure import (
    conjure_weapon_options,
    resolve_conjure_weapon_ref,
    validate_conjure_event_ref,
    validate_conjure_payload,
)
from src.rulesets.dnd2024.features.equipment import Dnd2024EquipmentCatalog
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


CATALOG = ("combat_catalog", "srd_combat_core")
GOBLIN = "enemy:goblin-1"
PLAYER = "player:gm"
ENERGY_BOW = "item:energy_bow"
SUN_BLADE = "item:sun_blade"
ACROBAT_STAFF = "item:quarterstaff_of_the_acrobat"

#: 22 件 DMG 魔法武器 + 本片前已存在、这次改成继承的 ``longsword_plus_1``
#: + IT-26 的 flame_tongue。
MAGIC_WEAPONS = {
    "berserker_axe": ("battleaxe", {}, ()),
    "dagger_of_venom": ("dagger", {}, ()),
    "defender": ("longsword", {}, ()),
    "dragon_slayer": ("longsword", {}, ()),
    "energy_bow": ("longbow", {"damage_type": "force"}, ("ammunition_item_ref",)),
    "flame_tongue": ("longsword", {}, ()),
    "frost_brand": ("longsword", {}, ()),
    "giant_slayer": ("longsword", {}, ()),
    "hammer_of_thunderbolts": ("maul", {}, ()),
    "holy_avenger": ("longsword", {}, ()),
    "longsword_plus_1": ("longsword", {}, ()),
    "luck_blade": ("longsword", {}, ()),
    "mace_of_smiting": ("mace", {}, ()),
    "nine_lives_stealer": ("longsword", {}, ()),
    "quarterstaff_of_the_acrobat": (
        "quarterstaff",
        {"thrown_range": 30, "long_range": 120},
        (),
    ),
    "rod_of_lordly_might": ("mace", {}, ()),
    "scimitar_of_speed": ("scimitar", {}, ()),
    "staff_of_striking": ("quarterstaff", {}, ()),
    "staff_of_the_woodlands": ("quarterstaff", {}, ()),
    "staff_of_thunder_and_lightning": ("quarterstaff", {}, ()),
    "sun_blade": ("longsword", {"damage_type": "radiant", "finesse": True}, ()),
    "thunderous_greatclub": ("greatclub", {}, ()),
    "trident_of_fish_command": ("trident", {}, ()),
    "vorpal_sword": ("longsword", {}, ()),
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


class _PatchedCatalogBundle:
    """只替换战斗目录的补丁包，其余委托给真 bundle。"""

    def __init__(self, bundle: Any, catalog: dict[str, Any]) -> None:
        self._bundle = bundle
        self._catalog = catalog

    def get(self, kind: str, entity_id: str = ""):
        if (kind, entity_id) == CATALOG:
            return self._catalog
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        return self._bundle.list(kind)

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _patched_weapons(bundle, mutate) -> Any:
    catalog = json.loads(json.dumps(bundle.get(*CATALOG)))
    mutate(catalog["weapons"])
    return _PatchedCatalogBundle(bundle, catalog)


# --------------------------------------------------------------------------
# 1. 数据：22 件魔法武器档案 + longsword_plus_1 改为继承
# --------------------------------------------------------------------------

def test_raw_catalog_rows_declare_inheritance_instead_of_copies(bundle) -> None:
    raw = bundle.get(*CATALOG)["weapons"]

    # IT-20 的 vicious_weapon / sword_of_life_stealing、IT-21 的 dwarven_thrower
    # 与 IT-23 的 mace_of_disruption / sword_of_sharpness / sword_of_wounding
    # 各带一条继承档案。
    assert len(raw) == 38 + len(MAGIC_WEAPONS) + 6
    assert raw["longsword_plus_1"] == {"base_weapon": "longsword"}
    assert raw["energy_bow"] == {
        "base_weapon": "longbow",
        "damage_type": "force",
        "ammunition_item_ref": None,
    }
    assert raw["sun_blade"] == {
        "base_weapon": "longsword",
        "damage_type": "radiant",
        "finesse": True,
    }
    assert raw["quarterstaff_of_the_acrobat"] == {
        "base_weapon": "quarterstaff",
        "thrown_range": 30,
        "long_range": 120,
    }
    for weapon_id, (base, overrides, removed) in MAGIC_WEAPONS.items():
        row = raw[weapon_id]
        assert row["base_weapon"] == base, weapon_id
        expected_raw = {**overrides, **{field: None for field in removed}}
        assert {
            key: value for key, value in row.items() if key != "base_weapon"
        } == expected_raw


def test_every_magic_weapon_resolves_to_base_plus_its_declared_difference(
    bundle,
) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    raw = bundle.get(*CATALOG)["weapons"]
    plain = {wid for wid, row in raw.items() if "base_weapon" not in row}

    assert len(plain) == 38
    assert len(catalog.weapons) == 38 + len(MAGIC_WEAPONS) + 6
    assert set(catalog.weapons) == set(raw)
    for weapon_id, (base_id, overrides, removed) in MAGIC_WEAPONS.items():
        expected = {
            key: value for key, value in catalog.weapons[base_id].items()
            if key not in removed
        }
        expected.update(overrides)
        expected["base_weapon"] = base_id
        assert catalog.weapons[weapon_id] == expected, weapon_id

    energy_bow = catalog.weapons["energy_bow"]
    assert energy_bow["damage_type"] == "force"
    assert "ammunition_item_ref" not in energy_bow
    assert (energy_bow["range"], energy_bow["long_range"]) == (150, 600)
    assert energy_bow["ranged"] is True and energy_bow["mastery"] == "slow"

    sun_blade = catalog.weapons["sun_blade"]
    assert sun_blade["damage_type"] == "radiant"
    assert sun_blade["finesse"] is True
    assert (sun_blade["damage"], sun_blade["damage_two_handed"]) == ("1d8", "1d10")
    assert sun_blade["mastery"] == "sap"

    acrobat = catalog.weapons["quarterstaff_of_the_acrobat"]
    assert (acrobat["thrown_range"], acrobat["long_range"]) == (30, 120)
    assert "ranged" not in acrobat
    assert "light" not in acrobat
    assert acrobat["damage"] == "1d6" and acrobat["damage_two_handed"] == "1d8"

    hammer = catalog.weapons["hammer_of_thunderbolts"]
    assert hammer["damage"] == "2d6" and hammer["two_handed"] is True
    assert hammer["mastery"] == "topple"
    assert catalog.weapons["rod_of_lordly_might"]["category"] == "simple"
    assert catalog.weapons["vorpal_sword"]["category"] == "martial"
    assert "base_weapon" not in catalog.weapons["longsword"]


def test_equipment_catalog_reads_resolved_profiles_not_inheritance_rows(
    bundle,
) -> None:
    """``features/equipment`` 曾直接拷贝 raw weapons；继承行会缺 category/ranged。"""

    equipment = Dnd2024EquipmentCatalog.from_bundle(bundle)

    assert len(equipment.weapons) == 38 + len(MAGIC_WEAPONS) + 6
    assert equipment.weapons["energy_bow"]["ranged"] is True
    assert equipment.weapons["hammer_of_thunderbolts"]["two_handed"] is True
    assert equipment.weapons["quarterstaff_of_the_acrobat"]["category"] == "simple"
    assert equipment.is_monk_weapon("item:staff_of_striking") is True
    assert equipment.is_monk_weapon("item:quarterstaff_of_the_acrobat") is True
    assert equipment.is_monk_weapon("item:vorpal_sword") is False


# --------------------------------------------------------------------------
# 2. 继承契约：覆盖 / null 删除 / 失败关闭 / 物品伤害一致
# --------------------------------------------------------------------------

@pytest.mark.parametrize("mutate,match", [
    (
        lambda w: w.__setitem__("battleaxe", {"base_weapon": "battleaxe"}),
        "inherit from itself",
    ),
    (
        lambda w: w.__setitem__("battleaxe", {"base_weapon": "no_such_weapon"}),
        "unknown base weapon",
    ),
    (
        lambda w: w.__setitem__("battleaxe", {"base_weapon": "energy_bow"}),
        "cannot inherit from a derived profile",
    ),
    (
        lambda w: w.__setitem__("battleaxe", {"base_weapon": ""}),
        "non-empty string",
    ),
    (
        lambda w: w.__setitem__("battleaxe", {"base_weapon": 7}),
        "non-empty string",
    ),
    (
        lambda w: w.__setitem__("energy_bow", {"base_weapon": "longbow", "finese": True}),
        "unknown field",
    ),
    (
        lambda w: w.__setitem__("energy_bow", {"base_weapon": "longbow", "thrown_range": None}),
        "undeclared field",
    ),
    (
        lambda w: w.__setitem__(
            "energy_bow", {"base_weapon": "longbow", "damage": "1d10"},
        ),
        "damage does not match its item",
    ),
])
def test_invalid_inheritance_fails_closed_at_load(bundle, mutate, match) -> None:
    proxy = _patched_weapons(bundle, mutate)
    with pytest.raises(CombatCatalogError, match=match):
        Dnd2024CombatCatalog.from_bundle(proxy)


@pytest.mark.parametrize("field", ["finesse", "light", "heavy", "ranged"])
def test_inherited_weapon_rejects_non_boolean_flags(bundle, field: str) -> None:
    def mutate(weapons: dict[str, Any]) -> None:
        weapons["energy_bow"] = {"base_weapon": "longbow", field: "false"}

    with pytest.raises(CombatCatalogError, match=f"{field} must be a boolean"):
        Dnd2024CombatCatalog.from_bundle(_patched_weapons(bundle, mutate))


def test_override_and_null_removal_are_applied_on_the_fly(bundle) -> None:
    def mutate(weapons: dict[str, Any]) -> None:
        weapons["energy_bow"] = {
            "base_weapon": "longbow",
            "damage_type": "force",
            "heavy": None,
            "range": 40,
        }

    proxy = _patched_weapons(bundle, mutate)
    catalog = Dnd2024CombatCatalog.from_bundle(proxy)
    profile = catalog.weapons["energy_bow"]

    assert profile["category"] == "martial"
    assert (profile["range"], profile["long_range"]) == (40, 600)
    assert profile["damage_type"] == "force"
    assert "heavy" not in profile
    assert profile["ammunition_item_ref"] == "item:arrows"
    assert profile["base_weapon"] == "longbow"


# --------------------------------------------------------------------------
# 3. 本地化：收窄三件已自动化部分的 guided_choice / description
# --------------------------------------------------------------------------

def test_three_special_weapons_localize_the_narrowed_choice_and_text(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")

    expected = {
        "energy_bow": (
            "player: resolve the Arrow of Restraint and Arrow of Transport properties by hand",
            "玩家：手工处理束缚之箭与传送之箭特性",
        ),
        "sun_blade": (
            "player: track the blade form and the sunlight property by hand",
            "玩家：手工记录光刃形态与阳光特性",
        ),
        "quarterstaff_of_the_acrobat": (
            "player: track the form changes, Acrobatics Advantage, +5 AC Reaction, and the thrown return by hand",
            "玩家：手工记录形态变化、特技检定优势、+5 AC 反应与投掷返回",
        ),
    }
    for item_id, (en_choice, zh_choice) in expected.items():
        en_item = en.get("item", item_id)
        zh_item = zh.get("item", item_id)
        assert en_item["guided_choice"] == en_choice, item_id
        assert zh_item["guided_choice"] == zh_choice, item_id
        assert en_item["guided_choice"] != zh_item["guided_choice"]
        assert zh_item["description"] != en_item["description"]

    assert "Force damage instead of Piercing" in en.get("item", "energy_bow")["description"]
    assert "力场伤害而非穿刺伤害" in zh.get("item", "energy_bow")["description"]

    sun_en = en.get("item", "sun_blade")["description"]
    sun_zh = zh.get("item", "sun_blade")["description"]
    assert "Finesse" in sun_en and "Radiant damage instead of Slashing" in sun_en
    assert "灵巧词条" in sun_zh and "光耀伤害而非挥砍伤害" in sun_zh

    acrobat_en = en.get("item", "quarterstaff_of_the_acrobat")["description"]
    acrobat_zh = zh.get("item", "quarterstaff_of_the_acrobat")["description"]
    assert "Thrown (30/120)" in acrobat_en
    assert "Light" not in acrobat_en
    assert "投掷（30/120）" in acrobat_zh
    assert "轻型" not in acrobat_zh


# --------------------------------------------------------------------------
# 4. 消费行为：Energy Bow / Sun Blade / Quarterstaff of the Acrobat
# --------------------------------------------------------------------------

def _hero_sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Magic Weapon Hero"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    return sheet


def _combat_with(
    runtime: Dnd2024Runtime, weapon_ref: str, *, distance: int,
    abilities: dict[str, int] | None = None,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    sheet = _hero_sheet(runtime)
    sheet["equipment"] = [{
        "name": weapon_ref, "type": "weapon", "slot": "main_hand",
        "item_ref": weapon_ref,
    }]
    sheet["inventory"] = []
    reconciler = Dnd2024CharacterStateReconciler(runtime.load_bundle("en"))
    reconciler.reconcile(sheet, frozenset({"equipment"}))
    if abilities is not None:
        sheet["ruleset_character"]["abilities"].update(abilities)
        reconciler.reconcile(sheet, frozenset())
    instance = GameInstance(
        game_key=("test", "dnd2024-it18", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Magic Weapon Hero", "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    start = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 80, "armor_class": 5,
            "speed": 30, "position": distance, "initiative_modifier": 2,
            "abilities": {
                "str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8,
            },
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": [{
                "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
                "damage": "1d6+2", "damage_type": "slashing", "range": 5,
            }],
        }],
    }
    resolved = engine.resolve_intent(instance, start, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _attack_events(
    engine: Dnd2024CombatEngine, instance: GameInstance, weapon_ref: str,
) -> dict[str, Any]:
    version = ruleset_runtime.state(instance)["version"]
    resolved = engine.resolve_intent(instance, {
        "intent_id": "it18-attack", "type": "attack", "expected_version": version,
        "submitted_by": "gm", "actor_id": PLAYER, "target_id": GOBLIN,
        "weapon_ref": weapon_ref,
    }, SequenceRng([15, 4]))
    assert resolved["ok"] is True, resolved
    return resolved


def _hit_check(resolved: dict[str, Any]) -> dict[str, Any]:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    )


def _hit_damage(resolved: dict[str, Any]) -> dict[str, Any]:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
    )


def test_energy_bow_deals_force_damage_without_requiring_or_consuming_arrows(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(runtime, ENERGY_BOW, distance=60)

    resolved = _attack_events(engine, instance, ENERGY_BOW)

    assert _hit_damage(resolved)["damage_type"] == "force"
    assert not any(
        event.get("type") == "dnd2024.item.consumed"
        for event in resolved["event_batch"]["events"]
    )


def test_sun_blade_deals_radiant_damage_and_uses_dex_through_finesse(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(
        runtime, SUN_BLADE, distance=5, abilities={"str": 8, "dex": 18},
    )

    resolved = _attack_events(engine, instance, SUN_BLADE)

    assert _hit_damage(resolved)["damage_type"] == "radiant"
    # 敏捷 +4 + 熟练 +2（1 级）；无灵巧时力量 -1 只会是 +1。
    assert _hit_check(resolved)["modifier"] == 6


def test_acrobat_staff_throws_from_melee_reach_to_30_120(
    runtime: Dnd2024Runtime,
) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(runtime.load_bundle("en"))
    profile = catalog.weapons["quarterstaff_of_the_acrobat"]
    engine, instance = _combat_with(runtime, ACROBAT_STAFF, distance=60)

    assert engine.attack_range_disadvantage(profile, 25) is False
    assert engine.attack_range_disadvantage(profile, 60) is True
    resolved = _attack_events(engine, instance, ACROBAT_STAFF)
    assert _hit_damage(resolved)["damage_type"] == "bludgeoning"


# --------------------------------------------------------------------------
# 5. Pact of the Blade：魔法武器不进候选、提交与重放事件均被拒
# --------------------------------------------------------------------------

def test_conjure_offers_only_the_28_plain_melee_weapons(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    options = conjure_weapon_options(catalog, bundle)
    refs = {row["item_ref"] for row in options}

    assert len(options) == 28
    expected = {
        f"item:{weapon_id}"
        for weapon_id, weapon in catalog.weapons.items()
        if not weapon.get("base_weapon")
        and not weapon.get("ranged")
        and str(weapon.get("category") or "") in {"simple", "martial"}
    }
    assert refs == expected
    assert "item:longsword" in refs
    for magic_weapon in (
        "item:longsword_plus_1", "item:vorpal_sword", "item:energy_bow",
        "item:berserker_axe", "item:quarterstaff_of_the_acrobat",
    ):
        assert magic_weapon not in refs


@pytest.mark.parametrize("magic_weapon", [
    "item:longsword_plus_1", "item:vorpal_sword", "item:energy_bow",
    "item:berserker_axe", "item:quarterstaff_of_the_acrobat",
])
def test_magic_weapons_cannot_be_conjured(bundle, magic_weapon: str) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    reason = ("", "a conjured pact weapon cannot be a magic weapon")

    assert resolve_conjure_weapon_ref(catalog.weapons, magic_weapon) == reason
    assert validate_conjure_payload(
        catalog, "weapon_ref", {"weapon_ref": magic_weapon},
    ) == reason
    assert validate_conjure_event_ref(bundle, magic_weapon) == reason
