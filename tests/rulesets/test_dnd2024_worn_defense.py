"""IT-2：穿戴防御三件——抗性 / 伤害免疫 / 豁免加值 / 条件免疫。

断言落三处权威出口：加载期校验（``validate_item_declarations``）、聚合入口
（``worn_effects``）、以及三个消费点的返回值与事件流（``_resist_damage``、
``_saving_throw_check``、``condition.blocked``）。视图只用来确认"投影出来了"，
判定一律回到权威函数。

端到端用例都从 ``Dnd2024CharacterStateReconciler.reconcile`` 起步：戒指与奇物
进 ``equipment_refs`` 靠的是 ``_PROJECTED_ITEM_TYPES``（D6），直接构造
``equipment_refs`` 的用例会绕过这一层，绿了也不证明玩家真的能受益。
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.derivation import derive_armor_class
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.catalog import DAMAGE_TYPES
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import WORN_DAMAGE_TYPES, worn_effects
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


CLOAK = "item:cloak_of_protection"
RING = "item:ring_of_fire_resistance"
PERIAPT = "item:periapt_of_proof_against_poison"
CARRIERS = ("cloak_of_protection", "ring_of_fire_resistance",
            "periapt_of_proof_against_poison")

# 斗篷的 AC 是顶层字段（D3），不在 worn 里；这里单列出来，是因为"一件物品
# 两个通道"正是本片要证明的事。
CLOAK_AC_BONUS = 1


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
        return getattr(self._bundle, name)


def _clone(bundle, item_id: str) -> dict:
    return json.loads(json.dumps(bundle.get("item", item_id)))


def _patched(bundle, mutations: dict[str, Any]):
    """Patch one or more items; ``mutations`` maps item id → mutator."""

    patches = {}
    for item_id, mutate in mutations.items():
        key = str(item_id).removeprefix("item:")
        item = _clone(bundle, key)
        mutate(item)
        patches[key] = item
    return _PatchedItems(bundle, patches)


def _worn(rows):
    return lambda item: item.__setitem__("worn", rows)


def _empty() -> dict[str, Any]:
    """Nine keys, always — 消费点靠 ``.get()`` 读，不判存在。"""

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


# --------------------------------------------------------------------------
# 一致性：伤害类型白名单是副本，靠本用例钉住
# --------------------------------------------------------------------------

def test_damage_type_whitelist_matches_the_combat_catalog() -> None:
    """``items/`` 不能反向 import ``combat/``（反向即环），所以这里是副本。

    副本没有测试就是传闻：``combat/catalog.py`` 加一类伤害而本文件没跟上，
    加载期就会开始拒绝合法内容。
    """

    assert WORN_DAMAGE_TYPES == DAMAGE_TYPES
    assert len(WORN_DAMAGE_TYPES) == 13


# --------------------------------------------------------------------------
# 加载期：四个 mode 的形状、白名单与互斥
# --------------------------------------------------------------------------

BAD_DECLARATIONS = [
    (
        "resistance-unknown-type",
        [{"mode": "resistance", "damage_type": "sonic"}],
        "unknown damage type",
    ),
    (
        "immunity-unknown-type",
        [{"mode": "immunity", "damage_type": "sonic"}],
        "unknown damage type",
    ),
    (
        "immunity-not-a-string",
        [{"mode": "immunity", "damage_type": 3}],
        "unknown damage type",
    ),
    (
        "resistance-and-immunity",
        [
            {"mode": "resistance", "damage_type": "poison"},
            {"mode": "immunity", "damage_type": "poison"},
        ],
        "resistance and immunity",
    ),
    (
        "conditions-not-array",
        [{"mode": "condition_immunity", "conditions": "poisoned"}],
        "non-empty array",
    ),
    (
        "conditions-empty",
        [{"mode": "condition_immunity", "conditions": []}],
        "non-empty array",
    ),
    (
        "conditions-not-strings",
        [{"mode": "condition_immunity", "conditions": [7]}],
        "must contain strings",
    ),
    (
        "condition-not-in-registry",
        [{"mode": "condition_immunity", "conditions": ["blessed"]}],
        "unknown condition",
    ),
    (
        "save-bonus-zero",
        [{"mode": "save_bonus", "value": 0}],
        "worn.value",
    ),
    (
        "save-bonus-too-large",
        [{"mode": "save_bonus", "value": 4}],
        "worn.value",
    ),
    (
        "save-bonus-bool",
        [{"mode": "save_bonus", "value": True}],
        "worn.value",
    ),
    (
        "duplicate-same-type",
        [
            {"mode": "resistance", "damage_type": "fire"},
            {"mode": "resistance", "damage_type": "fire"},
        ],
        "duplicate worn mode",
    ),
    (
        "weapon-mode-on-a-ring",
        [{"mode": "attack_bonus", "value": 1, "applies_to": "this_weapon"}],
        "only allowed on a weapon",
    ),
]


@pytest.mark.parametrize(
    ("label", "rows", "fragment"),
    BAD_DECLARATIONS,
    ids=[row[0] for row in BAD_DECLARATIONS],
)
def test_bad_worn_declarations_fail_at_load(
    bundle, label, rows, fragment,
) -> None:
    patched = _patched(bundle, {CLOAK: _worn(rows)})

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    assert fragment in str(error.value)


def test_two_damage_types_in_one_item_are_legal(bundle) -> None:
    """"免疫火与冰"是合法的一件物品；重复判定按 ``mode + damage_type``。"""

    patched = _patched(bundle, {CLOAK: _worn([
        {"mode": "immunity", "damage_type": "fire"},
        {"mode": "immunity", "damage_type": "cold"},
    ])})

    validate_item_declarations(patched)


def test_unknown_condition_is_tolerated_when_the_pack_declares_none() -> None:
    """包没写 conditions 段时，那一轴不校验——不能用"我们表里没有"否决。

    读不到注册表意味着"这个包不带状态定义"，此时拒绝一条含条件的物品等于
    要求外部内容包复刻我们的状态名。
    """

    item = {
        "id": "homebrew_amulet", "item_type": "wondrous",
        "worn": [{"mode": "condition_immunity", "conditions": ["blessed"]}],
    }

    validate_worn_declaration(item, condition_ids=None)
    with pytest.raises(ItemActivationError):
        validate_worn_declaration(item, condition_ids=["poisoned"])


AC_BONUS_DECLARATIONS = [
    ("negative", -1, "non-negative integer"),
    ("not-an-integer", 1.5, "non-negative integer"),
    ("bool", True, "non-negative integer"),
]


@pytest.mark.parametrize(
    ("label", "value", "fragment"),
    AC_BONUS_DECLARATIONS,
    ids=[row[0] for row in AC_BONUS_DECLARATIONS],
)
def test_bad_ac_bonus_fails_at_load(bundle, label, value, fragment) -> None:
    patched = _patched(
        bundle,
        {"longsword_plus_1": lambda item: item.__setitem__("ac_bonus", value)},
    )

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    assert fragment in str(error.value)


def test_ac_bonus_is_rejected_on_an_item_that_cannot_use_it(bundle) -> None:
    """武器写 ``ac_bonus`` 是"数据合法、加载通过、永远不生效"，必须红。

    这条把 IT-1 §10 未决 5 收口：派生里按 ``item_type`` 取值，别的类型
    （武器、工具、消耗品）写了也没有分支消费。
    """

    patched = _patched(
        bundle,
        {"longsword_plus_1": lambda item: item.__setitem__("ac_bonus", 1)},
    )

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    assert "not allowed on item_type" in str(error.value)


def test_three_defense_carriers_load(bundle) -> None:
    validate_item_declarations(bundle)

    for item_id in CARRIERS:
        assert bundle.get("item", item_id) is not None
    # SRD 5.2.1 p238：Ring of Resistance 是 "Ring, Rare"，不带 Requires
    # Attunement——按 SRD 原文它不需要同调（写错会让门控多扣一件）。
    assert "requires_attunement" not in bundle.get("item", "ring_of_fire_resistance")
    # 斗篷两个通道：顶层 AC + worn 的豁免加值。
    cloak = bundle.get("item", "cloak_of_protection")
    assert cloak["ac_bonus"] == CLOAK_AC_BONUS
    assert [row["mode"] for row in cloak["worn"]] == ["save_bonus"]
    # 辟毒护符两个效果成对落盘。
    periapt = bundle.get("item", "periapt_of_proof_against_poison")
    assert {row["mode"] for row in periapt["worn"]} == {"immunity", "condition_immunity"}


# --------------------------------------------------------------------------
# 聚合入口
# --------------------------------------------------------------------------

def _actor(equipment, attuned=()) -> dict:
    return {"equipment_refs": list(equipment), "attuned_refs": list(attuned)}


def test_payload_always_carries_six_keys(bundle) -> None:
    """空角色也返回六键：消费点不必判存在，事件形状也就不必分叉。"""

    assert worn_effects(_actor([]), bundle).as_payload() == _empty()


def test_a_duplicated_ref_counts_once(bundle) -> None:
    """同一 ref 在装备清单里出现两次，不能把一件物品的加值结算两遍。"""

    payload = worn_effects(_actor([CLOAK, CLOAK], [CLOAK]), bundle).as_payload()
    assert payload["save_bonus"] == 1


def test_ring_grants_resistance_named_by_canonical_ref(bundle) -> None:
    payload = worn_effects(_actor([RING], [RING]), bundle).as_payload()

    assert payload == {**_empty(), "resistance": {"fire": RING}}


def test_periapt_grants_damage_and_condition_immunity(bundle) -> None:
    payload = worn_effects(_actor([PERIAPT], [PERIAPT]), bundle).as_payload()

    assert payload == {
        **_empty(),
        "immunity": {"poison": PERIAPT},
        "condition_immunity": {"poisoned": PERIAPT},
    }


def test_cloak_keeps_its_two_channels_apart(bundle) -> None:
    """AC 走顶层 ``ac_bonus``，豁免走 ``worn``——载荷里不该出现 AC。"""

    payload = worn_effects(_actor([CLOAK], [CLOAK]), bundle).as_payload()

    assert payload == {**_empty(), "save_bonus": 1}


def test_save_bonus_is_a_flat_sum_across_items(bundle) -> None:
    """豁免加值叠加是 RAW；它是标量，不需要来源列表。"""

    patched = _patched(bundle, {
        "cloak_of_protection": lambda item: None,
        "ring_of_fire_resistance": _worn([
            {"mode": "save_bonus", "value": 2},
        ]),
    })

    payload = worn_effects(_actor([CLOAK, RING], [CLOAK, RING]), patched).as_payload()

    assert payload["save_bonus"] == 3


def test_attunement_gates_every_mode_of_the_item(bundle) -> None:
    """整件门控：只绑了斗篷的辟毒护符一件都不给。"""

    payload = worn_effects(_actor([PERIAPT], [CLOAK]), bundle).as_payload()

    assert payload == _empty()


def test_first_declaration_wins_for_the_same_damage_type(bundle) -> None:
    """抗性不叠加，取 ``equipment_refs`` 顺序里的第一条并记下它的名字。"""

    patched = _patched(bundle, {
        "cloak_of_protection": _worn([
            {"mode": "resistance", "damage_type": "fire"},
        ]),
    })

    first = worn_effects(_actor([CLOAK, RING], [CLOAK, RING]), patched).as_payload()
    second = worn_effects(_actor([RING, CLOAK], [CLOAK, RING]), patched).as_payload()

    assert first["resistance"] == {"fire": CLOAK}
    assert second["resistance"] == {"fire": RING}


def test_unknown_item_reference_is_ignored(bundle) -> None:
    assert worn_effects(_actor(["item:no_such_item"]), bundle).as_payload() == _empty()


# --------------------------------------------------------------------------
# 消费点 a/b：伤害抗性与免疫
# --------------------------------------------------------------------------

ABILITIES = {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10}


def _combat_instance(
    runtime: Dnd2024Runtime, equipment: list[dict], *, attuned: tuple[str, ...] = (),
    bundle: Any = None, damage_type: str = "slashing",
    riders: list[dict] | None = None,
    extra_attacks: tuple[tuple[str, str], ...] = (),
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    bundle = bundle if bundle is not None else runtime.load_bundle("en")
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Warded Hero"},
    )
    # 重掷窗口会把伤害挂起，本文件要直接断言落地的数值。
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = equipment
    sheet["inventory"] = []
    # 同调状态必须在 reconcile 之前写入：缺失会被当成旧档并初始化为空。
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"equipment"}))
    instance = GameInstance(
        game_key=("test", "dnd2024-worn-defense", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Warded Hero", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    attacks = [{
        "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
        "damage": "1d6+2", "damage_type": damage_type, "range": 5,
        "riders": list(riders or ()),
    }]
    for attack_id, kind in extra_attacks:
        attacks.append({
            "id": attack_id, "name": attack_id.title(), "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": kind, "range": 5,
        })
    start = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 60, "armor_class": 5,
            "speed": 30, "position": 5, "initiative_modifier": 2,
            "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": attacks,
        }],
    }
    # 敌人先动：玩家掷 1，敌人 20 + 2。敌人持有回合才能被驱动着打玩家。
    resolved = engine.resolve_intent(instance, start, SequenceRng([1, 20]))
    assert resolved["ok"] is True
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _equip(item_ref: str) -> dict:
    return {"name": item_ref.removeprefix("item:"), "item_ref": item_ref}


def _view(engine, instance, actor_id: str = "player:gm") -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, actor_id)


def _version(instance) -> int:
    return int(ruleset_runtime.state(instance)["version"])


def _enemy_attack(engine, instance, rng, *, attack_id: str = "scimitar") -> list[dict]:
    intent = {
        "intent_id": f"enemy-attack-{_version(instance)}", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:goblin-1", "target_id": "player:gm",
        "attack_id": attack_id,
    }
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    # 免疫过滤发生在 ``apply_batch``（特性免疫是目标的属性，一个 intent 只问一次），
    # 所以权威批次在返回值的 ``event_batch`` 里，而不是 ``resolve_intent`` 的原件。
    return applied["event_batch"]["events"]


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _pass_turn(engine, instance, actor_id: str) -> list[dict]:
    intent = {
        "intent_id": f"pass-{_version(instance)}", "type": "end_turn",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": actor_id,
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return applied["event_batch"]["events"]


def _player_hp(events: list[dict]) -> dict:
    return next(
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp"
    )


def test_item_resistance_halves_once_and_names_its_source(runtime, bundle) -> None:
    engine, instance = _combat_instance(runtime, [_equip(RING)], attuned=(RING,))
    target = _view(engine, instance)

    assert engine._resist_damage(target, 8, "fire") == (
        4, f"item_resistance:{RING}",
    )


def test_other_damage_types_are_untouched(runtime) -> None:
    engine, instance = _combat_instance(runtime, [_equip(RING)], attuned=(RING,))
    target = _view(engine, instance)

    assert engine._resist_damage(target, 8, "slashing") == (8, "")


def test_item_immunity_zeroes_damage_and_names_its_source(runtime) -> None:
    engine, instance = _combat_instance(runtime, [_equip(PERIAPT)], attuned=(PERIAPT,))
    target = _view(engine, instance)

    assert engine._resist_damage(target, 8, "poison") == (
        0, f"item_immunity:{PERIAPT}",
    )


def test_item_immunity_outranks_vulnerability(runtime) -> None:
    """免疫必须排在易伤之前；反过来一条易伤声明就能把免疫变成双倍伤害。"""

    engine, instance = _combat_instance(runtime, [_equip(PERIAPT)], attuned=(PERIAPT,))
    target = _view(engine, instance)
    target["vulnerable_damage_types"] = ["poison"]

    assert engine._resist_damage(target, 8, "poison") == (
        0, f"item_immunity:{PERIAPT}",
    )


def test_item_resistance_does_not_stack_with_a_condition(runtime) -> None:
    """物品抗性与临时条件抗性同层：数值上仍只减半一次。"""

    engine, instance = _combat_instance(runtime, [_equip(RING)], attuned=(RING,))
    target = _view(engine, instance)
    target["conditions"] = {"raging": {"resist_damage_types": ["fire"]}}

    assert engine._resist_damage(target, 8, "fire") == (
        4, f"item_resistance:{RING}",
    )


def test_attunement_gate_covers_resistance(bundle) -> None:
    """同调门控也覆盖 ``resistance`` 模式。

    SRD 5.2.1 的抗性戒指不带同调，所以这里在真实物品上补同调声明来验证
    门控本身（未同调时的真实行为见下一条）。
    """

    patched = _patched(bundle, {
        "ring_of_fire_resistance": lambda item: item.__setitem__(
            "requires_attunement", True,
        ),
    })

    assert worn_effects(_actor([RING]), patched).as_payload() == _empty()
    assert worn_effects(_actor([RING], [RING]), patched).as_payload() == {
        **_empty(), "resistance": {"fire": RING},
    }


def test_srd_ring_grants_resistance_without_attunement(runtime) -> None:
    """SRD 5.2.1 p238："Ring, Rare"——抗性戒指不需要同调就生效。"""

    engine, instance = _combat_instance(runtime, [_equip(RING)])

    assert engine._resist_damage(_view(engine, instance), 8, "fire") == (
        4, f"item_resistance:{RING}",
    )


def test_fire_damage_event_carries_the_item_source(runtime, bundle) -> None:
    """端到端：装备行经 reconcile 进 ``equipment_refs``，伤害事件才认这件物品。"""

    engine, instance = _combat_instance(
        runtime, [_equip(RING)], attuned=(RING,), damage_type="fire",
    )

    events = _enemy_attack(engine, instance, SequenceRng([15, 4]))

    damage = _player_hp(events)
    assert damage["amount"] == 3  # (4 + 2) // 2
    assert damage["resistance"] == f"item_resistance:{RING}"
    assert damage["resisted"] is True


def test_poison_damage_is_fully_absorbed_end_to_end(runtime) -> None:
    engine, instance = _combat_instance(
        runtime, [_equip(PERIAPT)], attuned=(PERIAPT,), damage_type="poison",
    )

    events = _enemy_attack(engine, instance, SequenceRng([15, 4]))

    damage = _player_hp(events)
    assert damage["amount"] == 0
    assert damage["resistance"] == f"item_immunity:{PERIAPT}"


# --------------------------------------------------------------------------
# 消费点 c：豁免加值
# --------------------------------------------------------------------------

def _save(engine, instance, *, dc: int = 15, rng: SequenceRng | None = None) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = _view(engine, instance)
    return engine._saving_throw_check(
        instance, combat, actor, "player:gm", "dex", dc, "enemy:goblin-1",
        [], rng or SequenceRng([10]),
    )


def test_item_save_bonus_enters_the_total_and_the_event(runtime, bundle) -> None:
    plain_engine, plain_instance = _combat_instance(runtime, [])
    cloak_engine, cloak_instance = _combat_instance(
        runtime, [_equip(CLOAK)], attuned=(CLOAK,),
    )

    plain = _save(plain_engine, plain_instance)
    cloak = _save(cloak_engine, cloak_instance)

    assert cloak["total"] == plain["total"] + 1
    assert cloak["item_bonus"] == 1
    # 条件性加键：没有物品的豁免事件形状与引入本片之前逐字相同。
    assert list(cloak) == [*list(plain), "item_bonus"]
    assert "item_bonus" not in plain


def test_unattuned_cloak_adds_nothing_to_the_save(runtime) -> None:
    plain_engine, plain_instance = _combat_instance(runtime, [])
    cloak_engine, cloak_instance = _combat_instance(runtime, [_equip(CLOAK)])

    plain = _save(plain_engine, plain_instance)
    cloak = _save(cloak_engine, cloak_instance)

    assert cloak["total"] == plain["total"]
    assert list(cloak) == list(plain)


def test_save_bonus_does_not_leak_into_the_derived_modifier(runtime) -> None:
    """穿戴是投影：脱下斗篷后 ``saving_throws`` 派生值不必重算。"""

    _, plain_instance = _combat_instance(runtime, [])
    _, cloak_instance = _combat_instance(runtime, [_equip(CLOAK)], attuned=(CLOAK,))

    plain = plain_instance.get_character_sheet("gm")["ruleset_character"]
    cloak = cloak_instance.get_character_sheet("gm")["ruleset_character"]

    assert plain["derived"]["saving_throws"] == cloak["derived"]["saving_throws"]


# --------------------------------------------------------------------------
# 消费点 d：条件免疫
# --------------------------------------------------------------------------

BLOCKED_KEYS = [
    "type", "target_id", "condition", "reason", "blocked_by", "source_actor_id",
]


def test_item_immunity_blocks_the_poisoned_condition(runtime) -> None:
    engine, instance = _combat_instance(
        runtime, [_equip(PERIAPT)], attuned=(PERIAPT,),
        riders=[{"kind": "condition", "condition": "poisoned"}],
    )

    events = _enemy_attack(engine, instance, SequenceRng([15, 4]))

    blocked = _of_type(events, "condition.blocked")
    assert len(blocked) == 1
    assert blocked[0]["condition"] == "poisoned"
    assert blocked[0]["reason"] == "immune"
    assert blocked[0]["blocked_by"] == PERIAPT
    # 事件键集合与既有免疫一字不变，变的只有 ``blocked_by`` 的值。
    assert list(blocked[0]) == BLOCKED_KEYS
    assert not [
        event for event in _of_type(events, "condition.applied")
        if event.get("condition") == "poisoned"
    ]


def test_unattuned_periapt_lets_the_condition_land(runtime) -> None:
    engine, instance = _combat_instance(
        runtime, [_equip(PERIAPT)],
        riders=[{"kind": "condition", "condition": "poisoned"}],
    )

    events = _enemy_attack(engine, instance, SequenceRng([15, 4]))

    assert not _of_type(events, "condition.blocked")
    assert [
        event for event in _of_type(events, "condition.applied")
        if event.get("condition") == "poisoned"
    ]


def test_shape_change_clears_every_worn_mode(runtime) -> None:
    """德鲁伊变形丢掉装备后，六键全归零，火焰伤害恢复全额。"""

    engine, instance = _combat_instance(
        runtime, [_equip(CLOAK), _equip(RING), _equip(PERIAPT)],
        attuned=(CLOAK, PERIAPT, RING), damage_type="fire",
    )
    character = instance.get_character_sheet("gm")["ruleset_character"]
    view = engine._player_view("gm", character)
    assert view["worn"]["resistance"] == {"fire": RING}

    character["forms"] = {
        "active": {
            "effect_id": "wild_shape", "form_ref": "wolf", "form_name": "Wolf",
            "equipment_modes": {"*": "drop"},
        },
    }
    shaped = engine._shaped_view(view, character)

    assert shaped["equipment_refs"] == []
    assert shaped["worn"] == _empty()
    assert engine._resist_damage(shaped, 8, "fire") == (8, "")


# --------------------------------------------------------------------------
# 三件同装：互不干扰 + 载荷六键
# --------------------------------------------------------------------------

def test_all_three_carriers_work_side_by_side(runtime) -> None:
    engine, instance = _combat_instance(
        runtime, [_equip(CLOAK), _equip(RING), _equip(PERIAPT)],
        attuned=(CLOAK, PERIAPT, RING), damage_type="fire",
        riders=[{"kind": "condition", "condition": "poisoned"}],
        extra_attacks=(("dagger", "poison"),),
    )
    _, plain_instance = _combat_instance(runtime, [])

    fire_events = _enemy_attack(engine, instance, SequenceRng([15, 4]))
    # 一个回合只有一个动作：把回合交回玩家再交回敌人，第二次攻击才合法。
    _pass_turn(engine, instance, "enemy:goblin-1")
    _pass_turn(engine, instance, "player:gm")
    poison_events = _enemy_attack(engine, instance, SequenceRng([15, 4]), attack_id="dagger")

    # 同一个回合里：火焰减半、毒素归零、中毒被挡，三条互不干扰。
    assert _player_hp(fire_events)["resistance"] == f"item_resistance:{RING}"
    assert _player_hp(fire_events)["amount"] == 3
    assert _player_hp(poison_events)["amount"] == 0
    # rider 挂在弯刀上（额外那把匕首只是另一条伤害通道）。
    assert _of_type(fire_events, "condition.blocked")[0]["blocked_by"] == PERIAPT

    view = _view(engine, instance)
    assert view["worn"] == {
        "attack_bonus": {}, "damage_bonus": {}, "save_bonus": 1,
        "resistance": {"fire": RING},
        "immunity": {"poison": PERIAPT},
        "condition_immunity": {"poisoned": PERIAPT},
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
    # 斗篷的 AC 走另一条通道：视图里看得见，``worn`` 里没有。
    plain_sheet = plain_instance.get_character_sheet("gm")["ruleset_character"]
    assert view["armor_class"] == plain_sheet["derived"]["armor_class"] + CLOAK_AC_BONUS


def test_cloak_raises_armor_class_through_derivation(bundle) -> None:
    plain = derive_armor_class(ABILITIES, [], bundle, armor_category_refs=[])
    worn = derive_armor_class(
        ABILITIES, [CLOAK], bundle, armor_category_refs=[], attuned_refs=[CLOAK],
    )

    assert worn == plain + CLOAK_AC_BONUS


def test_unattuned_cloak_gives_no_armor_class(bundle) -> None:
    plain = derive_armor_class(ABILITIES, [], bundle, armor_category_refs=[])
    unbound = derive_armor_class(
        ABILITIES, [CLOAK], bundle, armor_category_refs=[],
    )

    assert unbound == plain


def test_reconciled_sheet_shows_the_cloak_in_armor_class(runtime) -> None:
    """端到端：装备行 → ``equipment_refs`` → 派生 AC。两条通道都靠 reconcile。"""

    _, plain_instance = _combat_instance(runtime, [])
    _, cloak_instance = _combat_instance(runtime, [_equip(CLOAK)], attuned=(CLOAK,))
    _, unbound_instance = _combat_instance(runtime, [_equip(CLOAK)])

    def _ac(instance) -> int:
        sheet = instance.get_character_sheet("gm")["ruleset_character"]
        return int(sheet["derived"]["armor_class"])

    assert _ac(cloak_instance) == _ac(plain_instance) + CLOAK_AC_BONUS
    assert _ac(unbound_instance) == _ac(plain_instance)


def test_combat_does_not_mutate_the_sheet(runtime) -> None:
    engine, instance = _combat_instance(
        runtime, [_equip(CLOAK), _equip(RING)], attuned=(CLOAK,),
    )
    before = copy.deepcopy(
        instance.get_character_sheet("gm")["ruleset_character"],
    )

    _enemy_attack(engine, instance, SequenceRng([15, 4]))

    after = instance.get_character_sheet("gm")["ruleset_character"]
    assert after["derived"] == before["derived"]
    assert after["equipment"] == before["equipment"]
    assert after["attunement"] == before["attunement"]


def test_accessory_items_can_be_worn_together(runtime) -> None:
    """戒指、奇物与法器共用通用饰物槽，但同槽不该互相挤掉。

    5e 允许同时佩戴多枚戒指与多件奇物；``equip_owned_item`` 的"同槽顶掉
    旧件"只适用于武器/护甲/盾牌这类唯一的槽位。
    """

    from src.commands.state_items import equip_owned_item

    bundle = runtime.load_bundle("en")
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Accessory Hero"},
    )
    sheet["equipment"] = []
    sheet["inventory"] = [
        {"name": ref.removeprefix("item:"), "item_ref": ref, "qty": 1}
        for ref in (CLOAK, RING, PERIAPT)
    ]
    reconciler = Dnd2024CharacterStateReconciler(bundle)
    reconciler.prepare_owned_rows(sheet)
    for ref in (CLOAK, RING, PERIAPT):
        assert equip_owned_item(
            sheet, ref.removeprefix("item:"), item_ref=ref,
        ) is True

    assert [row.get("item_ref") for row in sheet["equipment"]] == [
        CLOAK, RING, PERIAPT,
    ]
    sheet["ruleset_character"]["attunement"] = {"refs": [CLOAK, RING, PERIAPT]}
    reconciler.reconcile(sheet, frozenset({"equipment"}))
    canonical = sheet["ruleset_character"]
    assert canonical["equipment"]["item_refs"] == [CLOAK, RING, PERIAPT]
    payload = worn_effects(
        {
            "equipment_refs": canonical["equipment"]["item_refs"],
            "attuned_refs": canonical["attunement"]["refs"],
        },
        bundle,
    ).as_payload()
    assert payload["resistance"] == {"fire": RING}
    assert payload["immunity"] == {"poison": PERIAPT}
    assert payload["save_bonus"] == 1


def test_cloak_covers_death_saves_and_concentration_and_relentless_rage(
    runtime,
) -> None:
    """斗篷的"全部豁免 +1"不能只覆盖普通豁免这一条路。"""

    def death(equipment, attuned):
        engine, instance = _combat_instance(runtime, equipment, attuned=attuned)
        combat = ruleset_runtime.state(instance)["combat"]
        events = engine._death_save_events(
            instance, combat, {"actor_id": "player:gm"}, SequenceRng([9]),
        )
        return next(event for event in events if event.get("kind") == "death_save")

    plain_death = death([], ())
    cloak_death = death([_equip(CLOAK)], (CLOAK,))
    assert plain_death["success"] is False
    assert cloak_death["item_bonus"] == 1
    assert cloak_death["success"] is True

    def concentration(equipment, attuned, roll):
        engine, instance = _combat_instance(runtime, equipment, attuned=attuned)
        combat = ruleset_runtime.state(instance)["combat"]
        target = _view(engine, instance)
        target["concentration"] = {"spell_ref": "spell:bless"}
        events = engine._concentration_events(
            instance, combat, target, 20, SequenceRng([roll]),
        )
        return events[0]

    conc_probe = concentration([], (), 1)
    # 「差 1 失败、多 1 成功」的 roll：按事件自报的调整值反推，不猜预设的 Con。
    conc_roll = 10 - conc_probe["modifier"] - conc_probe["check_bonus"] - conc_probe["aura_bonus"] - 1
    assert 1 <= conc_roll <= 20
    plain_conc = concentration([], (), conc_roll)
    cloak_conc = concentration([_equip(CLOAK)], (CLOAK,), conc_roll)
    assert plain_conc["success"] is False
    assert cloak_conc["item_bonus"] == 1
    assert cloak_conc["success"] is True

    def rage(equipment, attuned, roll):
        engine, instance = _combat_instance(runtime, equipment, attuned=attuned)
        combat = ruleset_runtime.state(instance)["combat"]
        events = engine._finish_relentless_rage(
            instance, combat,
            {
                "decision_id": "decision:relentless",
                "actor_id": "player:gm",
                "damage_event": {
                    "type": "resource.changed", "resource": "hp",
                    "target_id": "player:gm", "delta": -20, "amount": 20,
                },
                "dc": 10, "hp_amount": 12,
            },
            {"option": "use"},
            SequenceRng([roll]),
        )
        return next(
            event for event in events
            if event.get("type") == "check.resolved"
            and event.get("feature_id") == "relentless_rage"
        )

    rage_probe = rage([], (), 1)
    rage_roll = 10 - rage_probe["modifier"] - rage_probe["check_bonus"] - rage_probe["aura_bonus"] - 1
    assert 1 <= rage_roll <= 20
    plain_rage = rage([], (), rage_roll)
    cloak_rage = rage([_equip(CLOAK)], (CLOAK,), rage_roll)
    assert plain_rage["success"] is False
    assert cloak_rage["item_bonus"] == 1
    assert cloak_rage["success"] is True
