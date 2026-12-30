"""IT-6：充能边角——恢复量上界、第一次真实销毁、按环卖价的法术。

这一片**没有新机制**：充能回补接在休息引擎、销毁判定接在战斗激活，两者在 main
上都能跑，只是从没吃过真实物品。要证明的是三件事：

1. **上界**：`recharge.amount` 的骰面上界不得超过 `charges.max`，加载期拒。
   运行期会 `min(maximum, ...)` 把越界部分悄悄吃掉，于是"每次长休都满"这种
   数据错永远不报。
2. **销毁**：治愈法杖是 `destroy_on_empty` 的第一个真实用户。花掉最后一充能
   要掷 d20，骰 1 时物品从角色身上消失（canonical 与 live 背包都清）。
3. **按环卖价**：疗伤术在杖上是"每环 1 充能，至多 4 环"。四档各写一条、
   各标各的环阶——价格是物品的事，不做"每环 N 充能"的公式。
"""

from __future__ import annotations

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.activation_spells import normalise_spell_entries
from src.rulesets.dnd2024.items.charges import ChargesError, charges_of
from src.rulesets.dnd2024.items.charges import recharge_for_rest
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from tests.rulesets.test_dnd2024_item_embedded_spell import (
    SequenceRng,
    _character,
    _applied,
    _canonical,
    _carry,
    _charge,
    _event,
    _in_combat,
    _instance_key,
    _kinds,
    _party,
    _set_charges,
)

STAFF = "item:staff_of_healing"

#: 治愈法杖的法术表（`城主指南2024/7.宝藏/魔法物品详述/法杖/珍稀.htm`）。
#: 与数据文件互为对照：改价必须两边一起改。
DECLARED: list[tuple[str, int, int | None]] = [
    ("cure_wounds", 1, 1), ("cure_wounds", 2, 2),
    ("cure_wounds", 3, 3), ("cure_wounds", 4, 4),
    ("lesser_restoration", 2, None), ("mass_cure_wounds", 5, None),
]


