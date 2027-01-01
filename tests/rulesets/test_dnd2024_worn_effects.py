"""IT-1：穿戴效果骨架与 +1 武器 / 护甲 / 盾牌。

断言只落在三处权威出口：加载期校验（``validate_item_declarations``）、聚合
入口（``worn_effects``）、以及战斗事件流本身。视图字段单独断一次，是因为
"形状过滤后必须为空"只能从投影看出来。
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.rulesets.dnd2024.character.derivation import derive_armor_class
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.worn import worn_effects
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


CARRIERS = ("chain_mail_plus_1", "shield_plus_1", "longsword_plus_1")
SWORD = "item:longsword_plus_1"
PLAIN_SWORD = "item:longsword"


def _worn_payload(attack=None, damage=None) -> dict:
    """十二键恒定（IT-2 §3.1，IT-3a/3b/IT-12/IT-16 各加键）：空值也必须出现，消费点才能只写 ``.get()``。"""

    return {
        "attack_bonus": dict(attack or {}),
        "damage_bonus": dict(damage or {}),
        "save_bonus": 0,
        "resistance": {}, "immunity": {}, "condition_immunity": {},
        "set_ability": {},
        "ability_bonus": {},
        "spell_bonus": {"attack": 0, "dc": 0},
        "advantage": {},
        "weapon_attack_bonus": {}, "weapon_damage_bonus": {},
        "weapon_proficiency": {},
        "ability_check_bonus": 0, "ignore_cover": {}, "disadvantage": {},
        "skill_bonus": {}, "darkvision": [],
        "critical_defense": False,
        "speed_grants": [], "difficult_terrain_immune": False,
        "speed_reduction_immune": False, "weapon_riders": {},
    }

# 盾牌 +1 是"单字段 ac_bonus 含魔法加值"的声明（3 = 普通盾牌 2 + 1）；RAW 里
# 护甲/盾牌/武器 +1 都不需同调，所以门控本身用补丁包单独验证。
PLAIN_SHIELD_AC_BONUS = 2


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
    """Patch item definitions while keeping the rest of the bundle intact."""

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
        return [self._patches.get(str(row.get("id") or ""), row) for row in rows]

    def __getattr__(self, name: str):
        # 引擎会读 bundle 的其它属性；补丁只替换物品行，其余必须透传。
        return getattr(self._bundle, name)


def _patched(bundle, item_id: str, mutate) -> _PatchedItems:
    item = json.loads(json.dumps(bundle.get("item", item_id)))
    mutate(item)
    return _PatchedItems(bundle, {item_id: item})


# --------------------------------------------------------------------------
# 加载期：形状与跨字段互斥
# --------------------------------------------------------------------------

def _set_worn(rows):
    return lambda item: item.__setitem__("worn", rows)


def _worn_row(**overrides) -> dict:
    row = {"mode": "attack_bonus", "value": 1, "applies_to": "this_weapon"}
    row.update(overrides)
    return row


BAD_WORN_DECLARATIONS = [
    ("worn-not-array", _set_worn({"mode": "attack_bonus"}), "worn must be an array"),
    ("row-not-object", _set_worn([[_worn_row()]]), "worn[0] must be an object"),
    ("unknown-mode", _set_worn([_worn_row(mode="ac_bonus")]), "unknown worn mode"),
    (
        "extra-field",
        _set_worn([{**_worn_row(), "note": "x"}]),
        "unknown worn field",
    ),
    ("zero-value", _set_worn([_worn_row(value=0)]), "worn.value"),
    ("too-large", _set_worn([_worn_row(value=4)]), "worn.value"),
    ("bool-value", _set_worn([_worn_row(value=True)]), "worn.value"),
    (
        "wrong-applies-to",
        _set_worn([_worn_row(applies_to="all_attacks")]),
        "worn.applies_to",
    ),
    (
        "duplicate-mode",
        _set_worn([_worn_row(), _worn_row()]),
        "duplicate worn mode",
    ),
]


@pytest.mark.parametrize(
    ("label", "mutate", "fragment"),
    BAD_WORN_DECLARATIONS,
    ids=[row[0] for row in BAD_WORN_DECLARATIONS],
)
def test_bad_worn_rows_fail_at_load(bundle, label, mutate, fragment) -> None:
    patched = _patched(bundle, "longsword_plus_1", mutate)

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    assert fragment in str(error.value)


def test_worn_bonus_on_armor_fails_at_load(bundle) -> None:
    patched = _patched(
        bundle,
        "chain_mail_plus_1",
        _set_worn([_worn_row()]),
    )

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    assert "only allowed on a weapon" in str(error.value)


@pytest.mark.parametrize("rarity", ["mythic", 7, None])
def test_unknown_rarity_fails_at_load(bundle, rarity) -> None:
    patched = _patched(
        bundle, "longsword_plus_1", lambda item: item.__setitem__("rarity", rarity),
    )

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    assert "unknown item rarity" in str(error.value)


def test_missing_rarity_fails_for_builtin_bundle(bundle) -> None:
    """IT-7 起内置包缺 ``rarity`` 即拒；外部包降级为 warning。"""

    patched = _patched(bundle, "longsword_plus_1", lambda item: item.pop("rarity"))

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    assert "longsword_plus_1" in str(error.value)
    assert "rarity" in str(error.value)


def test_three_carriers_load_and_declare_worn_rows(bundle) -> None:
    validate_item_declarations(bundle)

    for item_id in CARRIERS:
        assert bundle.get("item", item_id) is not None
    assert len(bundle.get("item", "longsword_plus_1")["worn"]) == 2
    # 武器必须同时是战斗目录里的档案，否则"装备了却打不出去"。
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    assert "longsword_plus_1" in catalog.weapons


# --------------------------------------------------------------------------
# 聚合入口
# --------------------------------------------------------------------------

def _actor(equipment, attuned=()) -> dict:
    return {"equipment_refs": list(equipment), "attuned_refs": list(attuned)}


def test_worn_effects_keys_are_canonical_refs(bundle) -> None:
    effects = worn_effects(_actor([SWORD]), bundle)

    assert effects.as_payload() == _worn_payload({SWORD: 1}, {SWORD: 1})


def test_attunable_item_grants_nothing_while_unattuned(bundle) -> None:
    """整组门控：未同调时该物品的全部 worn 效果都为 0。"""

    patched = _patched(
        bundle,
        "longsword_plus_1",
        lambda item: item.__setitem__("requires_attunement", True),
    )

    assert worn_effects(_actor([SWORD]), patched).as_payload() == _worn_payload()
    assert worn_effects(_actor([SWORD], [SWORD]), patched).as_payload() == (
        _worn_payload({SWORD: 1}, {SWORD: 1})
    )


def test_legacy_bare_id_is_tolerated_on_both_sides(bundle) -> None:
    """旧存档可能只写裸 id：装备与同调两侧都要能归一。"""

    patched = _patched(
        bundle,
        "longsword_plus_1",
        lambda item: item.__setitem__("requires_attunement", True),
    )

    effects = worn_effects(_actor(["longsword_plus_1"], ["longsword_plus_1"]), patched)

    assert effects.attack_bonus == {SWORD: 1}


def test_unworn_item_grants_nothing(bundle) -> None:
    assert worn_effects(_actor([PLAIN_SWORD]), bundle).as_payload() == _worn_payload()


def test_unknown_item_reference_is_ignored(bundle) -> None:
    assert worn_effects(_actor(["item:no_such_item"]), bundle).as_payload() == (
        _worn_payload()
    )


# --------------------------------------------------------------------------
# 护甲等级：护甲与盾牌只用数据表达，代码零改动
# --------------------------------------------------------------------------

ABILITIES = {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10}


def _ac(bundle, refs, armor_category_refs, attuned_refs=()) -> int:
    return derive_armor_class(
        ABILITIES, refs, bundle,
        armor_category_refs=armor_category_refs,
        attuned_refs=attuned_refs,
    )


def test_chain_mail_plus_1_is_plain_armor_plus_one(bundle) -> None:
    """RAW：护甲 +1 是珍稀、不需同调，同调与否都是 17。"""

    heavy = ["armor_category:heavy"]

    assert _ac(bundle, ["item:chain_mail_plus_1"], heavy) == 17
    assert _ac(bundle, ["item:chain_mail_plus_1"], heavy, ["item:chain_mail_plus_1"]) == 17


def test_attunement_gate_still_guards_magic_armor(bundle) -> None:
    """声明成需同调后，未绑定就必须退回普通链甲——门控没被载体数据绕开。"""

    attunable = _patched(
        bundle,
        "chain_mail_plus_1",
        lambda item: item.__setitem__("requires_attunement", True),
    )
    heavy = ["armor_category:heavy"]

    assert _ac(attunable, ["item:chain_mail_plus_1"], heavy) == 16
    assert (
        _ac(attunable, ["item:chain_mail_plus_1"], heavy, ["item:chain_mail_plus_1"])
        == 17
    )


def test_shield_plus_1_is_three_while_proficient(bundle) -> None:
    shield = ["armor_category:shield"]
    unarmored = _ac(bundle, [], shield)

    assert _ac(bundle, ["item:shield_plus_1"], shield) == unarmored + 3
    # 未受训：盾牌一分不给，魔法加值也救不回来。
    assert _ac(bundle, ["item:shield_plus_1"], []) == _ac(bundle, [], [])


def test_attunement_gate_degrades_a_magic_shield_to_a_plain_one(bundle) -> None:
    """盾牌的退化是另一条分支：退回 ``PLAIN_SHIELD_AC_BONUS`` 而不是 0。"""

    attunable = _patched(
        bundle,
        "shield_plus_1",
        lambda item: item.__setitem__("requires_attunement", True),
    )
    shield = ["armor_category:shield"]
    unarmored = _ac(attunable, [], shield)

    assert _ac(attunable, ["item:shield_plus_1"], shield) == unarmored + PLAIN_SHIELD_AC_BONUS
    assert (
        _ac(attunable, ["item:shield_plus_1"], shield, ["item:shield_plus_1"])
        == unarmored + 3
    )


# --------------------------------------------------------------------------
# 战斗：视图投影 + 两处加值消费
# --------------------------------------------------------------------------

def _sheet(runtime: Dnd2024Runtime, name: str = "Worn Hero") -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )
    # Savage Attacker 的重掷窗口会把伤害挂起，本文件要直接断言落地的数值。
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    return sheet


def _combat_instance(
    runtime: Dnd2024Runtime, equipment: list[dict], *, attuned: tuple[str, ...] = (),
    bundle: Any = None,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    bundle = bundle if bundle is not None else runtime.load_bundle("en")
    sheet = _sheet(runtime)
    sheet["equipment"] = equipment
    sheet["inventory"] = []
    # 同调状态在 reconcile 之前写入：缺失会被当成旧档并初始化为空。
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    Dnd2024CharacterStateReconciler(bundle).reconcile(
        sheet, frozenset({"equipment"}),
    )
    instance = GameInstance(
        game_key=("test", "dnd2024-worn-effects", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Worn Hero", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    start = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 60, "armor_class": 5,
            "speed": 30, "position": 5, "initiative_modifier": 2,
            "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": [{
                "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
                "damage": "1d6+2", "damage_type": "slashing", "range": 5,
            }],
        }],
    }
    resolved = engine.resolve_intent(instance, start, SequenceRng([20, 1]))
    assert resolved["ok"] is True
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _equip(item_ref: str, slot: str = "main_hand") -> dict:
    return {"name": item_ref.removeprefix("item:"), "type": "weapon",
            "slot": slot, "item_ref": item_ref}


def _attack(engine, instance, intent_id: str, weapon_ref: str, rng) -> dict:
    intent = {
        "intent_id": intent_id, "type": "attack", "expected_version": 1,
        "submitted_by": "gm", "actor_id": "player:gm", "target_id": "enemy:goblin-1",
        "weapon_ref": weapon_ref,
    }
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    return resolved


def _check(resolved: dict) -> dict:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event.get("type") == "check.resolved" and event.get("kind") == "attack"
    )


def _damage(resolved: dict) -> dict:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed" and event["resource"] == "hp"
    )


def test_actor_view_projects_worn_and_attunement(runtime) -> None:
    engine, instance = _combat_instance(
        runtime, [_equip(SWORD)], attuned=(SWORD,),
    )
    character = instance.get_character_sheet("gm")["ruleset_character"]

    view = engine._player_view("gm", character)

    assert view["attuned_refs"] == [SWORD]
    assert view["worn"] == _worn_payload({SWORD: 1}, {SWORD: 1})


def test_shape_filter_clears_worn_effects(runtime) -> None:
    """德鲁伊变形清空装备后，+1 长剑不能再算数。"""

    engine, instance = _combat_instance(
        runtime, [_equip(SWORD)], attuned=(SWORD,),
    )
    character = instance.get_character_sheet("gm")["ruleset_character"]
    view = engine._player_view("gm", character)
    assert view["worn"]["attack_bonus"] == {SWORD: 1}

    character["forms"] = {
        "active": {
            "effect_id": "wild_shape", "form_ref": "wolf", "form_name": "Wolf",
            "equipment_modes": {"*": "drop"},
        },
    }
    shaped = engine._shaped_view(view, character)

    assert shaped["equipment_refs"] == []
    assert shaped["worn"] == _worn_payload()


def test_plus_one_sword_adds_attack_and_damage(runtime) -> None:
    plain_engine, plain_instance = _combat_instance(runtime, [_equip(PLAIN_SWORD)])
    magic_engine, magic_instance = _combat_instance(
        runtime, [_equip(SWORD)], attuned=(SWORD,),
    )

    plain = _attack(plain_engine, plain_instance, "plain", PLAIN_SWORD, SequenceRng([15, 8]))
    magic = _attack(magic_engine, magic_instance, "magic", SWORD, SequenceRng([15, 8]))

    assert _check(magic)["modifier"] == _check(plain)["modifier"] + 1
    assert _damage(magic)["amount"] == _damage(plain)["amount"] + 1
    # 常量加值不伪造骰迹：骰子数量与点数逐项相同。
    assert _damage(magic)["rolls"] == _damage(plain)["rolls"] == [8]
    assert list(_check(magic)) == list(_check(plain))


def test_critical_doubles_the_dice_but_not_the_flat_bonus(runtime) -> None:
    plain_engine, plain_instance = _combat_instance(runtime, [_equip(PLAIN_SWORD)])
    magic_engine, magic_instance = _combat_instance(
        runtime, [_equip(SWORD)], attuned=(SWORD,),
    )

    plain = _attack(plain_engine, plain_instance, "crit", PLAIN_SWORD, SequenceRng([20, 8, 8]))
    magic = _attack(magic_engine, magic_instance, "crit", SWORD, SequenceRng([20, 8, 8]))

    assert _damage(plain)["rolls"] == [8, 8]
    assert _damage(magic)["rolls"] == [8, 8]
    # 2d8 翻倍，+1 仍是 +1。
    assert _damage(magic)["amount"] == _damage(plain)["amount"] + 1


def test_another_weapon_does_not_borrow_the_bonus(runtime) -> None:
    """装备的 +1 长剑不能给同一角色手里的另一把武器加值。

    这里用矛而不是长弓：远程武器要先备弹药，而本用例考的是"按 ref 匹配"，
    与弹药无关。
    """

    plain_engine, plain_instance = _combat_instance(
        runtime, [_equip(PLAIN_SWORD), _equip("item:spear", "off_hand")],
    )
    magic_engine, magic_instance = _combat_instance(
        runtime,
        [_equip(SWORD), _equip("item:spear", "off_hand")],
        attuned=(SWORD,),
    )

    plain = _attack(plain_engine, plain_instance, "spear", "item:spear", SequenceRng([15, 5]))
    magic = _attack(magic_engine, magic_instance, "spear", "item:spear", SequenceRng([15, 5]))

    assert _check(magic)["modifier"] == _check(plain)["modifier"]
    assert _damage(magic)["amount"] == _damage(plain)["amount"]


def test_attunement_gate_applies_to_the_whole_item(runtime, bundle) -> None:
    """需同调的 +1 长剑：未绑定就只是一把长剑，攻击与伤害都不加。"""

    attunable = _patched(
        bundle,
        "longsword_plus_1",
        lambda item: item.__setitem__("requires_attunement", True),
    )
    plain_engine, plain_instance = _combat_instance(runtime, [_equip(PLAIN_SWORD)])
    unbound_engine, unbound_instance = _combat_instance(
        runtime, [_equip(SWORD)], bundle=attunable,
    )

    plain = _attack(plain_engine, plain_instance, "plain", PLAIN_SWORD, SequenceRng([15, 8]))
    unbound = _attack(unbound_engine, unbound_instance, "unbound", SWORD, SequenceRng([15, 8]))

    character = unbound_instance.get_character_sheet("gm")["ruleset_character"]
    assert unbound_engine._player_view("gm", character)["worn"] == _worn_payload()
    assert _check(unbound)["modifier"] == _check(plain)["modifier"]
    assert _damage(unbound)["amount"] == _damage(plain)["amount"]


def test_combat_leaves_canonical_and_item_state_untouched(runtime) -> None:
    engine, instance = _combat_instance(runtime, [_equip(SWORD)], attuned=(SWORD,))
    before = copy.deepcopy(instance.get_character_sheet("gm")["ruleset_character"])

    resolved = _attack(engine, instance, "clean", SWORD, SequenceRng([15, 8]))
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    after = instance.get_character_sheet("gm")["ruleset_character"]
    assert after["abilities"] == before["abilities"]
    assert after["derived"] == before["derived"]
    assert after["equipment"] == before["equipment"]
    # 穿戴效果是投影，不是状态变更：战斗事件里不出现新的物品事件类型。
    types = {event["type"] for event in resolved["event_batch"]["events"]}
    assert not any(
        event_type.startswith("dnd2024.item.") and event_type != "dnd2024.item.consumed"
        for event_type in types
    )
