"""IT-3b：法术加值（``spell_bonus``）——战法师魔杖 +1。

本片要证明的不是"再加一个 mode"，而是**同一个施法数值只有一处投影**：
它加在 `derived` 上是错的（升级、改专长、换子职业都会重写那两个键），加在
两处视图上又必须共用一个函数。所以断言分四层：

1. 加载期（``validate_item_declarations``）拒绝写错的声明；
2. 聚合（``worn_effects``）逐轴求和；
3. 投影（``spell_numbers``）返回绝对值、且不施法者拿不到；
4. 两条真实出口：战斗视图 + 法术攻击事件、探索视图。

端到端用例一律从 ``reconcile`` 起步，并且**事件级**用例读 ``check.resolved``
的 ``modifier``，不读视图——视图给的是同一个函数的返回值，只断言视图会让
"消费者没接上"这类缺陷假绿。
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
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    SPELL_BONUS_AXES,
    WornEffects,
    spell_numbers,
    worn_effects,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


WAND = "item:wand_of_the_war_mage_plus_1"
CASTER = "curious_arcanist"
FIGHTER = "stalwart_guardian"
SPELL_ATTACK = "spell:ray_of_frost"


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
    """只替换 ``get``/``list`` 的物品补丁包，其余委托给真 bundle。

    本片的两条分支没有官方载体：第二件 ``spell_bonus``（求和）与只加 DC 的
    权杖（D4）。合成物品是它们唯一的覆盖，这一点必须写在用例里，别让人以为
    DC 轴有端到端载体。
    """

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
        return getattr(self._bundle, name)


def _bonus_item(item_id: str, *, attack: int, dc: int) -> dict:
    return {
        "schema_version": 1,
        "kind": "item",
        "id": item_id,
        "automation_level": "deterministic",
        "item_type": "focus",
        "rarity": "rare",
        "requires_attunement": False,
        "worn": [{"mode": "spell_bonus", "attack": attack, "dc": dc}],
    }


def _empty() -> dict[str, Any]:
    """十二键恒定：消费点靠 ``.get()`` 读，不判存在。"""

    return {
        "attack_bonus": {}, "damage_bonus": {}, "save_bonus": 0,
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


def _equip(item_ref: str) -> dict:
    return {"name": item_ref.removeprefix("item:"), "item_ref": item_ref}


# --------------------------------------------------------------------------
# 1. 加载期：两轴的取值域、键集合、空声明与重复
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("row", "needle"),
    [
        ({"mode": "spell_bonus", "attack": 4, "dc": 0}, "worn.attack"),
        ({"mode": "spell_bonus", "attack": -1, "dc": 0}, "worn.attack"),
        ({"mode": "spell_bonus", "attack": True, "dc": 0}, "worn.attack"),
        ({"mode": "spell_bonus", "attack": "1", "dc": 0}, "worn.attack"),
        ({"mode": "spell_bonus", "attack": 1}, "worn.dc"),
        ({"mode": "spell_bonus", "attack": 0, "dc": 0}, "no bonus"),
        ({"mode": "spell_bonus", "attack": 1, "dc": 0, "value": 1}, "unknown worn field"),
    ],
)
def test_bad_spell_bonus_declarations_fail_at_load(row, needle) -> None:
    item = _bonus_item("bad_wand", attack=1, dc=0)
    item["worn"] = [row]

    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(item)

    assert needle in str(excinfo.value)


def test_one_item_cannot_declare_spell_bonus_twice() -> None:
    """两轴写在同一行，所以第二条 ``spell_bonus`` 一定是数据错误。"""

    item = _bonus_item("greedy_wand", attack=1, dc=0)
    item["worn"] = [
        {"mode": "spell_bonus", "attack": 1, "dc": 0},
        {"mode": "spell_bonus", "attack": 0, "dc": 1},
    ]

    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(item)
    assert "duplicate" in str(excinfo.value)


def test_the_carrier_passes_the_whole_load_boundary(bundle) -> None:
    """整条加载边界（不只是 worn 一段）对载体必须放行。"""

    validate_item_declarations(bundle)


# --------------------------------------------------------------------------
# 2. 聚合：逐轴求和
# --------------------------------------------------------------------------

def test_a_worn_attuned_wand_declares_one_attack(bundle) -> None:
    effects = worn_effects(
        {"equipment_refs": [WAND], "attuned_refs": [WAND]}, bundle,
    )

    assert effects.spell_bonus == {"attack": 1, "dc": 0}
    assert effects.as_payload()["spell_bonus"] == {"attack": 1, "dc": 0}
    assert set(effects.as_payload()) == set(_empty())
    assert list(effects.as_payload()["spell_bonus"]) == list(SPELL_BONUS_AXES)


def test_unattuned_or_unworn_wand_grants_nothing(bundle) -> None:
    assert worn_effects({"equipment_refs": [WAND]}, bundle).spell_bonus == {
        "attack": 0, "dc": 0,
    }
    assert worn_effects(
        {"equipment_refs": [], "attuned_refs": [WAND]}, bundle,
    ).spell_bonus == {"attack": 0, "dc": 0}


def test_two_items_sum_on_the_same_axis(bundle) -> None:
    """平坦加值逐轴求和（与 ``save_bonus`` 同类，不是取高）。"""

    patched = _PatchedItems(bundle, {
        "second_wand": _bonus_item("second_wand", attack=1, dc=0),
    })
    effects = worn_effects(
        {
            "equipment_refs": [WAND, "item:second_wand"],
            # 魔杖需同调；第二件合成物品不需要。
            "attuned_refs": [WAND],
        },
        patched,
    )

    assert effects.spell_bonus == {"attack": 2, "dc": 0}


def test_the_dc_axis_moves_alone(bundle) -> None:
    """D4：DC 轴本期没有官方载体，这条合成用例是它唯一的覆盖。"""

    patched = _PatchedItems(bundle, {
        "rod_of_the_pact_keeper": _bonus_item(
            "rod_of_the_pact_keeper", attack=0, dc=2,
        ),
    })
    effects = worn_effects(
        {"equipment_refs": ["item:rod_of_the_pact_keeper"]}, patched,
    )

    assert effects.spell_bonus == {"attack": 0, "dc": 2}


def test_a_malformed_row_is_skipped_at_runtime(bundle) -> None:
    """加载期已拒；运行期遇到坏数据只是不生效，绝不猜一个加值。"""

    patched = _PatchedItems(bundle, {"bad_wand": {
        **_bonus_item("bad_wand", attack=1, dc=0),
        "worn": [{"mode": "spell_bonus", "attack": 99, "dc": 1}],
    }})
    effects = worn_effects({"equipment_refs": ["item:bad_wand"]}, patched)

    assert effects.spell_bonus == {"attack": 0, "dc": 1}


# --------------------------------------------------------------------------
# 3. 投影：绝对值，且"没有这个数"的人拿不到
# --------------------------------------------------------------------------

def test_spell_numbers_add_to_a_caster() -> None:
    numbers = spell_numbers(
        {"derived": {"spell_attack_bonus": 5, "spell_save_dc": 13}},
        {"spell_bonus": {"attack": 1, "dc": 0}},
    )

    assert numbers == {"spell_attack_bonus": 6, "spell_save_dc": 13}


def test_spell_numbers_leave_a_non_caster_without_a_number() -> None:
    """战士身上没有这两个派生键：+1 不能凭空造出一个可消费的法术加值。

    直接返回 0 而不是"0 + 1"，因为 ``spell_resolution`` 在法术攻击路径里
    无条件读 ``spell_attack_bonus``——造出来就能花。
    """

    assert spell_numbers({}, {"spell_bonus": {"attack": 1, "dc": 0}}) == {
        "spell_attack_bonus": 0, "spell_save_dc": 0,
    }
    assert spell_numbers(
        {"derived": {"armor_class": 18}}, {"spell_bonus": {"attack": 1, "dc": 0}},
    ) == {"spell_attack_bonus": 0, "spell_save_dc": 0}


def test_spell_numbers_are_absolute_not_additive() -> None:
    """同一份基数算两次必须同答案：``_shaped_view`` 会重算一次 worn。"""

    character = {"derived": {"spell_attack_bonus": 5, "spell_save_dc": 13}}
    worn = {"spell_bonus": {"attack": 1, "dc": 0}}

    first = spell_numbers(character, worn)
    second = spell_numbers(character, worn)

    assert first == second == {"spell_attack_bonus": 6, "spell_save_dc": 13}
    assert spell_numbers(character, {"spell_bonus": {"attack": 0, "dc": 0}}) == {
        "spell_attack_bonus": 5, "spell_save_dc": 13,
    }


# --------------------------------------------------------------------------
# 4. 两条真实出口：战斗视图 / 法术攻击事件 / 探索视图
# --------------------------------------------------------------------------

def _sheet(runtime, preset_id: str, *, equipment=(), attuned=()):
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == preset_id
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Spell Hero"},
    )
    # 重掷窗口会把伤害挂起；本文件不测伤害重掷。
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [dict(row) for row in equipment]
    sheet["inventory"] = []
    # 同调状态必须在 reconcile 之前写入：缺失会被当成旧档并初始化为空。
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    return sheet


def _reconciled(runtime, bundle, preset_id: str, *, equipment=(), attuned=()):
    sheet = _sheet(runtime, preset_id, equipment=equipment, attuned=attuned)
    Dnd2024CharacterStateReconciler(bundle).reconcile(
        sheet, frozenset({"equipment"}),
    )
    return sheet


def _combat(runtime, bundle, sheet):
    instance = GameInstance(
        game_key=("test", "dnd2024-worn-spell-bonus", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Spell Hero", "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    start = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 60, "armor_class": 5,
            # 30 尺：本文件只测法术加值，不叠贴身远程劣势。
            "speed": 30, "position": 30, "initiative_modifier": 2,
            "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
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


def _view(engine, instance, actor_id: str = "player:gm") -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, actor_id)


def _spell_attack(engine, instance, spell_ref: str = SPELL_ATTACK) -> dict:
    """Cast one spell attack at the goblin and return its ``check.resolved``.

    直接调 ``_spell_events`` 与 ``tests/rulesets/test_dnd2024_combat.py`` 同一
    手法：本文件关心的是"加值有没有进这一掷"，不是意图层校验。
    """

    combat = ruleset_runtime.state(instance)["combat"]
    events = engine._spell_events(instance, combat, {
        "actor_id": "player:gm", "spell_ref": spell_ref,
        "target_id": "enemy:goblin-1", "slot_level": 0,
    }, SequenceRng([17, 3]))
    return next(event for event in events if event.get("kind") == "spell_attack")


def test_the_combat_view_carries_the_bonus(runtime, bundle) -> None:
    plain = _reconciled(runtime, bundle, CASTER)
    base = plain["ruleset_character"]["derived"]
    worn = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(WAND)], attuned=(WAND,),
    )

    engine, instance = _combat(runtime, bundle, worn)
    view = _view(engine, instance)

    assert view["worn"]["spell_bonus"] == {"attack": 1, "dc": 0}
    assert view["spell_attack_bonus"] == base["spell_attack_bonus"] + 1
    # 战法师魔杖不加 DC：这一条是"两轴独立"的钉子。
    assert view["spell_save_dc"] == base["spell_save_dc"]


def test_the_spell_attack_event_rolls_with_the_bonus(runtime, bundle) -> None:
    """事件里的 ``modifier`` 就是 ``actor["spell_attack_bonus"]``。

    读事件而不是读视图：视图是同一个函数的返回值，只断言视图会让"消费者没
    接上投影"假绿。
    """

    plain = _reconciled(runtime, bundle, CASTER)
    worn = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(WAND)], attuned=(WAND,),
    )

    plain_engine, plain_instance = _combat(runtime, bundle, plain)
    worn_engine, worn_instance = _combat(runtime, bundle, worn)
    plain_check = _spell_attack(plain_engine, plain_instance)
    worn_check = _spell_attack(worn_engine, worn_instance)

    assert worn_check["modifier"] == plain_check["modifier"] + 1
    assert worn_check["natural"] == plain_check["natural"] == 17
    assert worn_check["total"] == plain_check["total"] + 1


def test_an_unattuned_wand_changes_nothing(runtime, bundle) -> None:
    plain = _reconciled(runtime, bundle, CASTER)
    unattuned = _reconciled(runtime, bundle, CASTER, equipment=[_equip(WAND)])

    plain_engine, plain_instance = _combat(runtime, bundle, plain)
    other_engine, other_instance = _combat(runtime, bundle, unattuned)

    assert _view(other_engine, other_instance)["worn"]["spell_bonus"] == {
        "attack": 0, "dc": 0,
    }
    assert (
        _spell_attack(other_engine, other_instance)["modifier"]
        == _spell_attack(plain_engine, plain_instance)["modifier"]
    )


def test_a_fighter_holding_the_wand_gains_no_spell_number(runtime, bundle) -> None:
    """非施法者：同调也不加。合成一个 +1 会让法术攻击路径凭空多出加值。"""

    sheet = _reconciled(
        runtime, bundle, FIGHTER, equipment=[_equip(WAND)], attuned=(WAND,),
    )
    engine, instance = _combat(runtime, bundle, sheet)
    view = _view(engine, instance)

    assert view["worn"]["spell_bonus"] == {"attack": 1, "dc": 0}
    assert view["spell_attack_bonus"] == 0
    assert view["spell_save_dc"] == 0


def test_a_shape_that_drops_the_equipment_drops_the_bonus(runtime, bundle) -> None:
    """形态把装备过滤掉之后，法术加值必须回到基数（绝对值语义的钉子）。

    若 ``spell_numbers`` 返回增量、调用点写 ``+=``，这里会读到 base + 1
    ——`_player_view` 已经加过一次，`_shaped_view` 再算一次。等价地，若
    ``_shaped_view`` 忘了重算，这里也会读到 base + 1（装备已不在身上）。
    """

    worn = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(WAND)], attuned=(WAND,),
    )
    base = worn["ruleset_character"]["derived"]["spell_attack_bonus"]
    engine, instance = _combat(runtime, bundle, worn)

    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical["forms"] = {"active": {
        "effect_id": "wild_shape", "form_ref": "wolf",
        "equipment_modes": {"*": "drop"},
    }}
    view = _view(engine, instance)

    assert view["form_ref"] == "wolf"
    assert view["worn"]["spell_bonus"] == {"attack": 0, "dc": 0}
    assert view["spell_attack_bonus"] == base


def test_the_exploration_view_agrees_with_the_combat_view(runtime, bundle) -> None:
    """脱战施法与战斗中必须是同一个数：两处都调 ``spell_numbers``。

    探索层此前根本不算 ``worn``：只改战斗视图会得到"战斗中 +1、脱战不加"，
    同一个角色两个数。
    """

    plain = _reconciled(runtime, bundle, CASTER)
    worn = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(WAND)], attuned=(WAND,),
    )

    def exploration_numbers(sheet) -> dict:
        instance = GameInstance(
            game_key=("test", "dnd2024-worn-spell-bonus", "bot"),
            rule_id="dnd2024_srd", gm_uid="gm", language="en",
        )
        instance.players["gm"] = {
            "character_name": "Spell Hero", "character_sheet": sheet,
        }
        assert instance.bind_ruleset_runtime(sheet["rule_binding"])
        view = Dnd2024ExplorationEngine(bundle, "en")._actor_view(
            instance, "player:gm",
        )
        return {
            "spell_attack_bonus": view["spell_attack_bonus"],
            "spell_save_dc": view["spell_save_dc"],
        }

    plain_engine, plain_instance = _combat(runtime, bundle, plain)
    engine, instance = _combat(runtime, bundle, worn)
    combat_view = _view(engine, instance)

    assert exploration_numbers(worn) == {
        "spell_attack_bonus": combat_view["spell_attack_bonus"],
        "spell_save_dc": combat_view["spell_save_dc"],
    }
    assert (
        exploration_numbers(worn)["spell_attack_bonus"]
        > _view(plain_engine, plain_instance)["spell_attack_bonus"]
    )
    assert exploration_numbers(plain) == {
        "spell_attack_bonus": _view(plain_engine, plain_instance)["spell_attack_bonus"],
        "spell_save_dc": _view(plain_engine, plain_instance)["spell_save_dc"],
    }


def test_the_worn_payload_carries_both_axes(bundle) -> None:
    effects = worn_effects(
        {"equipment_refs": [WAND], "attuned_refs": [WAND]}, bundle,
    )

    assert isinstance(effects, WornEffects)
    assert list(effects.as_payload()) == [
        "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
        "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
        "advantage",
        "weapon_attack_bonus", "weapon_damage_bonus", "weapon_proficiency",
        "speed_grants", "difficult_terrain_immune", "speed_reduction_immune",
        "weapon_riders", "ability_check_bonus", "ignore_cover", "disadvantage",
        "skill_bonus", "darkvision",
        "critical_defense",
    ]
    assert json.dumps(effects.as_payload()["spell_bonus"], sort_keys=True) == (
        '{"attack": 1, "dc": 0}'
    )
