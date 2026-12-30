"""IT-5 / IT-5b：物品代替角色施放法术（魔法飞弹魔杖）。

四条要证明的事，对应四个不同的"能出错的地方"：

1. **复用** ：一次激活只付一次钱——动作由物品付、充能由物品付，法术不再付
   第二遍（没有第二条 ``action.spent``、没有 ``spell.slot_spent``）；
2. **形状** ：事件序列与 ``spell.cast`` 的键序逐字固定，法术排在
   ``item.activated`` 之前（效果在前、激活收尾在后，与其余三个 mode 一致）；
3. **目标轴** ：目标与射程来自**这一条法术**，不是物品的触碰 5 尺；物品数据
   里不许再写 ``target``（写了就是第二份射程，必然漂）；
4. **闭合面** ：没有机制的法术在**点击之前**被拒（结算按**下标**读
   ``spell_effects``），脱战侧压根不提供这类物品。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.field.scope import FIELD_ACTION_UNSUPPORTED
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.charges import charges_of
from src.rulesets.dnd2024.items.charges import recharge_for_rest
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

WAND = "item:wand_of_magic_missiles"
#: 声明 2 充能的替身：``charge_cost`` 写成常量 1 时，用打包数据（本来就是 1）
#: 断不出来——兜底值等于期望值。
HEAVY = "item:test_wand_heavy"
#: 点名一个"没有任何机制"的法术（``light`` 在 339 条法术里，但不在 70 条
#: ``spell_effects`` 里）。
UNMAPPED = "item:test_wand_unmapped"
POTION = "item:potion_of_healing"


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _wand(item_id: str = "wand_of_magic_missiles", **overrides: object) -> dict:
    """与打包数据同形的一份替身（内容文件另有断言，见 ``test_the_packaged_wand``）。"""

    item: dict = {
        "schema_version": 1, "kind": "item", "id": item_id,
        "source_ref": "test:item:wand_of_magic_missiles",
        "automation_level": "deterministic", "item_type": "wand",
        "rarity": "uncommon", "consumable": False,
        "charges": {"max": 7},
        "recharge": {"on": "dawn", "amount": "1d6+1"},
        "activation": {
            "cost": "action",
            "spells": [{"spell": "magic_missile", "charge_cost": 1}],
        },
    }
    item.update(overrides)
    return item


def _potion() -> dict:
    return {
        "schema_version": 1, "kind": "item", "id": "potion_of_healing",
        "source_ref": "test:item:potion_of_healing", "automation_level": "deterministic",
        "item_type": "potion", "rarity": "common", "consumable": True,
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {"mode": "healing", "healing": "2d4+2"},
        },
    }


def _party() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    hero = _character(runtime, "stalwart_guardian", "Arden")
    ally = _character(runtime, "curious_arcanist", "Mira")
    entities = runtime.load_bundle("en").entities
    entities["item"][_potion()["id"]] = _potion()
    instance = GameInstance(
        game_key=("test", "dnd2024-item-embedded-spell", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": hero}
    instance.players["ally"] = {"character_name": "Mira", "character_sheet": ally}
    assert instance.bind_ruleset_runtime(hero["rule_binding"])
    reconciler = Dnd2024CharacterStateReconciler(runtime.load_bundle("en"))
    reconciler.reconcile(hero, frozenset({"equipment"}))
    reconciler.reconcile(ally, frozenset({"equipment"}))
    return runtime, instance


def _carry(
    runtime: Dnd2024Runtime, instance: GameInstance, uid: str,
    refs: dict[str, int],
) -> None:
    """Put rows in the live backpack and re-project so each gets an instance id.

    Charge state is keyed by instance id, so carrying an item without a
    reconciliation leaves the charge state uninitialised and activation refuses.
    """

    instance.players[uid]["character_sheet"]["inventory"] = [
        {"name": ref, "item_ref": ref, "type": "gear", "qty": qty}
        for ref, qty in refs.items()
    ]
    reconciler = Dnd2024CharacterStateReconciler(runtime.load_bundle("en"))
    reconciler.reconcile(
        instance.players[uid]["character_sheet"], frozenset({"equipment"}),
    )


def _canonical(instance: GameInstance, uid: str) -> dict:
    return instance.players[uid]["character_sheet"]["ruleset_character"]


def _instance_key(instance: GameInstance, uid: str, ref: str) -> str:
    for row in instance.players[uid]["character_sheet"].get("inventory") or []:
        if isinstance(row, dict) and row.get("item_ref") == ref and row.get("instance_id"):
            return str(row["instance_id"])
    raise AssertionError(f"{ref} has no carried instance")


def _charge(instance: GameInstance, uid: str, ref: str) -> int | None:
    return charges_of(_canonical(instance, uid), _instance_key(instance, uid, ref))


def _set_charges(instance: GameInstance, uid: str, ref: str, value: int) -> None:
    state = _canonical(instance, uid).setdefault("equipment", {}).setdefault(
        "item_state", {},
    )
    key = _instance_key(instance, uid, ref)
    state.setdefault(key, {}).setdefault("charges", {})["current"] = value


def _start_combat(
    engine: Dnd2024CombatEngine, instance: GameInstance, *,
    enemies: list[dict] | None = None,
) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    return engine.resolve_intent(instance, {
        "intent_id": "start-it5", "type": "combat.start",
        "expected_version": version, "submitted_by": "gm",
        "enemies": enemies or [_goblin()],
    }, SequenceRng([20, 1]))


def _goblin(**overrides: object) -> dict:
    enemy: dict = {
        "id": "goblin-1", "name": "Goblin", "hp": 18, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 2,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "saving_throws": {"dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }
    enemy.update(overrides)
    return enemy


def _in_combat(
    runtime: Dnd2024Runtime, instance: GameInstance, *,
    enemies: list[dict] | None = None,
) -> Dnd2024CombatEngine:
    combat = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    started = _start_combat(combat, instance, enemies=enemies)
    assert started["ok"] is True, started
    assert combat.apply_batch(instance, started["event_batch"])["applied"] is True
    _to_hero_turn(combat, instance)
    return combat


def _to_hero_turn(combat: Dnd2024CombatEngine, instance: GameInstance) -> None:
    """掷出来的先攻不一定让勇者先动；把回合交到 ``player:gm`` 手上。

    直接改 ``turn_index`` 不够：动作经济记在 ``economy.actor_id`` 上，投影与
    校验都读那一份，跳过回合只会让两边不一致。
    """

    for attempt in range(4):
        state = ruleset_runtime.state(instance)["combat"]
        current = str((state.get("economy") or {}).get("actor_id") or "")
        if current == "player:gm":
            return
        assert current, state
        # 提交者必须是这个角色自己的 uid：队友的回合由队友交出，不能由 GM 代交。
        submitted = "gm" if current.startswith("enemy:") else current.split(":", 1)[1]
        result = combat.resolve_intent(instance, {
            "intent_id": f"yield-{attempt}", "type": "end_turn",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": submitted, "actor_id": current,
        }, SequenceRng([]))
        assert result["ok"] is True, result
        assert combat.apply_batch(instance, result["event_batch"])["applied"] is True
    raise AssertionError("could not reach the hero's turn")


def _activate(
    combat: Dnd2024CombatEngine, instance: GameInstance, *,
    target: str = "enemy:goblin-1", item_ref: str = WAND,
    spell: str = "magic_missile", intent_id: str = "wand-1",
    rng: SequenceRng | None = None,
) -> dict:
    return combat.resolve_intent(instance, {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": target, "item_ref": item_ref, "spell": spell,
    }, rng or SequenceRng([1, 2, 3]))


def _applied(combat: Dnd2024CombatEngine, instance: GameInstance, result: dict) -> None:
    assert result["ok"] is True, result
    assert combat.apply_batch(instance, result["event_batch"])["applied"] is True


def _kinds(result: dict) -> list[str]:
    return [
        event["type"] for event in result["event_batch"]["events"]
        if event["type"] != "intent.submitted"
    ]


def _event(result: dict, kind: str) -> dict:
    events = [e for e in result["event_batch"]["events"] if e["type"] == kind]
    assert len(events) == 1, result["event_batch"]["events"]
    return events[0]


def _damages(result: dict) -> list[dict]:
    return [
        event for event in result["event_batch"]["events"]
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and not event.get("healing")
    ]


def test_the_wand_fires_three_darts_with_no_attack_roll() -> None:
    """三发各 1d4+1 独立结算：不掷攻击、不判豁免，三次 ``resource.changed``。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)

    result = _activate(combat, instance, rng=SequenceRng([1, 2, 3]))

    kinds = _kinds(result)
    assert "dnd2024.attack.roll" not in kinds
    assert "dnd2024.save.roll" not in kinds
    damages = _damages(result)
    assert [damage["damage_type"] for damage in damages] == ["force"] * 3
    assert [damage["rolls"] for damage in damages] == [[1], [2], [3]]
    assert [damage["amount"] for damage in damages] == [2, 3, 4]
    assert [damage["delta"] for damage in damages] == [-2, -3, -4]
    assert [damage["target_id"] for damage in damages] == ["enemy:goblin-1"] * 3
    assert sum(damage["amount"] for damage in damages) == 9


