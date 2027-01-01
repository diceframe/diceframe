"""IT-33：无甲基础 AC（大法师长袍 #189）+ 解除状态激活（健康灵药 #71）。

两件物品均为完整 ``deterministic``：

* Robe of the Archmagi（#189，guided → det）：
  - 新 ``worn`` mode ``unarmored_base_ac``（``value: 15``）：仅在未着护甲时把
    基础 AC 从 ``10 + 敏捷`` 替换为 ``15 + 敏捷``；与 ``unarmored_ac_bonus``
    （防御护腕）同进唯一公式 ``derive_armor_class_parts``，不进
    ``WornEffects`` payload（23 键顺序不变）；与无甲防御、盾牌、Mage Armor
    下限、Shield 反应按既有叠加顺序共存。
  - ``worn.advantage`` 新增数据行 ``scope: "spell_save"``（Magic Resistance），
    沿用 IT-12/IT-30 已有的法术豁免优势通道。
* Elixir of Health（#71，新落盘）：
  - 新 ``activation.effect.mode`` ``remove_condition``，载荷为闭集
    ``conditions``（校验复用 ``spells.removal.REMOVE_CONDITION_CHOICES``）；
    事件工厂在战斗与探索双入口都只对目标身上真实存在的条件发三键
    ``condition.removed``，目标无可解除状态时药水仍照常消耗。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.derivation import (
    derive_armor_class,
    derive_armor_class_parts,
)
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat.activation_effects import activation_effect_events
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    MAX_UNARMORED_BASE_AC,
    MIN_UNARMORED_BASE_AC,
    VALUE_MODES,
    WORN_MODE_KEYS,
    WORN_MODES,
    WornEffects,
    validate_unarmored_base_ac_row,
    worn_effects,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.removal import REMOVE_CONDITION_CHOICES
from dnd2024_monk_common import SequenceRng, goblin, monk_instance
from test_dnd2024_channel_control import _inject
from test_dnd2024_item_resistance import _at, _party as resistance_party
from test_dnd2024_magic_items_i0b import I0B_IDS
from test_dnd2024_magic_items_it27a import _equip, _reconciled

ROBE_ID = "robe_of_the_archmagi"
ROBE = f"item:{ROBE_ID}"
ELIXIR_ID = "elixir_of_health"
ELIXIR = f"item:{ELIXIR_ID}"
BRACERS = "item:bracers_of_defense"
SHIELD = "item:shield"
CHAIN_MAIL = "item:chain_mail"
LEATHER = "item:leather_armor"
PLAYER = "player:gm"
ALLY = "player:ally"
GOBLIN = "enemy:goblin-1"

PREV_23_KEYS = [
    "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
    "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
    "advantage", "weapon_attack_bonus", "weapon_damage_bonus",
    "weapon_proficiency", "speed_grants", "difficult_terrain_immune",
    "speed_reduction_immune", "weapon_riders", "ability_check_bonus",
    "ignore_cover", "disadvantage", "skill_bonus", "darkvision",
    "critical_defense",
]

#: 无甲基础 AC 精确断言用的属性：Dex 16（+3），15 + 3 = 18，裸 10 + 3 = 13。
ABILITIES = {"str": 10, "dex": 16, "con": 14, "int": 16, "wis": 12, "cha": 10}
ALL_PROF = [
    "armor_category:light", "armor_category:medium",
    "armor_category:heavy", "armor_category:shield",
]

_ITEM_DIR = Path(__file__).resolve().parents[2] / "templates" / "rulesets" / "dnd2024_srd"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads(
        (_ITEM_DIR / "content" / "items" / f"{item_id}.json").read_text(encoding="utf-8")
    )


def _locale_fields(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads(
        (_ITEM_DIR / "locales" / locale / "items" / f"{item_id}.json")
        .read_text(encoding="utf-8")
    )["fields"]


def _version(instance: Any) -> int:
    return int(ruleset_runtime.state(instance).get("version", 0) or 0)


class _MiniBundle:
    def __init__(self, items: dict[str, dict[str, Any]]) -> None:
        self._items = items

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item":
            return self._items.get(entity_id)
        return None

    def list(self, kind: str):
        return list(self._items.values()) if kind == "item" else []


def _ac(equipped, *, attuned=(ROBE,), prof=ALL_PROF, abilities=ABILITIES, bundle, **kw) -> int:
    return derive_armor_class(
        abilities, equipped, bundle, armor_category_refs=prof,
        attuned_refs=attuned, **kw,
    )


def _parts(equipped, *, attuned=(ROBE,), prof=ALL_PROF, abilities=ABILITIES, bundle, **kw) -> dict:
    return derive_armor_class_parts(
        abilities, equipped, bundle, armor_category_refs=prof,
        attuned_refs=attuned, **kw,
    )


def _sheet(
    runtime: Dnd2024Runtime, bundle: Any, *,
    equipment: tuple[dict[str, Any], ...] | None = None,
    attuned: tuple[str, ...] = (ROBE,),
    dex: int = 16,
    preset: str = "stalwart_guardian",
) -> dict[str, Any]:
    rows = (_equip(ROBE, "wondrous"),) if equipment is None else equipment
    sheet = _reconciled(runtime, bundle, preset, equipment=rows, attuned=attuned)
    sheet["ruleset_character"]["abilities"]["dex"] = dex
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset())
    return sheet


def _start_combat(runtime, bundle, sheet, *, enemy: dict[str, Any] | None = None):
    engine, instance = monk_instance(runtime, sheet)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-it33", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy or goblin(position=30, hp=80)],
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _advance_to(engine: Any, instance: Any, actor_id: str) -> None:
    for index in range(20):
        combat = ruleset_runtime.state(instance)["combat"]
        current = str(combat.get("economy", {}).get("actor_id") or "")
        if current == actor_id:
            return
        owner = current.split(":", 1)[0]
        submitted_by = "gm" if owner != "player" else current.split(":", 1)[1]
        resolved = engine.resolve_intent(instance, {
            "intent_id": f"end-{index}-{_version(instance)}", "type": "end_turn",
            "expected_version": _version(instance), "submitted_by": submitted_by,
            "actor_id": current,
        }, SequenceRng([5, 5, 5]))
        assert resolved["ok"], resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    raise AssertionError(f"never reached turn of {actor_id}")


def _two_player_combat(runtime, bundle, sheet_gm: dict[str, Any]):
    ally_sheet = _reconciled(runtime, bundle, "curious_arcanist")
    engine, instance = monk_instance(runtime, sheet_gm)
    instance.players["ally"] = {"character_name": "Mira", "character_sheet": ally_sheet}
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-two", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=30, hp=80)],
    }, SequenceRng([5, 20, 1, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _combat_conditions(engine, instance, actor_id: str) -> dict[str, Any]:
    combat = ruleset_runtime.state(instance)["combat"]
    target = engine._actor_view(instance, combat, actor_id)
    return target.get("conditions") or {}


# ---------------------------------------------------------------------------
# A. 词表、校验与 payload 键序
# ---------------------------------------------------------------------------

def test_vocabulary_unarmored_base_ac_and_payload_unchanged() -> None:
    assert "unarmored_base_ac" in WORN_MODES
    assert WORN_MODE_KEYS["unarmored_base_ac"] == frozenset({"mode", "value"})
    assert "unarmored_base_ac" not in VALUE_MODES
    assert (MIN_UNARMORED_BASE_AC, MAX_UNARMORED_BASE_AC) == (10, 30)
    payload = WornEffects().as_payload()
    assert list(payload) == PREV_23_KEYS
    assert "unarmored_base_ac" not in payload


@pytest.mark.parametrize("value", [10, 15, 30])
def test_unarmored_base_ac_valid_values(value: int) -> None:
    validate_worn_declaration(
        {"item_type": "wondrous", "worn": [{"mode": "unarmored_base_ac", "value": value}]},
    )
    assert validate_unarmored_base_ac_row({"mode": "unarmored_base_ac", "value": value},
                                          "wondrous") == value


@pytest.mark.parametrize("bad", [9, 31, 0, -1, True, "15", 15.0, None])
def test_unarmored_base_ac_rejects_bad_values(bad: Any) -> None:
    with pytest.raises(ItemActivationError, match="unarmored_base_ac value"):
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [{"mode": "unarmored_base_ac", "value": bad}]},
        )


@pytest.mark.parametrize("item_type", ["armor", "shield"])
def test_unarmored_base_ac_only_on_non_armor_items(item_type: str) -> None:
    with pytest.raises(ItemActivationError, match="only allowed on non-armor items"):
        validate_worn_declaration(
            {"item_type": item_type, "worn": [{"mode": "unarmored_base_ac", "value": 15}]},
        )


def test_unarmored_base_ac_rejects_extra_keys_and_duplicates() -> None:
    with pytest.raises(ItemActivationError, match="unknown worn field"):
        validate_worn_declaration(
            {"item_type": "wondrous",
             "worn": [{"mode": "unarmored_base_ac", "value": 15, "scope": "x"}]},
        )
    with pytest.raises(ItemActivationError, match="duplicate worn mode"):
        validate_worn_declaration(
            {"item_type": "wondrous",
             "worn": [
                 {"mode": "unarmored_base_ac", "value": 15},
                 {"mode": "unarmored_base_ac", "value": 14},
             ]},
        )


def test_unarmored_base_ac_never_leaks_into_worn_effects_bonuses() -> None:
    item = {
        "id": "fake_robe", "item_type": "wondrous", "requires_attunement": False,
        "worn": [{"mode": "unarmored_base_ac", "value": 15}],
    }
    agg = worn_effects(
        {"equipment_refs": ["item:fake_robe"], "attuned_refs": []},
        _MiniBundle({"fake_robe": item}),
    )
    assert agg.save_bonus == 0
    assert agg.ability_check_bonus == 0
    assert agg.critical_defense is False


def test_remove_condition_activation_validation() -> None:
    good = {
        "id": "elixir", "item_type": "potion", "consumable": True,
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {
                "mode": "remove_condition",
                "conditions": ["blinded", "deafened", "paralyzed", "poisoned"],
            },
        },
    }
    normalised = validate_activation_declaration(good)
    assert normalised["effect"] == {
        "mode": "remove_condition",
        "conditions": list(REMOVE_CONDITION_CHOICES),
    }
    assert normalised["cost"] == "bonus_action" and normalised["target"] == "ally"


@pytest.mark.parametrize(
    ("conditions", "match"),
    [
        ([], "non-empty array"),
        ("blinded", "non-empty array"),
        (None, "non-empty array"),
        (["blinded", "stunned"], "must list condition codes"),
        (["blinded", 7], "must list condition codes"),
        (["blinded", "blinded"], "must not repeat"),
    ],
)
def test_remove_condition_rejects_bad_payload(conditions: Any, match: str) -> None:
    item = {
        "id": "bad_elixir", "item_type": "potion",
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {"mode": "remove_condition", "conditions": conditions},
        },
    }
    with pytest.raises(ItemActivationError, match=match):
        validate_activation_declaration(item)


def test_remove_condition_payload_is_closed_per_mode() -> None:
    # healing 上写 conditions 是未知字段；remove_condition 上缺 conditions 也不合法。
    healing = {
        "id": "bad", "item_type": "potion",
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {"mode": "healing", "healing": "2d4+2", "conditions": ["poisoned"]},
        },
    }
    with pytest.raises(ItemActivationError, match="unknown activation.effect field"):
        validate_activation_declaration(healing)
    missing = {
        "id": "bad", "item_type": "potion",
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {"mode": "remove_condition"},
        },
    }
    with pytest.raises(ItemActivationError, match="must declare exactly the payload"):
        validate_activation_declaration(missing)


# ---------------------------------------------------------------------------
# B. 数据、locale、计数
# ---------------------------------------------------------------------------

def test_robe_and_elixir_item_data(bundle) -> None:
    robe = _raw_item(ROBE_ID)
    loaded = bundle.get("item", ROBE_ID)
    assert all(loaded[k] == v for k, v in robe.items())
    assert robe["automation_level"] == "deterministic"
    assert "guided_choice" not in robe
    assert robe["item_type"] == "wondrous" and robe["rarity"] == "legendary"
    assert robe["requires_attunement"] is True
    assert robe["srd_scope"] == "srd-5.2.1:p240:magic-item:189"
    assert robe["worn"] == [
        {"mode": "spell_bonus", "attack": 2, "dc": 2},
        {"mode": "unarmored_base_ac", "value": 15},
        {"mode": "advantage", "scope": "spell_save"},
    ]
    assert {row["id"] for row in robe["attunement_requirement"]["any_of"]} == {
        "sorcerer", "warlock", "wizard",
    }

    elixir = _raw_item(ELIXIR_ID)
    loaded_elixir = bundle.get("item", ELIXIR_ID)
    assert all(loaded_elixir[k] == v for k, v in elixir.items())
    assert elixir["automation_level"] == "deterministic"
    assert "guided_choice" not in elixir
    assert elixir["item_type"] == "potion" and elixir["rarity"] == "rare"
    assert elixir["consumable"] is True
    assert "requires_attunement" not in elixir
    assert elixir["source_ref"] == "dmg-2024:treasure:elixir-of-health"
    assert elixir["srd_scope"] == "srd-5.2.1:p220:magic-item:71"
    assert elixir["activation"] == {
        "cost": "bonus_action", "target": "ally",
        "effect": {
            "mode": "remove_condition",
            "conditions": ["blinded", "deafened", "paralyzed", "poisoned"],
        },
    }


@pytest.mark.parametrize("item_id", [ROBE_ID, ELIXIR_ID])
def test_locales_are_bilingual_without_manual_words(item_id: str) -> None:
    en = _locale_fields("en", item_id)
    zh = _locale_fields("zh-CN", item_id)
    import re

    cjk = re.compile(r"[\u4e00-\u9fff]")
    assert en["name"] and zh["name"]
    assert en["description"] and zh["description"]
    assert not cjk.search(en["name"] + en["description"])
    assert cjk.search(zh["name"]) and cjk.search(zh["description"])
    assert en["description"] != zh["description"]
    assert "guided_choice" not in en and "guided_choice" not in zh
    for forbidden in ("by hand", "manual", "guided", "手工"):
        assert forbidden not in en["description"].lower()
        assert forbidden not in zh["description"]


def test_counts_and_srd_coverage_after_it33(bundle) -> None:
    validate_item_declarations(bundle)
    validate_item_declarations(Dnd2024Runtime().load_bundle("zh-CN"))
    items = list(bundle.list("item"))
    magic = [i for i in items if i.get("rarity") != "none"]
    scoped = [
        i for i in items
        if str(i.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    assert len(items) == 375
    assert len(magic) == 260
    assert len(scoped) == 260
    tiers: dict[str, int] = {}
    for item in items:
        tier = str(item["automation_level"])
        tiers[tier] = tiers.get(tier, 0) + 1
    assert tiers == {"deterministic": 177, "guided": 94, "reference": 104}
    assert len(I0B_IDS) == 87
    assert ROBE_ID not in I0B_IDS
    covered = {
        int(str(i["srd_scope"]).rsplit(":", 1)[1])
        for i in items if ":magic-item:" in str(i.get("srd_scope") or "")
    }
    assert len(covered) == 199
    assert {71, 189} <= covered


# ---------------------------------------------------------------------------
# C. 无甲基础 AC：唯一公式 derive_armor_class_parts
# ---------------------------------------------------------------------------

def test_robe_sets_unarmored_base_to_15_plus_dex_when_attuned(bundle) -> None:
    attuned = _parts([ROBE], bundle=bundle)
    assert attuned["base"] == 15 + ability_modifier(16)
    assert attuned["unarmored_ac_bonus"] == 0
    assert attuned["total"] == 18


def test_unattuned_robe_grants_no_base_ac(bundle) -> None:
    assert _ac([ROBE], attuned=(), bundle=bundle) == 13
    assert _parts([ROBE], attuned=(), bundle=bundle)["base"] == 13


def test_robe_does_not_apply_while_wearing_armor(bundle) -> None:
    # 链甲 16（无敏捷加值）；长袍的 15 + 3 = 18 绝不能在着甲时顶掉护甲 AC。
    assert _ac([ROBE, CHAIN_MAIL], bundle=bundle) == 16
    assert _ac([ROBE, LEATHER], bundle=bundle) == 14
    assert _parts([ROBE, CHAIN_MAIL], bundle=bundle)["base"] == 16


def test_robe_unarmored_with_shield_keeps_base_and_adds_shield_bonus(bundle) -> None:
    parts = _parts([ROBE, SHIELD], bundle=bundle)
    assert parts["base"] == 18
    assert parts["shield_bonus"] == 2
    assert parts["total"] == 20


def test_robe_stacks_with_bracers_only_when_armor_free(bundle) -> None:
    unshielded = _parts([ROBE, BRACERS], attuned=(ROBE, BRACERS), bundle=bundle)
    assert unshielded["base"] == 18
    assert unshielded["unarmored_ac_bonus"] == 2
    assert unshielded["total"] == 20

    shielded = _parts([ROBE, BRACERS, SHIELD], attuned=(ROBE, BRACERS), bundle=bundle)
    assert shielded["base"] == 18
    assert shielded["unarmored_ac_bonus"] == 0
    assert shielded["shield_bonus"] == 2
    assert shielded["total"] == 20

    armored = _parts([ROBE, BRACERS, CHAIN_MAIL], attuned=(ROBE, BRACERS), bundle=bundle)
    assert armored["base"] == 16
    assert armored["unarmored_ac_bonus"] == 0
    assert armored["total"] == 16


def test_robe_takes_max_with_unarmored_defense(bundle) -> None:
    # Dex 14（+2）、Wis 20（+5）：武僧无甲防御 10 + 2 + 5 = 17，长袍 15 + 2 = 17；
    # Wis 24（+7）时无甲防御 19 > 长袍 17，取高应为 19。
    abilities = {"str": 10, "dex": 14, "con": 14, "int": 10, "wis": 20, "cha": 10}
    even = _parts(
        [ROBE], abilities=abilities, bundle=bundle,
        unarmored_ability_bonuses=("wis",),
    )
    assert even["base"] == 17 and even["total"] == 17
    monk_heavy = _parts(
        [ROBE], abilities={**abilities, "wis": 24}, bundle=bundle,
        unarmored_ability_bonuses=("wis",),
    )
    assert monk_heavy["base"] == 19 and monk_heavy["total"] == 19
    # 武僧 Wis 8（-1），Dex 16（+3）：无甲防御 10 + 3 - 1 = 12 < 长袍 18。
    low_wis = _parts(
        [ROBE], abilities={**ABILITIES, "wis": 8}, bundle=bundle,
        unarmored_ability_bonuses=("wis",),
    )
    assert low_wis["base"] == 18


def test_robe_malformed_runtime_value_fails_closed(bundle) -> None:
    for bad in (9, 31, True, "15"):
        item = {
            "id": "fake_robe", "item_type": "wondrous",
            "requires_attunement": False,
            "worn": [{"mode": "unarmored_base_ac", "value": bad}],
        }
        mini = _MiniBundle({"fake_robe": item})
        assert _ac(["item:fake_robe"], bundle=mini, attuned=()) == 13


def test_effective_armor_class_interacts_with_mage_armor_and_bonuses(bundle) -> None:
    parts = _parts([ROBE], bundle=bundle)
    target = {
        "armor_class": parts["total"],
        "unarmored_ac_bonus": parts["unarmored_ac_bonus"],
        "conditions": {},
    }
    assert effective_armor_class(target) == 18
    # Mage Armor 是 base AC 替换（13 + Dex = 16 作为下限）：不压低长袍的 18。
    target["conditions"]["mage_armor"] = {"armor_class_base_min": 13 + ability_modifier(16)}
    assert effective_armor_class(target) == 18
    target["conditions"]["shield_of_faith"] = {"armor_class_bonus": 2}
    assert effective_armor_class(target) == 20
    target["conditions"]["shield"] = {"armor_class_bonus": 5}
    assert effective_armor_class(target) == 25
    # 低敏捷（Dex 10 → 长袍 15）时 Mage Armor 的 13 仍低于 15。
    low = {"armor_class": 15, "unarmored_ac_bonus": 0,
           "conditions": {"mage_armor": {"armor_class_base_min": 13}}}
    assert effective_armor_class(low) == 15


def test_real_combat_view_projects_robe_armor_class(runtime, bundle) -> None:
    sheet = _sheet(runtime, bundle)
    engine, instance = _start_combat(runtime, bundle, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    assert view["armor_class"] == 18
    assert view["unarmored_ac_bonus"] == 0
    assert view["worn"]["advantage"] == {"spell_save": ROBE}
    assert view["worn"]["spell_bonus"] == {"attack": 2, "dc": 2}

    unattuned = _sheet(runtime, bundle, attuned=())
    engine2, instance2 = _start_combat(runtime, bundle, unattuned)
    combat2 = ruleset_runtime.state(instance2)["combat"]
    view2 = engine2._actor_view(instance2, combat2, PLAYER)
    assert view2["armor_class"] == 13
    assert view2["worn"]["advantage"] == {}


def test_real_enemy_attack_respects_robe_armor_class_boundary(runtime, bundle) -> None:
    sheet = _sheet(runtime, bundle)
    engine, instance = _start_combat(runtime, bundle, sheet, enemy=goblin(position=5, hp=80))
    _advance_to(engine, instance, GOBLIN)
    # 地精弯刀攻击 +4：掷 13 → 17 < 18 未命中；掷 14 → 18 >= 18 命中。
    miss = engine.resolve_intent(instance, {
        "intent_id": "robe-miss", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": GOBLIN, "target_id": PLAYER, "attack_id": "scimitar",
    }, SequenceRng([13]))
    assert miss["ok"] is True, miss
    misses = [e for e in miss["event_batch"]["events"]
              if e.get("type") == "check.resolved" and e.get("kind") == "attack"]
    assert len(misses) == 1
    assert misses[0]["success"] is False and misses[0]["total"] == 17

    hit = engine.resolve_intent(instance, {
        "intent_id": "robe-hit", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": GOBLIN, "target_id": PLAYER, "attack_id": "scimitar",
    }, SequenceRng([14, 3]))
    assert hit["ok"] is True, hit
    hits = [e for e in hit["event_batch"]["events"]
            if e.get("type") == "check.resolved" and e.get("kind") == "attack"]
    assert len(hits) == 1
    assert hits[0]["success"] is True and hits[0]["total"] == 18


# ---------------------------------------------------------------------------
# D. 法术豁免优势（Magic Resistance）与 War Mage
# ---------------------------------------------------------------------------

def test_robe_grants_spell_save_advantage_only_against_spells(runtime, bundle) -> None:
    sheet = _sheet(runtime, bundle)
    engine, instance = _start_combat(runtime, bundle, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)

    vs_spell = engine._saving_throw_check(
        instance, combat, view, PLAYER, "dex", 15, GOBLIN, [],
        SequenceRng([3, 18]), against_spell=True,
    )
    assert vs_spell["advantage_mode"] == "advantage"
    assert vs_spell["rolls"] == [3, 18] and vs_spell["natural"] == 18
    assert {"code": ROBE, "mode": "advantage"} in vs_spell["advantage_sources"]

    plain = engine._saving_throw_check(
        instance, combat, view, PLAYER, "dex", 15, GOBLIN, [],
        SequenceRng([3]), against_spell=False,
    )
    assert plain.get("advantage_mode") is None
    assert plain["rolls"] == [3]
    assert all(row.get("code") != ROBE for row in (plain.get("advantage_sources") or []))


def test_unattuned_or_unequipped_robe_grants_no_spell_save_advantage(runtime, bundle) -> None:
    for equipment, attuned in (((_equip(ROBE, "wondrous"),), ()), ((), (ROBE,))):
        sheet = _sheet(runtime, bundle, equipment=equipment, attuned=attuned)
        engine, instance = _start_combat(runtime, bundle, sheet)
        combat = ruleset_runtime.state(instance)["combat"]
        view = engine._actor_view(instance, combat, PLAYER)
        save = engine._saving_throw_check(
            instance, combat, view, PLAYER, "dex", 15, GOBLIN, [],
            SequenceRng([3]), against_spell=True,
        )
        assert save.get("advantage_mode") is None
        assert save["rolls"] == [3]


# ---------------------------------------------------------------------------
# E. 健康灵药：事件工厂 + 战斗 + 探索
# ---------------------------------------------------------------------------

def test_elixir_effect_factory_emits_only_present_conditions(bundle) -> None:
    item = bundle.get("item", ELIXIR_ID)
    events = activation_effect_events(
        item["activation"], item_ref=ELIXIR, target_id=ALLY, source_actor_id=PLAYER,
        target={"hp": 10, "max_hp": 10, "conditions": {"poisoned": {}, "blinded": {}}},
        rng=SequenceRng([]), now_minute=0,
    )
    assert [list(e) for e in events] == [["type", "target_id", "condition"]] * 2
    assert events == [
        {"type": "condition.removed", "target_id": ALLY, "condition": "blinded"},
        {"type": "condition.removed", "target_id": ALLY, "condition": "poisoned"},
    ]
    assert activation_effect_events(
        item["activation"], item_ref=ELIXIR, target_id=ALLY, source_actor_id=PLAYER,
        target={"hp": 10, "max_hp": 10, "conditions": {"prone": {}}},
        rng=SequenceRng([]), now_minute=0,
    ) == []


def test_combat_elixir_ends_the_four_conditions_on_ally(runtime, bundle) -> None:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(), attuned=())
    sheet["inventory"] = [
        {"name": "Elixir of Health", "item_ref": ELIXIR, "type": "potion", "qty": 1},
    ]
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    engine, instance = _two_player_combat(runtime, bundle, sheet)
    _advance_to(engine, instance, PLAYER)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"].update({PLAYER: 30, ALLY: 30, GOBLIN: 30})
    _inject(engine, instance, [
        {"type": "condition.applied", "target_id": ALLY, "condition": code}
        for code in ("blinded", "deafened", "paralyzed", "poisoned")
    ])
    assert {"blinded", "deafened", "paralyzed", "poisoned"} <= set(
        _combat_conditions(engine, instance, ALLY)
    )

    result = engine.resolve_intent(instance, {
        "intent_id": "drink-elixir", "type": "activate_item",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": PLAYER, "target_id": ALLY, "item_ref": ELIXIR,
    }, SequenceRng([]))
    assert result["ok"] is True, result
    events = result["event_batch"]["events"]
    assert [e["type"] for e in events] == [
        "intent.submitted", "dnd2024.action.spent", "dnd2024.item.consumed",
        "condition.removed", "condition.removed", "condition.removed",
        "condition.removed", "dnd2024.item.activated",
    ]
    assert [e["condition"] for e in events if e["type"] == "condition.removed"] == [
        "blinded", "deafened", "paralyzed", "poisoned",
    ]
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    remaining = _combat_conditions(engine, instance, ALLY)
    assert remaining.keys().isdisjoint({"blinded", "deafened", "paralyzed", "poisoned"})


def test_combat_elixir_removes_only_present_ones_and_still_consumes(runtime, bundle) -> None:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(), attuned=())
    sheet["inventory"] = [
        {"name": "Elixir of Health", "item_ref": ELIXIR, "type": "potion", "qty": 1},
    ]
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    engine, instance = _two_player_combat(runtime, bundle, sheet)
    _advance_to(engine, instance, PLAYER)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"].update({PLAYER: 30, ALLY: 30, GOBLIN: 30})
    _inject(engine, instance, [
        {"type": "condition.applied", "target_id": ALLY, "condition": "poisoned"},
        {"type": "condition.applied", "target_id": ALLY, "condition": "prone"},
    ])
    result = engine.resolve_intent(instance, {
        "intent_id": "drink-elixir-2", "type": "activate_item",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": PLAYER, "target_id": ALLY, "item_ref": ELIXIR,
    }, SequenceRng([]))
    assert result["ok"] is True, result
    events = result["event_batch"]["events"]
    removed = [e["condition"] for e in events if e["type"] == "condition.removed"]
    assert removed == ["poisoned"]
    assert "dnd2024.item.consumed" in [e["type"] for e in events]
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    remaining = _combat_conditions(engine, instance, ALLY)
    assert "poisoned" not in remaining and "prone" in remaining


def test_exploration_elixir_removes_target_conditions_and_consumes() -> None:
    bundle = Dnd2024Runtime().load_bundle("en")
    _rt, instance = resistance_party()
    _at(instance, 100)
    sheet = instance.get_character_sheet("gm")
    sheet["inventory"] = [
        {"name": "Elixir of Health", "item_ref": ELIXIR, "type": "potion", "qty": 2},
    ]
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    ally_canonical = instance.players["ally"]["character_sheet"]["ruleset_character"]
    ally_canonical["conditions"] = {
        "poisoned": {}, "blinded": {}, "prone": {},
    }
    gm_canonical = instance.get_character_sheet("gm")["ruleset_character"]
    gm_canonical["conditions"] = {"prone": {}}
    engine = Dnd2024ExplorationEngine(bundle, "en")

    def submit(intent_id: str) -> dict:
        return engine.resolve_intent(instance, {
            "intent_id": intent_id, "type": "exploration.activate_item",
            "expected_version": _version(instance), "submitted_by": "gm",
            "actor_id": PLAYER, "target_id": ALLY, "item_ref": ELIXIR,
        }, SequenceRng([]))

    first = submit("exp-elixir-1")
    assert first["ok"] is True, first
    assert [e["type"] for e in first["event_batch"]["events"]
            if e["type"] != "intent.submitted"] == [
        "dnd2024.item.consumed", "condition.removed", "condition.removed",
        "dnd2024.item.activated",
    ]
    assert [e["condition"] for e in first["event_batch"]["events"]
            if e["type"] == "condition.removed"] == ["blinded", "poisoned"]
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True
    ally_after = instance.players["ally"]["character_sheet"]["ruleset_character"]
    assert "blinded" not in ally_after["conditions"]
    assert "poisoned" not in ally_after["conditions"]
    assert "prone" in ally_after["conditions"]
    gm_after = instance.get_character_sheet("gm")["ruleset_character"]
    assert "prone" in gm_after["conditions"]

    # 第二瓶：目标身上已无可解除的声明状态，仍照常消耗且不伪造移除事件。
    second = submit("exp-elixir-2")
    assert second["ok"] is True, second
    assert [e["type"] for e in second["event_batch"]["events"]
            if e["type"] != "intent.submitted"] == [
        "dnd2024.item.consumed", "dnd2024.item.activated",
    ]
    assert engine.apply_batch(instance, second["event_batch"])["applied"] is True
    inventory = instance.get_character_sheet("gm")["inventory"]
    remaining = sum(
        int(row.get("qty", 0) or 0)
        for row in inventory if row.get("item_ref") == ELIXIR
    )
    assert remaining == 0
    ally_final = instance.players["ally"]["character_sheet"]["ruleset_character"]
    assert "prone" in ally_final["conditions"]


def test_robe_still_requires_class_attunement_via_short_rest(runtime, bundle) -> None:
    # 转 deterministic 后同调职业门槛仍是结构声明：fighter 被拒、wizard 接受。
    from test_dnd2024_magic_items_i0b import _attunement_events, _hold, _sheet as _i0b_sheet, _short_rest

    fighter = _i0b_sheet(runtime, "stalwart_guardian")
    _hold(fighter, ROBE)
    rejected = _short_rest(runtime, fighter, {"attune": ROBE})
    events = _attunement_events(rejected)
    assert [event["type"] for event in events] == ["attunement_rejected"]
    assert "requires attunement by" in events[0]["reason"]

    wizard = _i0b_sheet(runtime, "curious_arcanist")
    _hold(wizard, ROBE)
    accepted = _short_rest(runtime, wizard, {"attune": ROBE})
    assert [event["type"] for event in _attunement_events(accepted)] == ["attune_item"]