def _healer_party() -> tuple[Dnd2024Runtime, GameInstance]:
    """施法者是法师：治愈法杖写的是"使用你自己的施法属性调整值"。

    守卫（``stalwart_guardian``）没有 ``spell_ability``，用它施法会走到
    "没有那一项"的分支——那条分支另有专门的用例。
    """

    runtime = Dnd2024Runtime()
    hero = _character(runtime, "curious_arcanist", "Mira")
    ally = _character(runtime, "stalwart_guardian", "Arden")
    bundle = runtime.load_bundle("en")
    instance = GameInstance(
        game_key=("test", "dnd2024-item-charge-edges", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Mira", "character_sheet": hero}
    instance.players["ally"] = {"character_name": "Arden", "character_sheet": ally}
    assert instance.bind_ruleset_runtime(hero["rule_binding"])
    reconciler = Dnd2024CharacterStateReconciler(bundle)
    reconciler.reconcile(hero, frozenset({"equipment"}))
    reconciler.reconcile(ally, frozenset({"equipment"}))
    return runtime, instance


def _staff_ready(
    runtime: Dnd2024Runtime, instance, *, charges: int | None = None,
) -> None:
    """把法杖放进背包、初始化充能并完成同调（珍稀物品必须同调才能激活）。"""

    _carry(runtime, instance, "gm", {STAFF: 1})
    key = _instance_key(instance, "gm", STAFF)
    _canonical(instance, "gm")["attunement"] = {"refs": [f"{STAFF}@{key}"]}
    if charges is not None:
        _set_charges(instance, "gm", STAFF, charges)


def _cast(
    combat, instance, *, level: int | None = None, spell: str = "cure_wounds",
    target: str = "player:gm", rng: SequenceRng | None = None,
    intent_id: str = "heal-1", item_ref: str = STAFF,
) -> dict:
    intent = {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": target, "item_ref": item_ref, "spell": spell,
    }
    if level is not None:
        intent["slot_level"] = level
    return combat.resolve_intent(instance, intent, rng or SequenceRng([1] * 10))


def _heal_rolls(result: dict) -> list:
    changed = [e for e in result["event_batch"]["events"]
               if e["type"] == "resource.changed"]
    assert len(changed) == 1, changed
    return list(changed[0]["rolls"])


def _dock_row(combat, instance) -> dict | None:
    for action in combat.available_intents(instance, "gm"):
        if action["type"] != "activate_item":
            continue
        for row in action["items"]:
            if row["item_ref"] == STAFF:
                return row
    return None


# --------------------------------------------------------------------------
# 1. 恢复量上界
# --------------------------------------------------------------------------

def test_a_recharge_above_the_maximum_is_refused_at_load() -> None:
    """``4d6+2`` 写在 4 充能的物品上：一次长休能补 26 点，池子只有 4。"""

    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    bundle.entities["item"]["test_staff_overcharge"] = {
        "schema_version": 1, "kind": "item", "id": "test_staff_overcharge",
        "source_ref": "test:item:test_staff_overcharge",
        "automation_level": "deterministic", "item_type": "staff",
        "rarity": "rare", "charges": {"max": 4},
        "recharge": {"on": "dawn", "amount": "4d6+2"},
        "activation": {
            "cost": "action",
            "spells": [{"spell": "invisibility", "charge_cost": 1}],
        },
    }
    with pytest.raises(ChargesError) as caught:
        validate_item_declarations(bundle)
    assert "recharges more charges than it can hold" in str(caught.value)


def test_a_flat_recharge_above_the_maximum_is_refused_at_load() -> None:
    """定值也一样：``amount: 6`` 写在 4 充能的物品上，每次长休补 6 点。"""

    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    bundle.entities["item"]["test_staff_flat_over"] = {
        "schema_version": 1, "kind": "item", "id": "test_staff_flat_over",
        "source_ref": "test:item:test_staff_flat_over",
        "automation_level": "deterministic", "item_type": "staff",
        "rarity": "rare", "charges": {"max": 4},
        "recharge": {"on": "short_rest", "amount": 6},
        "activation": {
            "cost": "action",
            "spells": [{"spell": "invisibility", "charge_cost": 1}],
        },
    }
    with pytest.raises(ChargesError) as caught:
        validate_item_declarations(bundle)
    assert "recharges more charges than it can hold" in str(caught.value)


def test_a_recharge_that_can_fill_the_pool_is_allowed() -> None:
    """上界**正好等于**上限是合法的——DMG 里大半物品就是"一次补满"。"""

    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    bundle.entities["item"]["test_staff_full"] = {
        "schema_version": 1, "kind": "item", "id": "test_staff_full",
        "source_ref": "test:item:test_staff_full",
        "automation_level": "deterministic", "item_type": "staff",
        "rarity": "rare", "charges": {"max": 10},
        "recharge": {"on": "dawn", "amount": "1d6+4"},
        "activation": {
            "cost": "action",
            "spells": [{"spell": "invisibility", "charge_cost": 1}],
        },
    }
    validate_item_declarations(bundle)  # 不抛就是通过


# --------------------------------------------------------------------------
# 2. 真实数据
# --------------------------------------------------------------------------

def test_the_real_bundle_carries_the_staff_of_healing() -> None:
    runtime = Dnd2024Runtime()
    item = runtime.load_bundle("en").get("item", "staff_of_healing")

    assert item["rarity"] == "rare"
    assert item["requires_attunement"] is True
    assert item["charges"] == {"max": 10}
    assert item["recharge"] == {"on": "dawn", "amount": "1d6+4"}
    # 耗竭即掷 d20，骰 1 永久消失：这是 destroy_on_empty 的第一个真实用户。
    assert item["destroy_on_empty"] == {"die": "1d20", "threshold": 1}
    declared = [
        (row["spell"], row["charge_cost"], row.get("slot_level"))
        for row in item["activation"]["spells"]
    ]
    assert declared == DECLARED, "法术表与规则书原文必须逐条一致"


# --------------------------------------------------------------------------
# 3. 按环卖价
# --------------------------------------------------------------------------

@pytest.mark.parametrize("level", [1, 2, 3, 4])
def test_each_tier_of_cure_wounds_costs_its_own_charge_price(level: int) -> None:
    """"每环 1 充能"：四环就扣 4，不是扣 1，也不是扣"法术本环"。"""

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    result = _cast(combat, instance, level=level, intent_id=f"heal-l{level}")
    _applied(combat, instance, result)

    assert _event(result, "dnd2024.item.charge_spent")["amount"] == level
    assert _event(result, "dnd2024.spell.cast")["slot_level"] == level
    assert _charge(instance, "gm", STAFF) == 10 - level


def test_the_fourth_level_cure_wounds_heals_the_upcast_amount() -> None:
    """四环那一发的骰面是 8d8（2d8 + 3×2d8），不是 2d8。

    数骰子而不是比总治疗：施法属性加值是个常量，混进比较里会让"少骰 6 颗"与
    "属性加值算错"看起来一样。
    """

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    first = _cast(combat, instance, level=1, intent_id="heal-l1")
    _applied(combat, instance, first)
    assert len(_heal_rolls(first)) == 2

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)
    fourth = _cast(combat, instance, level=4, intent_id="heal-l4")
    _applied(combat, instance, fourth)
    assert len(_heal_rolls(fourth)) == 8


def test_a_tier_the_staff_does_not_sell_is_refused() -> None:
    """杖上写着"至多 4 环"：按 5 环放不是省钱技巧，是数据边界外的一次请求。"""

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    result = _cast(combat, instance, level=5, intent_id="heal-l5")
    assert result["ok"] is False
    assert "does not cast that spell at that level" in str(result["error"])
    assert _charge(instance, "gm", STAFF) == 10


def test_a_tiered_spell_must_name_its_tier() -> None:
    """四档都在时不给环阶：替玩家挑最低档就是让他少付充能，而少付是静默的。"""

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    result = _cast(combat, instance, intent_id="heal-untiered")
    assert result["ok"] is False
    assert "several levels" in str(result["error"])


def test_a_wielder_without_a_spellcasting_ability_heals_without_it() -> None:
    """没有施法属性的持用者：治疗加 0，不是按下标取值。

    治愈法杖的法术写 ``add_spell_ability``，而守卫的 ``spell_ability`` 是空串。
    这条路径在治愈法杖之前没有真实调用者——法杖是第一个"物品代替非施法者治疗"
    的数据，所以这条分支第一次被走到就是 ``KeyError: ''``。
    """

    runtime, instance = _party()
    _staff_ready(runtime, instance, charges=10)
    combat = _in_combat(runtime, instance)

    result = _cast(combat, instance, level=1, rng=SequenceRng([1, 1, 5]))
    _applied(combat, instance, result)

    changed = [e for e in result["event_batch"]["events"]
               if e["type"] == "resource.changed"]
    assert changed[0]["rolls"] == [1, 1]
    assert changed[0]["delta"] == 2  # 2d8 全是 1，没有属性加值可加


def test_the_same_spell_at_the_same_level_still_conflicts() -> None:
    """放宽的是"同法术不同环"，不是"同法术同价两条"——后者仍然是歧义。"""

    with pytest.raises(ItemActivationError) as caught:
        normalise_spell_entries([
            {"spell": "cure_wounds", "charge_cost": 1, "slot_level": 1},
            {"spell": "cure_wounds", "charge_cost": 2, "slot_level": 1},
        ], spell_levels={"cure_wounds": 1})
    assert "twice at the same level" in str(caught.value)


def test_the_same_spell_at_different_levels_is_two_entries() -> None:
    entries = normalise_spell_entries([
        {"spell": "cure_wounds", "charge_cost": 1, "slot_level": 1},
        {"spell": "cure_wounds", "charge_cost": 4, "slot_level": 4},
    ], spell_levels={"cure_wounds": 1})
    assert [entry["charge_cost"] for entry in entries] == [1, 4]


def test_the_dock_lists_every_tier_and_counts_the_rest() -> None:
    """坞里疗伤术四行各带环阶、次级复原术已可放；没机制的群体疗伤术计数，不冒充可点。"""

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    row = _dock_row(combat, instance)
    assert row is not None
    tiers = [(entry["spell"], entry["slot_level"], entry["charge_cost"])
             for entry in row["spells"] if entry["spell"] == "cure_wounds"]
    assert tiers == [
        ("cure_wounds", 1, 1), ("cure_wounds", 2, 2),
        ("cure_wounds", 3, 3), ("cure_wounds", 4, 4),
    ]
    lesser = [entry for entry in row["spells"] if entry["spell"] == "lesser_restoration"]
    assert len(lesser) == 1
    assert lesser[0]["remove_condition_choices"] == [
        "blinded", "deafened", "paralyzed", "poisoned",
    ]
    assert row["spells_pending"] == 1  # 仅剩群体疗伤术


# --------------------------------------------------------------------------
# 4. 销毁
# --------------------------------------------------------------------------

def test_spending_the_last_charge_can_destroy_the_staff() -> None:
    """花掉最后一充能：掷 d20，骰 1 时法杖消失，骰 2 时留在身上。"""

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance, charges=1)
    combat = _in_combat(runtime, instance)
    key = _instance_key(instance, "gm", STAFF)

    # 2d8 治疗骰 + 销毁骰，第三次掷骰是 d20。
    result = _cast(combat, instance, level=1, rng=SequenceRng([1, 1, 1]))
    _applied(combat, instance, result)

    check = _event(result, "dnd2024.item.destroy_check")
    assert (check["roll"], check["threshold"], check["destroyed"]) == (1, 1, True)
    assert "dnd2024.item.destroyed" in _kinds(result)
    assert charges_of(_canonical(instance, "gm"), key) is None
    assert not [row for row in instance.players["gm"]["character_sheet"]["inventory"]
                if row.get("item_ref") == STAFF]

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance, charges=1)
    combat = _in_combat(runtime, instance)
    result = _cast(combat, instance, level=1, rng=SequenceRng([1, 1, 2]))
    _applied(combat, instance, result)

    assert _event(result, "dnd2024.item.destroy_check")["destroyed"] is False
    assert "dnd2024.item.destroyed" not in _kinds(result)
    assert _charge(instance, "gm", STAFF) == 0


