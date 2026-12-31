"""IT-32：精金甲 #1（`worn.critical_defense`）与 SRD 命中/重击解耦。

规则事实（SRD 5.2.1 p7 "Rolling 20 or 1"、p16 "Critical Hits"、p49 Improved Critical）：
* 自动命中/自动失手属于 d20 骰面（天然 20 / 天然 1），不属于 `critical` 标志。
* Critical Hit 的本体效果是把攻击伤害骰掷两次（含偷袭等附加骰）；Improved Critical
  只把重击范围扩到 19–20，不给 19 自动命中。
* 精金甲把对穿戴者的 Critical Hit 变成 normal hit：去掉 `critical` 与 5 尺暴击升级、
  伤害骰不翻倍；天然 20 仍然命中，且 Shield 挡不住天然 20 的自动命中。

代码结构上，所有攻击命中/重击结论汇入纯叶子模块 `combat/attack_crit.py` 的
`attack_hit_and_critical` / `apply_attack_crit_to_check`，精金甲只作为
`critical_defense: bool` 参与重击判据，不再在各处各写特例。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat.attack_crit import (
    apply_attack_crit_to_check,
    attack_hit_and_critical,
)
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_enchantment_layer_declaration,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.composition import (
    is_enchantment_layer,
    resolve_item,
    validate_armor_overrides_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    VALUE_MODES,
    WORN_MODE_KEYS,
    WORN_MODES,
    WornEffects,
    worn_critical_defense,
    worn_effects,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from dnd2024_monk_common import SequenceRng, monk_instance, with_equipment
from test_dnd2024_improved_critical import _attack, _combat, _fighter_sheet
from test_dnd2024_magic_items_it12 import goblin
from test_dnd2024_magic_items_it27a import _equip, _reconciled
from test_dnd2024_monster_spellcasting import (
    _action,
    _cast,
    _enemy,
    _instance as ms_instance,
    _next_turn,
    _start as ms_start,
)
from test_dnd2024_origin_feat_spells import (
    apply as sage_apply,
    intent as sage_intent,
    sage_monk_sheet,
    start_combat as sage_start,
)

ADAM_ID = "adamantine_armor"
ADAM = f"item:{ADAM_ID}"
CM = "item:chain_mail"
HALF_PLATE = "item:half_plate"
LEATHER = "item:leather_armor"
HIDE = "item:hide"
DAGGER = "item:dagger"
PLAYER = "player:gm"
GOBLIN = "enemy:goblin-1"
WYRMLING = "enemy:wyrmling-1"

PREV_22_KEYS = [
    "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
    "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
    "advantage", "weapon_attack_bonus", "weapon_damage_bonus",
    "weapon_proficiency", "speed_grants", "difficult_terrain_immune",
    "speed_reduction_immune", "weapon_riders", "ability_check_bonus",
    "ignore_cover", "disadvantage", "skill_bonus", "darkvision",
]

_ITEM_DIR = Path(__file__).resolve().parents[2] / "templates" / "rulesets" / "dnd2024_srd"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str = ADAM_ID) -> dict[str, Any]:
    return json.loads(
        (_ITEM_DIR / "content" / "items" / f"{item_id}.json").read_text(encoding="utf-8")
    )


def _locale_fields(locale: str, item_id: str = ADAM_ID) -> dict[str, Any]:
    return json.loads(
        (_ITEM_DIR / "locales" / locale / "items" / f"{item_id}.json").read_text(encoding="utf-8")
    )["fields"]


def _layer_row(base_ref: str = CM) -> dict[str, Any]:
    return {
        "name": ADAM, "item_ref": ADAM, "type": "armor", "qty": 1,
        "base_item_ref": base_ref,
    }


def _version(instance: Any) -> int:
    return int(ruleset_runtime.state(instance).get("version", 0) or 0)


def _start_enemy_turn(runtime, sheet: dict, *, position: int = 5):
    engine, instance = monk_instance(runtime, sheet)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-it32", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=position, hp=80)],
    }, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["initiative"][combat["turn_index"]] == GOBLIN
    return engine, instance


def _goblin_attack(
    engine, instance, rng_values: list[int], *,
    attack_id: str = "scimitar", target_id: str = PLAYER,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"gatk-{_version(instance)}", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": GOBLIN, "target_id": target_id, "attack_id": attack_id,
    }, SequenceRng(rng_values))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved, list(resolved["event_batch"]["events"])


def _attack_checks(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in events if e.get("type") == "check.resolved" and e.get("kind") == "attack"]


def _hp_changes(events: list[dict[str, Any]], target_id: str = PLAYER) -> list[dict[str, Any]]:
    return [
        e for e in events
        if e.get("type") == "resource.changed" and e.get("resource") == "hp"
        and e.get("target_id") == target_id
    ]


def _adamantine_chain_sheet(runtime, bundle):
    return _reconciled(runtime, bundle, "stalwart_guardian", equipment=(_layer_row(CM),), attuned=())


def _plain_chain_sheet(runtime, bundle):
    return _reconciled(runtime, bundle, "stalwart_guardian", equipment=(_equip(CM, "armor"),), attuned=())


# ---------------------------------------------------------------------------
# A. 词表、payload 键序、计数与物品/locale 数据
# ---------------------------------------------------------------------------



class _FixedD20Rng:
    """Deterministic die-size-aware RNG so rerolls/advantage never skew dice order."""

    def __init__(self, d20_face: int, small_face: int = 2) -> None:
        self.d20_face = d20_face
        self.small_face = small_face

    def randint(self, a: int, b: int) -> int:
        return self.d20_face if int(b) == 20 else self.small_face


def test_vocabulary_keys_and_payload_23rd_key() -> None:
    assert "critical_defense" in WORN_MODES
    assert WORN_MODE_KEYS["critical_defense"] == frozenset({"mode"})
    assert "critical_defense" not in VALUE_MODES
    payload = WornEffects().as_payload()
    assert list(payload)[:22] == PREV_22_KEYS
    assert list(payload)[22:] == ["critical_defense"]
    assert payload["critical_defense"] is False


def test_counts_and_srd_coverage_after_it32(bundle) -> None:
    validate_item_declarations(bundle)
    items = list(bundle.list("item"))
    magic = [i for i in items if i.get("rarity") != "none"]
    scoped = [
        i for i in items
        if str(i.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    assert len(items) == 372
    assert len(magic) == 257
    assert len(scoped) == 257
    tiers: dict[str, int] = {}
    for item in items:
        tier = str(item["automation_level"])
        tiers[tier] = tiers.get(tier, 0) + 1
    assert tiers == {"deterministic": 174, "guided": 94, "reference": 104}
    covered = {
        int(str(i["srd_scope"]).rsplit(":", 1)[1])
        for i in items if ":magic-item:" in str(i.get("srd_scope") or "")
    }
    assert len(covered) == 196 and 1 in covered


def test_adamantine_item_data_and_bilingual_locale(bundle) -> None:
    raw = _raw_item()
    assert raw["automation_level"] == "deterministic"
    assert "guided_choice" not in raw and "activation" not in raw
    assert "base_item_ref" not in raw and "name" not in raw
    assert raw["srd_scope"] == "srd-5.2.1:p209:magic-item:1"
    assert raw["source_ref"] == "dmg-2024:treasure:adamantine-armor"
    assert raw["item_type"] == "armor" and raw["base_kind"] == "armor"
    assert raw["rarity"] == "uncommon" and raw["requires_attunement"] is False
    assert raw["armor_overrides"] == {
        "remove_properties": [],
        "base_categories": ["medium", "heavy"],
        "exclude_bases": ["hide"],
    }
    assert raw["worn"] == [{"mode": "critical_defense"}]
    assert is_enchantment_layer(raw)

    for loc in ("en", "zh-CN"):
        loc_data = json.loads(
            (_ITEM_DIR / "locales" / loc / "items" / f"{ADAM_ID}.json").read_text(encoding="utf-8")
        )
        assert loc_data["target"] == {"kind": "item", "id": ADAM_ID}
        assert "guided_choice" not in loc_data["fields"]

    en_loaded = bundle.get("item", ADAM_ID)
    zh_bundle = runtime_zh_bundle()
    zh_loaded = zh_bundle.get("item", ADAM_ID)
    assert en_loaded["name"] == "Adamantine {base}"
    assert zh_loaded["name"] == "精金{base}"
    assert zh_loaded["name"] != en_loaded["name"]
    assert "by hand" not in _locale_fields("en")["description"]
    assert "手工" not in _locale_fields("zh-CN")["description"]


def runtime_zh_bundle():
    return Dnd2024Runtime().load_bundle("zh-CN")


def test_merged_layer_names_and_keeps_base_properties(bundle) -> None:
    en_res = resolve_item(bundle, ADAM, CM)
    zh_res = resolve_item(runtime_zh_bundle(), ADAM, CM)
    assert en_res is not None and zh_res is not None
    assert en_res["name"] == "Adamantine Chain Mail"
    assert zh_res["name"] == "精金链甲"
    assert en_res["ac_base"] == 16 and en_res["weight_lb"] == 55
    assert en_res["strength_minimum"] == 13 and en_res["stealth_disadvantage"] is True
    assert en_res["worn"] == [{"mode": "critical_defense"}]
    assert "armor_overrides" not in en_res
    assert en_res["base_item_ref"] == CM

    # 基座目录定义不被层修改污染
    base = bundle.get("item", "chain_mail")
    assert base["strength_minimum"] == 13 and "worn" not in base


def test_layer_worn_concatenates_with_base_worn(bundle) -> None:
    # 自定义带基座 worn 行时，合并结果应保留基座行并追加层行。
    raw_base = dict(bundle.get("item", "half_plate"))
    raw_base["worn"] = [{"mode": "resistance", "damage_type": "fire"}]
    raw_layer = _raw_item()

    class _LayerBundle:
        def get(self, kind: str, entity_id: str = ""):
            if kind != "item":
                return None
            if entity_id == ADAM_ID:
                return raw_layer
            if entity_id == "half_plate":
                return raw_base
            return bundle.get(kind, entity_id)

    merged = resolve_item(_LayerBundle(), ADAM, HALF_PLATE)
    assert merged is not None
    assert merged["worn"] == [
        {"mode": "resistance", "damage_type": "fire"},
        {"mode": "critical_defense"},
    ]


# ---------------------------------------------------------------------------
# B. 层与 worn 声明校验、合法基座闭集
# ---------------------------------------------------------------------------


def test_remove_properties_empty_list_accepted_elsewhere_rules_unchanged() -> None:
    item = _raw_item()
    validate_armor_overrides_declaration(item, armor_ids={"chain_mail", "hide"})
    validate_enchantment_layer_declaration(item, armor_ids={"chain_mail", "hide"})
    item["armor_overrides"]["remove_properties"] = ["stealth_disadvantage"]
    validate_armor_overrides_declaration(item)

    bad_list = _raw_item()
    bad_list["armor_overrides"]["base_categories"] = []
    with pytest.raises(ItemActivationError, match="base_categories"):
        validate_armor_overrides_declaration(bad_list)

    bad_prop = _raw_item()
    bad_prop["armor_overrides"]["remove_properties"] = ["ac_base"]
    with pytest.raises(ItemActivationError, match="remove_properties"):
        validate_armor_overrides_declaration(bad_prop)

    non_list = _raw_item()
    non_list["armor_overrides"]["remove_properties"] = "none"
    with pytest.raises(ItemActivationError, match="remove_properties"):
        validate_armor_overrides_declaration(non_list)


def test_critical_defense_worn_exact_key_set_and_duplicates() -> None:
    validate_worn_declaration({
        "item_type": "armor", "worn": [{"mode": "critical_defense"}],
    })
    for extra in ({"value": 1}, {"scope": "all"}, {"applies_to": "this_weapon"}):
        row = {"mode": "critical_defense", **extra}
        with pytest.raises(ItemActivationError, match="unknown worn field"):
            validate_worn_declaration({"item_type": "armor", "worn": [row]})
    with pytest.raises(ItemActivationError, match="duplicate worn mode"):
        validate_worn_declaration({
            "item_type": "armor",
            "worn": [{"mode": "critical_defense"}, {"mode": "critical_defense"}],
        })


def test_worn_aggregation_and_reader_fail_closed(bundle) -> None:
    equipped = worn_effects({"equipment_refs": [ADAM], "attuned_refs": []}, bundle)
    assert equipped.critical_defense is True
    assert equipped.as_payload()["critical_defense"] is True
    assert worn_critical_defense(equipped.as_payload()) is True

    unequipped = worn_effects({"equipment_refs": [], "attuned_refs": []}, bundle)
    assert unequipped.critical_defense is False
    assert worn_critical_defense(unequipped.as_payload()) is False
    assert worn_critical_defense(None) is False
    assert worn_critical_defense({"critical_defense": 1}) is False  # 非 True 布尔不算
    assert worn_critical_defense({"critical_defense": "true"}) is False


@pytest.mark.parametrize("base_id,expected_ac", [
    ("chain_shirt", 13), ("scale_mail", 14),
    ("breastplate", 14), ("half_plate", 15), ("ring_mail", 14),
    ("chain_mail", 16), ("splint", 17), ("plate", 18),
])
def test_adamantine_accepts_all_medium_heavy_except_hide_bases(bundle, base_id, expected_ac) -> None:
    resolved = resolve_item(bundle, ADAM, f"item:{base_id}")
    assert resolved is not None
    assert resolved["ac_base"] == expected_ac
    assert resolved["worn"] == [{"mode": "critical_defense"}]


@pytest.mark.parametrize("bad_base", [HIDE, LEATHER, "item:studded_leather_armor", None, "item:longsword"])
def test_adamantine_rejects_light_hide_and_missing_bases(bundle, bad_base) -> None:
    assert resolve_item(bundle, ADAM, bad_base) is None
    row = _layer_row(CM)
    row["base_item_ref"] = bad_base
    sheet = _reconciled(runtime_from_bundle(bundle), bundle, "stalwart_guardian", equipment=(row,), attuned=())
    # 非法基座被协调器剥除后，层自身不携带基座 AC（AC 不被伪装成重甲）。
    merged = resolve_item(bundle, ADAM, bad_base)
    assert merged is None
    assert sheet["ruleset_character"]["equipment"]["item_refs"] == [ADAM]


def runtime_from_bundle(bundle):
    return Dnd2024Runtime()


# ---------------------------------------------------------------------------
# C. 唯一结论纯函数矩阵（重击与命中解耦、精金甲只进重击判据）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("natural", "total", "ac", "threshold", "eligible", "expected"),
    [
        (1, 30, 10, 20, True, (False, False, False)),
        (20, 5, 30, 20, True, (True, True, False)),   # 天然 20 必中且重击
        (20, 5, 30, 19, False, (True, True, False)),  # 阈值 19 时 20 仍是天然 20
        (19, 25, 20, 20, False, (True, False, False)),
        (19, 25, 20, 19, False, (True, True, False)),  # Champion 19 达 AC：重击且命中
        (19, 15, 20, 19, False, (False, False, False)),  # Champion 19 不达 AC：失手！
        (18, 15, 20, 18, False, (False, False, False)),  # Superior Critical 18 同理
        (13, 22, 20, 19, True, (True, True, True)),      # 5 尺麻痹命中升级重击
        (13, 18, 20, 19, True, (False, False, False)),   # 升级前提是命中
        (20, 22, 20, 20, True, (True, True, False)),     # 天然 20 不算升级
    ],
)
def test_attack_hit_and_critical_without_defense(natural, total, ac, threshold, eligible, expected) -> None:
    assert attack_hit_and_critical(
        natural, total, ac, crit_threshold=threshold, crit_on_hit_eligible=eligible,
    ) == expected


@pytest.mark.parametrize(
    ("natural", "total", "ac", "threshold", "eligible"),
    [
        (20, 5, 30, 20, True),      # 精金甲剥掉重击，但天然 20 仍必中
        (20, 25, 20, 20, False),
        (19, 25, 20, 19, False),    # Champion 19 剥掉重击后只是普通命中
        (18, 25, 20, 18, True),
        (13, 22, 20, 19, True),     # 麻痹 5 尺命中升级也被剥掉
    ],
)
def test_attack_hit_and_critical_with_defense_keeps_hit_only(natural, total, ac, threshold, eligible) -> None:
    expected_hit = natural != 1 and (natural == 20 or total >= ac)
    assert attack_hit_and_critical(
        natural, total, ac, crit_threshold=threshold,
        crit_on_hit_eligible=eligible, critical_defense=True,
    ) == (expected_hit, False, False)


def test_apply_attack_crit_to_check_mutates_in_place_and_pops_upgrade() -> None:
    check = {
        "kind": "attack", "natural": 20, "total": 5, "target": 30,
        "critical": True, "success": True, "crit_threshold": 19,
    }
    assert apply_attack_crit_to_check(check, critical_defense=True) is False
    assert check["success"] is True and check["critical"] is False
    assert "critical_upgrade" not in check

    check2 = {
        "kind": "attack", "natural": 13, "total": 25, "target": 20,
        "critical": True, "critical_upgrade": True,
    }
    assert apply_attack_crit_to_check(check2, critical_defense=False) is True
    assert check2["critical"] is True and check2["critical_upgrade"] is True

    # 削低下 AC 后升级重击退回失手且清掉 critical
    check2["total"] = 19
    assert apply_attack_crit_to_check(check2, critical_defense=False) is False
    assert check2["success"] is False and check2["critical"] is False
    assert "critical_upgrade" not in check2


# ---------------------------------------------------------------------------
# D. 真实武器攻击 resolve_intent（敌方攻击精金甲穿戴者）
# ---------------------------------------------------------------------------


def test_natural_twenty_against_plain_vs_adamantine_armor(runtime, bundle) -> None:
    results = {}
    for label, sheet in [
        ("plain", _plain_chain_sheet(runtime, bundle)),
        ("adam", _adamantine_chain_sheet(runtime, bundle)),
    ]:
        engine, instance = _start_enemy_turn(runtime, sheet)
        _res, events = _goblin_attack(engine, instance, [20, 4])
        check = _attack_checks(events)[0]
        hp = _hp_changes(events)
        results[label] = (check, hp, sheet["ruleset_character"]["derived"]["armor_class"])

    plain_check, plain_hp, plain_ac = results["plain"]
    adam_check, adam_hp, adam_ac = results["adam"]
    assert plain_check["critical"] is True and plain_check["success"] is True
    assert plain_hp[0]["critical"] is True and len(plain_hp[0]["rolls"]) == 2

    assert adam_check["critical"] is False and adam_check["success"] is True
    assert adam_hp[0]["critical"] is False and len(adam_hp[0]["rolls"]) == 1
    # 精金链甲保留链甲自身 AC（与普通链甲相同，且不低于基础链甲 16）
    assert adam_ac == plain_ac >= 16
    assert adam_check["target"] == plain_check["target"]


def test_natural_twenty_below_ac_still_hits_adamantine_wearer(runtime, bundle) -> None:
    for label, eq in [("plain", (_equip(CM, "armor"),)), ("adam", (_layer_row(CM),))]:
        sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=eq, attuned=())
        engine, instance = _start_enemy_turn(runtime, sheet)
        combat = ruleset_runtime.state(instance)["combat"]
        for row in combat["enemies"]["goblin-1"]["attacks"]:
            if row["id"] == "scimitar":
                row["attack_bonus"] = -30
        _res, events = _goblin_attack(engine, instance, [20, 4])
        check = _attack_checks(events)[0]
        assert check["natural"] == 20
        assert check["total"] < check["target"]  # 点数确实低于 AC
        assert check["success"] is True
        assert check["critical"] is (label == "plain")
        assert len(_hp_changes(events)) == 1


def test_natural_one_always_misses_adamantine_wearer(runtime, bundle) -> None:
    engine, instance = _start_enemy_turn(runtime, _adamantine_chain_sheet(runtime, bundle))
    _res, events = _goblin_attack(engine, instance, [1, 6])
    check = _attack_checks(events)[0]
    assert check["success"] is False and check["critical"] is False
    assert _hp_changes(events) == []


def test_unworn_adamantine_in_inventory_gives_no_protection(runtime, bundle) -> None:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(), attuned=())
    sheet["inventory"] = [_layer_row(CM)]
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    engine, instance = _start_enemy_turn(runtime, sheet)
    _res, events = _goblin_attack(engine, instance, [20, 4])
    check = _attack_checks(events)[0]
    assert check["critical"] is True and _hp_changes(events)[0]["critical"] is True


@pytest.mark.parametrize("label,is_crit", [("plain", True), ("adam", False)])
def test_paralyzed_five_foot_crit_upgrade_suppressed_by_adamantine(
    runtime, bundle, label, is_crit,
) -> None:
    sheet = (
        _adamantine_chain_sheet(runtime, bundle) if label == "adam"
        else _plain_chain_sheet(runtime, bundle)
    )
    sheet["ruleset_character"].setdefault("conditions", {})["paralyzed"] = {"source": "test"}
    engine, instance = monk_instance(runtime, sheet)
    start = engine.resolve_intent(instance, {
        "intent_id": "start-par", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=5, hp=80)],
    }, SequenceRng([1, 20]))
    assert start["ok"] is True
    engine.apply_batch(instance, start["event_batch"])
    _res, events = _goblin_attack(engine, instance, [11, 13, 4, 4])
    check = _attack_checks(events)[0]
    # 骰面最高 13（13 < 20，也不达 19），靠麻痹 5 尺命中升级
    assert check["natural"] == 13 and check["success"] is True
    assert check["critical"] is is_crit
    if is_crit:
        assert check.get("critical_upgrade") is True
        assert len(_hp_changes(events)[0]["rolls"]) == 2
    else:
        assert "critical_upgrade" not in check
        assert len(_hp_changes(events)[0]["rolls"]) == 1


# ---------------------------------------------------------------------------
# E. 真实窗口收尾与命中重判（英雄激励重掷、Cutting Words 判定函数）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("label,is_crit", [("plain", True), ("adam", False)])
def test_heroic_reroll_into_twenty_against_adamantine_target(
    runtime, bundle, label, is_crit,
) -> None:
    sheet = (
        _adamantine_chain_sheet(runtime, bundle) if label == "adam"
        else _plain_chain_sheet(runtime, bundle)
    )
    engine, instance = _start_enemy_turn(runtime, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    tview = engine._actor_view(instance, combat, PLAYER)
    ac = int(tview.get("armor_class") or tview.get("armor_class_value") or 17)
    check = {
        "type": "check.resolved", "kind": "attack", "actor_id": GOBLIN,
        "target_id": PLAYER, "rolls": [5], "natural": 5, "modifier": 4,
        "total": 9, "target": ac, "success": False, "critical": False,
        "roll_id": "roll-it32-reroll",
    }
    settlement = {
        "actor_id": GOBLIN, "target_id": PLAYER, "weapon": {"unarmed": True, "damage": "1d6"},
        "ability": "str", "modifier": 3, "damage_formula": "1d6", "damage_type": "slashing",
        "intent": {"type": "attack", "target_id": PLAYER},
        "crit_threshold": 19, "crit_on_hit_eligible": False, "crit_on_hit": False,
        "rage_sustain": False,
    }
    decision = {"settlement": settlement, "check": check, "roll_id": "roll-it32-reroll"}
    reroll = {
        "spent": True, "old_rolls": [5], "rolls": [20], "die_index": 0,
        "window_id": "w-it32", "source": "test", "owner": GOBLIN,
        "luck": False, "stamp_suffix": "hi",
    }
    out = engine._heroic_finish_attack_check(
        instance, combat, decision, {}, [], reroll, SequenceRng([4, 4, 4, 4]),
    )
    chk = _attack_checks(out)[0]
    hp = _hp_changes(out)
    assert chk["natural"] == 20 and chk["success"] is True and chk["critical"] is is_crit
    assert len(hp[0]["rolls"]) == (2 if is_crit else 1)


def test_heroic_reroll_into_nineteen_threshold_19_uses_ac_not_crit_auto_hit(runtime, bundle) -> None:
    sheet = _plain_chain_sheet(runtime, bundle)
    engine, instance = _start_enemy_turn(runtime, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    tview = engine._actor_view(instance, combat, PLAYER)
    ac = int(tview.get("armor_class") or 17)
    # 设 modifier 极小使 natural 19 + modifier 仍低于 AC
    check = {
        "type": "check.resolved", "kind": "attack", "actor_id": GOBLIN,
        "target_id": PLAYER, "rolls": [5], "natural": 5, "modifier": -40,
        "total": -35, "target": ac, "success": False, "critical": False,
        "roll_id": "roll-it32-19",
    }
    settlement = {
        "actor_id": GOBLIN, "target_id": PLAYER, "weapon": {"unarmed": True, "damage": "1d6"},
        "ability": "str", "modifier": -40, "damage_formula": "1d6", "damage_type": "slashing",
        "intent": {"type": "attack", "target_id": PLAYER},
        "crit_threshold": 19, "crit_on_hit_eligible": False, "crit_on_hit": False,
        "rage_sustain": False,
    }
    decision = {"settlement": settlement, "check": check, "roll_id": "roll-it32-19"}
    reroll = {
        "spent": True, "old_rolls": [5], "rolls": [19], "die_index": 0,
        "window_id": "w-it32-19", "source": "test", "owner": GOBLIN,
        "luck": False, "stamp_suffix": "hi",
    }
    out = engine._heroic_finish_attack_check(
        instance, combat, decision, {}, [], reroll, SequenceRng([4, 4, 4]),
    )
    chk = _attack_checks(out)[0]
    assert chk["natural"] == 19 and chk["total"] < chk["target"]
    assert chk["success"] is False and chk["critical"] is False
    assert _hp_changes(out) == []


def test_window_attack_check_success_reads_natural_20_not_critical(runtime, bundle) -> None:
    sheet = _plain_chain_sheet(runtime, bundle)
    engine, instance = _start_enemy_turn(runtime, sheet)
    assert engine._attack_check_success({"natural": 20, "critical": False, "total": 3, "target": 30}) is True
    assert engine._attack_check_success({"natural": 19, "critical": True, "total": 15, "target": 20}) is False
    assert engine._attack_check_success({"natural": 1, "critical": False, "total": 30, "target": 20}) is False
    assert engine._attack_check_success({"natural": 14, "critical": False, "total": 20, "target": 20}) is True


# ---------------------------------------------------------------------------
# F. Champion 19 在真实武器初掷路径上的 SRD 解耦（非精金甲回归修复）
# ---------------------------------------------------------------------------


def test_champion_nineteen_below_ac_misses_in_real_attack(runtime) -> None:
    from test_dnd2024_improved_critical import _enemy_state

    sheet = with_equipment(runtime, _fighter_sheet(runtime, 3), DAGGER)
    engine, instance = _combat(runtime, sheet)
    _enemy_state(instance)["armor_class"] = 30
    events = _attack(engine, instance, DAGGER, [19, 2, 3])
    check = next(e for e in events if e.get("type") == "check.resolved" and e.get("kind") == "attack")
    assert check["total"] < check["target"]
    assert check["crit_threshold"] == 19
    assert check["success"] is False and check["critical"] is False
    assert not any(e.get("type") == "resource.changed" and e.get("resource") == "hp" for e in events)

    # 对照：同一 3 级 Champion 掷天然 20 对 AC 30 仍因天然 20 必中且重击
    sheet2 = with_equipment(runtime, _fighter_sheet(runtime, 3), DAGGER)
    engine2, instance2 = _combat(runtime, sheet2)
    _enemy_state(instance2)["armor_class"] = 30
    events2 = _attack(engine2, instance2, DAGGER, [20, 2, 3])
    check2 = next(e for e in events2 if e.get("type") == "check.resolved" and e.get("kind") == "attack")
    assert check2["success"] is True and check2["critical"] is True


# ---------------------------------------------------------------------------
# G. 法术攻击（真实 spellcasting，天然 20 第一道射线）
# ---------------------------------------------------------------------------


def _scorch_enemy(attack_bonus: int = 5):
    row = _enemy(_action([{"spell": "scorching_ray"}], attack_bonus=attack_bonus), position=30)
    row["attacks"] = goblin()["attacks"]
    return row


def _run_scorching_ray(runtime, sheet, *, state_attack_bonus: int | None = None):
    engine, instance = ms_instance()
    instance.players["gm"]["character_sheet"] = sheet
    ms_start(engine, instance, _scorch_enemy())
    if state_attack_bonus is not None:
        enemy_state = ruleset_runtime.state(instance)["combat"]["enemies"][WYRMLING.split(":", 1)[1]]
        for action_row in enemy_state.get("actions") or []:
            if isinstance(action_row, dict) and action_row.get("kind") == "spellcasting":
                action_row["attack_bonus"] = state_attack_bonus
    _next_turn(engine, instance, WYRMLING)
    events = _cast(
        engine, instance,
        SequenceRng([20, 3, 5, 4, 3, 2, 6, 4, 5, 3, 2, 1]),
        spell_ref="spell:scorching_ray", target_ids=[PLAYER] * 3,
    )
    checks = [
        e for e in events
        if e.get("type") == "check.resolved" and e.get("kind") == "spell_attack"
    ]
    dmg = [e for e in events if e.get("type") == "resource.changed" and e.get("damage_type") == "fire"]
    return checks, dmg


def test_scorching_ray_natural_twenty_on_plain_vs_adamantine(runtime, bundle) -> None:
    p_checks, p_dmg = _run_scorching_ray(runtime, _plain_chain_sheet(runtime, bundle))
    a_checks, a_dmg = _run_scorching_ray(runtime, _adamantine_chain_sheet(runtime, bundle))
    assert p_checks[0]["success"] is True and p_checks[0]["critical"] is True
    assert a_checks[0]["success"] is True and a_checks[0]["critical"] is False
    assert p_dmg[0]["critical"] is True and a_dmg[0]["critical"] is False
    assert len(a_dmg[0]["rolls"]) * 2 == len(p_dmg[0]["rolls"])


def test_scorching_ray_natural_twenty_below_ac_still_hits_adamantine(runtime, bundle) -> None:
    # 把敌方施法命中加值调到 -40，使天然 20 的 total 仍低于精金链甲 AC。
    a_checks, a_dmg = _run_scorching_ray(
        runtime, _adamantine_chain_sheet(runtime, bundle), state_attack_bonus=-40,
    )
    first = a_checks[0]
    assert first["natural"] == 20 and first["total"] < first["target"]
    assert first["success"] is True and first["critical"] is False
    assert a_dmg and a_dmg[0]["critical"] is False


# ---------------------------------------------------------------------------
# H. Shield / Parry 与 AI 反应：必中认 natural == 20，非自然 20 重击可被 AC 挡下
# ---------------------------------------------------------------------------


def _shield_capable_adamantine_setup(runtime, bundle):
    sheet = sage_monk_sheet(runtime)
    sheet["ruleset_character"]["proficiencies"]["armor_category_refs"] = [
        "armor_category:heavy", "armor_category:medium",
    ]
    sheet["equipment"] = [_layer_row(CM)]
    sheet["inventory"] = []
    Dnd2024CharacterStateReconciler(bundle).reconcile(
        sheet, frozenset({"equipment", "proficiencies"}),
    )
    return sheet


def test_natural_twenty_on_adamantine_cannot_be_blocked_by_shield(runtime, bundle) -> None:
    sheet = _shield_capable_adamantine_setup(runtime, bundle)
    engine, instance = monk_instance(runtime, sheet)
    sage_start(engine, instance, hp=100, position=5)
    sage_apply(engine, instance, sage_intent(instance, "end_turn"), [])
    assert ruleset_runtime.state(instance)["combat"]["initiative"][
        ruleset_runtime.state(instance)["combat"]["turn_index"]
    ] == GOBLIN

    _res, events = _goblin_attack(engine, instance, [20, 4])
    check = _attack_checks(events)[0]
    assert check["critical"] is False and check["success"] is True
    pending = [e for e in events if e.get("type") == "dnd2024.decision.pending"]
    assert len(pending) == 1 and pending[0]["kind"] == "hit_reaction_spell"
    preview = pending[0]["outcome_preview"]
    assert preview["critical"] is False
    shield_row = next(s for s in preview["spells"] if s["spell_ref"] == "spell:shield")
    assert shield_row["blocks_hit"] is False

    hp_before = int(instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"])
    cast = engine.resolve_intent(instance, {
        **sage_intent(instance, "decision.resolve"),
        "decision_id": pending[0]["decision_id"], "option": "cast",
        "spell_ref": "spell:shield", "slot_level": 0,
    }, SequenceRng([3, 3]))
    assert cast["ok"] is True, cast
    assert engine.apply_batch(instance, cast["event_batch"])["applied"] is True
    hp_after = int(instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"])
    assert hp_after < hp_before  # 天然 20 穿透 Shield 命中且只扣普通伤害
    rdefs = [
        e for e in cast["event_batch"]["events"]
        if e.get("type") == "check.resolved" and e.get("kind") == "reaction_defense"
    ]
    assert rdefs[0]["success"] is True and rdefs[0]["critical"] is False


@pytest.mark.parametrize(
    ("natural", "crit", "total", "blocks", "hp_lost"),
    [
        (19, True, 18, True, False),    # 非天然 20 重击可被 Shield 加 AC 挡成落空
        (19, True, 40, False, True),    # 点数远超新 AC 时 Shield 挡不住
        (20, False, 18, False, True),   # 被精金甲剥成普通命中的天然 20 仍防不住
    ],
)
def test_shield_decision_and_resolution_use_natural_20_rule(
    runtime, natural, crit, total, blocks, hp_lost,
) -> None:
    sheet = sage_monk_sheet(runtime)
    engine, instance = monk_instance(runtime, sheet)
    sage_start(engine, instance, hp=100, position=5)
    sage_apply(engine, instance, sage_intent(instance, "end_turn"), [])
    combat = ruleset_runtime.state(instance)["combat"]
    attacker = engine._actor_view(instance, combat, GOBLIN)
    defender = engine._actor_view(instance, combat, PLAYER)
    ac = int(defender.get("armor_class") or 14)
    check = {
        "type": "check.resolved", "kind": "attack", "total": total,
        "target": ac, "critical": crit, "natural": natural,
    }
    dmg_ev = {
        "type": "resource.changed", "resource": "hp", "target_id": PLAYER,
        "delta": -6, "amount": 6, "critical": crit, "rolls": [4],
        "source_actor_id": GOBLIN,
    }
    decision = engine._hit_reaction_offer(
        instance, combat, attacker, defender, check, dmg_ev,
        {"intent_id": f"syn-{natural}-{total}"}, next_decision=None,
    )
    assert decision is not None
    assert decision["natural"] == natural and decision["critical"] is crit
    shield_preview = next(
        s for s in decision["outcome_preview"]["spells"] if s["spell_ref"] == "spell:shield"
    )
    assert shield_preview["blocks_hit"] is blocks

    combat.setdefault("pending_decisions", []).append(decision)
    hp_before = int(instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"])
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"cast-{natural}-{total}", "type": "decision.resolve",
        "expected_version": _version(instance), "submitted_by": "gm",
        "decision_id": decision["decision_id"], "option": "cast",
        "spell_ref": "spell:shield", "slot_level": 0,
    }, SequenceRng([3, 3]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    hp_after = int(instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"])
    assert (hp_after < hp_before) is hp_lost


@pytest.mark.parametrize(
    ("natural", "crit", "attack_total", "expected_option"),
    [
        (20, False, 14, "decline"),  # 被剥重击的天然 20 不可被 Shield 挡，AI 不浪费
        (20, True, 14, "decline"),
        (19, True, 14, "cast"),      # 非天然 20 重击能被 Shield 变落空，AI 施放
        (14, False, 14, "cast"),
    ],
)
def test_ai_shield_auto_choice_uses_natural_20_not_critical(
    runtime, natural, crit, attack_total, expected_option,
) -> None:
    sheet = sage_monk_sheet(runtime)
    engine, instance = monk_instance(runtime, sheet)
    sage_start(engine, instance, hp=100, position=5)
    set_control(instance, "gm", "ai")
    combat = ruleset_runtime.state(instance)["combat"]
    decision = {
        "decision_id": "d-ai", "kind": "hit_reaction_spell", "actor_id": PLAYER,
        "attack_total": attack_total, "armor_class": 12,
        "natural": natural, "critical": crit,
        "spells": [{"spell_ref": "spell:shield", "available_slot_levels": [0], "armor_class_bonus": 5}],
    }
    auto = engine._automatic_hit_reaction(instance, combat, decision, 1)
    assert auto is not None and auto["option"] == expected_option

def test_heroic_reroll_preserves_five_foot_upgrade_on_plain_not_adamantine(runtime, bundle) -> None:
    # 精金甲剥掉重掷后的 5 尺麻痹升级；普通甲保留升级与翻倍。
    for label, eq, is_crit in [
        ("plain", (_equip(CM, "armor"),), True),
        ("adam", (_layer_row(CM),), False),
    ]:
        sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=eq, attuned=())
        sheet["ruleset_character"].setdefault("conditions", {})["paralyzed"] = {"source": "test"}
        engine, instance = _start_enemy_turn(runtime, sheet)
        combat = ruleset_runtime.state(instance)["combat"]
        tview = engine._actor_view(instance, combat, PLAYER)
        ac = int(tview.get("armor_class") or tview.get("armor_class_value") or 17)
        check = {
            "type": "check.resolved", "kind": "attack", "actor_id": GOBLIN,
            "target_id": PLAYER, "rolls": [5], "natural": 5, "modifier": 4,
            "total": 9, "target": ac, "success": False, "critical": False,
            "roll_id": f"roll-up-{label}",
        }
        settlement = {
            "actor_id": GOBLIN, "target_id": PLAYER,
            "weapon": {"unarmed": True, "damage": "1d6"},
            "ability": "str", "modifier": 4, "damage_formula": "1d6", "damage_type": "slashing",
            "intent": {"type": "attack", "target_id": PLAYER},
            "crit_threshold": 20, "crit_on_hit_eligible": True, "crit_on_hit": False,
            "rage_sustain": False,
        }
        # 重掷出 13（非重击骰面，13+4=17 >= AC），开启 5 尺升级资格
        check["modifier"] = max(4, ac - 13)
        check["total"] = check["modifier"] + 5
        settlement["modifier"] = check["modifier"]
        reroll = {
            "spent": True, "old_rolls": [5], "rolls": [13], "die_index": 0,
            "window_id": f"w-up-{label}", "source": "test", "owner": GOBLIN,
            "luck": False, "stamp_suffix": "hi",
        }
        decision = {"settlement": settlement, "check": check, "roll_id": f"roll-up-{label}"}
        out = engine._heroic_finish_attack_check(
            instance, combat, decision, {}, [], reroll, SequenceRng([4, 4, 4]),
        )
        chk = _attack_checks(out)[0]
        assert chk["natural"] == 13 and chk["success"] is True
        # crit_on_hit_eligible=True 会升级非重击命中；但目标是精金甲时被剥掉
        # 注：tview 是临时 view 对象，引擎内部会重新取 target view；用真实 canonical paralyzed 更稳。
        assert chk["critical"] is is_crit
        assert (chk.get("critical_upgrade") is True) is is_crit


def test_finish_attack_check_window_normalizes_check_before_emit(runtime, bundle) -> None:
    sheet = _adamantine_chain_sheet(runtime, bundle)
    engine, instance = _start_enemy_turn(runtime, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    check = {
        "type": "check.resolved", "kind": "attack", "actor_id": GOBLIN,
        "target_id": PLAYER, "rolls": [20], "natural": 20, "modifier": 4,
        "total": 24, "target": 16, "success": True, "critical": True,
        "roll_id": "roll-win-it32",
    }
    decision = {
        "decision_id": "win-it32", "window_code": "stroke_of_luck_attack",
        "window_owner_id": PLAYER, "attacker_id": GOBLIN, "target_id": PLAYER,
        "window_id": "w-win-it32",
        "settlement": {
            "rage_sustain": False, "ability": "str", "modifier": 4,
            "damage_formula": "1d6", "damage_type": "slashing",
            "weapon": {"unarmed": True, "damage": "1d6"},
            "intent": {"type": "attack"},
        },
    }
    out = engine._finish_attack_check_window(
        instance, combat, decision, check, False, [], SequenceRng([4, 4, 4]),
    )
    emitted = next(e for e in out if e.get("type") == "check.resolved")
    assert emitted["critical"] is False and emitted["success"] is True


def test_hit_settlement_events_backstop_masks_crit_and_upgrade(runtime, bundle) -> None:
    sheet = _adamantine_chain_sheet(runtime, bundle)
    engine, instance = _start_enemy_turn(runtime, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, GOBLIN)
    target = engine._actor_view(instance, combat, PLAYER)
    # 直接传入一个仍声称 critical=True 的 check 和 crit_on_hit=True，检验伤害漏斗兜底
    check = {
        "type": "check.resolved", "kind": "attack", "actor_id": GOBLIN,
        "target_id": PLAYER, "natural": 20, "rolls": [20], "total": 24,
        "target": 16, "success": True, "critical": True, "roll_id": "roll-backstop",
    }
    out = engine._hit_settlement_events(
        instance, combat, actor, target, {"damage": "1d6", "unarmed": True}, check,
        {"type": "attack"}, SequenceRng([4, 4, 4, 4]),
        ability="str", modifier=3, damage_formula="1d6", damage_type="slashing",
        crit_on_hit=True,
    )
    hp = _hp_changes(out)
    assert hp and hp[0]["critical"] is False and len(hp[0]["rolls"]) == 1


def test_scorching_ray_paralyzed_five_foot_upgrade_on_plain_vs_adamantine(runtime, bundle) -> None:
    for label, eq, is_crit in [
        ("plain", (_equip(CM, "armor"),), True),
        ("adam", (_layer_row(CM),), False),
    ]:
        sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=eq, attuned=())
        sheet["ruleset_character"].setdefault("conditions", {})["paralyzed"] = {"source": "test"}
        engine, instance = ms_instance()
        instance.players["gm"]["character_sheet"] = sheet
        ms_start(engine, instance, _scorch_enemy(5))
        # 拉近距离到 5 尺内以触发 crit_on_hit_within_5
        ruleset_runtime.state(instance)["combat"]["positions"][PLAYER] = 5
        ruleset_runtime.state(instance)["combat"]["positions"][WYRMLING] = 5
        _next_turn(engine, instance, WYRMLING)
        events = _cast(
            engine, instance, _FixedD20Rng(13, 2),
            spell_ref="spell:scorching_ray", target_ids=[PLAYER] * 3,
        )
        checks = [
            e for e in events
            if e.get("type") == "check.resolved" and e.get("kind") == "spell_attack"
        ]
        first = checks[0]
        assert first["success"] is True
        assert first["critical"] is is_crit, first

