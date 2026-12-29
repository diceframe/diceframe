"""IT-25：武器激活状态 + 状态门控附伤（Dagger of Venom #53）。

武器附伤在 IT-20（条件/暴击）、IT-23（形态/1 小时/重复豁免）、IT-24（耗充能
选择）之后补上激活式状态轴：

* ``activation.effect.mode = "weapon_state"``：一次附赠动作 + 充能把具名状态
  挂到使用者手中的具体武器实例上（合成条件码带物品与实例，meta 写
  ``weapon_ref`` 寻址）；1 分钟双时钟（``turns_remaining`` + ``expires_at_minute``），
  ``ends_on: ["hit"]`` 表示落地命中即消耗。
* ``weapon_riders`` 行可以用 ``requires_state`` 门控（只有本武器实例的状态亮着
  才生效），并可用 ``save.damage_on_success``（``"none"`` / ``"half"``）让伤害
  本身也交给同一次豁免；豁免时长词表补 ``1_minute``。
* 命中消耗是延迟标记 ``damage_event["weapon_state_consumed"]``，由
  ``_consume_weapon_states`` 幂等弹出并发射 ``condition.removed``（reason
  ``weapon state hit``）：拨挡把主伤害减到 0 仍是命中，所以
  ``_damage_reduction_events`` 与 ``_submit_hit_damage`` 都调它；未命中 /
  被改判落空都不消耗。
* 豁免门控的伤害来自独立豁免而不是攻击的伤害骰：暴击不翻倍、攻击的伤害
  倍率（直觉闪避）不缩放它。

首件 ``dagger_of_venom`` 由 guided 转 deterministic；分层计数变为
deterministic 155 / guided 102 / reference 104，I0-B 余 93。
"""

from __future__ import annotations

import itertools
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.activation_effects import activation_effect_events
from src.rulesets.dnd2024.combat.visibility import public_pending_decisions
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.exploration.item_actions import (
    SUPPORTED_ACTIVATION_MODES,
)
from src.rulesets.dnd2024.items.activation import (
    ACTIVATION_EFFECT_MODES,
    ItemActivationError,
    activation_requires_worn,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.weapon_riders import (
    WEAPON_RIDER_KEYS,
    WEAPON_RIDER_SAVE_DURATIONS,
    WEAPON_RIDER_SAVE_KEYS,
    WEAPON_STATE_ENDS_ON,
    WEAPON_STATE_NAME_RE,
    WEAPON_STATE_SAVE_DAMAGE_ON_SUCCESS,
    rider_save_world_minutes,
    validate_weapon_riders_declaration,
    weapon_state_active,
    weapon_state_condition_code,
    weapon_states_consumed,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_magic_items_i0b import I0B_IDS  # noqa: E402
from test_dnd2024_magic_items_it20 import (  # noqa: E402
    EXPECTED_RIDERS,
    GOBLIN,
    PLAYER,
    SequenceRng,
    _combat_with,
    _patched_item,
)

DAGGER = "item:dagger_of_venom"
DAGGER_ID = "dagger_of_venom"
INSTANCE_ID = "inst-1"
WEAPON_REF = "item:dagger_of_venom@inst-1"
STATE = "coated"
STATE_CODE = "weapon_state_dagger_of_venom_coated@inst-1"
PERIAPT = "item:periapt_of_proof_against_poison"
POTION = "item:potion_of_healing"

_ITEMS_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "content" / "items"
)
_LOCALES_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "locales"
)

EXPECTED_ITEM: dict[str, Any] = {
    "schema_version": 1,
    "kind": "item",
    "id": DAGGER_ID,
    "source_ref": "dmg-2024:treasure:dagger-of-venom",
    "srd_scope": "srd-5.2.1:p216:magic-item:53",
    "automation_level": "deterministic",
    "item_type": "weapon",
    "damage": "1d4",
    "worn": [
        {"mode": "attack_bonus", "value": 1, "applies_to": "this_weapon"},
        {"mode": "damage_bonus", "value": 1, "applies_to": "this_weapon"},
    ],
    "charges": {"max": 1},
    "recharge": {"on": "dawn", "amount": 1},
    "activation": {
        "cost": "bonus_action",
        "target": "self",
        "charge_cost": 1,
        "effect": {
            "mode": "weapon_state",
            "state": STATE,
            "duration_minutes": 1,
            "ends_on": ["hit"],
        },
    },
    "weapon_riders": [
        {
            "on": "hit",
            "dice": "2d10",
            "damage_type": "poison",
            "requires_state": STATE,
            "save": {
                "ability": "con",
                "dc": 15,
                "condition": "poisoned",
                "duration": "1_minute",
                "damage_on_success": "none",
            },
        },
    ],
    "rarity": "rare",
    "requires_attunement": False,
}

EXPECTED_STATE_EVENT_KEYS = [
    "type", "target_id", "condition", "duration", "turns_remaining",
    "duration_minutes", "expires_at_minute", "ends_on", "weapon_state",
    "item_ref", "instance_id", "weapon_ref", "source_actor_id",
]

_ATTACK_COUNTER = itertools.count(1)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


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


def _state(instance: GameInstance, uid: str = "gm") -> dict[str, Any]:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _conditions(instance: GameInstance, uid: str = "gm") -> dict[str, Any]:
    return _state(instance, uid).get("conditions") or {}


def _charges(instance: GameInstance, key: str = INSTANCE_ID) -> int:
    item_state = _state(instance)["equipment"]["item_state"]
    return int(item_state[key]["charges"]["current"])


def _of_type(events: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [event for event in events if event["type"] == kind]


def _hp_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp"
    ]


def _poison_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        event for event in _hp_events(events)
        if event.get("feature_id") == "weapon_rider"
    ]


def _saving_throw(events: list[dict[str, Any]]) -> dict[str, Any]:
    return next(
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "saving_throw"
    )


def _activate_raw(
    engine: Dnd2024CombatEngine, instance: GameInstance, *,
    intent_id: str = "it25-coat", item_ref: str = DAGGER,
    target: str | None = None, rng: SequenceRng | None = None,
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": PLAYER, "item_ref": item_ref,
    }
    if target is not None:
        intent["target_id"] = target
    return engine.resolve_intent(instance, intent, rng or SequenceRng([]))