def test_the_activation_emits_the_declared_sequence() -> None:
    """事件序列与键序逐字：法术在 ``item.activated`` 之前，``slot_level`` 写本环。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)

    result = _activate(combat, instance)

    assert _kinds(result) == [
        "dnd2024.action.spent",
        "dnd2024.item.charge_spent",
        "dnd2024.spell.cast",
        "resource.changed",
        "resource.changed",
        "resource.changed",
        "dnd2024.item.activated",
    ]
    cast = _event(result, "dnd2024.spell.cast")
    # 键序逐字断言：读者按顺序读这条事件（见 test_dnd2024_effect_event_key_order）。
    assert list(cast) == [
        "type", "actor_id", "spell_ref", "slot_level", "target_ids",
    ]
    assert cast["spell_ref"] == "spell:magic_missile"
    assert cast["slot_level"] == 1
    assert cast["target_ids"] == ["enemy:goblin-1"] * 3


def test_the_cast_is_paid_by_the_charge_not_a_slot() -> None:
    """只付一次动作、只扣一次充能，没有法位事件。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)

    result = _activate(combat, instance)
    _applied(combat, instance, result)

    kinds = _kinds(result)
    assert kinds.count("dnd2024.action.spent") == 1
    assert "dnd2024.spell.slot_spent" not in kinds
    assert _event(result, "dnd2024.action.spent")["resource"] == "action"
    assert _event(result, "dnd2024.item.charge_spent")["amount"] == 1
    assert _charge(instance, "gm", WAND) == 6


