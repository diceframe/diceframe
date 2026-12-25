"""IT-22：物品法术条目覆盖 —— 自用限时增益首批。

物品的法术条目可以覆盖法术目录里写死的三件事：``self_only``（只能指向使用
者本人）、``no_concentration``（不接受专注）与 ``duration``（条件寿命码）。
覆盖只改"这件物品怎么放这条法术"，不改目录；验证与结算读同一份覆盖后的
effect（``item_spell_effect``），否则会出现"校验按法术原文放行、结算按物品
文本落地"的分裂。

首批落两件原有法术效果的物品：

* ``potion_of_speed``：``haste`` + 仅自身 + 免专注 + 1 分钟 → deterministic；
* ``oil_of_slipperiness``：``freedom_of_movement`` + 8 小时（法术原为 1 小时），
  地面上油打滑的替代用法仍留 guided。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.activation_spells import (
    SPELL_ENTRY_KEYS,
    item_spell_effect,
    normalise_spell_entries,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_counterspell import wizard_sheet  # noqa: E402
from test_dnd2024_item_embedded_spell import (  # noqa: E402
    SequenceRng,
    _applied,
    _canonical,
    _carry,
    _character,
    _event,
    _in_combat,
    _kinds,
    _party,
)

SPEED = "item:potion_of_speed"
OIL = "item:oil_of_slipperiness"
PLAYER = "player:gm"
ALLY = "player:ally"

_ITEMS_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "content" / "items"
)
_LOCALES_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "locales"
)


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads(
        (_ITEMS_DIR / f"{item_id}.json").read_text(encoding="utf-8"),
    )


def _raw_locale(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads(
        (_LOCALES_DIR / locale / "items" / f"{item_id}.json").read_text(
            encoding="utf-8",
        ),
    )


def _haste_effect() -> dict[str, Any]:
    return {
        "mode": "buff", "range_kind": "feet", "range": 30,
        "target_count": 1, "condition": "hasted",
        "condition_duration": "concentration", "concentration": True,
    }


def _freedom_effect() -> dict[str, Any]:
    return {
        "mode": "buff", "range_kind": "touch", "range": 5,
        "target_count": 1, "upcast_target_count": 1,
        "condition": "freedom_of_movement",
        "condition_duration": "1_hour",
    }


def _activate_speed(
    combat: Any, instance: Any, target: str = PLAYER,
    *, intent_id: str = "drink-speed",
) -> dict[str, Any]:
    from src.engine.modules import ruleset_runtime

    return combat.resolve_intent(instance, {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": PLAYER,
        "target_id": target, "item_ref": SPEED, "spell": "haste",
    }, SequenceRng([1]))


def _activate_oil(
    combat: Any, instance: Any, target: str = ALLY,
    *, intent_id: str = "apply-oil",
) -> dict[str, Any]:
    from src.engine.modules import ruleset_runtime

    return combat.resolve_intent(instance, {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": PLAYER,
        "target_id": target, "item_ref": OIL, "spell": "freedom_of_movement",
    }, SequenceRng([1]))


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


# --------------------------------------------------------------------------
# 1. 数据、计数与双语 locale
# --------------------------------------------------------------------------

def test_potion_of_speed_turns_deterministic_with_a_self_only_spell_entry() -> None:
    assert _raw_item("potion_of_speed") == {
        "schema_version": 1,
        "kind": "item",
        "id": "potion_of_speed",
        "source_ref": "dmg-2024:treasure:potion-of-speed",
        "srd_scope": "srd-5.2.1:p236:magic-item:160",
        "automation_level": "deterministic",
        "item_type": "potion",
        "activation": {
            "cost": "bonus_action",
            "spells": [{
                "spell": "haste",
                "charge_cost": 0,
                "self_only": True,
                "no_concentration": True,
                "duration": "1_minute",
            }],
        },
        "consumable": True,
        "rarity": "very_rare",
        "requires_attunement": False,
    }


def test_oil_of_slipperiness_overrides_duration_and_keeps_the_slick_alternative_guided() -> None:
    raw = _raw_item("oil_of_slipperiness")
    assert raw["automation_level"] == "guided"
    assert raw["guided_choice"] == "player: resolve the ground-slick alternative by hand"
    assert raw["activation"]["spells"] == [{
        "spell": "freedom_of_movement",
        "charge_cost": 0,
        "duration": "8_hour",
    }]
    # 油可以涂在另一名中型或更小的生物身上：不能收窄成 self_only。
    assert "self_only" not in raw["activation"]["spells"][0]


def test_both_items_localize_the_new_copy() -> None:
    assert _raw_locale("en", "potion_of_speed")["fields"] == {
        "name": "Potion of Speed",
        "description": (
            "Potion of Speed: when you drink this potion, you gain the effect "
            "of Haste for 1 minute; this requires no Concentration and does "
            "not cause the lethargy that follows Haste."
        ),
    }
    assert _raw_locale("zh-CN", "potion_of_speed")["fields"] == {
        "name": "迅捷药水",
        "description": (
            "迅捷药水：饮下后获得加速术效果，持续 1 分钟；无需专注，"
            "且不会像加速术结束后那样陷入迟缓。"
        ),
    }
    en_oil = _raw_locale("en", "oil_of_slipperiness")["fields"]
    zh_oil = _raw_locale("zh-CN", "oil_of_slipperiness")["fields"]
    assert en_oil["guided_choice"] == "player: resolve the ground-slick alternative by hand"
    assert zh_oil["guided_choice"] == "玩家：手工处理倒在地面形成油滑区域的替代用法"
    assert "for 8 hours" in en_oil["description"]
    assert "8 小时" in zh_oil["description"]


def test_tier_counts_after_it22(bundle) -> None:
    validate_item_declarations(bundle)
    validate_item_declarations(Dnd2024Runtime().load_bundle("zh-CN"))
    items = list(bundle.list("item"))
    magic = [item for item in items if item["rarity"] != "none"]
    tiers: dict[str, int] = {}
    for item in items:
        tier = item["automation_level"]
        tiers[tier] = tiers.get(tier, 0) + 1

    assert len(items) == 358
    assert len(magic) == 243
    assert tiers == {"deterministic": 153, "guided": 101, "reference": 104}


# --------------------------------------------------------------------------
# 2. 条目覆盖的加载期形状
# --------------------------------------------------------------------------

def test_override_keys_are_part_of_the_closed_entry_vocabulary() -> None:
    assert {"self_only", "no_concentration", "duration"} <= SPELL_ENTRY_KEYS
    entries = normalise_spell_entries([
        {
            "spell": "haste", "charge_cost": 0,
            "self_only": True, "no_concentration": True, "duration": "1_minute",
        },
        {"spell": "freedom_of_movement", "charge_cost": 0, "duration": "8_hour"},
    ])
    assert entries == [
        {
            "spell": "haste", "charge_cost": 0,
            "self_only": True, "no_concentration": True, "duration": "1_minute",
        },
        {"spell": "freedom_of_movement", "charge_cost": 0, "duration": "8_hour"},
    ]


@pytest.mark.parametrize(("entry", "reason"), [
    ({"spell": "haste", "charge_cost": 0, "self_only": False}, "self_only must be true"),
    ({"spell": "haste", "charge_cost": 0, "self_only": "yes"}, "self_only must be true"),
    ({"spell": "haste", "charge_cost": 0, "no_concentration": False}, "no_concentration must be true"),
    (
        {"spell": "haste", "charge_cost": 0, "no_concentration": True},
        "no_concentration requires duration",
    ),
    ({"spell": "haste", "charge_cost": 0, "duration": "concentration"}, "duration must be a duration code"),
    ({"spell": "haste", "charge_cost": 0, "duration": "8 hours"}, "duration must be a duration code"),
    ({"spell": "haste", "charge_cost": 0, "duration": "0_minute"}, "duration must be a duration code"),
    ({"spell": "haste", "charge_cost": 0, "duration": "2_round"}, "duration must be a duration code"),
    ({"spell": "haste", "charge_cost": 0, "duration": "1_round"}, "duration must be a duration code"),
    ({"spell": "haste", "charge_cost": 0, "duration": 8}, "duration must be a duration code"),
    ({"spell": "haste", "charge_cost": 0, "transmute": "fire"}, "unknown activation.spells field"),
])
def test_malformed_override_entry_fails_at_load(entry: dict, reason: str) -> None:
    with pytest.raises(ItemActivationError, match=reason):
        normalise_spell_entries([entry])


def test_item_spell_effect_overrides_a_copy_not_the_catalog() -> None:
    catalog = _haste_effect()
    effect = item_spell_effect(catalog, {
        "spell": "haste", "no_concentration": True, "duration": "1_minute",
    })

    assert effect is not None
    assert "concentration" not in effect
    assert effect == {
        "mode": "buff", "range_kind": "feet", "range": 30,
        "target_count": 1, "condition": "hasted",
        "condition_duration": "1_minute",
    }
    assert catalog == _haste_effect()

    plain = item_spell_effect(_freedom_effect(), {"spell": "freedom_of_movement"})
    assert plain == _freedom_effect()
    overridden = item_spell_effect(
        _freedom_effect(), {"spell": "freedom_of_movement", "duration": "8_hour"},
    )
    assert overridden is not None and overridden["condition_duration"] == "8_hour"
    assert item_spell_effect(None, {"spell": "haste"}) is None


# --------------------------------------------------------------------------
# 3. 结算：仅自身、免专注、时长覆盖
# --------------------------------------------------------------------------

def test_potion_of_speed_is_offered_self_only_and_casts_without_concentration(runtime) -> None:
    _, instance = _party()
    _carry(runtime, instance, "gm", {SPEED: 1})
    combat = _in_combat(runtime, instance)

    dock = next(
        action for action in combat.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    )
    row = next(item for item in dock["items"] if item["item_ref"] == SPEED)
    assert row["spells"] == [{
        "spell": "haste", "name": "Haste", "charge_cost": 0, "self_only": True,
    }]
    assert row["spells_pending"] == 0

    result = _activate_speed(combat, instance)
    _applied(combat, instance, result)

    cast = _event(result, "dnd2024.spell.cast")
    assert cast["spell_ref"] == "spell:haste"
    assert cast["slot_level"] == 3
    assert "dnd2024.concentration.started" not in _kinds(result)
    assert "dnd2024.item.consumed" in _kinds(result)
    applied = _event(result, "condition.applied")
    assert applied["target_id"] == PLAYER
    assert applied["condition"] == "hasted"
    assert applied.get("duration") == "one_minute"

    conditions = _canonical(instance, "gm").get("conditions") or {}
    assert "hasted" in conditions
    assert conditions["hasted"].get("duration") == "one_minute"
    assert conditions["hasted"].get("turns_remaining") == 10
    assert not conditions["hasted"].get("concentration_owner")


def test_potion_of_speed_refuses_a_target_other_than_its_user(runtime) -> None:
    _, instance = _party()
    _carry(runtime, instance, "gm", {SPEED: 1})
    combat = _in_combat(runtime, instance)

    refused = _activate_speed(combat, instance, target=ALLY)

    assert refused["ok"] is False, refused
    assert "this item can only target its user" in str(refused["error"])
    carried = [
        row.get("item_ref")
        for row in instance.players["gm"]["character_sheet"].get("inventory") or []
        if isinstance(row, dict)
    ]
    assert SPEED in carried
    assert "hasted" not in (_canonical(instance, "gm").get("conditions") or {})


def test_oil_of_slipperiness_grants_eight_hours_of_freedom_of_movement(runtime) -> None:
    _, instance = _party()
    _carry(runtime, instance, "gm", {OIL: 1})
    combat = _in_combat(runtime, instance)

    dock = next(
        action for action in combat.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    )
    row = next(item for item in dock["items"] if item["item_ref"] == OIL)
    assert [entry["spell"] for entry in row["spells"]] == ["freedom_of_movement"]
    assert "self_only" not in row["spells"][0]

    result = _activate_oil(combat, instance, target=ALLY)
    _applied(combat, instance, result)

    assert _event(result, "dnd2024.spell.cast")["spell_ref"] == "spell:freedom_of_movement"
    assert "dnd2024.concentration.started" not in _kinds(result)
    applied = _event(result, "condition.applied")
    assert applied["target_id"] == ALLY
    assert applied["condition"] == "freedom_of_movement"
    assert applied.get("duration") == "8_hour"

    conditions = _canonical(instance, "ally").get("conditions") or {}
    assert conditions["freedom_of_movement"].get("duration") == "8_hour"
    minute = conditions["freedom_of_movement"].get("expires_at_minute")
    assert isinstance(minute, int) and minute > 0


# --------------------------------------------------------------------------
# 4. 端到端：既有专注、省略目标、十回合到期与战斗结束清除
# --------------------------------------------------------------------------

def _caster_party() -> tuple[Dnd2024Runtime, GameInstance]:
    """A wizard hero (with ``blur`` prepared) plus a melee ally."""

    runtime = Dnd2024Runtime()
    hero = wizard_sheet(runtime, level=5)
    ally = _character(runtime, "stalwart_guardian", "Ally")
    instance = GameInstance(
        game_key=("test", "dnd2024-it22-caster", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Caster", "character_sheet": hero}
    instance.players["ally"] = {"character_name": "Ally", "character_sheet": ally}
    assert instance.bind_ruleset_runtime(hero["ruleset_character"]["rule_binding"])
    reconciler = Dnd2024CharacterStateReconciler(runtime.load_bundle("en"))
    reconciler.reconcile(hero, frozenset({"equipment"}))
    reconciler.reconcile(ally, frozenset({"equipment"}))
    return runtime, instance


def test_drinking_speed_while_concentrating_keeps_the_existing_concentration() -> None:
    runtime, instance = _caster_party()
    _carry(runtime, instance, "gm", {SPEED: 1})
    combat = _in_combat(runtime, instance)

    cast = combat.resolve_intent(instance, {
        "intent_id": "cast-blur", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": PLAYER,
        "spell_ref": "spell:blur", "slot_level": 2, "target_ids": [PLAYER],
    }, SequenceRng([1]))
    _applied(combat, instance, cast)
    before = dict((_canonical(instance, "gm").get("conditions") or {})["blurred"])
    assert before["concentration_owner"] == PLAYER

    result = _activate_speed(combat, instance, intent_id="drink-while-concentrating")

    assert result["ok"] is True, result
    kinds = _kinds(result)
    assert "dnd2024.concentration.started" not in kinds
    assert not any("concentration.ended" in kind for kind in kinds)
    _applied(combat, instance, result)
    conditions = _canonical(instance, "gm").get("conditions") or {}
    assert conditions["blurred"] == before
    assert "hasted" in conditions
    assert not conditions["hasted"].get("concentration_owner")


def test_activate_item_without_target_id_falls_back_to_the_user(runtime) -> None:
    _, instance = _party()
    _carry(runtime, instance, "gm", {SPEED: 1})
    combat = _in_combat(runtime, instance)

    result = combat.resolve_intent(instance, {
        "intent_id": "drink-no-target", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": PLAYER,
        "item_ref": SPEED, "spell": "haste",
    }, SequenceRng([1]))

    _applied(combat, instance, result)
    applied = _event(result, "condition.applied")
    assert applied["target_id"] == PLAYER
    assert applied["condition"] == "hasted"


def _end_hero_turns(
    combat, instance, turns: int, *, start: int = 0,
) -> int:
    ended = 0
    counter = start
    while ended < turns:
        state = ruleset_runtime.state(instance)["combat"]
        current = str(state["economy"]["actor_id"])
        submitted = "gm" if current.startswith("enemy:") else current.split(":", 1)[1]
        result = combat.resolve_intent(instance, {
            "intent_id": f"end-turn-{counter}", "type": "end_turn",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": submitted, "actor_id": current,
        }, SequenceRng([]))
        _applied(combat, instance, result)
        counter += 1
        if current == PLAYER:
            ended += 1
    return counter


def test_hasted_from_potion_expires_after_ten_holder_turns(runtime) -> None:
    _, instance = _party()
    _carry(runtime, instance, "gm", {SPEED: 1})
    combat = _in_combat(runtime, instance)
    _applied(combat, instance, _activate_speed(combat, instance))

    counter = _end_hero_turns(combat, instance, 9)
    remaining = (_canonical(instance, "gm").get("conditions") or {})["hasted"]
    assert remaining["turns_remaining"] == 1

    _end_hero_turns(combat, instance, 1, start=counter)
    assert "hasted" not in (_canonical(instance, "gm").get("conditions") or {})


def test_combat_end_clears_hasted_from_potion(runtime) -> None:
    _, instance = _party()
    _carry(runtime, instance, "gm", {SPEED: 1})
    combat = _in_combat(runtime, instance)
    _applied(combat, instance, _activate_speed(combat, instance))
    assert "hasted" in (_canonical(instance, "gm").get("conditions") or {})

    ended = combat.resolve_intent(instance, {
        "intent_id": "end-combat", "type": "combat.end",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
    }, SequenceRng([]))

    _applied(combat, instance, ended)
    assert "hasted" not in (_canonical(instance, "gm").get("conditions") or {})