def _activate(
    engine: Dnd2024CombatEngine, instance: GameInstance, **kwargs: Any,
) -> list[dict[str, Any]]:
    resolved = _activate_raw(engine, instance, **kwargs)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _attack(
    engine: Dnd2024CombatEngine, instance: GameInstance, rng: SequenceRng,
    *, weapon_ref: str = DAGGER,
) -> list[dict[str, Any]]:
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"it25-attack-{next(_ATTACK_COUNTER)}", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": PLAYER, "target_id": GOBLIN,
        "weapon_ref": weapon_ref,
    }, rng)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _combat(
    runtime: Dnd2024Runtime, *, equip: list[str] | None = None,
    carrying: dict[str, int] | None = None, worn: list[str] | None = None,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"]
        if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Weapon State Hero"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [
        {"name": ref, "type": "weapon", "slot": "main_hand", "item_ref": ref}
        for ref in equip or []
    ] + [
        {"name": ref, "type": "wondrous", "slot": "accessory", "item_ref": ref}
        for ref in worn or []
    ]
    sheet["inventory"] = [
        {"name": ref, "item_ref": ref, "type": "gear", "qty": qty}
        for ref, qty in (carrying or {}).items()
    ]
    sheet["ruleset_character"]["attunement"] = {
        "refs": [*(equip or []), *(worn or [])],
    }
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        sheet, frozenset({"equipment"}),
    )
    instance = GameInstance(
        game_key=("test", "dnd2024-it25", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Weapon State Hero", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    enemy = {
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
    start = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([20, 1]))
    assert start["ok"] is True, start
    assert engine.apply_batch(instance, start["event_batch"])["applied"] is True
    return engine, instance


def _thief_combat(runtime: Dnd2024Runtime) -> tuple[Dnd2024CombatEngine, GameInstance]:
    from test_dnd2024_spellbook_items import _thief_sheet

    sheet = deepcopy(_thief_sheet(runtime, 13))
    sheet["equipment"] = [{
        "name": DAGGER, "type": "weapon", "slot": "main_hand", "item_ref": DAGGER,
    }]
    sheet["inventory"] = []
    sheet["ruleset_character"]["attunement"] = {"refs": [DAGGER]}
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        sheet, frozenset({"equipment"}),
    )
    instance = GameInstance(
        game_key=("test", "dnd2024-it25-umd", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Vex", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    enemy = {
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
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _patched_combat(
    runtime: Dnd2024Runtime, mutate,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    bundle = runtime.load_bundle("en")
    patched = _patched_item(bundle, DAGGER_ID, mutate)
    original = runtime.load_bundle

    def load(locale: str = ""):
        if str(locale or "").replace("_", "-") in {"en", ""}:
            return patched
        return original(locale)

    runtime.load_bundle = load  # type: ignore[method-assign]
    try:
        return _combat_with(runtime, DAGGER)
    finally:
        runtime.load_bundle = original  # type: ignore[method-assign]


def _end_hero_turns(
    engine: Dnd2024CombatEngine, instance: GameInstance, turns: int,
    *, start: int = 0,
) -> int:
    ended = 0
    counter = start
    while ended < turns:
        combat = ruleset_runtime.state(instance)["combat"]
        current = str(combat["economy"]["actor_id"])
        submitted = "gm" if current.startswith("enemy:") else current.split(":", 1)[1]
        resolved = engine.resolve_intent(instance, {
            "intent_id": f"end-turn-{counter}", "type": "end_turn",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": submitted, "actor_id": current,
        }, SequenceRng([]))
        assert resolved["ok"] is True, resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
        counter += 1
        if current == PLAYER:
            ended += 1
    return counter


def _add_second_dagger(instance: GameInstance) -> None:
    sheet = instance.get_character_sheet("gm")
    second = deepcopy(sheet["equipment"][0])
    second["instance_id"] = "inst-2"
    sheet["equipment"].append(second)
    canonical = sheet["ruleset_character"]
    canonical["equipment"]["items"].append({
        "instance_id": "inst-2", "item_ref": DAGGER, "slot": "main_hand",
    })
    state = deepcopy(canonical["equipment"]["item_state"][INSTANCE_ID])
    state["charges"]["current"] = 1
    canonical["equipment"]["item_state"]["inst-2"] = state


def _fresh_hero_turn(engine: Dnd2024CombatEngine, instance: GameInstance) -> None:
    """End the current hero turn and the enemy turn so the hero acts again."""

    ended_hero = False
    for attempt in range(8):
        combat = ruleset_runtime.state(instance)["combat"]
        current = str(combat["economy"]["actor_id"])
        if current == PLAYER and ended_hero:
            return
        submitted = "gm" if current.startswith("enemy:") else current.split(":", 1)[1]
        resolved = engine.resolve_intent(instance, {
            "intent_id": f"fresh-turn-{attempt}", "type": "end_turn",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": submitted, "actor_id": current,
        }, SequenceRng([]))
        assert resolved["ok"] is True, resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
        if current == PLAYER:
            ended_hero = True
    raise AssertionError("could not return to the hero's turn")


def _exploration_party(
    runtime: Dnd2024Runtime, *, equip: tuple[str, ...] = (DAGGER,),
    carrying: dict[str, int] | None = None,
) -> GameInstance:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"]
        if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Coat Hero"},
    )
    sheet["equipment"] = [
        {"name": ref, "item_ref": ref, "type": "weapon", "slot": "main_hand", "qty": 1}
        for ref in equip
    ]
    sheet["inventory"] = [
        {"name": ref, "item_ref": ref, "type": "gear", "qty": qty}
        for ref, qty in (carrying or {}).items()
    ]
    sheet.setdefault("ruleset_character", {}).setdefault(
        "equipment", {},
    )["item_refs"] = list(equip)
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        sheet, frozenset({"equipment"}),
    )
    instance = GameInstance(
        game_key=("test", "dnd2024-it25-exploration", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Coat Hero", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    return instance


def _exploration_dagger_instance(instance: GameInstance) -> str:
    rows = _state(instance)["equipment"]["items"]
    return next(
        str(row["instance_id"]) for row in rows
        if row.get("item_ref") == DAGGER
    )


def _explore(
    engine: Dnd2024ExplorationEngine, instance: GameInstance,
    *, item_ref: str = DAGGER, target: str | None = None,
    intent_id: str = "it25-explore",
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": intent_id, "type": "exploration.activate_item",
        "expected_version": int(
            ruleset_runtime.read_state(instance).get("version", 0) or 0
        ),
        "submitted_by": "gm", "actor_id": "player:gm", "item_ref": item_ref,
    }
    if target is not None:
        intent["target_id"] = target
    return engine.resolve_intent(instance, intent, SequenceRng([]))


def _explore_applied(
    engine: Dnd2024ExplorationEngine, instance: GameInstance, **kwargs: Any,
) -> list[dict[str, Any]]:
    resolved = _explore(engine, instance, **kwargs)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


# --------------------------------------------------------------------------
# 1. 数据、文案、计数
# --------------------------------------------------------------------------


def test_raw_dagger_of_venom_is_a_deterministic_weapon_state_item() -> None:
    assert _raw_item(DAGGER_ID) == EXPECTED_ITEM
    assert EXPECTED_RIDERS[DAGGER_ID] == EXPECTED_ITEM["weapon_riders"]


def test_dagger_locales_drop_guided_choice_and_describe_automation(runtime) -> None:
    en = _raw_locale("en", DAGGER_ID)["fields"]
    zh = _raw_locale("zh-CN", DAGGER_ID)["fields"]

    assert en["name"] == "Dagger of Venom"
    assert zh["name"] == "毒液匕首"
    assert "guided_choice" not in en
    assert "guided_choice" not in zh
    assert en["description"].startswith("Dagger of Venom: ")
    assert zh["description"].startswith("毒液匕首：")
    assert en["description"] != zh["description"]
    assert "by hand" not in en["description"]
    assert "手工" not in zh["description"]
    assert "1 minute" in en["description"]
    assert "DC 15 Constitution saving throw" in en["description"]
    assert "2d10 Poison" in en["description"]
    assert "1 分钟" in zh["description"]
    assert "DC 15 体质豁免" in zh["description"]
    assert "2d10 毒素" in zh["description"]

    en_item = runtime.load_bundle("en").get("item", DAGGER_ID)
    zh_item = runtime.load_bundle("zh-CN").get("item", DAGGER_ID)
    assert en_item["description"] == en["description"]
    assert zh_item["description"] == zh["description"]
    assert en_item["automation_level"] == "deterministic"
    assert "guided_choice" not in en_item


def test_bundles_validate_and_counts_after_it25(runtime, bundle) -> None:
    validate_item_declarations(runtime.load_bundle("en"))
    validate_item_declarations(runtime.load_bundle("zh-CN"))

    items = list(bundle.list("item"))
    magic = [item for item in items if item["rarity"] != "none"]
    tiers: dict[str, int] = {}
    for item in items:
        tiers[item["automation_level"]] = tiers.get(item["automation_level"], 0) + 1
    scoped = [
        item for item in items
        if str(item.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]

    assert len(items) == 362
    assert len(magic) == 247
    assert len(scoped) == 247
    assert tiers == {"deterministic": 156, "guided": 102, "reference": 104}
    assert len(I0B_IDS) == 93
    assert DAGGER_ID not in I0B_IDS


def test_weapon_state_vocabulary_is_pinned() -> None:
    assert "requires_state" in WEAPON_RIDER_KEYS
    assert "damage_on_success" in WEAPON_RIDER_SAVE_KEYS
    assert "1_minute" in WEAPON_RIDER_SAVE_DURATIONS
    assert WEAPON_STATE_ENDS_ON == {"hit", "drop", "stow"}
    assert WEAPON_STATE_SAVE_DAMAGE_ON_SUCCESS == {"none", "half"}
    assert WEAPON_STATE_NAME_RE.fullmatch("coated")
    assert WEAPON_STATE_NAME_RE.fullmatch("Coated") is None
    assert "weapon_state" in ACTIVATION_EFFECT_MODES
    assert "weapon_state" in SUPPORTED_ACTIVATION_MODES
    assert rider_save_world_minutes({"duration": "1_minute"}) == 1
    assert rider_save_world_minutes({"duration": "1_hour"}) == 60
    assert weapon_state_condition_code(DAGGER, STATE, INSTANCE_ID) == STATE_CODE
    assert weapon_state_condition_code(DAGGER, STATE) == "weapon_state_dagger_of_venom_coated"


# --------------------------------------------------------------------------
# 2. 声明校验
# --------------------------------------------------------------------------


def _dagger_copy(mutate) -> dict[str, Any]:
    item = deepcopy(_raw_item(DAGGER_ID))
    mutate(item)
    return item


def _validate_parts(item: dict[str, Any]) -> None:
    validate_activation_declaration(item)
    validate_weapon_riders_declaration(item, condition_ids={"poisoned"})


def test_weapon_state_declaration_accepts_valid_shapes() -> None:
    base = _dagger_copy(lambda item: None)
    _validate_parts(base)
    declaration = validate_activation_declaration(base)
    assert declaration["effect"] == {
        "mode": "weapon_state", "state": STATE,
        "duration_minutes": 1, "ends_on": ["hit"],
    }
    assert declaration["charge_cost"] == 1
    assert activation_requires_worn(declaration) is True

    def duration_only(item: dict[str, Any]) -> None:
        item["activation"]["effect"].pop("ends_on")

    _validate_parts(_dagger_copy(duration_only))

    def ends_only(item: dict[str, Any]) -> None:
        item["activation"]["effect"].pop("duration_minutes")

    _validate_parts(_dagger_copy(ends_only))
    normalised = validate_activation_declaration(_dagger_copy(ends_only))["effect"]
    assert normalised == {
        "mode": "weapon_state", "state": STATE, "ends_on": ["hit"],
    }

    def crit_gate(item: dict[str, Any]) -> None:
        row = item["weapon_riders"][0]
        row.pop("save")
        row["on"] = "crit"

    _validate_parts(_dagger_copy(crit_gate))

    for on_success in ("none", "half"):
        def set_half(item: dict[str, Any], value: str = on_success) -> None:
            item["weapon_riders"][0]["save"]["damage_on_success"] = value

        _validate_parts(_dagger_copy(set_half))


@pytest.mark.parametrize(("mutate", "match"), [
    (lambda item: item["activation"]["effect"].__setitem__("bogus", 1),
     "unknown activation.effect field"),
    (lambda item: item["activation"]["effect"].__setitem__("state", "Coated"),
     "must be a weapon state id"),
    (lambda item: item["activation"]["effect"].__setitem__("state", ""),
     "must be a weapon state id"),
    (lambda item: item["activation"]["effect"].__setitem__("state", "coa-ted"),
     "must be a weapon state id"),
    (lambda item: item["activation"]["effect"].__setitem__("state", 7),
     "must be a weapon state id"),
    (lambda item: item["activation"]["effect"].pop("state"),
     "must be a weapon state id"),
    (lambda item: item["activation"]["effect"].__setitem__("duration_minutes", 0),
     "duration_minutes must be a positive integer"),
    (lambda item: item["activation"]["effect"].__setitem__("duration_minutes", True),
     "duration_minutes must be a positive integer"),
    (lambda item: item["activation"]["effect"].__setitem__("duration_minutes", "1"),
     "duration_minutes must be a positive integer"),
    (lambda item: item["activation"]["effect"].__setitem__("ends_on", []),
     "ends_on must list hit, drop or stow"),
    (lambda item: item["activation"]["effect"].__setitem__("ends_on", ["attack_roll"]),
     "ends_on must list hit, drop or stow"),
    (lambda item: item["activation"]["effect"].__setitem__("ends_on", ["sheathe"]),
     "ends_on must list hit, drop or stow"),
    (lambda item: item["activation"]["effect"].__setitem__("ends_on", "hit"),
     "ends_on must list hit, drop or stow"),
    (lambda item: (
        item["activation"]["effect"].pop("duration_minutes"),
        item["activation"]["effect"].pop("ends_on"),
    ),
     "must declare duration_minutes or ends_on"),
    (lambda item: item["activation"].__setitem__("target", "ally"),
     "weapon_state requires target self"),
    (lambda item: item.__setitem__("item_type", "wondrous"),
     "only allowed on a weapon"),
    (lambda item: item.__setitem__("consumable", True),
     "not allowed on a consumable item"),
])
def test_malformed_weapon_state_effects_fail_closed(mutate, match: str) -> None:
    item = _dagger_copy(mutate)
    with pytest.raises(ItemActivationError, match=match):
        validate_activation_declaration(item)


@pytest.mark.parametrize(("mutate", "match"), [
    (lambda item: item["weapon_riders"][0].__setitem__("requires_state", "Coated"),
     "requires_state must be a weapon state id"),
    (lambda item: item["weapon_riders"][0].__setitem__("requires_state", 7),
     "requires_state must be a weapon state id"),
    (lambda item: item["weapon_riders"][0].__setitem__("requires_state", "other"),
     "names a state this item does not declare"),
    (lambda item: item.__setitem__(
        "activation",
        {"cost": "bonus_action", "target": "self", "charge_cost": 1,
         "effect": {"mode": "condition", "condition": "poisoned", "duration_minutes": 1}},
     ),
     "names a state this item does not declare"),
    (lambda item: item.pop("activation"),
     "names a state this item does not declare"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__("damage_on_success", "full"),
     "damage_on_success is invalid"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__("damage_on_success", True),
     "damage_on_success is invalid"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__("damage_on_success", 1),
     "damage_on_success is invalid"),
    (lambda item: item["weapon_riders"][0]["save"].__setitem__("duration", "2_minute"),
     "save.duration is invalid"),
    (lambda item: (
        item["weapon_riders"][0].pop("save"),
        item["weapon_riders"][0].__setitem__("charge_cost", {"min": 1, "max": 1}),
    ),
     "requires_state is not allowed with charge_cost"),
])
def test_malformed_gate_and_save_fields_fail_closed(mutate, match: str) -> None:
    item = _dagger_copy(mutate)
    with pytest.raises(ItemActivationError, match=match):
        validate_weapon_riders_declaration(item, condition_ids={"poisoned"})


# --------------------------------------------------------------------------
# 3. 战斗激活
# --------------------------------------------------------------------------


def test_combat_activation_spends_charge_and_paints_addressed_state(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    assert _charges(instance) == 1

    events = _activate(engine, instance)

    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.action.spent",
        "dnd2024.item.charge_spent", "condition.applied",
        "dnd2024.item.activated",
    ]
    spent_action = events[1]
    assert spent_action["resource"] == "bonus_action"
    assert spent_action["amount"] == 1
    spent_charge = events[2]
    assert spent_charge["item_ref"] == DAGGER
    assert spent_charge["instance_id"] == INSTANCE_ID
    assert spent_charge["amount"] == 1
    applied = events[3]
    assert list(applied) == EXPECTED_STATE_EVENT_KEYS
    assert applied == {
        "type": "condition.applied",
        "target_id": PLAYER,
        "condition": STATE_CODE,
        "duration": "one_minute",
        "turns_remaining": 10,
        "duration_minutes": 1,
        "expires_at_minute": 1,
        "ends_on": ["hit"],
        "weapon_state": STATE,
        "item_ref": DAGGER,
        "instance_id": INSTANCE_ID,
        "weapon_ref": WEAPON_REF,
        "source_actor_id": PLAYER,
    }
    activated = events[4]
    assert activated["item_ref"] == DAGGER
    assert activated["target_id"] == PLAYER
    assert activated["cost"] == "bonus_action"

    assert _charges(instance) == 0
    meta = _conditions(instance)[STATE_CODE]
    assert meta["weapon_state"] == STATE
    assert meta["weapon_ref"] == WEAPON_REF
    assert meta["duration"] == "one_minute"
    assert meta["turns_remaining"] == 10
    assert meta["expires_at_minute"] == 1
    assert meta["ends_on"] == ["hit"]


def test_weapon_coating_survives_combat_end_until_world_expiry(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    instance.world_state = {"clock": {"day": 1, "minute": 0}}
    _activate(engine, instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "it25-end-with-coated-weapon", "type": "combat.end",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert _conditions(instance)[STATE_CODE]["expires_at_minute"] == 1


def test_activation_refused_when_no_charges_remain(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    assert _charges(instance) == 0

    # The next use must be a later turn (bonus action refreshed) so the refusal
    # is the empty charge pool, not the spent Bonus Action.
    _fresh_hero_turn(engine, instance)
    resolved = _activate_raw(engine, instance, intent_id="it25-coat-again")
    assert resolved["ok"] is False
    assert "charge" in str(resolved.get("error") or "")
    assert _conditions(instance)[STATE_CODE]["turns_remaining"] == 9


def test_activation_requires_the_dagger_to_be_worn(runtime) -> None:
    engine, instance = _combat(runtime, equip=[], carrying={DAGGER: 1})
    resolved = _activate_raw(engine, instance)
    assert resolved["ok"] is False
    assert "item must be worn to activate" in str(resolved.get("error") or "")
    assert STATE_CODE not in _conditions(instance)


def test_activation_refuses_any_target_other_than_its_user(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    resolved = _activate_raw(engine, instance, target=GOBLIN)
    assert resolved["ok"] is False
    assert "this item can only target its user" in str(resolved.get("error") or "")
    assert _charges(instance) == 1
    assert STATE_CODE not in _conditions(instance)


def test_use_magic_device_waives_the_coating_charge(runtime) -> None:
    engine, instance = _thief_combat(runtime)
    events = _activate(engine, instance, rng=SequenceRng([6]))

    rolled = _of_type(events, "dnd2024.item.charge_roll")
    assert len(rolled) == 1
    assert rolled[0]["declared"] == 1
    assert rolled[0]["roll"] == 6
    assert rolled[0]["threshold"] == 6
    assert rolled[0]["waived"] is True
    assert _of_type(events, "dnd2024.item.charge_spent") == []
    assert _charges(instance) == 1
    assert STATE_CODE in _conditions(instance)


# --------------------------------------------------------------------------
# 4. 探索激活与双时钟到期
# --------------------------------------------------------------------------


def test_exploration_activation_paints_the_same_weapon_state(runtime) -> None:
    instance = _exploration_party(runtime)
    dagger_instance = _exploration_dagger_instance(instance)
    code = weapon_state_condition_code(DAGGER, STATE, dagger_instance)
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")

    events = _explore_applied(engine, instance)

    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.item.charge_spent",
        "condition.applied", "dnd2024.item.activated",
    ]
    spent = events[1]
    assert spent["item_ref"] == DAGGER
    assert spent["instance_id"] == dagger_instance
    applied = events[2]
    assert applied["target_id"] == "player:gm"
    assert applied["condition"] == code
    assert applied["weapon_state"] == STATE
    assert applied["weapon_ref"] == f"{DAGGER}@{dagger_instance}"
    assert applied["duration"] == "one_minute"
    assert applied["turns_remaining"] == 10
    assert applied["expires_at_minute"] == 1
    assert applied["ends_on"] == ["hit"]
    assert code in _conditions(instance)
    assert _charges(instance, dagger_instance) == 0


def test_exploration_world_clock_expiry_boundary(runtime) -> None:
    instance = _exploration_party(runtime, carrying={POTION: 2})
    dagger_instance = _exploration_dagger_instance(instance)
    code = weapon_state_condition_code(DAGGER, STATE, dagger_instance)
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")
    _explore_applied(engine, instance, intent_id="it25-coat")

    instance.world_state = {"clock": {"day": 1, "minute": 0}}
    kept = _explore_applied(
        engine, instance, item_ref=POTION, target="player:gm",
        intent_id="it25-potion-0",
    )
    assert not [e for e in kept if e["type"] == "condition.removed"]
    assert code in _conditions(instance)

    instance.world_state = {"clock": {"day": 1, "minute": 1}}
    expired = _explore_applied(
        engine, instance, item_ref=POTION, target="player:gm",
        intent_id="it25-potion-1",
    )
    assert [event["type"] for event in expired][:2] == [
        "intent.submitted", "condition.removed",
    ]
    removed = expired[1]
    assert removed["target_id"] == "player:gm"
    assert removed["condition"] == code
    assert removed["reason"] == "duration expired"
    assert code not in _conditions(instance)


def test_weapon_state_expires_after_ten_holder_turns(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)

    counter = _end_hero_turns(engine, instance, 9)
    assert _conditions(instance)[STATE_CODE]["turns_remaining"] == 1

    _end_hero_turns(engine, instance, 1, start=counter)
    assert STATE_CODE not in _conditions(instance)


# --------------------------------------------------------------------------
# 5. 门控与豁免门控伤害
# --------------------------------------------------------------------------


def test_uncoated_dagger_deals_only_main_damage(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    rng = SequenceRng([15, 3])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    hp = _hp_events(events)
    assert len(hp) == 1
    assert hp[0]["damage_type"] == "piercing"
    assert "feature_id" not in hp[0]
    assert not [
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "saving_throw"
    ]
    assert not _of_type(events, "condition.applied")


def test_coated_hit_failed_save_deals_poison_and_consumes_the_state(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    rng = SequenceRng([15, 3, 1, 4, 4])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    main = [
        event for event in _hp_events(events)
        if event.get("damage_type") == "piercing"
    ]
    assert len(main) == 1
    # The deferred consumption marker never reaches the wire damage event.
    assert "weapon_state_consumed" not in main[0]
    removal = next(
        event for event in _of_type(events, "condition.removed")
        if event["condition"] == STATE_CODE
    )
    assert removal == {
        "type": "condition.removed",
        "target_id": PLAYER,
        "condition": STATE_CODE,
        "reason": "weapon state hit",
    }
    check = _saving_throw(events)
    assert check["actor_id"] == GOBLIN
    assert check["source_actor_id"] == PLAYER
    assert check["ability"] == "con"
    assert check["target"] == 15
    assert check["total"] == 1
    assert check["success"] is False

    poison = _poison_events(events)
    assert len(poison) == 1
    assert poison[0]["damage_type"] == "poison"
    assert poison[0]["rolls"] == [4, 4]
    assert poison[0]["amount"] == 8
    assert poison[0]["delta"] == -8
    assert poison[0]["critical"] is False
    assert poison[0]["owner_ref"] == DAGGER
    assert poison[0]["source_actor_id"] == PLAYER

    applied = next(
        event for event in _of_type(events, "condition.applied")
        if event["condition"] == "poisoned"
    )
    assert applied["target_id"] == GOBLIN
    assert applied["source_rider"] == "weapon_rider"
    assert applied["feature_id"] == DAGGER
    assert applied["duration"] == "one_minute"
    assert applied["expires_at_minute"] == 1
    assert applied["turns_remaining"] == 10
    assert list(applied) == [
        "type", "target_id", "condition", "source_actor_id", "source_rider",
        "feature_id", "duration", "expires_at_minute", "turns_remaining",
    ]

    order = [events.index(row) for row in (main[0], removal, check, poison[0], applied)]
    assert order == sorted(order)

    assert STATE_CODE not in _conditions(instance)
    enemy = ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]
    assert "poisoned" in enemy["conditions"]


def test_coated_hit_successful_save_takes_no_poison_and_no_condition(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    rng = SequenceRng([15, 3, 20])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    assert len(_hp_events(events)) == 1
    assert _poison_events(events) == []
    assert not _of_type(events, "condition.applied")
    check = _saving_throw(events)
    assert check["success"] is True
    assert any(
        event["type"] == "condition.removed" and event["condition"] == STATE_CODE
        for event in events
    )
    assert STATE_CODE not in _conditions(instance)


def test_critical_coated_hit_does_not_double_the_poison_dice(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    rng = SequenceRng([20, 3, 4, 1, 5, 5])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    attack_check = next(
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "attack"
    )
    assert attack_check["natural"] == 20
    assert attack_check["critical"] is True
    main = next(
        event for event in _hp_events(events)
        if event.get("damage_type") == "piercing"
    )
    # 暴击翻倍的是攻击本身的伤害骰（1d4 → 2d4）……
    assert main["rolls"] == [3, 4]
    # ……独立豁免触发的毒素伤害保持 2d10，不随暴击翻倍。
    poison = _poison_events(events)
    assert len(poison) == 1
    assert poison[0]["critical"] is False
    assert poison[0]["rolls"] == [5, 5]
    assert poison[0]["amount"] == 10
    assert STATE_CODE not in _conditions(instance)


def test_critical_hit_with_half_on_success_halves_two_dice_not_four(runtime) -> None:
    def mutate(item: dict[str, Any]) -> None:
        item["weapon_riders"][0]["save"]["damage_on_success"] = "half"

    engine, instance = _patched_combat(runtime, mutate)
    _activate(engine, instance)
    rng = SequenceRng([20, 3, 4, 15, 5, 6])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    attack_check = next(
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "attack"
    )
    assert attack_check["critical"] is True
    poison = _poison_events(events)
    assert len(poison) == 1
    assert poison[0]["critical"] is False
    assert poison[0]["rolls"] == [5, 6]
    assert poison[0]["amount"] == 5
    assert _saving_throw(events)["success"] is True
    assert not _of_type(events, "condition.applied")
    assert STATE_CODE not in _conditions(instance)


def test_poison_resistance_halves_only_the_gated_damage(runtime) -> None:
    engine, instance = _combat_with(
        runtime, DAGGER, resist_damage_types=["poison"],
    )
    _activate(engine, instance)
    events = _attack(engine, instance, SequenceRng([15, 3, 1, 4, 4]))

    poison = _poison_events(events)[0]
    assert poison["rolls"] == [4, 4]
    assert poison["resisted"] is True
    assert poison["resistance"] == "statblock:resist"
    assert poison["amount"] == 4
    assert poison["delta"] == -4
    main = next(
        event for event in _hp_events(events)
        if event.get("damage_type") == "piercing"
    )
    assert main["amount"] > 0
    assert "resisted" not in main


def test_poison_damage_immunity_zeroes_the_gated_damage(runtime) -> None:
    engine, instance = _combat_with(
        runtime, DAGGER, immune_damage_types=["poison"],
    )
    _activate(engine, instance)
    events = _attack(engine, instance, SequenceRng([15, 3, 1, 4, 4]))

    assert _saving_throw(events)["success"] is False
    poison = _poison_events(events)
    assert len(poison) == 1
    assert poison[0]["rolls"] == [4, 4]
    assert poison[0]["amount"] == 0
    assert poison[0]["delta"] == 0
    assert poison[0]["resisted"] is True
    assert poison[0]["resistance"] == "statblock:immune"
    # 毒伤免疫不等于中毒状态免疫：失败的豁免仍落 poisoned。
    applied = [
        event for event in _of_type(events, "condition.applied")
        if event["condition"] == "poisoned"
    ]
    assert len(applied) == 1


def test_poison_immunity_blocks_only_the_condition_not_the_damage(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER, worn_refs=[PERIAPT])
    combat = ruleset_runtime.state(instance)["combat"]
    target = deepcopy(engine._actor_view(instance, combat, PLAYER))
    # 只保留“免疫 poisoned 条件”这一半（别处另测过毒伤抗/免）：本用例要证明
    # 条件被 blocker 拦下时，豁免失败的 2d10 伤害本身不受影响。
    target["worn"]["immunity"].pop("poison", None)
    target["worn"]["resistance"].pop("poison", None)
    damage_event = {"weapon_rider_saves": [{
        "owner": DAGGER,
        "save": {
            "ability": "con", "dc": 15,
            "condition": "poisoned", "duration": "1_minute",
        },
        "damage": {
            "dice": "2d10", "damage_type": "poison", "on_success": "none",
        },
    }]}

    events, damage = engine._weapon_rider_save_events(
        instance, combat, GOBLIN, target, damage_event,
        SequenceRng([1, 5, 5]), events=[],
    )

    assert damage == 10
    check = _saving_throw(events)
    assert check["success"] is False
    assert check["blocked_condition"] == "poisoned"
    assert check["blocked_by_feature"]["feature_id"] == PERIAPT
    assert not _of_type(events, "condition.applied")
    poison = [e for e in _hp_events(events) if e.get("feature_id") == "weapon_rider"]
    assert len(poison) == 1
    assert poison[0]["amount"] == 10
    assert poison[0]["rolls"] == [5, 5]


def test_damage_on_success_half_rolls_a_fresh_halved_pool(runtime) -> None:
    def mutate(item: dict[str, Any]) -> None:
        item["weapon_riders"][0]["save"]["damage_on_success"] = "half"

    engine, instance = _patched_combat(runtime, mutate)
    _activate(engine, instance)
    rng = SequenceRng([15, 3, 15, 5, 6])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    poison = _poison_events(events)
    assert len(poison) == 1
    assert poison[0]["rolls"] == [5, 6]
    assert poison[0]["amount"] == 5
    assert not _of_type(events, "condition.applied")
    assert STATE_CODE not in _conditions(instance)


def test_damage_on_success_half_still_deals_full_damage_on_failure(runtime) -> None:
    def mutate(item: dict[str, Any]) -> None:
        item["weapon_riders"][0]["save"]["damage_on_success"] = "half"

    engine, instance = _patched_combat(runtime, mutate)
    _activate(engine, instance)
    rng = SequenceRng([15, 3, 1, 5, 6])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    poison = _poison_events(events)[0]
    assert poison["rolls"] == [5, 6]
    assert poison["amount"] == 11
    assert any(e["condition"] == "poisoned" for e in _of_type(events, "condition.applied"))


def test_uncanny_dodge_does_not_scale_the_gated_damage(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    combat = ruleset_runtime.state(instance)["combat"]
    target = engine._actor_view(instance, combat, GOBLIN)
    damage_event = {"weapon_rider_saves": [{
        "owner": DAGGER,
        "save": {
            "ability": "con", "dc": 15,
            "condition": "poisoned", "duration": "1_minute",
        },
        "damage": {
            "dice": "2d10", "damage_type": "poison", "on_success": "none",
        },
    }]}

    events, damage = engine._hit_tail_events(
        instance, combat, PLAYER, target, damage_event,
        SequenceRng([1, 5, 5]), multiplier=0.5,
    )

    # 直觉闪避只减半“这次攻击的伤害”；豁免门控的 2d10 来自独立豁免，
    # 即使攻击路径带着 multiplier=0.5 也不缩放。
    assert damage == 10
    poison = [e for e in _hp_events(events) if e.get("feature_id") == "weapon_rider"]
    assert poison[0]["amount"] == 10
    assert poison[0]["delta"] == -10
    assert poison[0]["rolls"] == [5, 5]


def test_gated_poison_damage_can_defeat_the_target(runtime) -> None:
    # 主伤害 7 把 8 HP 的目标打到 1，豁免失败的毒素 8 才是致命的那一下。
    engine, instance = _combat_with(runtime, DAGGER, hp=8)
    _activate(engine, instance)
    events = _attack(engine, instance, SequenceRng([15, 3, 1, 4, 4]))

    main = next(
        event for event in _hp_events(events)
        if event.get("damage_type") == "piercing"
    )
    poison = _poison_events(events)
    assert main["amount"] == 7
    assert poison[0]["amount"] == 8
    ended = _of_type(events, "dnd2024.combat.ended")
    assert [event["reason"] for event in ended] == ["victory"]
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 0


def test_gated_poison_damage_counts_toward_the_concentration_dc(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    canonical = _state(instance)
    canonical["resources"]["hp"] = 50
    canonical.setdefault("spellcasting", {}).setdefault("class", {})[
        "concentration"
    ] = {"spell_ref": "spell:bless"}
    combat = ruleset_runtime.state(instance)["combat"]
    target = engine._actor_view(instance, combat, PLAYER)
    damage_event = {
        "type": "resource.changed", "resource": "hp", "target_id": PLAYER,
        "delta": -8, "amount": 8, "damage_type": "piercing",
        "critical": False, "rolls": [8], "source_actor_id": GOBLIN,
        "weapon_rider_saves": [{
            "owner": DAGGER,
            "save": {
                "ability": "con", "dc": 15,
                "condition": "poisoned", "duration": "1_minute",
            },
            "damage": {
                "dice": "2d10", "damage_type": "poison",
                "on_success": "none",
            },
        }],
    }
    rng = SequenceRng([1, 7, 7, 15])

    events = engine._resolve_committed_hit(
        instance, combat, GOBLIN, target, damage_event, 8, rng,
    )

    assert rng.values == []
    poison = [
        event for event in _hp_events(events)
        if event.get("feature_id") == "weapon_rider"
    ]
    assert poison[0]["amount"] == 14
    concentration = next(
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "concentration"
    )
    # 一次命中一个专注 DC：主伤害 8 + 豁免门控毒素 14 = 22 → DC 11
    # （只算主伤害会是 DC 10）。
    assert concentration["target"] == 11
    assert concentration["success"] is True


# --------------------------------------------------------------------------
# 6. 状态消耗边界
# --------------------------------------------------------------------------


def test_a_miss_keeps_the_weapon_state(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    rng = SequenceRng([1])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    assert _hp_events(events) == []
    assert not _of_type(events, "condition.removed")
    assert not _of_type(events, "condition.applied")
    assert STATE_CODE in _conditions(instance)

    # The retained state still fires on the next landed hit.
    _fresh_hero_turn(engine, instance)
    events = _attack(engine, instance, SequenceRng([15, 3, 1, 4, 4]))
    assert _poison_events(events)[0]["amount"] == 8
    assert STATE_CODE not in _conditions(instance)


def test_a_parry_that_turns_the_hit_into_a_miss_keeps_the_state(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["goblin-1"]["reactions"] = [
        {"id": "parry", "kind": "ac_bonus", "bonus": 30},
    ]
    combat["enemies"]["goblin-1"]["armor_class"] = 1

    rng = SequenceRng([15, 3])
    _attack(engine, instance, rng)
    assert rng.values == []
    pending = [
        row for row in ruleset_runtime.state(instance)["combat"]["pending_decisions"]
        if row.get("kind") == "hit_reaction_spell"
    ]
    assert len(pending) == 1
    decision = pending[0]
    assert decision["damage_event"]["weapon_state_consumed"] == [STATE_CODE]

    resolved = engine.resolve_intent(instance, {
        "intent_id": "it25-parry", "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": decision["assigned_to"],
        "decision_id": decision["decision_id"], "option": "parry",
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    parry_events = resolved["event_batch"]["events"]

    assert not _of_type(parry_events, "condition.removed")
    assert not [
        event for event in _of_type(parry_events, "check.resolved")
        if event.get("kind") == "saving_throw"
    ]
    assert STATE_CODE in _conditions(instance)
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 100


@pytest.mark.parametrize("save_succeeds", [False, True])
def test_deflect_to_zero_still_consumes_the_coated_state(save_succeeds: bool) -> None:
    from test_dnd2024_damage_reactions import (
        _deflect_choice,
        _deflect_decision,
        _instance,
        _second_goblin,
        goblin,
    )

    engine, instance, _sheet = _instance(
        level=3, focus=3, enemy=[goblin(), _second_goblin()],
    )
    combat = ruleset_runtime.state(instance)["combat"]
    decision = _deflect_decision({
        "weapon_state_consumed": [STATE_CODE],
        "weapon_rider_saves": [{
            "owner": DAGGER,
            "save": {
                "ability": "con", "dc": 15,
                "condition": "poisoned", "duration": "1_minute",
            },
            "damage": {
                "dice": "2d10", "damage_type": "poison",
                "on_success": "none",
            },
        }],
    })
    rng = SequenceRng([10, 20] if save_succeeds else [10, 1, 4, 4])

    events = engine._damage_reduction_events(
        instance, combat, decision, _deflect_choice(), [], rng,
    )

    assert rng.values == []
    reduced = next(
        event for event in events
        if event["type"] == "dnd2024.damage.reduced"
    )
    assert reduced["final_amount"] == 0
    removals = [
        event for event in events
        if event["type"] == "condition.removed"
        and event["condition"] == STATE_CODE
    ]
    assert removals == [{
        "type": "condition.removed",
        "target_id": "enemy:goblin-1",
        "condition": STATE_CODE,
        "reason": "weapon state hit",
    }]
    # 主伤害被拨挡归零仍是一次命中：豁免照掷、毒素伤害照落，状态只消耗一次。
    poison = [
        event for event in events
        if event.get("type") == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("feature_id") == "weapon_rider"
    ]
    redirects = [
        event for event in events
        if event["type"] == "dnd2024.decision.pending"
        and event.get("options") == ["redirect", "decline"]
    ]
    if save_succeeds:
        assert poison == []
        assert len(redirects) == 1
    else:
        assert redirects == []
        assert len(poison) == 1
        assert poison[0]["damage_type"] == "poison"
        assert poison[0]["rolls"] == [4, 4]


def test_public_projection_hides_the_consumption_marker(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["goblin-1"]["reactions"] = [
        {"id": "parry", "kind": "ac_bonus", "bonus": 30},
    ]
    combat["enemies"]["goblin-1"]["armor_class"] = 1
    _attack(engine, instance, SequenceRng([15, 3]))
    decision = next(
        row for row in ruleset_runtime.state(instance)["combat"]["pending_decisions"]
        if row.get("kind") == "hit_reaction_spell"
    )
    assert decision["damage_event"]["weapon_state_consumed"] == [STATE_CODE]

    projected = public_pending_decisions(
        [decision], viewer_id=decision["assigned_to"], viewer_is_gm=False,
    )
    assert len(projected) == 1
    public_damage = projected[0]["damage_event"]
    assert "weapon_state_consumed" not in public_damage
    assert public_damage["amount"] > 0 and public_damage["type"] == "resource.changed"


def test_a_second_dagger_instance_neither_reads_nor_consumes_the_first_state(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    _add_second_dagger(instance)

    events = _attack(
        engine, instance, SequenceRng([15, 3]),
        weapon_ref=f"{DAGGER}@inst-2",
    )
    assert _poison_events(events) == []
    assert not _of_type(events, "condition.removed")
    assert STATE_CODE in _conditions(instance)
    assert _charges(instance, "inst-2") == 1

    _fresh_hero_turn(engine, instance)
    events = _attack(
        engine, instance, SequenceRng([15, 3, 1, 4, 4]), weapon_ref=WEAPON_REF,
    )
    assert _poison_events(events)[0]["amount"] == 8
    assert STATE_CODE not in _conditions(instance)


def test_a_consumed_state_does_not_fire_on_the_next_hit(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    _activate(engine, instance)
    first = _attack(engine, instance, SequenceRng([15, 3, 1, 4, 4]))
    assert _poison_events(first)
    assert STATE_CODE not in _conditions(instance)

    _fresh_hero_turn(engine, instance)
    rng = SequenceRng([15, 3])
    second = _attack(engine, instance, rng)
    assert rng.values == []
    assert len(_hp_events(second)) == 1
    assert _poison_events(second) == []
    assert not [
        event for event in _of_type(second, "check.resolved")
        if event.get("kind") == "saving_throw"
    ]


def test_weapon_state_readers_fail_closed_and_respect_ends_on() -> None:
    weapon = {"weapon_ref": WEAPON_REF}
    conditions = {
        "a": {"weapon_state": "coated", "weapon_ref": WEAPON_REF, "ends_on": ["hit"]},
        "b": {"weapon_state": "oiled", "weapon_ref": WEAPON_REF, "ends_on": ["combat"]},
        "c": {"weapon_state": "coated", "weapon_ref": f"{DAGGER}@inst-2", "ends_on": ["hit"]},
        "d": {"weapon_state": "coated", "weapon_ref": DAGGER, "ends_on": ["hit"]},
        "e": {"weapon_state": "coated", "weapon_ref": WEAPON_REF},
        "f": "garbage",
    }
    assert weapon_states_consumed(conditions, weapon) == ["a"]
    assert weapon_state_active(conditions, weapon, "coated") is True
    assert weapon_state_active(
        conditions, {"weapon_ref": f"{DAGGER}@inst-2"}, "coated",
    ) is True
    assert weapon_state_active(
        conditions, {"weapon_ref": "item:other@inst-1"}, "coated",
    ) is False
    assert weapon_state_active(conditions, weapon, "") is False
    assert weapon_state_active(conditions, {}, "coated") is False
    assert weapon_state_active(None, weapon, "coated") is False
    addressed = {
        "item_ref": WEAPON_REF, "weapon_ref": WEAPON_REF,
        "instance_id": INSTANCE_ID,
    }
    assert weapon_states_consumed(conditions, addressed) == ["a"]
    assert weapon_state_active(conditions, addressed, "coated") is True
    assert weapon_states_consumed(None, weapon) == []
    assert weapon_states_consumed(conditions, {}) == []


# --------------------------------------------------------------------------
# 7. 激活效果工厂与动作坞
# --------------------------------------------------------------------------


def test_weapon_state_event_factory_supports_each_ending_mode() -> None:
    base = _dagger_copy(lambda item: None)
    ends_only = deepcopy(base)
    ends_only["activation"]["effect"].pop("duration_minutes")
    event = activation_effect_events(
        validate_activation_declaration(ends_only),
        item_ref=DAGGER, target_id=PLAYER, source_actor_id=PLAYER,
        target={}, rng=SequenceRng([]), now_minute=5, instance_id=INSTANCE_ID,
    )[0]
    assert event["condition"] == STATE_CODE
    assert event["ends_on"] == ["hit"]
    assert event["weapon_ref"] == WEAPON_REF
    assert "duration_minutes" not in event
    assert "expires_at_minute" not in event
    assert "turns_remaining" not in event
    assert "duration" not in event

    duration_only = deepcopy(base)
    duration_only["activation"]["effect"].pop("ends_on")
    duration_only["activation"]["effect"]["duration_minutes"] = 2
    event = activation_effect_events(
        validate_activation_declaration(duration_only),
        item_ref=DAGGER, target_id=PLAYER, source_actor_id=PLAYER,
        target={}, rng=SequenceRng([]), now_minute=5, instance_id=INSTANCE_ID,
    )[0]
    assert event["duration_minutes"] == 2
    assert event["expires_at_minute"] == 7
    assert "ends_on" not in event
    # Longer than one minute: not turn-scoped.
    assert "turns_remaining" not in event
    assert "duration" not in event


def test_dock_offers_the_coating_row_only_with_a_charge(runtime) -> None:
    engine, instance = _combat_with(runtime, DAGGER)
    dock = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    )
    row = next(item for item in dock["items"] if item["item_ref"] == DAGGER)
    assert row == {
        "item_ref": DAGGER,
        "instance_id": INSTANCE_ID,
        "item_target": WEAPON_REF,
        "name": "Dagger of Venom",
        "cost": "bonus_action",
        "target": "self",
    }

    _state(instance)["equipment"]["item_state"][INSTANCE_ID]["charges"]["current"] = 0
    empty = next(
        (action for action in engine.available_intents(instance, "gm")
         if action["type"] == "activate_item"),
        None,
    )
    assert empty is None or all(
        item["item_ref"] != DAGGER for item in empty["items"]
    )

    engine2, instance2 = _combat_with(runtime, DAGGER)
    instance2.get_character_sheet("gm")["equipment"][0]["qty"] = 2
    _state(instance2)["equipment"]["items"][0]["qty"] = 2
    stacked = next(
        (action for action in engine2.available_intents(instance2, "gm")
         if action["type"] == "activate_item"),
        None,
    )
    assert stacked is None or all(
        item["item_ref"] != DAGGER for item in stacked["items"]
    )