def test_the_declared_charge_cost_is_charged_not_a_hardcoded_one() -> None:
    """声明 2 就扣 2：写死 1 在这里会红（数据 1 时兜底值等于期望值）。"""

    runtime, instance = _party()
    entities = runtime.load_bundle("en").entities
    entities["item"]["test_wand_heavy"] = _wand(
        "test_wand_heavy",
        activation={
            "cost": "action",
            "spells": [{"spell": "magic_missile", "charge_cost": 2}],
        },
    )
    _carry(runtime, instance, "gm", {HEAVY: 1})
    combat = _in_combat(runtime, instance)

    result = _activate(combat, instance, item_ref=HEAVY)
    _applied(combat, instance, result)

    assert _event(result, "dnd2024.item.charge_spent")["amount"] == 2
    assert _charge(instance, "gm", HEAVY) == 5


def test_an_emptied_wand_is_not_offered_and_cannot_fire() -> None:
    """充能不足：动作坞不列 + 直接激活被拒（同一件事的两条入口）。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    _set_charges(instance, "gm", WAND, 0)
    combat = _in_combat(runtime, instance)

    dock_rows = [
        action for action in combat.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    ]
    # 没有可用的物品就连这一行都不出现——不是一个空列表的按钮。
    assert dock_rows == []

    refused = _activate(combat, instance)
    assert refused["ok"] is False, refused
    assert "not enough charges" in str(refused["error"])


def test_the_wand_may_name_an_enemy_within_range() -> None:
    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance, enemies=[_goblin(position=120)])

    result = _activate(combat, instance)

    assert result["ok"] is True, result
    damages = _damages(result)
    assert [damage["target_id"] for damage in damages] == ["enemy:goblin-1"] * 3


def test_a_target_beyond_the_spells_range_is_refused() -> None:
    """射程读法术自己的 ``range``（120），不是物品的触碰 5 尺。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance, enemies=[_goblin(position=130)])

    refused = _activate(combat, instance)

    assert refused["ok"] is False, refused
    assert "out of range" in str(refused["error"])
    assert "120" in str(refused["error"])


