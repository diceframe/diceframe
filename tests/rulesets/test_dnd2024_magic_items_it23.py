"""IT-23：weapon_rider 第二批 —— 攻击形态限定、1 小时世界时钟与重复豁免。

第二批扩的是同一条 ``weapon_riders`` 通道的两个轴：

* ``attack_kinds``（``weapon`` / ``melee_weapon`` / ``ranged_weapon``）把附伤
  限定到攻击形态：Dwarven Thrower 的远程额外 1d8/2d8 力场伤害从 guided
  收窄为自动，``guided_choice`` 只剩回手；
* 豁免 rider 的 ``duration: "1_hour"``（世界时钟 ``expires_at_minute``）与
  ``repeat_save``（目标回合末重掷同一豁免，走效果目录的 ``save_repeat``
  维护槽），以及引擎按字面读取的 ``cannot_regain_hp`` 条件码。

本片落盘/收窄：

* ``sword_of_wounding``（#228）：deterministic —— 命中 +2d6 黯蚀，DC 15 体质
  豁免失败 1 小时无法恢复生命值，每回合末可重复豁免；
* ``mace_of_disruption``（#114）：guided —— 对邪魔/亡灵 +2d6 光耀自动，摧毁
  检定与光照仍手工；
* ``sword_of_sharpness``（#227）：guided —— 自然 20 额外 14 挥砍自动，力竭与
  对物件取满伤害仍手工；
* ``dwarven_thrower``（#67）：guided 收窄 —— 远程形态额外力场伤害自动，仅
  回手仍手工。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.world_state import apply_world_ops
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.primitives import (
    ATTACK_KINDS,
    attack_kind_matches,
    rider_attack_kind,
    world_minutes,
)
from src.rulesets.dnd2024.combat.spell_condition_refs import (
    LEGACY_CODE_ONLY_CONDITIONS,
)
from src.rulesets.dnd2024.features.equipment import Dnd2024EquipmentCatalog
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.weapon_riders import (
    RIDER_LITERAL_CONDITIONS,
    WEAPON_RIDER_ATTACK_KINDS,
    WEAPON_RIDER_KEYS,
    WEAPON_RIDER_REPEAT_SAVE_AT,
    WEAPON_RIDER_SAVE_DURATIONS,
    WEAPON_RIDER_SAVE_KEYS,
    rider_save_effect_item,
    rider_save_world_minutes,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_magic_items_it20 import (  # noqa: E402
    GOBLIN,
    PLAYER,
    SequenceRng,
    _attack_events,
    _combat_with,
    _hp_events,
    _patched_item,
    _rider_damage_events,
)

_ITEMS_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "content" / "items"
)

EXPECTED_NEW_RIDERS: dict[str, list[dict[str, Any]]] = {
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
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    path = _ITEMS_DIR / f"{item_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _end_current_turn(engine: Any, instance: Any, rng: SequenceRng) -> dict[str, Any]:
    state = ruleset_runtime.state(instance)["combat"]
    current = str(state["economy"]["actor_id"])
    submitted = "gm" if current.startswith("enemy:") else current.split(":", 1)[1]
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"it23-end-{current}-{state['round']}-{state['turn_index']}",
        "type": "end_turn",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": submitted,
        "actor_id": current,
    }, rng)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _wounded_target(engine: Any, instance: Any) -> dict[str, Any]:
    return ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]


# --------------------------------------------------------------------------
# 1. 原始数据、词汇表与计数
# --------------------------------------------------------------------------

def test_raw_items_declare_the_it23_weapon_riders() -> None:
    for item_id, rows in EXPECTED_NEW_RIDERS.items():
        assert _raw_item(item_id)["weapon_riders"] == rows, item_id


def test_weapon_rider_vocabulary_extends_attack_kinds_and_save_lifetimes() -> None:
    assert "attack_kinds" in WEAPON_RIDER_KEYS
    assert WEAPON_RIDER_ATTACK_KINDS == {"weapon", "melee_weapon", "ranged_weapon"}
    assert WEAPON_RIDER_ATTACK_KINDS <= ATTACK_KINDS
    # IT-25 增了 save.damage_on_success 与 1_minute 寿命。
    assert WEAPON_RIDER_SAVE_KEYS == {
        "ability", "dc", "condition", "duration", "repeat_save",
        "damage_on_success",
    }
    assert WEAPON_RIDER_SAVE_DURATIONS == {
        "1_hour", "1_minute", "combat", "until_stand",
    }
    assert WEAPON_RIDER_REPEAT_SAVE_AT == {"holder_turn_end", "holder_turn_start"}
    assert RIDER_LITERAL_CONDITIONS == {"cannot_regain_hp"}
    assert RIDER_LITERAL_CONDITIONS <= LEGACY_CODE_ONLY_CONDITIONS


def test_attack_kind_matching_separates_melee_and_thrown_forms() -> None:
    thrown = {"weapon_ref": "item:dwarven_thrower", "thrown_range": 20}
    assert rider_attack_kind(thrown, 15) == "ranged_weapon"
    assert rider_attack_kind(thrown, 5) == "melee_weapon"
    assert attack_kind_matches({"weapon"}, "melee_weapon")
    assert attack_kind_matches({"weapon"}, "ranged_weapon")
    assert not attack_kind_matches({"weapon"}, "unarmed_strike")
    assert attack_kind_matches({"ranged_weapon"}, "ranged_weapon")
    assert not attack_kind_matches({"ranged_weapon"}, "melee_weapon")


def test_new_magic_weapons_resolve_to_their_base_profiles(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    equipment = Dnd2024EquipmentCatalog.from_bundle(bundle)

    assert len(catalog.weapons) == 68
    assert len(equipment.weapons) == 68

    disruption = catalog.weapons["mace_of_disruption"]
    assert disruption["base_weapon"] == "mace"
    assert disruption["damage"] == "1d6"
    assert disruption["damage_type"] == "bludgeoning"
    assert disruption["mastery"] == "sap"
    for weapon_id in ("sword_of_sharpness", "sword_of_wounding"):
        profile = catalog.weapons[weapon_id]
        assert profile["base_weapon"] == "longsword", weapon_id
        assert profile["damage"] == "1d8", weapon_id
        assert profile["damage_type"] == "slashing", weapon_id
        assert profile["mastery"] == "sap", weapon_id
        assert equipment.weapons[weapon_id]["category"] == "martial", weapon_id


def test_items_and_tiers_after_it23(runtime, bundle) -> None:
    validate_item_declarations(bundle)
    validate_item_declarations(runtime.load_bundle("zh-CN"))
    items = list(bundle.list("item"))
    magic = [item for item in items if item["rarity"] != "none"]
    tiers: dict[str, int] = {}
    for item in items:
        tier = item["automation_level"]
        tiers[tier] = tiers.get(tier, 0) + 1
    scoped = [
        item for item in items
        if str(item.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]

    assert len(items) == 362
    assert len(magic) == 247
    assert len(scoped) == 247
    assert tiers == {"deterministic": 156, "guided": 102, "reference": 104}


def test_new_items_and_narrowed_thrower_are_bilingual(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    expected = {
        "sword_of_wounding": (
            "Sword of Wounding", "创伤之剑", "deterministic",
            "unable to regain Hit Points for 1 hour", "1 小时内无法恢复生命值",
        ),
        "mace_of_disruption": (
            "Mace of Disruption", "瓦解硬头锤", "guided",
            "extra 2d6 Radiant damage", "额外受到 2d6 点光耀伤害",
        ),
        "sword_of_sharpness": (
            "Sword of Sharpness", "锐锋剑", "guided",
            "extra 14 Slashing damage", "额外受到 14 点挥砍伤害",
        ),
    }
    for item_id, (en_name, zh_name, tier, en_clause, zh_clause) in expected.items():
        en_item = en.get("item", item_id)
        zh_item = zh.get("item", item_id)
        assert en_item["automation_level"] == tier, item_id
        assert zh_item["automation_level"] == tier, item_id
        assert en_item["name"] == en_name and zh_item["name"] == zh_name, item_id
        assert en_clause in en_item["description"], item_id
        assert zh_clause in zh_item["description"], item_id
        assert en_item["description"].startswith(f"{en_name}: "), item_id
        assert zh_item["description"].startswith(f"{zh_name}："), item_id
        if tier == "guided":
            assert en_item["guided_choice"].startswith("player: "), item_id
            assert zh_item["guided_choice"].startswith("玩家："), item_id
            assert zh_item["guided_choice"] != en_item["guided_choice"], item_id
        else:
            assert "guided_choice" not in en_item, item_id
            assert "guided_choice" not in zh_item, item_id

    thrower_en = en.get("item", "dwarven_thrower")
    thrower_zh = zh.get("item", "dwarven_thrower")
    assert thrower_en["guided_choice"] == (
        "player: track the return to hand after the attack by hand"
    )
    assert thrower_zh["guided_choice"] == "玩家：手工处理攻击后武器飞回手中"
    assert "extra 1d8 Force damage (2d8 if it is a Giant)" in thrower_en["description"]
    assert "handled by hand" in thrower_en["description"]
    assert "1d8 点力场伤害" in thrower_zh["description"]
    assert "需手工处理" in thrower_zh["description"]


# --------------------------------------------------------------------------
# 2. 加载期校验：新键 fail closed
# --------------------------------------------------------------------------

@pytest.mark.parametrize("mutate,match", [
    (lambda item: item["weapon_riders"][0]["save"].pop("duration"),
     "save.repeat_save requires duration"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__(
        "repeat_save", "end_of_turn"),
     "save.repeat_save is invalid"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__(
        "repeat_save", 1),
     "save.repeat_save is invalid"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__("duration", "1_round"),
     "save.duration is invalid"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__("duration", "rounds"),
     "save.duration is invalid"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__("condition", "asleep"),
     "unknown condition"),
    (lambda item: item["weapon_riders"][0].__setitem__("attack_kinds", "ranged_weapon"),
     "attack_kinds must be a non-empty array"),
    (lambda item: item["weapon_riders"][0].__setitem__("attack_kinds", []),
     "attack_kinds must be a non-empty array"),
    (lambda item: item["weapon_riders"][0].__setitem__(
        "attack_kinds", ["unarmed_strike"]),
     "unknown weapon_rider attack kind"),
    (lambda item: item["weapon_riders"][0].__setitem__(
        "attack_kinds", ["pact_weapon"]),
     "unknown weapon_rider attack kind"),
    (lambda item: item["weapon_riders"][0].__setitem__(
        "attack_kinds", ["ranged_weapon", "ranged_weapon"]),
     "duplicate attack kind"),
])
def test_malformed_it23_rider_fields_fail_closed_at_load(
    bundle, mutate, match: str,
) -> None:
    patched = _patched_item(bundle, "sword_of_wounding", mutate)
    with pytest.raises(ItemActivationError, match=match):
        validate_item_declarations(patched)


def test_attack_kinds_is_only_allowed_on_a_weapon(bundle) -> None:
    def mutate(item: dict) -> None:
        item["weapon_riders"] = [{
            "on": "hit", "dice": "1d6", "damage_type": "fire",
            "attack_kinds": ["ranged_weapon"],
        }]

    patched = _patched_item(bundle, "bracers_of_archery", mutate)
    with pytest.raises(ItemActivationError, match="only allowed on a weapon"):
        validate_item_declarations(patched)


def test_cannot_regain_hp_is_accepted_as_a_rider_save_condition(bundle) -> None:
    def mutate(item: dict) -> None:
        item["weapon_riders"].append({
            "on": "hit", "dice": "1d6", "damage_type": "necrotic",
            "save": {
                "ability": "con", "dc": 15,
                "condition": "cannot_regain_hp", "duration": "1_hour",
                "repeat_save": "holder_turn_end",
            },
        })

    validate_item_declarations(_patched_item(bundle, "dragon_slayer", mutate))


def test_save_effect_carries_repeat_upkeep_and_world_clock_minutes() -> None:
    save = {
        "ability": "con", "dc": 15, "condition": "cannot_regain_hp",
        "duration": "1_hour", "repeat_save": "holder_turn_end",
    }
    assert rider_save_effect_item(save) == {
        "condition": {"code": "cannot_regain_hp"},
        "gate": {"save": {"ability": "con", "dc": 15}},
        "lifetime": {"duration": "1_hour"},
        "upkeep": {"repeat_save": "con", "repeat_save_at": "holder_turn_end"},
    }
    assert rider_save_world_minutes(save) == 60
    assert rider_save_world_minutes({"duration": "combat"}) == 0
    assert rider_save_world_minutes({"duration": "until_stand"}) == 0
    assert rider_save_world_minutes({}) == 0
    plain = rider_save_effect_item({
        "ability": "str", "dc": 15, "condition": "prone",
        "duration": "until_stand",
    })
    assert "upkeep" not in plain
    assert plain["lifetime"] == {"duration": "until_stand"}


# --------------------------------------------------------------------------
# 3. 战斗结算：远程形态附伤、1 小时不可回血、重复豁免、自然 20
# --------------------------------------------------------------------------

def test_dwarven_thrower_ranged_rider_fires_only_for_ranged_attacks(
    runtime: Dnd2024Runtime,
) -> None:
    ranged_engine, ranged_instance = _combat_with(
        runtime, "item:dwarven_thrower", distance=15, abilities={"str": 18},
    )
    ranged = _attack_events(
        ranged_engine, ranged_instance, "item:dwarven_thrower",
        SequenceRng([15, 4, 5]),
    )
    riders = _rider_damage_events(ranged)
    assert len(riders) == 1
    assert riders[0]["amount"] == 5
    assert riders[0]["damage_type"] == "force"
    assert riders[0]["owner_ref"] == "item:dwarven_thrower"
    assert riders[0]["source_actor_id"] == PLAYER

    giant_engine, giant_instance = _combat_with(
        runtime, "item:dwarven_thrower", creature_type="giant",
        distance=15, abilities={"str": 18},
    )
    giant = _attack_events(
        giant_engine, giant_instance, "item:dwarven_thrower",
        SequenceRng([15, 4, 4, 4]),
    )
    giant_riders = _rider_damage_events(giant)
    assert len(giant_riders) == 1
    assert giant_riders[0]["amount"] == 8
    assert giant_riders[0]["damage_type"] == "force"

    melee_engine, melee_instance = _combat_with(
        runtime, "item:dwarven_thrower", distance=5, abilities={"str": 18},
    )
    melee = _attack_events(
        melee_engine, melee_instance, "item:dwarven_thrower",
        SequenceRng([15, 4]),
    )
    assert _rider_damage_events(melee) == []


def test_sword_of_wounding_adds_necrotic_and_applies_one_hour_cannot_regain_hp(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(
        runtime, "item:sword_of_wounding", creature_type="humanoid",
    )
    resolved = _attack_events(
        engine, instance, "item:sword_of_wounding",
        SequenceRng([15, 4, 3, 3, 1]),
    )
    riders = _rider_damage_events(resolved)
    assert len(riders) == 1
    assert riders[0]["amount"] == 6
    assert riders[0]["damage_type"] == "necrotic"
    assert riders[0]["owner_ref"] == "item:sword_of_wounding"

    events = resolved["event_batch"]["events"]
    save = next(
        event for event in events
        if event["type"] == "check.resolved"
        and event.get("kind") == "saving_throw"
    )
    assert save["ability"] == "con"
    assert save["target"] == 15
    assert save["success"] is False
    assert save["actor_id"] == GOBLIN and save["source_actor_id"] == PLAYER

    applied = next(
        event for event in events
        if event["type"] == "condition.applied"
        and event.get("condition") == "cannot_regain_hp"
    )
    assert applied == {
        "type": "condition.applied",
        "target_id": GOBLIN,
        "condition": "cannot_regain_hp",
        "source_actor_id": PLAYER,
        "source_rider": "weapon_rider",
        "feature_id": "item:sword_of_wounding",
        "duration": "1_hour",
        "expires_at_minute": 60,
        "save_repeat": {"ability": "con", "dc": 15, "at": "holder_turn_end"},
    }
    assert list(applied) == [
        "type", "target_id", "condition", "source_actor_id", "source_rider",
        "feature_id", "duration", "expires_at_minute", "save_repeat",
    ]

    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    wounded = _wounded_target(engine, instance)["conditions"]["cannot_regain_hp"]
    assert wounded["expires_at_minute"] == 60
    assert wounded["save_repeat"] == {
        "ability": "con", "dc": 15, "at": "holder_turn_end",
    }


def test_sword_of_wounding_save_success_leaves_no_condition(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(runtime, "item:sword_of_wounding")
    resolved = _attack_events(
        engine, instance, "item:sword_of_wounding",
        SequenceRng([15, 4, 3, 3, 20]),
    )
    assert len(_rider_damage_events(resolved)) == 1
    events = resolved["event_batch"]["events"]
    save = next(
        event for event in events
        if event["type"] == "check.resolved"
        and event.get("kind") == "saving_throw"
    )
    assert save["success"] is True
    assert not any(
        event["type"] == "condition.applied"
        and event.get("condition") == "cannot_regain_hp"
        for event in events
    )


def test_unattuned_sword_of_wounding_grants_no_rider(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(
        runtime, "item:sword_of_wounding", attuned=False,
    )
    resolved = _attack_events(
        engine, instance, "item:sword_of_wounding", SequenceRng([15, 4]),
    )
    assert _rider_damage_events(resolved) == []
    assert not any(
        event["type"] == "check.resolved"
        and event.get("kind") == "saving_throw"
        for event in resolved["event_batch"]["events"]
    )


def test_repeated_save_success_at_target_turn_end_ends_cannot_regain_hp(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(runtime, "item:sword_of_wounding")
    attack = _attack_events(
        engine, instance, "item:sword_of_wounding",
        SequenceRng([15, 4, 3, 3, 1]),
    )
    assert engine.apply_batch(instance, attack["event_batch"])["applied"] is True
    assert "cannot_regain_hp" in _wounded_target(engine, instance)["conditions"]

    _end_current_turn(engine, instance, SequenceRng([]))
    assert (
        ruleset_runtime.state(instance)["combat"]["economy"]["actor_id"] == GOBLIN
    )
    ended = _end_current_turn(engine, instance, SequenceRng([20]))

    events = ended["event_batch"]["events"]
    repeat = next(
        event for event in events
        if event["type"] == "check.resolved"
        and event.get("kind") == "saving_throw"
        and event.get("repeat_save")
    )
    assert repeat["ability"] == "con" and repeat["target"] == 15
    assert repeat["success"] is True
    assert any(
        event["type"] == "condition.removed"
        and event.get("condition") == "cannot_regain_hp"
        and event.get("reason") == "save_repeat"
        and event.get("target_id") == GOBLIN
        for event in events
    )
    assert "cannot_regain_hp" not in _wounded_target(engine, instance)["conditions"]


def test_repeated_save_failure_keeps_cannot_regain_hp(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(runtime, "item:sword_of_wounding")
    attack = _attack_events(
        engine, instance, "item:sword_of_wounding",
        SequenceRng([15, 4, 3, 3, 1]),
    )
    engine.apply_batch(instance, attack["event_batch"])
    _end_current_turn(engine, instance, SequenceRng([]))
    ended = _end_current_turn(engine, instance, SequenceRng([1]))

    events = ended["event_batch"]["events"]
    repeat = next(
        event for event in events
        if event["type"] == "check.resolved"
        and event.get("kind") == "saving_throw"
        and event.get("repeat_save")
    )
    assert repeat["success"] is False
    assert not any(
        event["type"] == "condition.removed"
        and event.get("condition") == "cannot_regain_hp"
        for event in events
    )
    assert "cannot_regain_hp" in _wounded_target(engine, instance)["conditions"]


def test_mace_of_disruption_adds_radiant_only_against_fiends_and_undead(
    runtime: Dnd2024Runtime,
) -> None:
    for creature_type in ("fiend", "undead"):
        engine, instance = _combat_with(
            runtime, "item:mace_of_disruption", creature_type=creature_type,
        )
        resolved = _attack_events(
            engine, instance, "item:mace_of_disruption",
            SequenceRng([15, 3, 4, 4]),
        )
        riders = _rider_damage_events(resolved)
        assert len(riders) == 1, creature_type
        assert riders[0]["amount"] == 8, creature_type
        assert riders[0]["damage_type"] == "radiant", creature_type
        assert not any(
            event["type"] == "check.resolved"
            and event.get("kind") == "saving_throw"
            for event in resolved["event_batch"]["events"]
        )

    for creature_type in ("humanoid", "construct"):
        engine, instance = _combat_with(
            runtime, "item:mace_of_disruption", creature_type=creature_type,
        )
        resolved = _attack_events(
            engine, instance, "item:mace_of_disruption",
            SequenceRng([15, 3]),
        )
        assert _rider_damage_events(resolved) == [], creature_type


def test_sword_of_sharpness_natural_20_adds_14_slashing(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _combat_with(runtime, "item:sword_of_sharpness")
    crit = _attack_events(
        engine, instance, "item:sword_of_sharpness", SequenceRng([20, 4, 4]),
    )
    riders = _rider_damage_events(crit)
    assert len(riders) == 1
    assert riders[0]["amount"] == 14
    assert riders[0]["damage_type"] == "slashing"
    assert riders[0]["owner_ref"] == "item:sword_of_sharpness"
    assert riders[0]["critical"] is False

    plain_engine, plain_instance = _combat_with(runtime, "item:sword_of_sharpness")
    plain = _attack_events(
        plain_engine, plain_instance, "item:sword_of_sharpness",
        SequenceRng([15, 4]),
    )
    assert _rider_damage_events(plain) == []


def test_sword_of_wounding_hit_points_stay_under_its_own_damage_style(
    runtime: Dnd2024Runtime,
) -> None:
    """The wounding hit is two separate instances: weapon and rider."""

    engine, instance = _combat_with(runtime, "item:sword_of_wounding")
    resolved = _attack_events(
        engine, instance, "item:sword_of_wounding", SequenceRng([15, 4]),
    )
    hp = _hp_events(resolved)
    assert len(hp) == 2
    assert hp[0]["damage_type"] == "slashing"
    assert hp[0].get("feature_id") is None
    assert hp[1]["damage_type"] == "necrotic"
    assert hp[1]["feature_id"] == "weapon_rider"


def _goblin_payload() -> dict[str, Any]:
    return {
        "id": "goblin-1", "name": "Target", "hp": 100, "armor_class": 5,
        "speed": 30, "position": 5, "initiative_modifier": 2,
        "creature_type": "humanoid",
        "abilities": {
            "str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8,
        },
        "saving_throws": {"str": -1, "dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }


def _end_combat(engine: Any, instance: Any) -> dict[str, Any]:
    version = int(ruleset_runtime.state(instance)["version"])
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"it23-end-combat-{version}",
        "type": "combat.end",
        "expected_version": version,
        "submitted_by": "gm",
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


@pytest.mark.parametrize(("minutes", "expired"), [(59, False), (60, True)])
def test_one_hour_cannot_regain_hp_survives_combat_end_until_world_clock_sweep(
    runtime: Dnd2024Runtime, minutes: int, expired: bool,
) -> None:
    """1-hour world-clock condition is not a combat-scoped effect.

    ``combat.end`` strips turn-scoped / ``combat`` / ``until_stand`` states;
    the 1-hour ``cannot_regain_hp`` must survive it (still present on the
    target view healing paths read), and the combat-side sweep must clear it
    only once the world clock reaches the deadline (``now >= expires``).
    """

    engine, instance = _combat_with(runtime, "item:sword_of_wounding")
    start_minute = world_minutes(instance)
    attack = _attack_events(
        engine, instance, "item:sword_of_wounding",
        SequenceRng([15, 4, 3, 3, 1]),
    )
    assert engine.apply_batch(instance, attack["event_batch"])["applied"] is True
    assert "cannot_regain_hp" in _wounded_target(engine, instance)["conditions"]

    _end_combat(engine, instance)
    state = ruleset_runtime.state(instance)
    assert state["combat"]["status"] == "ended"
    wounded = state["combat"]["enemies"]["goblin-1"]["conditions"]["cannot_regain_hp"]
    assert wounded["duration"] == "1_hour"
    assert wounded["expires_at_minute"] == start_minute + 60
    # Healing producers read the same actor-view condition map: after
    # combat.end the block is still in force.
    view = engine._actor_view(instance, state["combat"], GOBLIN)
    assert "cannot_regain_hp" in view["conditions"]

    apply_world_ops(instance, [{"op": "advance_time", "minutes": minutes}])
    assert world_minutes(instance) == start_minute + minutes
    restart = engine.resolve_intent(instance, {
        "intent_id": f"it23-restart-{minutes}",
        "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
        "enemies": [_goblin_payload()],
    }, SequenceRng([20, 1]))
    assert restart["ok"] is True, restart
    removed = [
        event for event in restart["event_batch"]["events"]
        if event["type"] == "condition.removed"
        and event.get("condition") == "cannot_regain_hp"
    ]
    if expired:
        assert removed == [{
            "type": "condition.removed",
            "target_id": GOBLIN,
            "condition": "cannot_regain_hp",
            "reason": "duration expired",
        }]
    else:
        assert removed == []


def test_repeat_save_holder_turn_start_fires_when_the_target_turn_begins(
    runtime: Dnd2024Runtime, bundle, monkeypatch,
) -> None:
    """The ``holder_turn_start`` timing is a real turn-start save, not end."""

    def mutate(item: dict[str, Any]) -> None:
        item["weapon_riders"][0]["save"]["repeat_save"] = "holder_turn_start"

    patched = _patched_item(bundle, "sword_of_wounding", mutate)
    original = runtime.load_bundle

    def load(locale: str = ""):
        if str(locale or "").replace("_", "-") in {"", "en"}:
            return patched
        return original(locale)

    monkeypatch.setattr(runtime, "load_bundle", load)
    engine, instance = _combat_with(runtime, "item:sword_of_wounding")
    attack = _attack_events(
        engine, instance, "item:sword_of_wounding",
        SequenceRng([15, 4, 3, 3, 1]),
    )
    assert engine.apply_batch(instance, attack["event_batch"])["applied"] is True
    wounded = _wounded_target(engine, instance)["conditions"]["cannot_regain_hp"]
    assert wounded["save_repeat"] == {
        "ability": "con", "dc": 15, "at": "holder_turn_start",
    }

    ended = _end_current_turn(engine, instance, SequenceRng([20]))
    events = ended["event_batch"]["events"]
    repeat = next(
        event for event in events
        if event["type"] == "check.resolved" and event.get("repeat_save")
    )
    assert repeat["actor_id"] == GOBLIN
    assert repeat["ability"] == "con" and repeat["target"] == 15
    assert repeat["success"] is True
    removed = [
        event for event in events
        if event["type"] == "condition.removed"
        and event.get("condition") == "cannot_regain_hp"
    ]
    assert removed == [{
        "type": "condition.removed",
        "target_id": GOBLIN,
        "condition": "cannot_regain_hp",
        "reason": "save_repeat",
    }]
    state = ruleset_runtime.state(instance)["combat"]
    assert state["economy"]["actor_id"] == GOBLIN
    assert "cannot_regain_hp" not in state["enemies"]["goblin-1"]["conditions"]