def test_a_free_cast_at_zero_charges_does_not_roll_the_destroy_die() -> None:
    """空池上放一条 0 费法术没有"耗尽"任何充能，不掷 d20。"""

    runtime, instance = _party()
    ref = "item:test_staff_free_destroy"
    runtime.load_bundle("en").entities["item"]["test_staff_free_destroy"] = {
        "schema_version": 1, "kind": "item", "id": "test_staff_free_destroy",
        "source_ref": "test:item:test_staff_free_destroy",
        "automation_level": "deterministic", "item_type": "staff", "rarity": "rare",
        "charges": {"max": 5},
        "destroy_on_empty": {"die": "1d20", "threshold": 20},
        "activation": {
            "cost": "action",
            "spells": [
                {"spell": "invisibility", "charge_cost": 0},
                {"spell": "magic_missile", "charge_cost": 1},
            ],
        },
    }
    _carry(runtime, instance, "gm", {ref: 1})
    _set_charges(instance, "gm", ref, 0)
    combat = _in_combat(runtime, instance)

    result = _cast(
        combat, instance, spell="invisibility", target="player:gm",
        rng=SequenceRng([20] * 10), intent_id="free-at-zero", item_ref=ref,
    )
    _applied(combat, instance, result)

    assert "dnd2024.item.destroy_check" not in _kinds(result)
    assert _charge(instance, "gm", ref) == 0