def test_the_dock_offers_enemy_targets_only_because_the_item_needs_them() -> None:
    """法术物品要有一份含敌人的候选表，否则前端无从选。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)

    dock = next(
        action for action in combat.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    )

    assert {row["target"] for row in dock["items"]} == {"creature"}
    assert "enemy:goblin-1" in {row["actor_id"] for row in dock["targets"]}
    assert [row["spell"] for row in dock["items"][0]["spells"]] == ["magic_missile"]


def test_a_potion_may_not_target_a_creature() -> None:
    """单效果物品的治疗 mode 目标轴只有 self / ally（creature 仅豁免效果可用）。"""

    item = _potion()
    item["activation"]["target"] = "creature"

    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item)
    assert "creature is only allowed on a save effect" in str(caught.value)


def test_a_spell_item_may_not_declare_an_item_target() -> None:
    """目标与射程由每条法术自述：物品写 ``target`` 就是把射程抄成第二份。"""

    item = _wand()
    item["activation"]["target"] = "creature"

    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item)
    assert "decided by each spell" in str(caught.value)


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        # 裸 id 之外的写法都不是目录键：带 ``spell:`` 前缀会查不到。
        ({"spell": "spell:magic_missile", "charge_cost": 1}, "must name a spell id"),
        ({"spell": "", "charge_cost": 1}, "must name a spell id"),
        # 价格必须显式写：缺省成 1 或 0 都是替数据编一个价。
        ({"spell": "magic_missile"}, "charge_cost must be a non-negative integer"),
        ({"spell": "magic_missile", "charge_cost": -1}, "non-negative"),
        ({"spell": "magic_missile", "charge_cost": 1, "effect": {}}, "unknown"),
    ],
)
def test_a_malformed_spell_entry_is_refused(entry: dict, reason: str) -> None:
    item = _wand()
    item["activation"]["spells"] = [entry]

    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item)
    assert reason in str(caught.value)


def test_effect_and_spells_cannot_be_declared_together() -> None:
    """两个来源都会写事件，读的一侧只能挑一个，另一个静默失效。"""

    item = _wand()
    item["activation"]["effect"] = {"mode": "healing", "healing": "2d4+2"}

    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item)
    assert "declares effect and spells" in str(caught.value)


def test_a_spell_without_an_effect_is_refused_before_it_can_be_clicked() -> None:
    """结算按下标读 ``spell_effects``：没有机制的法术必须在激活前挡。

    两条入口都要挡：动作坞不列（``spells`` 里没有它、``spells_pending`` 计数），
    直接提交也拒。动作坞那层最容易被漏——它是一条 ``continue``，删掉照样能跑。
    """

    runtime, instance = _party()
    bundle = runtime.load_bundle("en")
    bundle.entities["item"]["test_wand_unmapped"] = _wand(
        "test_wand_unmapped",
        activation={
            "cost": "action",
            "spells": [{"spell": "light", "charge_cost": 1}],
        },
    )
    _carry(runtime, instance, "gm", {UNMAPPED: 1})
    combat = _in_combat(runtime, instance)
    assert "light" not in combat.catalog.spell_effects, "本用例的前提：light 没有机制"

    # 加载期**不**按效应表拒绝：`light` 是合法的法术 id，而"有没有机制"要由
    # 带完整表的结算入口判。
    validate_item_declarations(bundle)

    dock_rows = [
        action for action in combat.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    ]
    assert dock_rows == []
    refused = _activate(combat, instance, item_ref=UNMAPPED, spell="light")
    assert refused["ok"] is False, refused
    assert "not automated" in str(refused["error"])


def test_a_typo_spell_id_is_refused_at_load() -> None:
    """法术目录是加载期的判据：写错 id 是数据错误，不是运行时才发现的空效果。"""

    runtime, instance = _party()
    bundle = runtime.load_bundle("en")
    bundle.entities["item"]["test_wand_typo"] = _wand(
        "test_wand_typo",
        activation={
            "cost": "action",
            "spells": [{"spell": "magic_missle", "charge_cost": 1}],
        },
    )

    with pytest.raises(ItemActivationError) as caught:
        validate_item_declarations(bundle)
    assert "is not in the bundle" in str(caught.value)


def test_the_wand_has_no_exploration_activation() -> None:
    """脱战侧没有法术结算：不进口袋、直接提交也拒。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1, POTION: 1})
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")

    actions = engine.available_intents(instance, "gm")
    dock = next(
        action for action in actions if action["type"] == "exploration.activate_item"
    )
    assert {row["item_ref"] for row in dock["items"]} == {POTION}

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    refused = engine.resolve_intent(instance, {
        "intent_id": "wand-out-of-combat", "type": "exploration.activate_item",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": "player:gm", "item_ref": WAND,
        "spell": "magic_missile",
    }, SequenceRng([]))
    assert refused["ok"] is False, refused
    assert "no exploration-safe activation effect" in str(refused["error"])


