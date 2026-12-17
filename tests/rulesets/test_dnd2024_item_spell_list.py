"""IT-5b：一根法杖的十九个法术——物品只声明价格，法术自己说射程。

这一片要证明的不是"法杖能放几个法术"，而是**物品与法术实现解耦**：

* 物品数据写 19 条，其中 4 条目录里有自动化效应、2 条能被物品放置；
* 动作坞只列现在能点的，其余计入 ``spells_pending``；
* 某条法术补上效应（或补上原点支持）之后，它自己从 pending 挪进可点列表，
  **物品 JSON 一个字节都不用改**（``test_the_same_item_offers_itself...``）。

顺带钉住四件容易出错的事：充能价按条目扣（不是常量）、声明的 ``slot_level``
会传到结算、0 充能条目真的不扣、没声明的法术一条都放不出去。
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import ItemActivationError
from src.rulesets.dnd2024.items.activation_spells import normalise_spell_entries
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from tests.rulesets.test_dnd2024_item_embedded_spell import (
    SequenceRng,
    _applied,
    _canonical,
    _carry,
    _charge,
    _damages,
    _event,
    _in_combat,
    _instance_key,
    _kinds,
    _party,
    _set_charges,
)

STAFF = "item:staff_of_the_magi"
WAND = "item:wand_of_magic_missiles"

#: 打包数据里的 19 条与价格（`.rulebooks/dnd5r/城主指南2024/7.宝藏/魔法物品详述/
#: 法杖/传说.htm`）。这张表与数据文件互为对照：改价必须两边一起改。
DECLARED: dict[str, int] = {
    "arcane_lock": 0, "detect_magic": 0, "enlarge_reduce": 0, "light": 0,
    "mage_hand": 0, "protection_from_evil_and_good": 0,
    "flaming_sphere": 2, "invisibility": 2, "knock": 2, "web": 2,
    "dispel_magic": 3,
    "ice_storm": 4, "wall_of_fire": 4,
    "passwall": 5, "telekinesis": 5,
    "conjure_elemental": 7, "fireball": 7, "lightning_bolt": 7, "plane_shift": 7,
}


def _staff_ready(runtime: Dnd2024Runtime, instance: Any, *, charges: int | None = None) -> None:
    """把法杖放进背包、初始化充能并完成同调（传说物品必须同调才能激活）。"""

    _carry(runtime, instance, "gm", {STAFF: 1})
    key = _instance_key(instance, "gm", STAFF)
    _canonical(instance, "gm")["attunement"] = {"refs": [f"{STAFF}@{key}"]}
    if charges is not None:
        _set_charges(instance, "gm", STAFF, charges)


def _activate_spell(
    combat: Dnd2024CombatEngine, instance: Any, spell: str, *,
    target: str = "enemy:goblin-1", item_ref: str = STAFF,
    rng: SequenceRng | None = None,
) -> dict:
    return combat.resolve_intent(instance, {
        "intent_id": f"item-spell-{spell}", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": target, "item_ref": item_ref, "spell": spell,
    }, rng or SequenceRng([1, 2, 3]))


def _item_dock(combat: Dnd2024CombatEngine, instance: Any, item_ref: str) -> dict | None:
    for action in combat.available_intents(instance, "gm"):
        if action["type"] != "activate_item":
            continue
        for row in action["items"]:
            if row["item_ref"] == item_ref:
                return row
    return None


def _item_fingerprint(runtime: Dnd2024Runtime) -> str:
    item = runtime.load_bundle("en").get("item", "staff_of_the_magi")
    return json.dumps(item, sort_keys=True, ensure_ascii=False)


def test_the_staff_declares_all_nineteen_spells() -> None:
    """数据文件本身：传说、需同调、50 充能、黎明 4d6+2、19 条法术各自一个价。"""

    runtime = Dnd2024Runtime()
    item = runtime.load_bundle("en").get("item", "staff_of_the_magi")

    assert item["rarity"] == "legendary"
    assert item["requires_attunement"] is True
    assert item["charges"] == {"max": 50}
    assert item["recharge"] == {"on": "dawn", "amount": "4d6+2"}

    declared = {row["spell"]: row["charge_cost"] for row in item["activation"]["spells"]}
    assert declared == DECLARED, "价格表与规则书原文必须逐条一致"
    # 火球与闪电束在杖上是**固定的七环版本**：不是"每多 1 充能升 1 环"，
    # 所以这一条是数据常量，不是玩家的档位选择。
    slots = {row["spell"]: row.get("slot_level") for row in item["activation"]["spells"]}
    assert slots["fireball"] == 7
    assert slots["lightning_bolt"] == 7
    assert [name for name, level in slots.items() if level is not None] == [
        "fireball", "lightning_bolt",
    ]


def test_dispel_magic_costs_three_charges() -> None:
    """放一次解除魔法：一次动作、扣 3 充能、``slot_level`` 是法术本环。"""

    runtime, instance = _party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    result = _activate_spell(combat, instance, "dispel_magic")
    _applied(combat, instance, result)

    assert _event(result, "dnd2024.spell.cast")["spell_ref"] == "spell:dispel_magic"
    assert _event(result, "dnd2024.spell.cast")["slot_level"] == 3
    assert _event(result, "dnd2024.item.charge_spent")["amount"] == 3
    assert _charge(instance, "gm", STAFF) == 47
    # 物品付充能、法术位一分不扣：这是"物品在施法"与"角色在施法"的分界。
    assert "dnd2024.spell.slot_spent" not in _kinds(result)


def test_the_declared_slot_level_reaches_the_settlement() -> None:
    """条目写了 ``slot_level``，结算就按那一环算（三环魔法飞弹 = 5 发）。

    法杖的七环火球是 ``area``、物品放不了（见下一条），所以"声明的环阶真的
    传下去了"这一条用一根替身法杖验证：同样的法术、同样的价格，只改
    ``slot_level``。
    """

    runtime, instance = _party()
    entities = runtime.load_bundle("en").entities
    entities["item"]["test_staff_upcast"] = {
        "schema_version": 1, "kind": "item", "id": "test_staff_upcast",
        "source_ref": "test:item:test_staff_upcast",
        "automation_level": "deterministic", "item_type": "staff",
        "rarity": "rare", "charges": {"max": 7},
        "activation": {
            "cost": "action",
            "spells": [{"spell": "magic_missile", "charge_cost": 3, "slot_level": 3}],
        },
    }
    _carry(runtime, instance, "gm", {"item:test_staff_upcast": 1})
    combat = _in_combat(runtime, instance)

    result = _activate_spell(
        combat, instance, "magic_missile", item_ref="item:test_staff_upcast",
        rng=SequenceRng([1, 2, 2, 2, 3]),
    )

    assert result["ok"] is True, result
    assert _event(result, "dnd2024.spell.cast")["slot_level"] == 3
    # 三环：5 发飞弹，每发独立 1d4+1 事件（S0-SP-MM 逐发结算）。
    damages = _damages(result)
    assert [event["rolls"] for event in damages] == [[1], [2], [2], [2], [3]]
    assert [event["amount"] for event in damages] == [2, 3, 3, 3, 4]
    assert sum(event["amount"] for event in damages) == 15


def test_an_at_will_spell_spends_no_charge() -> None:
    """``charge_cost: 0`` 是真的不扣：不是"扣 0 也算一次激活失败"。

    这样的物品**没有**充能池：一件声明了充能、却每条法术都免费的物品是自相
    矛盾的声明，加载期就拒（``test_a_charged_item_may_not_price_everything_free``）。
    """

    runtime, instance = _party()
    entities = runtime.load_bundle("en").entities
    ref = "item:test_staff_at_will"
    entities["item"]["test_staff_at_will"] = {
        "schema_version": 1, "kind": "item", "id": "test_staff_at_will",
        "source_ref": "test:item:test_staff_at_will",
        "automation_level": "deterministic", "item_type": "staff",
        "rarity": "rare",
        "activation": {
            "cost": "action",
            "spells": [{"spell": "invisibility", "charge_cost": 0}],
        },
    }
    _carry(runtime, instance, "gm", {ref: 1})
    combat = _in_combat(runtime, instance)

    result = _activate_spell(combat, instance, "invisibility", item_ref=ref, target="player:gm")
    _applied(combat, instance, result)

    assert "dnd2024.item.charge_spent" not in _kinds(result)
    assert "dnd2024.item.charge_roll" not in _kinds(result)
    assert _event(result, "dnd2024.spell.cast")["spell_ref"] == "spell:invisibility"


def test_a_spell_outside_the_list_is_refused() -> None:
    """法杖能放什么写在数据里：没声明的法术一条都放不出去。"""

    runtime, instance = _party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    refused = _activate_spell(combat, instance, "magic_missile")

    assert refused["ok"] is False, refused
    assert "not on this item's list" in str(refused["error"])


def test_an_unplaceable_spell_is_counted_not_offered() -> None:
    """区域法术要一个原点，物品给不了：列进 pending，不给点。"""

    runtime, instance = _party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    row = _item_dock(combat, instance, STAFF)

    assert row is not None
    offered = [entry["spell"] for entry in row["spells"]]
    assert offered == ["invisibility", "dispel_magic"]
    assert "fireball" not in offered
    assert "lightning_bolt" not in offered
    assert "wall_of_fire" not in offered
    # 能放的那几条之外全算 pending（下一条给"为什么"的精确口径）。
    assert row["spells_pending"] == len(DECLARED) - len(offered)


def test_a_spell_without_an_effect_is_counted_not_offered() -> None:
    """没有机制的法术与放不了的区域法术一起进 pending。

    口径按集合算，不写死条数：法术线补一条 effect，这条法术就从前一组挪到
    后一组（或直接进 offered），而物品数据一个字节没动——这正是解耦要证明
    的事，钉死总数只会证明"那一天的法术线"。
    """

    runtime, instance = _party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)

    row = _item_dock(combat, instance, STAFF)
    assert row is not None
    catalogue = combat.catalog.spell_effects
    offered = [entry["spell"] for entry in row["spells"]]
    without_effect = [name for name in DECLARED if name not in catalogue]
    unplaceable = [
        name for name in DECLARED
        if name in catalogue
        and str(catalogue[name]["mode"]) in {"area", "obscuring_zone", "triggered_damage"}
    ]
    assert unplaceable, "这条用例要靠至少一个放不了的区域法术才有意义"
    assert sorted(without_effect + unplaceable) == sorted(set(DECLARED) - set(offered))
    assert row["spells_pending"] == len(without_effect) + len(unplaceable)


def test_the_same_item_offers_itself_once_the_spell_is_automated() -> None:
    """解耦判据：法术补上效应，物品不用改一个字节就能放它。

    这条是整片的验收核心。它证明的是"物品侧不依赖法术线的排期"——否则每加
    一条法术都要回来改物品数据，物品线就只能永远追着法术线跑。
    """

    runtime, instance = _party()
    _staff_ready(runtime, instance)
    combat = _in_combat(runtime, instance)
    before = _item_fingerprint(runtime)

    row = _item_dock(combat, instance, STAFF)
    assert row is not None
    assert "light" not in {entry["spell"] for entry in row["spells"]}
    pending_before = row["spells_pending"]

    # 只补机制，不碰物品数据：行为等价于"法术线把 light 落地了"。
    catalogue = combat.catalog.spell_effects
    assert "light" not in catalogue
    catalogue["light"] = {"mode": "buff", "range": 5, "condition": "light"}
    try:
        after_row = _item_dock(combat, instance, STAFF)
        assert after_row is not None
        assert "light" in {entry["spell"] for entry in after_row["spells"]}
        assert after_row["spells_pending"] == pending_before - 1
    finally:
        del catalogue["light"]

    assert _item_fingerprint(runtime) == before


def test_an_emptied_staff_drops_the_entry_not_the_count() -> None:
    """充能不够是"暂时用不了"，不是"还没自动化"：不进 pending。

    把充能压到 2：解除魔法（3）付不起，于是只剩隐身术可点；但 pending 还是
    17——它统计的是"这条法术没有机制/放不了"，不是"我现在没充能"。
    """

    runtime, instance = _party()
    _staff_ready(runtime, instance, charges=2)
    combat = _in_combat(runtime, instance)

    row = _item_dock(combat, instance, STAFF)

    assert row is not None
    assert [entry["spell"] for entry in row["spells"]] == ["invisibility"]
    assert row["spells_pending"] == 17

    refused = _activate_spell(combat, instance, "dispel_magic")
    assert refused["ok"] is False, refused
    assert "not enough charges" in str(refused["error"])


def test_the_staff_has_no_exploration_activation() -> None:
    """脱战侧仍不给法术物品开口：没有敌方、也没有法术结算。"""

    runtime, instance = _party()
    _staff_ready(runtime, instance)
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")

    actions = engine.available_intents(instance, "gm")
    dock = next(
        (action for action in actions if action["type"] == "exploration.activate_item"),
        None,
    )
    assert dock is None or STAFF not in {row["item_ref"] for row in dock["items"]}


def test_a_spell_entry_below_its_own_level_is_refused() -> None:
    """声明"用 2 环放 3 环法术"是数据错误，不是省钱技巧。"""

    with pytest.raises(ItemActivationError) as caught:
        normalise_spell_entries(
            [{"spell": "fireball", "charge_cost": 2, "slot_level": 2}],
            spell_levels={"fireball": 3},
        )
    assert "below the spell's own level" in str(caught.value)


def test_a_listed_spell_cannot_be_priced_twice() -> None:
    """同一法术两条不同价格：读的一方只能猜哪条赢，所以加载期就拒。"""

    with pytest.raises(ItemActivationError) as caught:
        normalise_spell_entries([
            {"spell": "fireball", "charge_cost": 7},
            {"spell": "fireball", "charge_cost": 3},
        ])
    assert "twice" in str(caught.value)


def test_a_charged_item_may_not_price_everything_free() -> None:
    """有充能池、却每条法术都 0 费：声明自相矛盾，加载期就拒。"""

    from src.rulesets.dnd2024.items.charges import ChargesError
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime as _Runtime

    runtime = _Runtime()
    bundle = runtime.load_bundle("en")
    bundle.entities["item"]["test_staff_free"] = {
        "schema_version": 1, "kind": "item", "id": "test_staff_free",
        "source_ref": "test:item:test_staff_free",
        "automation_level": "deterministic", "item_type": "staff",
        "rarity": "rare", "charges": {"max": 7},
        "activation": {
            "cost": "action",
            "spells": [{"spell": "invisibility", "charge_cost": 0}],
        },
    }
    from src.rulesets.dnd2024.items.activation import validate_item_declarations

    with pytest.raises(ChargesError) as caught:
        validate_item_declarations(bundle)
    assert "without activation charge_cost" in str(caught.value)


def test_the_wand_migrated_to_the_list_shape() -> None:
    """老载体没有例外：单法术物品也走 ``spells``，只有一条路径要维护。"""

    runtime = Dnd2024Runtime()
    item = runtime.load_bundle("en").get("item", "wand_of_magic_missiles")

    assert "effect" not in item["activation"]
    assert item["activation"]["spells"] == [
        {"spell": "magic_missile", "charge_cost": 1},
    ]
