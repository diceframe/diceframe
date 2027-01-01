"""IT-28: ``activation.effect.mode == "save"`` with Potion of Poison & Wand of Paralysis.

Covers the declaration contract (load-time fail closed), shared save/damage/
condition settlement, combat target legality, repeat saves at holder turn end,
destroy-on-empty ordering, UMD waiver interplay, public feed hygiene, and the
deliberate exploration refusal (exploration lacks authoritative damage rules).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.activation_effects import activation_effect_events
from src.rulesets.dnd2024.combat.effect_items import (
    ORDER_ITEM_SAVE,
    EffectSource,
    render_effect,
)
from src.rulesets.dnd2024.combat.item_save_effects import (
    ENGINE_ACTIVATION_EFFECT_HANDLERS,
    item_save_effect_events,
    validate_item_save_target,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.character.attunement import attuned_instances
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.exploration.item_actions import (
    SUPPORTED_ACTIVATION_MODES,
    available_activation_items,
)
from src.rulesets.dnd2024.items.activation import (
    ACTIVATION_EFFECT_MODES,
    ACTIVATION_TARGETS,
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.activation_save import (
    ACTIVATION_SAVE_DAMAGE_ON_SUCCESS,
    ACTIVATION_SAVE_DURATION_LIFETIME,
    ACTIVATION_SAVE_DURATION_MINUTES,
    ACTIVATION_SAVE_MODES,
    SAVE_EFFECT_KEYS,
    activation_save_effect_item,
    validate_save_effect,
)
from src.rulesets.dnd2024.items.charges import charges_of
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_magic_items_it20 import SequenceRng
from test_dnd2024_magic_items_it26 import _exploration_party
from test_dnd2024_magic_items_it27a import (
    _PatchedItems,
    _combat as _base_combat,
    _equip,
    _reconciled,
)

POISON_ID = "potion_of_poison"
WAND_ID = "wand_of_paralysis"
POISON = f"item:{POISON_ID}"
WAND = f"item:{WAND_ID}"
PLAYER = "player:gm"
GOBLIN = "enemy:goblin-1"

_ITEM_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd"
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads((_ITEM_DIR / "content" / "items" / f"{item_id}.json").read_text(encoding="utf-8"))


def _locale_fields(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads((_ITEM_DIR / "locales" / locale / "items" / f"{item_id}.json").read_text(encoding="utf-8"))["fields"]


def _canon(instance: GameInstance) -> dict[str, Any]:
    return inst_character(instance)["ruleset_character"]


def inst_character(instance: GameInstance) -> dict[str, Any]:
    return instance.get_character_sheet("gm")


def _version(instance: GameInstance) -> int:
    return int(ruleset_runtime.state(instance)["version"])


def _wand_setup(
    runtime: Dnd2024Runtime, bundle: Any, *,
    equip: bool = True, attuned: bool = True, preset: str = "curious_arcanist",
    distance: int = 30, carrying_wand: bool = False,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    eq = (_equip(WAND, "focus"),) if equip else ()
    sheet = _reconciled(
        runtime, bundle, preset, equipment=eq, attuned=(WAND,) if attuned else (),
    )
    if carrying_wand:
        sheet["inventory"] = [
            {"name": WAND, "item_ref": WAND, "type": "wand", "qty": 1},
        ]
        Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    return _base_combat(runtime, bundle, sheet, distance=distance)


def _potion_setup(
    runtime: Dnd2024Runtime, bundle: Any, *, qty: int = 1,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(), attuned=())
    sheet["inventory"] = [
        {"name": POISON, "item_ref": POISON, "type": "potion", "qty": qty},
    ]
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    return _base_combat(runtime, bundle, sheet, distance=30)


def _activate_item(
    engine: Dnd2024CombatEngine, instance: GameInstance, *,
    item_ref: str, target_id: str | None = None, rng_values: list[int] | None = None,
    intent_id: str = "it28-act",
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": PLAYER, "item_ref": item_ref,
    }
    if target_id is not None:
        intent["target_id"] = target_id
    return engine.resolve_intent(instance, intent, SequenceRng(rng_values or []))


def _apply(engine: Dnd2024CombatEngine, instance: GameInstance, resolved: dict[str, Any]) -> list[dict[str, Any]]:
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return list(resolved["event_batch"]["events"])


def _types(events: list[dict[str, Any]]) -> list[str]:
    return [e["type"] for e in events if e["type"] != "intent.submitted"]


def _wand_item_state(instance: GameInstance) -> tuple[str, dict[str, Any]]:
    item_state = _canon(instance)["equipment"]["item_state"]
    for inst_id, state in item_state.items():
        row = next(r for r in inst_character(instance)["equipment"] if r.get("instance_id") == inst_id)
        if row.get("item_ref") == WAND:
            return inst_id, state["charges"]
    raise AssertionError("wand instance not found")


def _set_wand_charges(instance: GameInstance, current: int) -> None:
    _inst_id, charges = _wand_item_state(instance)
    charges["current"] = current


# --------------------------------------------------------------------------
# A. Data, vocabulary, counts, locales
# --------------------------------------------------------------------------


def test_vocabularies_and_key_sets() -> None:
    assert "save" in ACTIVATION_EFFECT_MODES
    assert ACTIVATION_SAVE_MODES == {"save"}
    assert "creature" in ACTIVATION_TARGETS
    assert SAVE_EFFECT_KEYS == {
        "ability", "dc", "condition", "duration_minutes", "repeat_save",
        "damage", "damage_type", "damage_on_success", "range_ft",
        "shape", "size_ft", "include_self",
    }
    assert ACTIVATION_SAVE_DURATION_MINUTES == {1, 60}
    assert ACTIVATION_SAVE_DURATION_LIFETIME == {1: "1_minute", 60: "1_hour"}
    assert ACTIVATION_SAVE_DAMAGE_ON_SUCCESS == {"none", "full", "half"}
    assert "save" not in SUPPORTED_ACTIVATION_MODES
    assert "save" in ENGINE_ACTIVATION_EFFECT_HANDLERS
    assert len(ORDER_ITEM_SAVE) == len(set(ORDER_ITEM_SAVE))


def test_both_items_land_deterministic_without_guided_choice() -> None:
    poison = _raw_item(POISON_ID)
    assert poison["automation_level"] == "deterministic"
    assert "guided_choice" not in poison
    assert poison["item_type"] == "potion" and poison["consumable"] is True
    assert poison["srd_scope"] == "srd-5.2.1:p236:magic-item:158"
    assert poison["source_ref"] == "dmg-2024:treasure:potion-of-poison"
    assert "requires_attunement" not in poison
    assert poison["activation"] == {
        "cost": "bonus_action",
        "target": "self",
        "effect": {
            "mode": "save", "ability": "con", "dc": 13,
            "damage": "4d6", "damage_type": "poison",
            "damage_on_success": "full",
            "condition": "poisoned", "duration_minutes": 60,
        },
    }

    wand = _raw_item(WAND_ID)
    assert wand["automation_level"] == "deterministic"
    assert "guided_choice" not in wand
    assert wand["item_type"] == "wand" and wand["rarity"] == "rare"
    assert wand["srd_scope"] == "srd-5.2.1:p251:magic-item:247"
    assert wand["source_ref"] == "dmg-2024:treasure:wand-of-paralysis"
    assert wand["requires_attunement"] is True
    assert wand["attunement_requirement"] == {"any_of": [{"kind": "spellcaster"}]}
    assert wand["charges"] == {"max": 7}
    assert wand["recharge"] == {"on": "dawn", "amount": "1d6+1"}
    assert wand["destroy_on_empty"] == {"die": "1d20", "threshold": 1}
    assert wand["activation"]["cost"] == "action"
    assert wand["activation"]["target"] == "creature"
    assert wand["activation"]["charge_cost"] == 1
    assert wand["activation"]["effect"] == {
        "mode": "save", "ability": "con", "dc": 15,
        "condition": "paralyzed", "duration_minutes": 1,
        "repeat_save": "holder_turn_end", "range_ft": 60,
    }


@pytest.mark.parametrize("locale,ids", [
    ("en", ("Potion of Poison", "Wand of Paralysis")),
    ("zh-CN", ("剧毒药水", "麻痹魔杖")),
])
def test_locales_have_names_and_full_rule_descriptions(locale: str, ids: tuple[str, str]) -> None:
    for iid, expected_name in zip((POISON_ID, WAND_ID), ids):
        fields = _locale_fields(locale, iid)
        assert set(fields) == {"name", "description"}
        assert fields["name"] == expected_name
        desc = fields["description"]
        for banned in ("by hand", "guided", "手工", "手动"):
            assert banned not in desc.lower()
        if iid == POISON_ID:
            assert "4d6" in desc and "13" in desc and ("Poisoned" in desc or "中毒" in desc)
        else:
            assert "7" in desc and "60" in desc and "15" in desc and "1d20" in desc


def test_bundle_declarations_validate_in_both_locales(runtime) -> None:
    for loc in ("en", "zh-CN"):
        b = runtime.load_bundle(loc)
        validate_item_declarations(b)
        assert b.get("item", POISON_ID)["automation_level"] == "deterministic"
        assert b.get("item", WAND_ID)["automation_level"] == "deterministic"


def test_layer_counts_move_exactly_for_two_new_deterministic_items(bundle) -> None:
    items = bundle.list("item")
    magic = [i for i in items if i.get("rarity") != "none"]
    scoped = [i for i in magic if str(i.get("srd_scope") or "").startswith("srd-5.2.1:")]
    tiers = {t: sum(1 for i in items if i["automation_level"] == t) for t in ("deterministic", "guided", "reference")}
    assert len(items) == 375
    assert len(magic) == 260
    assert len(scoped) == 260
    assert tiers == {"deterministic": 177, "guided": 94, "reference": 104}


# --------------------------------------------------------------------------
# B. Declaration validation (fail closed)
# --------------------------------------------------------------------------


def _base_save(**overrides: Any) -> dict[str, Any]:
    effect: dict[str, Any] = {
        "mode": "save", "ability": "con", "dc": 15,
        "condition": "paralyzed", "duration_minutes": 1,
        "repeat_save": "holder_turn_end", "range_ft": 60,
    }
    effect.update(overrides)
    return effect


def _item_for(effect: dict[str, Any], target: str = "creature") -> dict[str, Any]:
    return {
        "id": "synthetic_save_item", "kind": "item", "item_type": "wand",
        "rarity": "rare", "automation_level": "deterministic",
        "activation": {"cost": "action", "target": target, "effect": effect},
    }


def test_valid_self_save_normalises_without_range() -> None:
    effect = _base_save()
    effect.pop("range_ft")
    norm = validate_activation_declaration(_item_for(effect, target="self"))
    assert norm is not None
    assert norm["target"] == "self"
    assert norm["effect"] == {
        "mode": "save", "ability": "con", "dc": 15,
        "condition": "paralyzed", "duration_minutes": 1,
        "repeat_save": "holder_turn_end",
    }


def test_valid_creature_damage_only_save() -> None:
    norm = validate_activation_declaration(_item_for({
        "mode": "save", "ability": "dex", "dc": 14,
        "damage": "5d8", "damage_type": "thunder",
        "damage_on_success": "full", "range_ft": 30,
    }))
    assert norm is not None
    assert norm["effect"]["damage"] == "5d8"
    assert norm["effect"]["damage_on_success"] == "full"


@pytest.mark.parametrize("effect,target,match", [
    (dict(_base_save(), extra=1), "creature", "unknown activation.effect field"),
    (_base_save(ability="luck"), "creature", "ability"),
    (_base_save(ability=123), "creature", "ability"),
    (_base_save(dc=0), "creature", "dc must be"),
    (_base_save(dc=31), "creature", "dc must be"),
    (_base_save(dc=True), "creature", "dc must be"),
    ({"mode": "save", "ability": "con", "dc": 15}, "creature", "must declare condition or damage"),
    (_base_save(condition="not_a_condition"), "creature", "unknown condition"),
    (_base_save(duration_minutes=None), "creature", "duration_minutes must be 1 or 60"),
    (_base_save(duration_minutes=5), "creature", "duration_minutes must be 1 or 60"),
    (_base_save(duration_minutes=True), "creature", "duration_minutes must be 1 or 60"),
    ({"mode": "save", "ability": "con", "dc": 13, "damage": "2d6", "damage_type": "fire", "duration_minutes": 60, "range_ft": 30}, "creature", "requires condition"),
    ({"mode": "save", "ability": "con", "dc": 13, "damage": "2d6", "damage_type": "fire", "repeat_save": "holder_turn_end", "range_ft": 30}, "creature", "repeat_save requires condition"),
    (_base_save(repeat_save="every_minute"), "creature", "repeat_save"),
    (_base_save(damage="1d3", damage_type="fire"), "creature", "dice formula"),
    (_base_save(damage=True, damage_type="fire"), "creature", "dice formula"),
    (_base_save(damage="2d6", damage_type="slashing_fake"), "creature", "damage_type"),
    (_base_save(damage="2d6", damage_type="fire", damage_on_success="quarter"), "creature", "must be none, full or half"),
    (_base_save(damage_type="fire"), "creature", "require damage"),
    (_base_save(damage_on_success="full"), "creature", "require damage"),
    (_base_save(range_ft=None), "creature", "range_ft must be"),
    (_base_save(range_ft=0), "creature", "range_ft must be"),
    (_base_save(range_ft=601), "creature", "range_ft must be"),
    (_base_save(range_ft=True), "creature", "range_ft must be"),
    (_base_save(), "ally", "requires target self, creature, area or creatures"),
])
def test_invalid_save_declarations_raise(effect: dict[str, Any], target: str, match: str) -> None:
    with pytest.raises(ItemActivationError, match=match):
        validate_activation_declaration(
            _item_for(effect, target=target),
            condition_ids=["paralyzed", "poisoned"],
        )


def test_range_ft_forbidden_on_self_and_creature_target_only_for_save() -> None:
    with pytest.raises(ItemActivationError, match="range_ft is only allowed"):
        validate_activation_declaration(_item_for(_base_save(range_ft=60), target="self"))
    heal_creature = {
        "id": "synthetic_heal_creature", "kind": "item", "item_type": "potion",
        "rarity": "common", "automation_level": "deterministic",
        "activation": {
            "cost": "action", "target": "creature",
            "effect": {"mode": "healing", "healing": "2d4+2"},
        },
    }
    with pytest.raises(ItemActivationError, match="creature is only allowed on a save effect"):
        validate_activation_declaration(heal_creature)


def test_save_rejects_deactivate_and_unknown_condition_catalog() -> None:
    item = _item_for(_base_save(), target="creature")
    item["activation"]["deactivate"] = {"cost": "action"}
    with pytest.raises(ItemActivationError, match="deactivate"):
        validate_activation_declaration(item)
    with pytest.raises(ItemActivationError, match="unknown condition"):
        validate_activation_declaration(_item_for(_base_save(condition="custom_synthetic_code")), condition_ids=["paralyzed", "poisoned"])


def test_condition_id_membership_accepts_known_catalog() -> None:
    norm = validate_activation_declaration(_item_for(_base_save()), condition_ids=["paralyzed"])
    assert norm is not None and norm["effect"]["condition"] == "paralyzed"


def test_activation_save_effect_item_helper_fail_closed() -> None:
    good = activation_save_effect_item({
        "mode": "save", "ability": "con", "condition": "poisoned", "duration_minutes": 60,
    })
    assert good == {
        "condition": {"code": "poisoned"}, "lifetime": {"duration": "1_hour"},
    }
    with pytest.raises(ItemActivationError):
        activation_save_effect_item({"condition": "", "duration_minutes": 60})
    with pytest.raises(ItemActivationError):
        activation_save_effect_item({"condition": "poisoned", "duration_minutes": 7})


# --------------------------------------------------------------------------
# C. Pure settlement, key order, fail-closed factory
# --------------------------------------------------------------------------


def test_order_item_save_registered_and_key_order_pinned() -> None:
    order = ORDER_ITEM_SAVE
    assert order == (
        "type", "target_id", "condition", "source_actor_id", "feature_id",
        "duration", "save_repeat", "expires_at_minute",
    )
    rendered = render_effect(
        activation_save_effect_item(_base_save()),
        target_id=GOBLIN, source_actor_id=PLAYER,
        source=EffectSource(
            feature_id=WAND, order=ORDER_ITEM_SAVE, save_dc=15,
            extra=(("expires_at_minute", 11),),
        ),
    )
    assert list(rendered[0]) == [
        "type", "target_id", "condition", "source_actor_id", "feature_id",
        "duration", "save_repeat", "expires_at_minute",
    ]


def test_damage_only_save_default_none_consumes_no_damage_dice_on_success(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    target_view = engine._actor_view(instance, combat, GOBLIN)
    effect = {
        "mode": "save", "ability": "dex", "dc": 14,
        "damage": "2d6", "damage_type": "force",
    }
    decl = {
        "cost": "action", "target": "creature", "charge_cost": None,
        "effect": effect,
    }
    # Only 1 RNG value supplied: if success wrongly rolled damage dice, SequenceRng would run dry.
    events = item_save_effect_events(
        engine, instance, combat, decl, item_ref=WAND, target_id=GOBLIN,
        source_actor_id=PLAYER, target=target_view, rng=SequenceRng([20]),
    )
    assert [e["type"] for e in events] == ["check.resolved"]


def test_damage_only_save_failure_deals_damage_without_condition(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    target_view = engine._actor_view(instance, combat, GOBLIN)
    decl = {
        "cost": "action", "target": "creature", "charge_cost": None,
        "effect": {
            "mode": "save", "ability": "dex", "dc": 14,
            "damage": "2d6", "damage_type": "force", "range_ft": 30,
        },
    }
    events = item_save_effect_events(
        engine, instance, combat, decl, item_ref=WAND, target_id=GOBLIN,
        source_actor_id=PLAYER, target=target_view, rng=SequenceRng([1, 2, 2]),
    )
    assert [e["type"] for e in events] == ["check.resolved", "resource.changed"]
    assert events[1]["amount"] == 4 and events[1]["critical"] is False


def test_wand_creature_target_allows_explicit_self(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=PLAYER, rng_values=[20])
    events = _apply(engine, instance, resolved)
    check = next(e for e in events if e["type"] == "check.resolved")
    assert check["actor_id"] == PLAYER


def test_pure_effect_factory_refuses_save_mode(bundle) -> None:
    decl = validate_activation_declaration(_item_for(_base_save()))
    assert decl is not None
    with pytest.raises(ItemActivationError, match="unknown activation.effect.mode"):
        activation_effect_events(
            decl, item_ref=WAND, target_id=GOBLIN, source_actor_id=PLAYER,
            target={}, rng=SequenceRng([1]), now_minute=0,
        )


# --------------------------------------------------------------------------
# D. Combat end-to-end: Wand of Paralysis
# --------------------------------------------------------------------------


def test_wand_dock_row_and_targets_include_hostiles(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    rows = [a for a in engine.available_intents(instance, "gm") if a["type"] == "activate_item"]
    assert len(rows) == 1
    item_rows = [i for i in rows[0]["items"] if i["item_ref"] == WAND]
    assert len(item_rows) == 1 and item_rows[0]["target"] == "creature"
    assert item_rows[0]["cost"] == "action"
    target_ids = {t["actor_id"] for t in rows[0]["targets"]}
    assert PLAYER in target_ids and GOBLIN in target_ids


def test_wand_requires_attunement(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle, attuned=False)
    assert not (WAND in {r for r in attuned_instances(_canon(instance))})
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2])
    assert resolved["ok"] is False
    assert "item requires attunement" in str(resolved.get("error"))
    assert charges_of(_canon(instance), _wand_item_state(instance)[0]) == 7


def test_wand_unattuned_spellcaster_attunement_requirement_on_item() -> None:
    wand = _raw_item(WAND_ID)
    assert wand["attunement_requirement"]["any_of"] == [{"kind": "spellcaster"}]


def test_wand_failed_save_applies_paralyzed_and_spends_charge(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2])
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert _types(events) == [
        "dnd2024.action.spent", "dnd2024.item.charge_spent",
        "check.resolved", "condition.applied", "dnd2024.item.activated",
    ]
    check = next(e for e in events if e["type"] == "check.resolved")
    assert check["kind"] == "saving_throw" and check["ability"] == "con"
    assert check["actor_id"] == GOBLIN and check["source_actor_id"] == PLAYER
    assert check["target"] == 15 and check["success"] is False
    applied = next(e for e in events if e["type"] == "condition.applied")
    assert list(applied) == [
        "type", "target_id", "condition", "source_actor_id", "feature_id",
        "duration", "save_repeat", "expires_at_minute", "turns_remaining",
    ]
    assert applied["condition"] == "paralyzed" and applied["duration"] == "one_minute"
    assert applied["feature_id"] == WAND and applied["turns_remaining"] == 10
    assert "source_rider" not in applied
    assert applied["save_repeat"] == {"ability": "con", "dc": 15, "at": "holder_turn_end"}
    _apply(engine, instance, resolved)
    assert charges_of(_canon(instance), _wand_item_state(instance)[0]) == 6
    goblin_meta = ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["conditions"]["paralyzed"]
    assert goblin_meta["save_repeat"]["dc"] == 15
    assert goblin_meta["turns_remaining"] == 10


def test_wand_successful_save_does_not_apply_condition(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[20])
    events = _apply(engine, instance, resolved)
    check = next(e for e in events if e["type"] == "check.resolved")
    assert check["success"] is True
    assert not [e for e in events if e["type"] == "condition.applied"]
    assert "paralyzed" not in ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["conditions"]


def test_wand_action_economy_blocks_second_use_same_turn(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    _apply(engine, instance, _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[20]))
    second = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[20], intent_id="it28-act2")
    assert second["ok"] is False
    assert "action" in str(second.get("error")) and "spent" in str(second.get("error"))
    assert charges_of(_canon(instance), _wand_item_state(instance)[0]) == 6


def test_wand_zero_charges_rejected_without_events(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    _set_wand_charges(instance, 0)
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2])
    assert resolved["ok"] is False
    assert not [e for e in (resolved.get("event_batch") or {}).get("events", []) if e["type"] == "condition.applied"]
    assert charges_of(_canon(instance), _wand_item_state(instance)[0]) == 0


@pytest.mark.parametrize("distance,match", [(70, "out of range")])
def test_wand_range_limit_enforced(runtime, bundle, distance: int, match: str) -> None:
    engine, instance = _wand_setup(runtime, bundle, distance=distance)
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2])
    assert resolved["ok"] is False
    assert match in str(resolved.get("error"))
    assert charges_of(_canon(instance), _wand_item_state(instance)[0]) == 7


def test_wand_requires_explicit_target_and_visible_creature(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    no_target = _activate_item(engine, instance, item_ref=WAND, rng_values=[2])
    assert no_target["ok"] is False
    assert "requires a target" in str(no_target.get("error"))

    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["goblin-1"].setdefault("conditions", {})["invisible"] = {"source": "test"}
    hidden = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2])
    assert hidden["ok"] is False
    assert "cannot see" in str(hidden.get("error"))


def test_wand_dead_target_rejected(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["goblin-1"].setdefault("conditions", {})["dead"] = {}
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2])
    assert resolved["ok"] is False
    assert "dead" in str(resolved.get("error"))


def test_validate_item_save_target_wall_and_swallow_cover(monkeypatch) -> None:
    from src.rulesets.dnd2024.combat import item_save_effects as ise

    decl = validate_activation_declaration(_item_for(_base_save()))
    assert decl is not None

    class _StubEngine:
        def _actor_view(self, *_a, **_k):
            return {"actor_id": GOBLIN, "kind": "enemy", "side": "hostile", "conditions": {}}
        def _require_range(self, *_a, **_k):
            raise AssertionError("range checked before wall returned")

    actor = {"actor_id": PLAYER}
    monkeypatch.setattr(ise, "wall_cover_row", lambda *_a, **_k: {"type": "wall"})
    with pytest.raises(CombatIntentError, match="a wall blocks the line"):
        validate_item_save_target(_StubEngine(), None, {}, actor, decl, target_id=GOBLIN, explicit_target=True)

    monkeypatch.setattr(ise, "wall_cover_row", lambda *_a, **_k: None)
    monkeypatch.setattr(ise, "swallow_total_cover_row", lambda *_a, **_k: {"id": "swallow"})
    with pytest.raises(CombatIntentError, match="Total Cover blocks"):
        validate_item_save_target(_StubEngine(), None, {}, actor, decl, target_id=GOBLIN, explicit_target=True)


def test_repeat_save_at_holder_turn_end_removes_condition_on_success(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    _apply(engine, instance, _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2]))

    # Player ends turn -> goblin turn begins; goblin ends turn -> holder_turn_end repeat.
    first_end = engine.resolve_intent(instance, {
        "intent_id": "end-1", "type": "end_turn", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": ruleset_runtime.state(instance)["combat"]["economy"]["actor_id"],
    }, SequenceRng([20]))
    _apply(engine, instance, first_end)
    assert ruleset_runtime.state(instance)["combat"]["economy"]["actor_id"] == GOBLIN

    goblin_end = engine.resolve_intent(instance, {
        "intent_id": "end-2", "type": "end_turn", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": GOBLIN,
    }, SequenceRng([20]))
    events = _apply(engine, instance, goblin_end)
    repeat_checks = [e for e in events if e.get("repeat_save")]
    assert len(repeat_checks) == 1 and repeat_checks[0]["success"] is True
    removed = [e for e in events if e["type"] == "condition.removed" and e["condition"] == "paralyzed"]
    assert len(removed) == 1 and removed[0]["reason"] == "save_repeat"
    assert "paralyzed" not in ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["conditions"]


def test_repeat_save_failure_keeps_condition(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    _apply(engine, instance, _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2]))
    _apply(engine, instance, engine.resolve_intent(instance, {
        "intent_id": "end-a", "type": "end_turn", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": PLAYER,
    }, SequenceRng([20])))
    goblin_end = engine.resolve_intent(instance, {
        "intent_id": "end-b", "type": "end_turn", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": GOBLIN,
    }, SequenceRng([1]))
    events = _apply(engine, instance, goblin_end)
    repeat_checks = [e for e in events if e.get("repeat_save")]
    assert len(repeat_checks) == 1 and repeat_checks[0]["success"] is False
    assert not [e for e in events if e["type"] == "condition.removed" and e["condition"] == "paralyzed"]
    assert "paralyzed" in ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["conditions"]


def test_destroy_check_rolls_after_effect_and_destroys_on_one(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    _set_wand_charges(instance, 1)
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2, 1])
    events = _apply(engine, instance, resolved)
    types = _types(events)
    check_idx = types.index("dnd2024.item.destroy_check")
    assert types.index("condition.applied") < types.index("dnd2024.item.activated") < check_idx
    destroy_check = events[[i for i, e in enumerate(events) if e["type"] == "dnd2024.item.destroy_check"][0]]
    assert destroy_check["roll"] == 1 and destroy_check["threshold"] == 1 and destroy_check["destroyed"] is True
    assert any(e["type"] == "dnd2024.item.destroyed" for e in events)


def test_destroy_check_non_one_keeps_wand(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    _set_wand_charges(instance, 1)
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[20, 2])
    events = _apply(engine, instance, resolved)
    assert any(e["type"] == "dnd2024.item.destroy_check" and not e["destroyed"] for e in events)
    assert not [e for e in events if e["type"] == "dnd2024.item.destroyed"]


def test_umd_charge_waiver_skips_spend_but_settles_save(runtime, bundle, monkeypatch) -> None:
    from src.rulesets.dnd2024.items import charges as charges_mod

    engine, instance = _wand_setup(runtime, bundle)
    monkeypatch.setattr(charges_mod, "charge_waiver_roll", lambda *_a, **_k: (6, 6))
    resolved = _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2])
    events = _apply(engine, instance, resolved)
    assert any(e["type"] == "dnd2024.item.charge_roll" and e["waived"] is True for e in events)
    assert not [e for e in events if e["type"] == "dnd2024.item.charge_spent"]
    assert any(e["type"] == "condition.applied" for e in events)
    assert charges_of(_canon(instance), _wand_item_state(instance)[0]) == 7


def test_wand_condition_immunity_blocker_marks_check_without_applying(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    target_view = engine._actor_view(instance, combat, GOBLIN)
    decl = validate_activation_declaration(_raw_item(WAND_ID))
    assert decl is not None

    original = engine._condition_immunity_blocker
    def fake_blocker(_inst, _c, _t, code):
        if code == "paralyzed":
            return {"scope": "feature", "feature_id": "feature:synthetic_immunity"}
        return original(_inst, _c, _t, code)
    engine._condition_immunity_blocker = fake_blocker  # type: ignore[method-assign]
    try:
        events = item_save_effect_events(
            engine, instance, combat, decl, item_ref=WAND, target_id=GOBLIN,
            source_actor_id=PLAYER, target=target_view, rng=SequenceRng([1]),
        )
    finally:
        engine._condition_immunity_blocker = original  # type: ignore[method-assign]
    check = next(e for e in events if e["type"] == "check.resolved")
    assert check["blocked_condition"] == "paralyzed"
    assert check["blocked_by_feature"] == {"feature_id": "feature:synthetic_immunity"}
    assert not [e for e in events if e["type"] == "condition.applied"]


def test_wand_public_feed_keeps_condition_fact_without_internal_expiry(runtime, bundle) -> None:
    engine, instance = _wand_setup(runtime, bundle)
    _apply(engine, instance, _activate_item(engine, instance, item_ref=WAND, target_id=GOBLIN, rng_values=[2]))
    feed = runtime._recent_combat_events(instance)
    applied = next(e for e in feed if e["type"] == "condition.applied" and e.get("condition") == "paralyzed")
    assert "expires_at_minute" not in applied
    assert applied["condition"] == "paralyzed"


# --------------------------------------------------------------------------
# E. Combat end-to-end: Potion of Poison
# --------------------------------------------------------------------------


def test_potion_consumed_damage_and_condition_on_failed_save(runtime, bundle) -> None:
    engine, instance = _potion_setup(runtime, bundle)
    canon = _canon(instance)
    hp_before = int(canon["resources"]["hp"])
    canon["resources"]["temp_hp"] = 4

    # Con save modifier for stalwart_guardian is +4 -> natural 1 gives total 5 (<13).
    resolved = _activate_item(engine, instance, item_ref=POISON, rng_values=[1, 1, 1, 2, 1])
    assert resolved["ok"] is True, resolved
    raw_events = resolved["event_batch"]["events"]
    hp_event = next(e for e in raw_events if e["type"] == "resource.changed")
    assert hp_event["damage_type"] == "poison" and hp_event["critical"] is False
    assert hp_event["amount"] == 5 and hp_event["rolls"] == [1, 1, 2, 1]
    applied = next(e for e in raw_events if e["type"] == "condition.applied")
    assert applied["condition"] == "poisoned"
    assert list(applied) == [
        "type", "target_id", "condition", "source_actor_id", "feature_id",
        "duration", "expires_at_minute",
    ]
    assert applied["duration"] == "1_hour"
    assert "save_repeat" not in applied and "turns_remaining" not in applied
    events = _apply(engine, instance, resolved)
    assert "dnd2024.item.consumed" in _types(events)
    canon_after = _canon(instance)
    assert int(canon_after["resources"].get("temp_hp", 0) or 0) == 0
    assert int(canon_after["resources"]["hp"]) == hp_before - 1  # 5 damage - 4 temp HP
    assert "poisoned" in (canon_after.get("conditions") or {})
    assert all(r.get("item_ref") != POISON for r in (inst_character(instance).get("inventory") or []))


def test_potion_full_damage_on_success_but_no_condition(runtime, bundle) -> None:
    engine, instance = _potion_setup(runtime, bundle)
    hp_before = int(_canon(instance)["resources"]["hp"])
    # natural 12 + 4 = 16 >= DC 13 -> save succeeds; damage 1+1+1+1 = 4 still applies.
    resolved = _activate_item(engine, instance, item_ref=POISON, rng_values=[12, 1, 1, 1, 1])
    events = _apply(engine, instance, resolved)
    check = next(e for e in events if e["type"] == "check.resolved")
    assert check["success"] is True
    hp_event = next(e for e in events if e["type"] == "resource.changed" and e.get("resource") == "hp")
    assert hp_event["amount"] == 4
    assert not [e for e in events if e["type"] == "condition.applied"]
    assert "poisoned" not in (_canon(instance).get("conditions") or {})
    assert int(_canon(instance)["resources"]["hp"]) == hp_before - 4


def test_potion_poison_immunity_zeroes_damage_but_not_save_or_condition(runtime, bundle) -> None:
    engine, instance = _potion_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    target_view = engine._actor_view(instance, combat, PLAYER)
    target_view["immune_damage_types"] = ["poison"]
    decl = validate_activation_declaration(_raw_item(POISON_ID))
    assert decl is not None

    events = item_save_effect_events(
        engine, instance, combat, decl, item_ref=POISON, target_id=PLAYER,
        source_actor_id=PLAYER, target=target_view, rng=SequenceRng([1, 6, 6, 6, 6]),
    )
    # Immune target deals 0 damage -> HP event still records amount=0, delta=0, resisted=True.
    hp_events = [e for e in events if e["type"] == "resource.changed"]
    assert len(hp_events) == 1 and hp_events[0]["amount"] == 0 and hp_events[0]["delta"] == 0
    assert hp_events[0]["resisted"] is True
    check = next(e for e in events if e["type"] == "check.resolved")
    assert check["success"] is False
    assert any(e["type"] == "condition.applied" and e["condition"] == "poisoned" for e in events)


def test_potion_poison_resistance_halves_damage_only(runtime, bundle) -> None:
    engine, instance = _potion_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    target_view = engine._actor_view(instance, combat, PLAYER)
    # Resistance via a condition known to grant poison resistance is registry-specific;
    # stub only _resist_damage on the engine for this unit check of instance gating.
    decl = validate_activation_declaration(_raw_item(POISON_ID))
    assert decl is not None
    original = engine._resist_damage
    engine._resist_damage = lambda _t, amount, _dt: (amount // 2, "resistance_test")  # type: ignore[method-assign]
    try:
        events = item_save_effect_events(
            engine, instance, combat, decl, item_ref=POISON, target_id=PLAYER,
            source_actor_id=PLAYER, target=target_view, rng=SequenceRng([20, 4, 4, 4, 4]),
        )
    finally:
        engine._resist_damage = original  # type: ignore[method-assign]
    hp_event = next(e for e in events if e["type"] == "resource.changed")
    assert hp_event["amount"] == 8 and hp_event["resisted"] is True
    # natural 20 succeeded -> with damage_on_success "full" damage lands, condition never does.
    assert not [e for e in events if e["type"] == "condition.applied"]


def test_potion_damage_triggers_concentration_check_on_concentrating_drinker(runtime, bundle) -> None:
    engine, instance = _potion_setup(runtime, bundle)
    canon = _canon(instance)
    canon.setdefault("spellcasting", {}).setdefault("class", {})["concentration"] = {"spell_ref": "spell:bless"}
    # natural 20 succeeds on poison save, non-lethal damage 4*2=8 -> concentration DC 10, Con roll 1 fails.
    resolved = _activate_item(engine, instance, item_ref=POISON, rng_values=[20, 2, 2, 2, 2, 1])
    events = _apply(engine, instance, resolved)
    conc = [e for e in events if e.get("kind") == "concentration" or e["type"] == "concentration.ended"]
    assert conc, [e["type"] for e in events]


def test_potion_cannot_target_another_actor_and_keeps_copy(runtime, bundle) -> None:
    engine, instance = _potion_setup(runtime, bundle)
    resolved = _activate_item(engine, instance, item_ref=POISON, target_id=GOBLIN, rng_values=[1, 1, 1, 1, 1])
    assert resolved["ok"] is False
    assert "only target its user" in str(resolved.get("error"))
    rows = [r for r in (inst_character(instance).get("inventory") or []) if r.get("item_ref") == POISON]
    assert len(rows) == 1 and int(rows[0]["qty"]) == 1


# --------------------------------------------------------------------------
# F. Exploration honest boundary + compat
# --------------------------------------------------------------------------


def test_exploration_does_not_offer_save_items(runtime) -> None:
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")
    inst = _exploration_party(
        runtime, equip=(), carrying={POISON: 1, WAND: 1}, attuned=False,
    )
    canon = inst.get_character_sheet("gm")["ruleset_character"]
    rows = available_activation_items(engine, inst, PLAYER, canon)
    offered_refs = {r["item_ref"] for r in rows}
    assert POISON not in offered_refs and WAND not in offered_refs


@pytest.mark.parametrize("item_ref", [POISON, WAND])
def test_exploration_refuses_save_activation_without_spend(runtime, item_ref: str) -> None:
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")
    inst = _exploration_party(runtime, equip=(), carrying={item_ref: 1}, attuned=True)
    before_inv = copy.deepcopy(inst.get_character_sheet("gm").get("inventory"))
    resolved = engine.resolve_intent(inst, {
        "intent_id": f"exp-{item_ref}", "type": "exploration.activate_item",
        "expected_version": int(ruleset_runtime.read_state(inst).get("version", 0) or 0),
        "submitted_by": "gm", "actor_id": PLAYER, "item_ref": item_ref,
    }, SequenceRng([]))
    assert resolved["ok"] is False
    assert "exploration-safe activation effect" in str(resolved.get("error"))
    assert inst.get_character_sheet("gm").get("inventory") == before_inv


def test_patched_bundle_dock_ignores_malformed_save(runtime, bundle) -> None:
    bad_item = _item_for(_base_save(duration_minutes=99))
    bad_item["id"] = "bad_synthetic_wand"
    patched = _PatchedItems(bundle, {"bad_synthetic_wand": bad_item})
    with pytest.raises(ItemActivationError):
        validate_activation_declaration(bad_item)
    assert patched.get("item", "bad_synthetic_wand")["activation"]["effect"]["duration_minutes"] == 99


@pytest.mark.parametrize("item_ref", [POISON, WAND])
def test_field_engine_hides_and_refuses_save_items(runtime, bundle, item_ref: str) -> None:
    from src.rulesets.dnd2024.field.availability import _item_field_allowed
    from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine, _FieldRefusal

    field_engine = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox())
    assert _item_field_allowed(field_engine, item_ref) is False
    inst = _exploration_party(runtime, equip=(), carrying={item_ref: 1}, attuned=True)
    state = ruleset_runtime.read_state(inst)
    combat = state.get("combat") or {}
    actor = field_engine._actor_view(inst, combat, PLAYER)
    with pytest.raises(_FieldRefusal, match="item save activations require combat"):
        field_engine._validate_field_item(
            inst, combat,
            {"actor_id": PLAYER, "item_ref": item_ref, "target_id": PLAYER},
            actor,
        )


def test_item_save_damage_sets_source_skips_conc_on_zero_hp_and_ends_combat(runtime, bundle) -> None:
    engine, instance = _potion_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    decl = validate_activation_declaration(_raw_item(POISON_ID))
    assert decl is not None

    # 1. 非致死伤害携带 source_actor_id
    target_view = engine._actor_view(instance, combat, PLAYER)
    events = item_save_effect_events(
        engine, instance, combat, decl, item_ref=POISON, target_id=PLAYER,
        source_actor_id=GOBLIN, target=target_view, rng=SequenceRng([1, 2, 2, 2, 2]),
    )
    dmg = next(e for e in events if e["type"] == "resource.changed")
    assert dmg["source_actor_id"] == GOBLIN

    # 2. 致死伤害跳过专注豁免与状态施加
    canon = _canon(instance)
    canon.setdefault("spellcasting", {}).setdefault("class", {})["concentration"] = {
        "spell_ref": "spell:bless",
    }
    low_target = dict(target_view, hp=4)
    lethal_player = item_save_effect_events(
        engine, instance, combat, decl, item_ref=POISON, target_id=PLAYER,
        source_actor_id=GOBLIN, target=low_target, rng=SequenceRng([1, 6, 6, 6, 6]),
    )
    assert not any(e.get("kind") == "concentration" for e in lethal_player)
    assert not any(e.get("type") == "condition.applied" for e in lethal_player)

    # 3. 击杀最后一个敌人触发 dnd2024.combat.ended (victory)
    combat["enemies"]["goblin-1"]["hp"] = 5
    enemy_view = engine._actor_view(instance, combat, GOBLIN)
    lethal_enemy = item_save_effect_events(
        engine, instance, combat, decl, item_ref=POISON, target_id=GOBLIN,
        source_actor_id=PLAYER, target=enemy_view, rng=SequenceRng([1, 6, 6, 6, 6]),
    )
    assert any(
        e.get("type") == "dnd2024.combat.ended" and e.get("reason") == "victory"
        for e in lethal_enemy
    )


def test_validate_item_save_target_blocks_theater_total_cover_and_row_includes_range(
    runtime, bundle,
) -> None:
    from src.rulesets.dnd2024.combat.availability_items import build_item_row

    engine, instance = _wand_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    decl = validate_activation_declaration(_raw_item(WAND_ID))
    assert decl is not None

    combat.setdefault("cover", {})[GOBLIN] = {"level": "total", "source": "gm"}
    with pytest.raises(CombatIntentError, match="Total Cover"):
        validate_item_save_target(
            engine, instance, combat, actor, decl,
            target_id=GOBLIN, explicit_target=True,
        )

    row = build_item_row(
        item=_raw_item(WAND_ID), item_ref=WAND, instance_id="inst-1",
        item_target=WAND, cost="action", declaration=decl,
        maximum=7, current=7, count=1,
        spell_effects={}, spell_catalog={},
    )
    assert row is not None
    assert row["range_ft"] == 60