# --------------------------------------------------------------------------
# 5. 恢复
# --------------------------------------------------------------------------

def test_the_real_staff_recharges_on_a_long_rest_only() -> None:
    """真实数据上的第一次：黎明 1d6+4 补 7 点，封顶 10；短休一动不动。"""

    runtime, instance = _healer_party()
    _staff_ready(runtime, instance)
    canonical = _canonical(instance, "gm")
    bundle = runtime.load_bundle("en")
    key = _instance_key(instance, "gm", STAFF)
    held = {key: STAFF}
    _set_charges(instance, "gm", STAFF, 2)

    short = recharge_for_rest(canonical, bundle, held, "short", rng=SequenceRng([6]))
    assert short == []
    assert _charge(instance, "gm", STAFF) == 2

    events = recharge_for_rest(canonical, bundle, held, "long", rng=SequenceRng([3]))
    assert [event["type"] for event in events] == ["recharge_item"]
    assert events[0]["instance_id"] == key
    assert (events[0]["before"], events[0]["after"], events[0]["rolls"]) == (2, 9, [3])
    assert _charge(instance, "gm", STAFF) == 9

    # 面板上限真的封住：9 再加 7 也不会变成 16。
    recharge_for_rest(canonical, bundle, held, "long", rng=SequenceRng([6]))
    assert _charge(instance, "gm", STAFF) == 10