def test_the_item_spell_is_halved_by_resistance() -> None:
    """IT-4c 的通路复用：物品放的法术一样走 ``_resist_damage``。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)
    # 力场抗性：与火焰抗性同一个条件通道，只是抗的类型不同。
    state = ruleset_runtime.state(instance)["combat"]
    state["enemies"]["goblin-1"].setdefault("conditions", {})["resistance_force"] = {
        "resist_damage_types": ["force"],
    }

    result = _activate(combat, instance, rng=SequenceRng([1, 2, 3]))

    damages = _damages(result)
    # 每发各自减半：2→1、3→1、4→2（向下取整），不是合计 9 再减半。
    assert [damage["amount"] for damage in damages] == [1, 1, 2]
    assert all(damage["resisted"] is True for damage in damages)
    assert all(damage["resistance"] == "resistance_force" for damage in damages)


def test_a_long_rest_rolls_the_wand_back_up() -> None:
    """``recharge`` 是能兑现的声明：长休掷 ``1d6+1`` 并把充能推回上限。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    _set_charges(instance, "gm", WAND, 1)
    key = _instance_key(instance, "gm", WAND)

    events = recharge_for_rest(
        _canonical(instance, "gm"), runtime.load_bundle("en"), {key: WAND}, "long",
        rng=SequenceRng([4]),
    )

    assert events == [{
        "type": "recharge_item", "item_ref": WAND, "instance_id": key,
        "before": 1, "after": 6, "rolls": [4],
    }]
    assert _charge(instance, "gm", WAND) == 6


def test_the_packaged_wand_declares_seven_charges_of_magic_missile() -> None:
    """数据文件本身：非普通、非消耗、7 充能、黎明 1d6+1、动作、一条法术一次充能。"""

    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    item = bundle.get("item", "wand_of_magic_missiles")
    assert item["rarity"] == "uncommon"
    assert item["consumable"] is False
    assert item["charges"] == {"max": 7}
    assert item["recharge"] == {"on": "dawn", "amount": "1d6+1"}
    declaration = validate_activation_declaration(item)
    assert declaration == {
        "cost": "action",
        "target": "creature",
        "spells": [{"spell": "magic_missile", "charge_cost": 1}],
        "charge_cost": None,
    }
    assert deepcopy(item["activation"]["spells"]) == declaration["spells"]

