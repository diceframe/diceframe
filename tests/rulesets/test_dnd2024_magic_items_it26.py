"""IT-26：Flame Tongue（#80）——开关式武器状态 + 光照事实 + 脱手即灭。

IT-25 的 ``weapon_state`` 只支持「限时 + 命中消耗」；IT-26 补齐一件「无充能、
附赠动作开关、直到熄灭 / 丢下 / 收起」的武器：

* ``activation.effect.mode = "weapon_state"`` 加可选光照事实
  （``bright_light_radius`` / ``dim_light_beyond``，随状态一起消失、只报不判）；
* ``activation.deactivate`` 扩到 ``weapon_state``（按实例寻址的
  ``activation_condition_is_active``），动作坞在已点亮时给 deactivate 行；
* ``ends_on`` 扩 ``drop`` / ``stow``：脱手由战斗 / 探索两条意图前清扫
  （``weapon_states_shed``，reason ``weapon dropped or stowed``）与战斗内
  ``weapon_swap.stow``（``weapon_swap_events``，reason ``weapon stowed``）结束；
* ``weapon_riders`` 沿用 IT-25 的 ``requires_state`` 门控：命中 +2d6 火焰，命中
  不消耗状态。

首件 ``flame_tongue`` 落盘为 deterministic；计数 362 / 247 / 247，deterministic
156，guided 102 / reference 104 / I0-B 93 不变，武器目录 68。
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
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.hands import weapon_swap_events
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    activation_condition_is_active,
    activation_requires_worn,
    build_item_deactivation_events,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.weapon_riders import (
    WEAPON_STATE_ENDS_ON,
    WEAPON_STATE_SHED_ENDS_ON,
    validate_weapon_riders_declaration,
    weapon_state_condition_code,
    weapon_state_held_refs,
    weapon_states_shed,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_magic_items_i0b import I0B_IDS  # noqa: E402
from test_dnd2024_magic_items_it20 import (  # noqa: E402
    EXPECTED_RIDERS,
    GOBLIN,
    PLAYER,
    SequenceRng,
)

FLAME = "item:flame_tongue"
FLAME_ID = "flame_tongue"
STATE = "lit"
POTION = "item:potion_of_healing"
SHORTSWORD = "item:shortsword"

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
    "id": FLAME_ID,
    "source_ref": "dmg-2024:treasure:flame-tongue",
    "srd_scope": "srd-5.2.1:p223:magic-item:80",
    "automation_level": "deterministic",
    "item_type": "weapon",
    "damage": "1d8",
    "activation": {
        "cost": "bonus_action",
        "target": "self",
        "effect": {
            "mode": "weapon_state",
            "state": STATE,
            "ends_on": ["drop", "stow"],
            "bright_light_radius": 40,
            "dim_light_beyond": 40,
        },
        "deactivate": {"cost": "bonus_action"},
    },
    "weapon_riders": [
        {
            "on": "hit",
            "dice": "2d6",
            "damage_type": "fire",
            "requires_state": STATE,
        },
    ],
    "rarity": "rare",
    "requires_attunement": True,
}

EXPECTED_EVENT_KEYS = [
    "type", "target_id", "condition", "ends_on", "weapon_state",
    "item_ref", "instance_id", "weapon_ref", "bright_light_radius",
    "dim_light_beyond", "source_actor_id",
]

_ATTACK_COUNTER = itertools.count(1)
_TURN_COUNTER = itertools.count(1)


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


def _refs(instance: GameInstance, item_ref: str = FLAME) -> tuple[str, str]:
    """The equipped instance id and its addressed ref for ``item_ref``."""

    rows = _state(instance)["equipment"]["items"]
    row = next(row for row in rows if row.get("item_ref") == item_ref)
    instance_id = str(row.get("instance_id") or "")
    return instance_id, f"{item_ref}@{instance_id}"


def _state_code(instance: GameInstance) -> str:
    instance_id, _ref = _refs(instance)
    return weapon_state_condition_code(FLAME, STATE, instance_id)


def _of_type(events: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [event for event in events if event["type"] == kind]


def _hp_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp"
    ]


def _fire_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        event for event in _hp_events(events)
        if event.get("feature_id") == "weapon_rider"
    ]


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


def _reconcile(runtime: Dnd2024Runtime, sheet: dict[str, Any]) -> None:
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        sheet, frozenset({"equipment"}),
    )


def _combat(
    runtime: Dnd2024Runtime, *, equip: tuple[str, ...] = (FLAME,),
    carrying: dict[str, int] | None = None, attuned: bool = True,
    resist_damage_types: list[str] | None = None,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"]
        if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Flame Tongue Hero"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [
        {"name": ref, "type": "weapon", "slot": "main_hand", "item_ref": ref}
        for ref in equip
    ]
    sheet["inventory"] = [
        {"name": ref, "item_ref": ref, "type": "gear", "qty": qty}
        for ref, qty in (carrying or {}).items()
    ]
    sheet["ruleset_character"]["attunement"] = {
        "refs": list(equip) if attuned else [],
    }
    _reconcile(runtime, sheet)
    instance = GameInstance(
        game_key=("test", "dnd2024-it26", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Flame Tongue Hero", "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    enemy = _goblin_payload()
    if resist_damage_types is not None:
        enemy["resist_damage_types"] = list(resist_damage_types)
    start = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([20, 1]))
    assert start["ok"] is True, start
    assert engine.apply_batch(instance, start["event_batch"])["applied"] is True
    return engine, instance


def _activate_raw(
    engine: Dnd2024CombatEngine, instance: GameInstance, *,
    intent_id: str = "it26-light", item_ref: str = FLAME,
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
    *, weapon_ref: str | None = None, weapon_swap: dict[str, Any] | None = None,
    intent_id: str | None = None,
) -> list[dict[str, Any]]:
    if weapon_ref is None:
        _instance_id, weapon_ref = _refs(instance)
    intent: dict[str, Any] = {
        "intent_id": intent_id or f"it26-attack-{next(_ATTACK_COUNTER)}",
        "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": PLAYER, "target_id": GOBLIN,
        "weapon_ref": weapon_ref,
    }
    if weapon_swap is not None:
        intent["weapon_swap"] = weapon_swap
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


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
            "intent_id": f"fresh-turn-{next(_TURN_COUNTER)}", "type": "end_turn",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": submitted, "actor_id": current,
        }, SequenceRng([]))
        assert resolved["ok"] is True, resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
        if current == PLAYER:
            ended_hero = True
    raise AssertionError("could not return to the hero's turn")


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


def _end_combat(engine: Dnd2024CombatEngine, instance: GameInstance) -> None:
    version = int(ruleset_runtime.state(instance)["version"])
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"it26-end-combat-{version}",
        "type": "combat.end", "expected_version": version,
        "submitted_by": "gm",
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _exploration_party(
    runtime: Dnd2024Runtime, *, equip: tuple[str, ...] = (FLAME,),
    carrying: dict[str, int] | None = None, attuned: bool = True,
) -> GameInstance:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"]
        if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Flame Tongue Scout"},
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
    sheet["ruleset_character"].setdefault("attunement", {})[
        "refs"
    ] = list(equip) if attuned else []
    _reconcile(runtime, sheet)
    instance = GameInstance(
        game_key=("test", "dnd2024-it26-exploration", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Flame Tongue Scout", "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    return instance


def _explore(
    engine: Dnd2024ExplorationEngine, instance: GameInstance,
    *, item_ref: str = FLAME, target: str | None = None,
    intent_id: str = "it26-explore",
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


def _exploration_dock(engine: Dnd2024ExplorationEngine, instance: GameInstance) -> list[dict[str, Any]]:
    offered = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "exploration.activate_item"
    )
    return [row for row in offered["items"] if row["item_ref"] == FLAME]


def _flame_copy(mutate) -> dict[str, Any]:
    item = deepcopy(EXPECTED_ITEM)
    mutate(item)
    return item


def _first_error(item: dict[str, Any]) -> str:
    for validate in (
        lambda: validate_activation_declaration(item),
        lambda: validate_weapon_riders_declaration(item),
    ):
        try:
            validate()
        except ItemActivationError as exc:
            return str(exc)
    return ""


# --------------------------------------------------------------------------
# 1. 数据、文案、计数
# --------------------------------------------------------------------------


def test_raw_flame_tongue_is_a_deterministic_weapon_state_item() -> None:
    raw = _raw_item(FLAME_ID)
    assert raw == EXPECTED_ITEM
    assert "guided_choice" not in raw
    assert EXPECTED_RIDERS[FLAME_ID] == raw["weapon_riders"]


def test_flame_tongue_weapon_profile_inherits_longsword(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    assert len(catalog.weapons) == 68
    profile = catalog.weapons[FLAME_ID]
    assert profile["base_weapon"] == "longsword"
    assert profile["damage"] == "1d8"
    assert profile["damage_two_handed"] == "1d10"
    assert profile["damage_type"] == "slashing"
    assert profile["mastery"] == "sap"
    assert profile["two_handed"] is False


def test_flame_tongue_locales_describe_automation(runtime) -> None:
    en = _raw_locale("en", FLAME_ID)["fields"]
    zh = _raw_locale("zh-CN", FLAME_ID)["fields"]

    assert en["name"] == "Flame Tongue"
    assert zh["name"] == "焰舌"
    assert "guided_choice" not in en
    assert "guided_choice" not in zh
    assert en["description"].startswith("Flame Tongue: ")
    assert zh["description"].startswith("焰舌：")
    assert en["description"] != zh["description"]
    assert "by hand" not in en["description"]
    assert "手工" not in zh["description"]
    assert "2d6 Fire" in en["description"]
    assert "40-foot radius" in en["description"]
    assert "Bright Light" in en["description"]
    assert "Dim Light" in en["description"]
    assert "drop, stow, or sheathe" in en["description"]
    assert "2d6 火焰" in zh["description"]
    assert "40 尺" in zh["description"]
    assert "明亮光照" in zh["description"]
    assert "微光光照" in zh["description"]
    assert "放下、收起或入鞘" in zh["description"]

    en_item = runtime.load_bundle("en").get("item", FLAME_ID)
    zh_item = runtime.load_bundle("zh-CN").get("item", FLAME_ID)
    assert en_item["description"] == en["description"]
    assert zh_item["description"] == zh["description"]
    assert en_item["automation_level"] == "deterministic"
    assert "guided_choice" not in en_item


def test_bundles_validate_and_counts_after_it26(runtime, bundle) -> None:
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
    assert FLAME_ID not in I0B_IDS


# --------------------------------------------------------------------------
# 2. 词表与声明校验
# --------------------------------------------------------------------------


def test_flame_tongue_vocabulary_is_pinned() -> None:
    assert WEAPON_STATE_ENDS_ON == {"hit", "drop", "stow"}
    assert WEAPON_STATE_SHED_ENDS_ON == {"drop", "stow"}
    assert weapon_state_condition_code(FLAME, STATE, "inst-1") == (
        "weapon_state_flame_tongue_lit@inst-1"
    )


def test_flame_tongue_declaration_accepts_valid_shapes() -> None:
    base = _flame_copy(lambda item: None)
    declaration = validate_activation_declaration(base)
    assert declaration["effect"] == {
        "mode": "weapon_state",
        "state": STATE,
        "ends_on": ["drop", "stow"],
        "bright_light_radius": 40,
        "dim_light_beyond": 40,
    }
    assert declaration["deactivate"] == {"cost": "bonus_action"}
    assert declaration["charge_cost"] is None
    assert activation_requires_worn(declaration) is True
    validate_weapon_riders_declaration(base)
    assert _first_error(base) == ""

    def bright_only(item: dict[str, Any]) -> None:
        item["activation"]["effect"].pop("dim_light_beyond")

    _first_error(_flame_copy(bright_only))
    bright_only_item = _flame_copy(bright_only)
    assert validate_activation_declaration(bright_only_item)["effect"] == {
        "mode": "weapon_state", "state": STATE,
        "ends_on": ["drop", "stow"], "bright_light_radius": 40,
    }

    def no_light(item: dict[str, Any]) -> None:
        item["activation"]["effect"].pop("bright_light_radius")
        item["activation"]["effect"].pop("dim_light_beyond")

    assert validate_activation_declaration(_flame_copy(no_light))["effect"] == {
        "mode": "weapon_state", "state": STATE, "ends_on": ["drop", "stow"],
    }

    def action_deactivate(item: dict[str, Any]) -> None:
        item["activation"]["deactivate"]["cost"] = "action"

    assert validate_activation_declaration(
        _flame_copy(action_deactivate),
    )["deactivate"] == {"cost": "action"}

    for ends in (["hit"], ["stow"], ["drop", "stow", "hit"]):
        def set_ends(item: dict[str, Any], value: list[str] = ends) -> None:
            item["activation"]["effect"]["ends_on"] = list(value)

        item = _flame_copy(set_ends)
        normalised = validate_activation_declaration(item)["effect"]
        assert normalised["ends_on"] == list(dict.fromkeys(ends))
        validate_weapon_riders_declaration(item)


@pytest.mark.parametrize(("mutate", "match"), [
    (lambda item: item["activation"]["effect"].__setitem__("ends_on", []),
     "ends_on must list hit, drop or stow"),
    (lambda item: item["activation"]["effect"].__setitem__("ends_on", ["sheathe"]),
     "ends_on must list hit, drop or stow"),
    (lambda item: item["activation"]["effect"].__setitem__("ends_on", ["attack_roll"]),
     "ends_on must list hit, drop or stow"),
    (lambda item: item["activation"]["effect"].__setitem__("ends_on", "stow"),
     "ends_on must list hit, drop or stow"),
    (lambda item: item["activation"]["effect"].__setitem__("bright_light_radius", 0),
     "bright_light_radius must be a positive integer"),
    (lambda item: item["activation"]["effect"].__setitem__("bright_light_radius", -1),
     "bright_light_radius must be a positive integer"),
    (lambda item: item["activation"]["effect"].__setitem__("bright_light_radius", True),
     "bright_light_radius must be a positive integer"),
    (lambda item: item["activation"]["effect"].__setitem__("bright_light_radius", "40"),
     "bright_light_radius must be a positive integer"),
    (lambda item: item["activation"]["effect"].__setitem__("bright_light_radius", 121),
     "bright_light_radius must be at most 120"),
    (lambda item: item["activation"]["effect"].__setitem__("dim_light_beyond", 0),
     "dim_light_beyond must be a positive integer"),
    (lambda item: item["activation"]["effect"].__setitem__("dim_light_beyond", 121),
     "dim_light_beyond must be at most 120"),
    (lambda item: item["activation"]["effect"].__setitem__("dim_light_beyond", False),
     "dim_light_beyond must be a positive integer"),
    (lambda item: item["activation"]["effect"].pop("bright_light_radius"),
     "dim_light_beyond requires bright_light_radius"),
    (lambda item: item["activation"]["effect"].__setitem__("state", "Lit"),
     "must be a weapon state id"),
    (lambda item: item["activation"]["effect"].__setitem__("state", ""),
     "must be a weapon state id"),
    (lambda item: item["activation"]["deactivate"].__setitem__("cost", "reaction"),
     "activation.deactivate.cost must be action or bonus_action"),
    (lambda item: item["activation"]["deactivate"].__setitem__("target", "self"),
     "unknown activation.deactivate field"),
    (lambda item: item["activation"].__setitem__("target", "ally"),
     "activation.deactivate requires target self"),
    (lambda item: item.__setitem__(
        "weapon_riders",
        [{"on": "hit", "dice": "2d6", "damage_type": "fire", "requires_state": "burning"}],
    ), "requires_state names a state this item does not declare"),
    (lambda item: item.__setitem__(
        "weapon_riders",
        [{"on": "hit", "dice": "2d6", "damage_type": "fire", "requires_state": "Lit"}],
    ), "requires_state must be a weapon state id"),
    (lambda item: (
        item.pop("activation"),
        item.__setitem__("weapon_riders", [
            {"on": "hit", "dice": "2d6", "damage_type": "fire", "requires_state": "lit"},
        ]),
    ), "requires_state names a state this item does not declare"),
])
def test_malformed_flame_tongue_declarations_fail_closed(mutate, match: str) -> None:
    assert match in _first_error(_flame_copy(mutate))


def test_deactivate_gate_rejects_other_activation_modes() -> None:
    def healing_with_deactivate(item: dict[str, Any]) -> None:
        item["activation"]["effect"] = {"mode": "healing", "healing": "1d4"}
        item["weapon_riders"] = [
            {"on": "hit", "dice": "2d6", "damage_type": "fire"},
        ]

    error = _first_error(_flame_copy(healing_with_deactivate))
    assert "activation.deactivate requires a condition or weapon_state effect" in error


# --------------------------------------------------------------------------
# 3. 纯读者、停用判定、事件工厂
# --------------------------------------------------------------------------


def test_weapon_state_held_refs_and_shed_readers() -> None:
    addressed, bases = weapon_state_held_refs([
        {"item_ref": FLAME, "instance_id": "inst-1"},
        {"base_item_ref": "shortsword"},
        {"item_ref": "item:dagger@inst-9"},
        {"item_ref": ""},
        "garbage",
    ])
    assert addressed == frozenset({
        "item:flame_tongue@inst-1", "item:shortsword", "item:dagger",
    })
    assert bases == frozenset({FLAME, "item:shortsword", "item:dagger"})
    assert weapon_state_held_refs(None) == (frozenset(), frozenset())
    assert weapon_state_held_refs({"not": "a list"}) == (frozenset(), frozenset())

    conditions = {
        "live": {
            "weapon_state": STATE, "weapon_ref": "item:flame_tongue@inst-1",
            "ends_on": ["drop", "stow"],
        },
        "gone": {
            "weapon_state": STATE, "weapon_ref": "item:flame_tongue@inst-2",
            "ends_on": ["drop"],
        },
        "hit_only": {
            "weapon_state": "coated", "weapon_ref": "item:flame_tongue@inst-1",
            "ends_on": ["hit"],
        },
        "timed_gone": {
            "weapon_state": STATE, "weapon_ref": "item:flame_tongue@inst-2",
            "ends_on": ["stow"], "duration_minutes": 1,
        },
        "empty_ref": {"weapon_state": STATE, "weapon_ref": "", "ends_on": ["stow"]},
        "bare_ref": {
            "weapon_state": STATE, "weapon_ref": FLAME, "ends_on": ["drop"],
        },
        "no_state": {"weapon_ref": "item:any", "ends_on": ["drop"]},
        "bad_ends": {"weapon_state": STATE, "weapon_ref": "item:any", "ends_on": "drop"},
        "garbage": "garbage",
        "bare_gone": {
            "weapon_state": STATE, "weapon_ref": "item:other", "ends_on": ["drop"],
        },
    }
    equipment = [{"item_ref": FLAME, "instance_id": "inst-1"}]
    assert weapon_states_shed(conditions, equipment) == {
        "bare_gone": "weapon dropped or stowed",
        "empty_ref": "weapon dropped or stowed",
        "gone": "weapon dropped or stowed",
        "timed_gone": "weapon dropped or stowed",
    }
    assert weapon_states_shed(conditions, []) == {
        "bare_gone": "weapon dropped or stowed",
        "bare_ref": "weapon dropped or stowed",
        "empty_ref": "weapon dropped or stowed",
        "gone": "weapon dropped or stowed",
        "live": "weapon dropped or stowed",
        "timed_gone": "weapon dropped or stowed",
    }
    assert weapon_states_shed(None, equipment) == {}


def test_weapon_swap_events_stow_sheds_only_the_stowed_addressed_state() -> None:
    actor = {
        "actor_id": PLAYER,
        "conditions": {
            "weapon_state_flame_tongue_lit@inst-1": {
                "weapon_state": STATE,
                "weapon_ref": "item:flame_tongue@inst-1",
                "ends_on": ["drop", "stow"],
            },
            "weapon_state_flame_tongue_lit@inst-2": {
                "weapon_state": STATE,
                "weapon_ref": "item:flame_tongue@inst-2",
                "ends_on": ["drop", "stow"],
            },
            "weapon_state_dagger_of_venom_coated@inst-9": {
                "weapon_state": "coated",
                "weapon_ref": "item:dagger_of_venom@inst-9",
                "ends_on": ["hit"],
            },
            "garbage": "garbage",
        },
    }
    stowed = weapon_swap_events(
        actor,
        {"left": None, "right": "item:flame_tongue@inst-1"},
        {"left": None, "right": None},
    )
    assert stowed == [
        {
            "type": "dnd2024.weapon.swapped", "actor_id": PLAYER,
            "left": None, "right": None,
        },
        {
            "type": "condition.removed", "target_id": PLAYER,
            "condition": "weapon_state_flame_tongue_lit@inst-1",
            "reason": "weapon stowed",
        },
    ]

    drawn = weapon_swap_events(
        actor,
        {"left": None, "right": None},
        {"left": None, "right": "item:flame_tongue@inst-1"},
    )
    assert drawn == [{
        "type": "dnd2024.weapon.swapped", "actor_id": PLAYER,
        "left": None, "right": "item:flame_tongue@inst-1",
    }]

    other = weapon_swap_events(
        actor,
        {"left": None, "right": "item:shortsword@inst-3"},
        {"left": None, "right": None},
    )
    assert other == [{
        "type": "dnd2024.weapon.swapped", "actor_id": PLAYER,
        "left": None, "right": None,
    }]

    hit_only = {
        "actor_id": PLAYER,
        "conditions": {
            "weapon_state_dagger_of_venom_coated@inst-9": {
                "weapon_state": "coated",
                "weapon_ref": "item:dagger_of_venom@inst-9",
                "ends_on": ["hit"],
            },
        },
    }
    assert weapon_swap_events(
        hit_only,
        {"left": None, "right": "item:dagger_of_venom@inst-9"},
        {"left": None, "right": None},
    ) == [{
        "type": "dnd2024.weapon.swapped", "actor_id": PLAYER,
        "left": None, "right": None,
    }]


def test_activation_condition_is_active_resolves_addressed_weapon_state() -> None:
    declaration = validate_activation_declaration(_flame_copy(lambda item: None))
    instance_id, weapon_ref = "inst-1", "item:flame_tongue@inst-1"
    code = "weapon_state_flame_tongue_lit@inst-1"
    conditions = {
        code: {"weapon_state": STATE, "weapon_ref": weapon_ref, "item_ref": FLAME},
    }
    assert activation_condition_is_active(
        conditions, FLAME, declaration, instance_id=instance_id,
    ) == code
    assert activation_condition_is_active(conditions, FLAME, declaration) == ""
    assert activation_condition_is_active(
        conditions, FLAME, declaration, instance_id="inst-2",
    ) == ""
    assert activation_condition_is_active(
        {code: {"weapon_state": STATE, "weapon_ref": weapon_ref, "item_ref": "item:other"}},
        FLAME, declaration, instance_id=instance_id,
    ) == ""
    assert activation_condition_is_active(
        {code: {"weapon_state": STATE, "weapon_ref": "item:flame_tongue@inst-2",
                "item_ref": FLAME}},
        FLAME, declaration, instance_id=instance_id,
    ) == ""
    assert activation_condition_is_active(None, FLAME, declaration) == ""
    assert activation_condition_is_active(
        conditions, FLAME, {"effect": {"mode": "healing", "healing": "1d4"}},
    ) == ""

    # The condition path is unchanged and still ignores instance ids.
    ring = {"effect": {"mode": "condition", "condition": "invisible"}}
    assert activation_condition_is_active(
        {"invisible": {"item_ref": "item:ring_of_invisibility"}},
        "item:ring_of_invisibility", ring,
    ) == "invisible"
    assert activation_condition_is_active(
        {"invisible": {"item_ref": "item:other"}},
        "item:ring_of_invisibility", ring,
    ) == ""


def test_weapon_state_event_factory_writes_light_keys_in_order() -> None:
    declaration = validate_activation_declaration(_flame_copy(lambda item: None))
    event = activation_effect_events(
        declaration, item_ref=FLAME, target_id=PLAYER, source_actor_id=PLAYER,
        target={}, rng=SequenceRng([]), now_minute=3, instance_id="inst-1",
    )[0]
    assert list(event) == EXPECTED_EVENT_KEYS
    assert event == {
        "type": "condition.applied",
        "target_id": PLAYER,
        "condition": "weapon_state_flame_tongue_lit@inst-1",
        "ends_on": ["drop", "stow"],
        "weapon_state": STATE,
        "item_ref": FLAME,
        "instance_id": "inst-1",
        "weapon_ref": "item:flame_tongue@inst-1",
        "bright_light_radius": 40,
        "dim_light_beyond": 40,
        "source_actor_id": PLAYER,
    }
    for forbidden in ("duration", "turns_remaining", "duration_minutes", "expires_at_minute"):
        assert forbidden not in event

    def no_light(item: dict[str, Any]) -> None:
        item["activation"]["effect"].pop("bright_light_radius")
        item["activation"]["effect"].pop("dim_light_beyond")

    dark = activation_effect_events(
        validate_activation_declaration(_flame_copy(no_light)),
        item_ref=FLAME, target_id=PLAYER, source_actor_id=PLAYER,
        target={}, rng=SequenceRng([]), now_minute=3, instance_id="inst-1",
    )[0]
    assert list(dark) == [
        "type", "target_id", "condition", "ends_on", "weapon_state",
        "item_ref", "instance_id", "weapon_ref", "source_actor_id",
    ]


def test_build_item_deactivation_events_ends_only_the_addressed_state() -> None:
    declaration = validate_activation_declaration(_flame_copy(lambda item: None))
    code = "weapon_state_flame_tongue_lit@inst-1"
    actor = {
        "conditions": {
            code: {
                "weapon_state": STATE,
                "weapon_ref": "item:flame_tongue@inst-1",
                "item_ref": FLAME,
            },
        },
    }
    events = build_item_deactivation_events(
        actor=actor, item_ref=FLAME, instance_id="inst-1",
        declaration=declaration, actor_id=PLAYER,
    )
    assert events == [
        {
            "type": "dnd2024.action.spent", "actor_id": PLAYER,
            "resource": "bonus_action", "amount": 1,
        },
        {
            "type": "condition.removed", "target_id": PLAYER,
            "condition": code, "reason": "item deactivated",
        },
        {
            "type": "dnd2024.item.activated", "actor_id": PLAYER,
            "item_ref": FLAME, "instance_id": "inst-1",
            "target_id": PLAYER, "cost": "bonus_action",
        },
    ]
    assert build_item_deactivation_events(
        actor=actor, item_ref=FLAME, instance_id="inst-2",
        declaration=declaration, actor_id=PLAYER,
    ) is None
    assert build_item_deactivation_events(
        actor={"conditions": {}}, item_ref=FLAME, instance_id="inst-1",
        declaration=declaration, actor_id=PLAYER,
    ) is None


# --------------------------------------------------------------------------
# 4. 战斗点燃、熄灭与动作坞
# --------------------------------------------------------------------------


def test_combat_activation_lights_flames_with_light_facts(runtime) -> None:
    engine, instance = _combat(runtime)
    instance_id, weapon_ref = _refs(instance)
    code = _state_code(instance)

    events = _activate(engine, instance)

    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.action.spent",
        "condition.applied", "dnd2024.item.activated",
    ]
    assert _of_type(events, "dnd2024.item.charge_roll") == []
    assert _of_type(events, "dnd2024.item.charge_spent") == []
    spent = events[1]
    assert spent["resource"] == "bonus_action" and spent["amount"] == 1
    applied = events[2]
    assert list(applied) == EXPECTED_EVENT_KEYS
    assert applied == {
        "type": "condition.applied",
        "target_id": PLAYER,
        "condition": code,
        "ends_on": ["drop", "stow"],
        "weapon_state": STATE,
        "item_ref": FLAME,
        "instance_id": instance_id,
        "weapon_ref": weapon_ref,
        "bright_light_radius": 40,
        "dim_light_beyond": 40,
        "source_actor_id": PLAYER,
    }
    for forbidden in ("duration", "turns_remaining", "duration_minutes", "expires_at_minute"):
        assert forbidden not in applied
    activated = events[3]
    assert activated["item_ref"] == FLAME
    assert activated["instance_id"] == instance_id
    assert activated["target_id"] == PLAYER
    assert activated["cost"] == "bonus_action"

    meta = _conditions(instance)[code]
    assert meta["weapon_state"] == STATE
    assert meta["weapon_ref"] == weapon_ref
    assert meta["item_ref"] == FLAME
    assert meta["ends_on"] == ["drop", "stow"]
    assert meta["bright_light_radius"] == 40
    assert meta["dim_light_beyond"] == 40
    assert "duration" not in meta
    assert "expires_at_minute" not in meta


def test_lighting_requires_the_weapon_to_be_worn(runtime) -> None:
    engine, instance = _combat(runtime, equip=(), carrying={FLAME: 1}, attuned=False)
    sheet = instance.get_character_sheet("gm")
    inventory_id = next(
        str(row["instance_id"]) for row in sheet["inventory"]
        if row.get("item_ref") == FLAME
    )
    # Attuned to the carried copy: the refusal must be the worn gate, not attunement.
    sheet["ruleset_character"]["attunement"]["refs"] = [f"{FLAME}@{inventory_id}"]
    resolved = _activate_raw(engine, instance)
    assert resolved["ok"] is False
    assert "item must be worn to activate" in str(resolved.get("error") or "")
    assert not _conditions(instance)


def test_lighting_requires_attunement(runtime) -> None:
    engine, instance = _combat(runtime, attuned=False)
    resolved = _activate_raw(engine, instance)
    assert resolved["ok"] is False
    assert "item requires attunement" in str(resolved.get("error") or "")
    assert not _conditions(instance)


def test_lighting_refuses_any_target_other_than_its_user(runtime) -> None:
    engine, instance = _combat(runtime)
    resolved = _activate_raw(engine, instance, target=GOBLIN)
    assert resolved["ok"] is False
    assert "this item can only target its user" in str(resolved.get("error") or "")
    assert not _conditions(instance)


def test_spent_bonus_action_blocks_a_second_ignition(runtime) -> None:
    engine, instance = _combat(runtime)
    code = _state_code(instance)
    _activate(engine, instance)
    resolved = _activate_raw(engine, instance, intent_id="it26-light-again")
    assert resolved["ok"] is False
    assert "the bonus action has already been spent" in str(resolved.get("error") or "")
    assert code in _conditions(instance)


def test_extinguish_uses_deactivate_and_relights_next_turn(runtime) -> None:
    engine, instance = _combat(runtime)
    instance_id, _ref = _refs(instance)
    code = _state_code(instance)
    _activate(engine, instance)
    assert code in _conditions(instance)
    _fresh_hero_turn(engine, instance)

    events = _activate(engine, instance, intent_id="it26-douse")

    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.action.spent",
        "condition.removed", "dnd2024.item.activated",
    ]
    assert _of_type(events, "dnd2024.item.charge_roll") == []
    assert _of_type(events, "dnd2024.item.charge_spent") == []
    assert events[1]["resource"] == "bonus_action"
    assert events[2] == {
        "type": "condition.removed",
        "target_id": PLAYER,
        "condition": code,
        "reason": "item deactivated",
    }
    assert events[3] == {
        "type": "dnd2024.item.activated",
        "actor_id": PLAYER,
        "item_ref": FLAME,
        "instance_id": instance_id,
        "target_id": PLAYER,
        "cost": "bonus_action",
    }
    assert code not in _conditions(instance)

    _fresh_hero_turn(engine, instance)
    again = _activate(engine, instance, intent_id="it26-relight")
    applied = next(event for event in again if event["type"] == "condition.applied")
    assert applied["condition"] == code
    assert applied["bright_light_radius"] == 40
    assert applied["dim_light_beyond"] == 40
    assert code in _conditions(instance)


def test_combat_dock_switches_to_deactivate_while_ablaze(runtime) -> None:
    engine, instance = _combat(runtime)
    instance_id, weapon_ref = _refs(instance)
    dock = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    )
    row = next(item for item in dock["items"] if item["item_ref"] == FLAME)
    assert row == {
        "item_ref": FLAME,
        "instance_id": instance_id,
        "item_target": weapon_ref,
        "name": "Flame Tongue",
        "cost": "bonus_action",
        "target": "self",
    }

    _activate(engine, instance)
    spent_dock = next(
        (action for action in engine.available_intents(instance, "gm")
         if action["type"] == "activate_item"),
        None,
    )
    assert spent_dock is None or all(
        item["item_ref"] != FLAME for item in spent_dock["items"]
    )

    _fresh_hero_turn(engine, instance)
    lit_dock = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    )
    lit_row = next(item for item in lit_dock["items"] if item["item_ref"] == FLAME)
    assert lit_row == {
        "item_ref": FLAME,
        "instance_id": instance_id,
        "item_target": weapon_ref,
        "name": "Flame Tongue",
        "cost": "bonus_action",
        "target": "self",
        "action": "deactivate",
    }


# --------------------------------------------------------------------------
# 5. 探索激活、熄灭与脱手
# --------------------------------------------------------------------------


def test_exploration_light_uses_no_action_and_can_be_extinguished(runtime) -> None:
    instance = _exploration_party(runtime)
    instance_id, weapon_ref = _refs(instance)
    code = weapon_state_condition_code(FLAME, STATE, instance_id)
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")

    before = _exploration_dock(engine, instance)
    assert before == [{
        "item_ref": FLAME,
        "instance_id": instance_id,
        "item_target": weapon_ref,
        "name": "Flame Tongue",
        "cost": "bonus_action",
        "target": "self",
    }]

    events = _explore_applied(engine, instance, intent_id="it26-explore-light")

    assert [event["type"] for event in events] == [
        "intent.submitted", "condition.applied", "dnd2024.item.activated",
    ]
    applied = events[1]
    assert applied["target_id"] == "player:gm"
    assert applied["condition"] == code
    assert applied["weapon_state"] == STATE
    assert applied["weapon_ref"] == weapon_ref
    assert applied["ends_on"] == ["drop", "stow"]
    assert applied["bright_light_radius"] == 40
    assert applied["dim_light_beyond"] == 40
    assert "duration" not in applied
    assert code in _conditions(instance)

    lit = _exploration_dock(engine, instance)
    assert lit == [{
        "item_ref": FLAME,
        "instance_id": instance_id,
        "item_target": weapon_ref,
        "name": "Flame Tongue",
        "cost": "bonus_action",
        "target": "self",
        "action": "deactivate",
    }]

    doused = _explore_applied(engine, instance, intent_id="it26-explore-douse")
    assert [event["type"] for event in doused] == [
        "intent.submitted", "condition.removed", "dnd2024.item.activated",
    ]
    assert doused[1] == {
        "type": "condition.removed",
        "target_id": "player:gm",
        "condition": code,
        "reason": "item deactivated",
    }
    assert doused[2] == {
        "type": "dnd2024.item.activated",
        "actor_id": "player:gm",
        "item_ref": FLAME,
        "instance_id": instance_id,
        "target_id": "player:gm",
        "cost": "bonus_action",
    }
    assert code not in _conditions(instance)


def test_exploration_light_requires_worn_and_attuned(runtime) -> None:
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")
    unworn = _exploration_party(runtime, equip=(), carrying={FLAME: 1}, attuned=False)
    sheet = unworn.get_character_sheet("gm")
    inventory_id = next(
        str(row["instance_id"]) for row in sheet["inventory"]
        if row.get("item_ref") == FLAME
    )
    sheet["ruleset_character"]["attunement"]["refs"] = [f"{FLAME}@{inventory_id}"]
    resolved = _explore(engine, unworn)
    assert resolved["ok"] is False
    assert "item must be worn to activate" in str(resolved.get("error") or "")

    unattuned = _exploration_party(runtime, attuned=False)
    resolved = _explore(engine, unattuned)
    assert resolved["ok"] is False
    assert "item requires attunement" in str(resolved.get("error") or "")


def test_world_clock_never_expires_the_flames(runtime) -> None:
    instance = _exploration_party(runtime, carrying={POTION: 1})
    code = _state_code(instance)
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")
    _explore_applied(engine, instance, intent_id="it26-clock-light")

    instance.world_state = {"clock": {"day": 1, "minute": 600}}
    later = _explore_applied(
        engine, instance, item_ref=POTION, target="player:gm",
        intent_id="it26-potion-later",
    )
    assert not _of_type(later, "condition.removed")
    assert code in _conditions(instance)


def test_removing_the_weapon_from_the_equipped_list_sheds_the_flames(runtime) -> None:
    instance = _exploration_party(runtime, carrying={POTION: 2})
    code = _state_code(instance)
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")
    _explore_applied(engine, instance, intent_id="it26-shed-light")
    assert code in _conditions(instance)

    still_worn = _explore_applied(
        engine, instance, item_ref=POTION, target="player:gm",
        intent_id="it26-potion-still-worn",
    )
    assert not _of_type(still_worn, "condition.removed")
    assert code in _conditions(instance)

    live = instance.get_character_sheet("gm")
    live["equipment"] = []
    live["inventory"].append({
        "name": FLAME, "item_ref": FLAME, "type": "gear", "qty": 1,
    })
    _reconcile(runtime, live)

    after = _explore_applied(
        engine, instance, item_ref=POTION, target="player:gm",
        intent_id="it26-potion-after-shed",
    )
    assert [event["type"] for event in after][:2] == [
        "intent.submitted", "condition.removed",
    ]
    assert after[1] == {
        "type": "condition.removed",
        "target_id": "player:gm",
        "condition": code,
        "reason": "weapon dropped or stowed",
    }
    assert code not in _conditions(instance)


# --------------------------------------------------------------------------
# 6. 命中附伤
# --------------------------------------------------------------------------


def test_unlit_flame_tongue_deals_only_main_damage(runtime) -> None:
    engine, instance = _combat(runtime)
    rng = SequenceRng([15, 4])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    hp = _hp_events(events)
    assert len(hp) == 1
    assert hp[0]["damage_type"] == "slashing"
    assert "feature_id" not in hp[0]
    assert _fire_events(events) == []
    assert _of_type(events, "condition.removed") == []


def test_lit_flame_tongue_adds_2d6_fire_and_keeps_the_flames(runtime) -> None:
    engine, instance = _combat(runtime)
    code = _state_code(instance)
    _activate(engine, instance)

    rng = SequenceRng([15, 4, 3, 3])
    events = _attack(engine, instance, rng)

    assert rng.values == []
    fire = _fire_events(events)
    assert len(fire) == 1
    rider = fire[0]
    assert rider["amount"] == 6 and rider["rolls"] == [3, 3]
    assert rider["damage_type"] == "fire"
    assert rider["critical"] is False
    assert rider["owner_ref"] == FLAME
    assert rider["source_actor_id"] == PLAYER
    assert "resisted" not in rider
    main = next(
        event for event in _hp_events(events)
        if event.get("damage_type") == "slashing"
    )
    assert main["amount"] > 0
    assert _of_type(events, "condition.removed") == []
    assert code in _conditions(instance)

    _fresh_hero_turn(engine, instance)
    second = _attack(engine, instance, SequenceRng([15, 4, 4, 4]))
    assert _fire_events(second)[0]["amount"] == 8
    assert _fire_events(second)[0]["rolls"] == [4, 4]
    assert code in _conditions(instance)


def test_critical_lit_hit_doubles_the_fire_dice(runtime) -> None:
    engine, instance = _combat(runtime)
    _activate(engine, instance)

    events = _attack(engine, instance, SequenceRng([20, 4, 4, 3, 3, 3, 3]))

    rider = _fire_events(events)[0]
    assert rider["critical"] is True
    assert rider["rolls"] == [3, 3, 3, 3]
    assert rider["amount"] == 12


def test_fire_resistance_halves_only_the_fire_damage(runtime) -> None:
    engine, instance = _combat(runtime, resist_damage_types=["fire"])
    _activate(engine, instance)

    events = _attack(engine, instance, SequenceRng([15, 4, 3, 3]))

    fire = _fire_events(events)[0]
    assert fire["rolls"] == [3, 3]
    assert fire["resisted"] is True
    assert fire["resistance"] == "statblock:resist"
    assert fire["amount"] == 3
    assert fire["delta"] == -3
    main = next(
        event for event in _hp_events(events)
        if event.get("damage_type") == "slashing"
    )
    assert main["amount"] > 0
    assert "resisted" not in main


def test_a_second_flame_tongue_instance_neither_reads_nor_sheds_the_first_state(
    runtime,
) -> None:
    engine, instance = _combat(runtime)
    code = _state_code(instance)
    _activate(engine, instance)

    sheet = instance.get_character_sheet("gm")
    second = deepcopy(sheet["equipment"][0])
    second["instance_id"] = "inst-2"
    sheet["equipment"].append(second)
    canonical = _state(instance)
    canonical["equipment"]["items"].append({
        "instance_id": "inst-2", "item_ref": FLAME, "slot": "main_hand",
    })
    second_ref = f"{FLAME}@inst-2"

    _fresh_hero_turn(engine, instance)
    events = _attack(
        engine, instance, SequenceRng([15, 4]), weapon_ref=second_ref,
    )
    assert _fire_events(events) == []
    assert _of_type(events, "condition.removed") == []
    assert code in _conditions(instance)


def test_combat_sweep_removes_flames_once_the_weapon_left_the_equipment(runtime) -> None:
    engine, instance = _combat(runtime)
    code = _state_code(instance)
    _activate(engine, instance)

    canonical = _state(instance)
    canonical["equipment"]["items"] = [
        row for row in canonical["equipment"]["items"]
        if row.get("item_ref") != FLAME
    ]
    canonical["equipment"]["item_refs"] = [
        ref for ref in canonical["equipment"].get("item_refs") or []
        if str(ref).split("@", 1)[0] != FLAME
    ]

    resolved = engine.resolve_intent(instance, {
        "intent_id": "it26-message-after-shed", "type": "combat.message",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": PLAYER, "text": "the sword is gone",
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert [event["type"] for event in events][:2] == [
        "intent.submitted", "condition.removed",
    ]
    assert events[1] == {
        "type": "condition.removed",
        "target_id": PLAYER,
        "condition": code,
        "reason": "weapon dropped or stowed",
    }
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert code not in _conditions(instance)


def test_combat_stow_ends_the_flames_and_the_same_attack_has_no_fire(runtime) -> None:
    engine, instance = _combat(runtime)
    _instance_id, weapon_ref = _refs(instance)
    code = _state_code(instance)
    _activate(engine, instance)

    rng = SequenceRng([15, 4])
    events = _attack(engine, instance, rng, weapon_swap={"stow": weapon_ref})

    assert rng.values == []
    types = [event["type"] for event in events]
    assert types[:3] == [
        "intent.submitted", "dnd2024.weapon.swapped", "condition.removed",
    ]
    assert events[1] == {
        "type": "dnd2024.weapon.swapped",
        "actor_id": PLAYER,
        "left": None,
        "right": None,
    }
    assert events[2] == {
        "type": "condition.removed",
        "target_id": PLAYER,
        "condition": code,
        "reason": "weapon stowed",
    }
    assert _fire_events(events) == []
    assert code not in _conditions(instance)


def test_draw_does_not_relight_and_stowing_another_weapon_keeps_the_flames(runtime) -> None:
    engine, instance = _combat(runtime, equip=(FLAME, SHORTSWORD))
    _instance_id, flame_ref = _refs(instance)
    _short_id, short_ref = _refs(instance, SHORTSWORD)
    code = _state_code(instance)
    _activate(engine, instance)

    kept = _attack(
        engine, instance, SequenceRng([15, 4, 3, 3]),
        weapon_ref=flame_ref, weapon_swap={"stow": short_ref},
    )
    types = [event["type"] for event in kept]
    assert "dnd2024.weapon.swapped" in types
    assert _of_type(kept, "condition.removed") == []
    assert len(_fire_events(kept)) == 1
    assert code in _conditions(instance)

    _fresh_hero_turn(engine, instance)
    stow_flame = _attack(
        engine, instance, SequenceRng([15, 4]),
        weapon_ref=short_ref, weapon_swap={"stow": flame_ref},
    )
    assert any(
        event["type"] == "condition.removed" and event["condition"] == code
        for event in stow_flame
    )
    assert code not in _conditions(instance)

    _fresh_hero_turn(engine, instance)
    drawn = _attack(
        engine, instance, SequenceRng([15, 4]),
        weapon_ref=short_ref, weapon_swap={"draw": flame_ref},
    )
    assert any(event["type"] == "dnd2024.weapon.swapped" for event in drawn)
    assert not [
        event for event in drawn
        if event["type"] == "condition.applied" and event.get("condition") == code
    ]
    assert code not in _conditions(instance)


# --------------------------------------------------------------------------
# 7. 跨战斗保留与公开投影
# --------------------------------------------------------------------------


def test_stowed_flame_tongue_must_be_drawn_before_reignition(runtime) -> None:
    engine, instance = _combat(runtime, equip=(FLAME, SHORTSWORD))
    _, flame_ref = _refs(instance)
    _, short_ref = _refs(instance, SHORTSWORD)
    _activate(engine, instance)
    _attack(engine, instance, SequenceRng([15, 4]), weapon_ref=short_ref,
            weapon_swap={"stow": flame_ref})
    assert _state_code(instance) not in _conditions(instance)
    _fresh_hero_turn(engine, instance)
    dock = next((row for row in engine.available_intents(instance, "gm")
                 if row["type"] == "activate_item"), None)
    assert dock is None or all(row["item_ref"] != FLAME for row in dock["items"])
    rejected = _activate_raw(engine, instance, item_ref=flame_ref, intent_id="stowed-flame")
    assert rejected["ok"] is False
    assert "must be held" in rejected["error"]

    _attack(engine, instance, SequenceRng([15, 4]), weapon_ref=short_ref,
            weapon_swap={"draw": flame_ref})
    _activate(engine, instance, item_ref=flame_ref, intent_id="drawn-flame")
    assert _state_code(instance) in _conditions(instance)


def test_flames_survive_ten_hero_turns_and_combat_end(runtime) -> None:
    engine, instance = _combat(runtime)
    code = _state_code(instance)
    _activate(engine, instance)

    _end_hero_turns(engine, instance, 10)
    assert code in _conditions(instance)

    _end_combat(engine, instance)
    assert code in _conditions(instance)
    state = ruleset_runtime.state(instance)
    assert state["combat"]["status"] == "ended"

    restart = engine.resolve_intent(instance, {
        "intent_id": "it26-restart",
        "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
        "enemies": [_goblin_payload()],
    }, SequenceRng([20, 1]))
    assert restart["ok"] is True, restart
    assert not [
        event for event in restart["event_batch"]["events"]
        if event["type"] == "condition.removed" and event.get("condition") == code
    ]
    assert engine.apply_batch(instance, restart["event_batch"])["applied"] is True
    assert code in _conditions(instance)

    events = _attack(engine, instance, SequenceRng([15, 4, 3, 3]))
    assert _fire_events(events)[0]["amount"] == 6
    assert code in _conditions(instance)


def test_public_combat_feed_reports_the_light_facts(runtime) -> None:
    engine, instance = _combat(runtime)
    code = _state_code(instance)
    _activate(engine, instance)

    feed = runtime._recent_combat_events(instance)
    applied = next(
        event for event in feed
        if event["type"] == "condition.applied" and event.get("condition") == code
    )
    assert applied["bright_light_radius"] == 40
    assert applied["dim_light_beyond"] == 40
    assert applied["weapon_ref"] == _refs(instance)[1]
    # Internal bookkeeping keys never reach the public presentation feed.
    for hidden in ("weapon_state", "ends_on", "duration_minutes", "expires_at_minute"):
        assert hidden not in applied

    _fresh_hero_turn(engine, instance)
    _activate(engine, instance, intent_id="it26-feed-douse")
    feed = runtime._recent_combat_events(instance)
    removed = next(
        event for event in reversed(feed)
        if event["type"] == "condition.removed" and event.get("condition") == code
    )
    assert removed["reason"] == "item deactivated"