# --------------------------------------------------------------------------
# 6. 黎明回充 1d3（SRD 5.2.1 的 14 条真实物品）
# --------------------------------------------------------------------------

def test_a_d3_recharge_is_accepted_only_on_the_recharge_axis() -> None:
    """``1d3`` 在 ``recharge.amount`` 合法；同一份 ``1d3`` 不能当治疗骰。

    SRD 里 14 件魔法物品黎明回充 1d3（立方门、传送头盔等）。放开的是充能
    恢复这一格：伤害/治疗仍走不含 d3 的 ``DICE_RE``，避免把 d3 扩散到战斗骰。
    """

    from src.rulesets.dnd2024.items.charges import (
        recharge_upper_bound,
        validate_recharge_declaration,
    )

    declaration = validate_recharge_declaration({"recharge": {"on": "dawn", "amount": "1d3"}})
    assert declaration == {"on": "dawn", "amount": "1d3"}
    assert recharge_upper_bound(declaration) == 3

    with pytest.raises(ItemActivationError, match="healing must be a dice formula"):
        validate_activation_declaration({"activation": {
            "cost": "action", "target": "self",
            "effect": {"mode": "healing", "healing": "1d3"},
        }})


def test_a_d3_recharge_restores_rolled_charges_on_a_long_rest() -> None:
    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    bundle.entities["item"]["test_staff_d3"] = {
        "schema_version": 1, "kind": "item", "id": "test_staff_d3",
        "source_ref": "test:item:test_staff_d3",
        "automation_level": "deterministic", "item_type": "staff",
        "rarity": "rare", "charges": {"max": 3},
        "recharge": {"on": "dawn", "amount": "1d3"},
        "activation": {
            "cost": "action",
            "spells": [{"spell": "invisibility", "charge_cost": 1}],
        },
    }
    validate_item_declarations(bundle)
    canonical = {"equipment": {"item_state": {"inst-1": {"charges": {"current": 0}}}}}

    events = recharge_for_rest(
        canonical, bundle, {"inst-1": "item:test_staff_d3"}, "long",
        rng=SequenceRng([2]),
    )

    assert [event["type"] for event in events] == ["recharge_item"]
    assert (events[0]["before"], events[0]["after"], events[0]["rolls"]) == (0, 2, [2])
    assert canonical["equipment"]["item_state"]["inst-1"]["charges"]["current"] == 2