def test_the_field_engine_offers_no_spell_item_and_refuses_one() -> None:
    """``activate_item`` 脱战走的字段引擎同样不能放法术：不列表、直接交也拒。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1, POTION: 1})
    engine = Dnd2024FieldEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())

    actions = engine.available_intents(instance, "gm")
    dock = next(action for action in actions if action["type"] == "activate_item")
    assert {row["item_ref"] for row in dock["items"]} == {POTION}

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    refused = engine.resolve_intent(instance, {
        "intent_id": "wand-field", "type": "activate_item",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": "player:gm", "item_ref": WAND,
    }, SequenceRng([]))

    assert refused["ok"] is False, refused
    assert refused["code"] == FIELD_ACTION_UNSUPPORTED
    assert _charge(instance, "gm", WAND) == 7


def test_the_wand_refuses_itself_and_its_allies() -> None:
    """物品施法仍是法术：进攻法术的目标规则（敌对阵营）不能绕过。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)
    for target in ("player:gm", "player:ally"):
        refused = _activate(combat, instance, target=target)
        assert refused["ok"] is False, refused
        assert "offensive spells require a hostile target" in str(refused["error"])
    assert _charge(instance, "gm", WAND) == 7


def test_a_wall_blocks_the_wands_line() -> None:
    """与普通施法同一条判据：Total Cover 的目标不能被直接指定。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance, enemies=[_goblin(position=5)])
    state = ruleset_runtime.state(instance)["combat"]
    state["position_mode"] = "grid"
    state["board"] = {
        "id": "scene:wall", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024",
        "walls": [{
            "id": "w-solid", "x0": 3.0, "y0": 0.0, "x1": 3.0, "y1": 9.0,
            "blocks_movement": True, "blocks_sight": True,
            "door": False, "door_state": "closed",
        }],
    }
    state["spatial_position"] = {
        "player:gm": {"x": 2, "y": 1, "footprint": {"w": 1, "h": 1}},
        "enemy:goblin-1": {"x": 3, "y": 1, "footprint": {"w": 1, "h": 1}},
    }

    refused = _activate(combat, instance)

    assert refused["ok"] is False, refused
    assert "a wall blocks the line to that target" in str(refused["error"])


def test_a_downed_target_cannot_be_hit_by_an_item_spell() -> None:
    """倒地（0 HP）目标与普通施法同一个拒绝，不是一条更宽松的物品通道。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)
    ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] = 0

    refused = _activate(combat, instance)

    assert refused["ok"] is False, refused
    assert "spell target is not active" in str(refused["error"])


def test_a_beneficial_item_spell_requires_an_allied_target() -> None:
    """反向同样成立：治疗法术不能借 ``creature`` 把敌人治一遍。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)
    runtime.load_bundle("en").entities["item"]["test_wand_cure"] = _wand(
        "test_wand_cure",
        activation={
            **_wand()["activation"],
            "spells": [{"spell": "cure_wounds", "charge_cost": 1}],
        },
    )
    _carry(runtime, instance, "gm", {"item:test_wand_cure": 1})

    refused = _activate(
        combat, instance, item_ref="item:test_wand_cure", target="enemy:goblin-1",
        spell="cure_wounds",
    )

    assert refused["ok"] is False, refused
    assert "healing and beneficial spells require an allied target" in str(refused["error"])


def test_an_item_healing_spell_survives_a_caster_without_a_spell_ability() -> None:
    """物品施法者可以不是施法者：``add_spell_ability`` 拿不到属性时不崩，只是不加修正。"""

    runtime, instance = _party()
    _carry(runtime, instance, "gm", {WAND: 1})
    combat = _in_combat(runtime, instance)
    runtime.load_bundle("en").entities["item"]["test_wand_cure"] = _wand(
        "test_wand_cure",
        activation={
            **_wand()["activation"],
            "spells": [{"spell": "cure_wounds", "charge_cost": 1}],
        },
    )
    _carry(runtime, instance, "gm", {"item:test_wand_cure": 1})

    result = _activate(
        combat, instance, item_ref="item:test_wand_cure", target="player:ally",
        spell="cure_wounds", rng=SequenceRng([4, 4]),
    )

    _applied(combat, instance, result)
    assert "dnd2024.spell.cast" in _kinds(result)
    assert _charge(instance, "gm", "item:test_wand_cure") == 6
