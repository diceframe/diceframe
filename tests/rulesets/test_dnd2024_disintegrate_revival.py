"""GAP-68: disintegrate dust, nonmagical item destruction and revival ban."""

from __future__ import annotations

import itertools
from copy import deepcopy
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.disintegrate import (
    DISINTEGRATED_EVENT,
    REVIVAL_FORBIDDEN_CODE,
    disintegration_cast_events,
    is_magic_item_row,
    reduce_disintegrated,
    revival_forbidden_refusal,
)
from src.rulesets.dnd2024.exploration import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.field import Dnd2024FieldEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id

from dnd2024_monk_common import SequenceRng
from tests.rulesets.test_dnd2024_revive_penalty import (
    NoRollRng,
    _clock,
    _field_cast,
    _field_setup,
)

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
PLAYER = "player:gm"
ALLY = "player:ally"
REM_ID = f"remains:{ALLY}"
_IDS = itertools.count(1)


class _MinRng:
    """Every die lands on its lowest face (nat 1 on saves, minimum damage)."""

    def randint(self, minimum: int, maximum: int) -> int:
        return minimum


def _next_id(prefix: str) -> str:
    return f"{prefix}-{next(_IDS)}"


def _canonical(instance: GameInstance, uid: str) -> dict[str, Any]:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _slots_current(instance: GameInstance) -> dict[str, Any]:
    return _canonical(instance, "gm")["spellcasting"]["class"]["slots_current"]


def _living_ally_sheet() -> dict[str, Any]:
    presets = RUNTIME.builder_choices(None, {"locale": "en"})["quick_presets"]
    preset = next(row for row in presets if row["id"] == "stalwart_guardian")
    return RUNTIME.finalize_character(
        None, {**deepcopy(preset["draft"]), "locale": "en", "name": "Ally"},
    )


def _combat_engine() -> Dnd2024CombatEngine:
    return Dnd2024CombatEngine(BUNDLE, EncounterAccess.sandbox())


def _apply_events(engine: Any, instance: GameInstance, events: list[dict[str, Any]]) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": _next_id("inject"), "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:gap68-disintegrate",
    }
    applied = engine.apply_batch(instance, batch)
    assert applied.get("ok") is True and applied.get("applied") is True, applied
    return applied


def _resolve(engine: Any, instance: GameInstance, **payload: Any) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": _next_id(str(payload.get("type") or "intent")),
        "expected_version": version, "submitted_by": "gm", **payload,
    }
    return engine.resolve_intent(instance, intent, SequenceRng([1] * 80))


def _set_turn(engine: Any, instance: GameInstance, actor_id: str = PLAYER) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    slots = combat.get("turn_slots") or []
    combat["turn_index"] = next(
        index for index, slot in enumerate(slots)
        if str(slot.get("actor_id") or "") == actor_id
    )
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, actor_id),
    )


def _dust_events(target: str = ALLY, *, damage: int = 500) -> list[dict[str, Any]]:
    return [
        {
            "type": "resource.changed", "resource": "hp", "target_id": target,
            "delta": -damage, "amount": damage, "damage_type": "force",
            "critical": False, "rolls": [], "source_actor_id": "enemy:caster",
        },
        {"type": DISINTEGRATED_EVENT, "actor_id": target, "source": "spell:disintegrate"},
    ]


def _rich_ally_sheet() -> dict[str, Any]:
    sheet = _living_ally_sheet()
    sheet["inventory"] = [
        {"name": "Robe", "type": "clothing", "qty": 1, "item_ref": "item:robe", "rarity": "none"},
        # Duplicate ref on a second row without instance_id must NOT break removal.
        {"name": "Robe 2", "type": "clothing", "qty": 1, "item_ref": "item:robe", "rarity": "none"},
        {"name": "Custom Cloth", "type": "clothing", "qty": 1, "item_ref": "item:custom_cloth"},
        {"name": "Healing Potion", "type": "potion", "qty": 1,
         "item_ref": "item:potion_of_healing", "rarity": "common"},
    ]
    sheet["equipment"] = [
        {"name": "Dagger", "type": "weapon", "qty": 2, "item_ref": "item:dagger", "rarity": "none"},
        {"name": "Health Amulet", "type": "wondrous", "qty": 1,
         "item_ref": "item:amulet_of_health", "rarity": "rare"},
    ]
    return sheet


def _start_combat(*, rich_ally: bool = False, enemy_hp: int = 40):
    sheet = _living_ally_sheet()
    # Use a cleric-caster sheet with revive spells + disintegrate + wish prepared.
    from tests.rulesets.test_dnd2024_undead import _sheet as cleric_sheet

    sheet = deepcopy(cleric_sheet(17))
    magic = sheet["ruleset_character"]["spellcasting"]["class"]
    prepared = magic.setdefault("prepared_spell_refs", [])
    for ref in (
        "spell:revivify", "spell:raise_dead", "spell:resurrection",
        "spell:wish", "spell:disintegrate",
    ):
        if ref not in prepared:
            prepared.append(ref)
    magic["slots_current"].update({"3": 3, "5": 2, "6": 2, "7": 2, "9": 2})

    engine = _combat_engine()
    instance = GameInstance(
        game_key=("test", "dnd2024-gap68", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Hero", "character_sheet": sheet}
    instance.players["ally"] = {
        "character_name": "Ally",
        "character_sheet": _rich_ally_sheet() if rich_ally else _living_ally_sheet(),
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    _clock(instance, 1000)

    enemy = {
        "id": "goblin-1", "name": "Goblin", "hp": enemy_hp, "max_hp": enemy_hp,
        "armor_class": 12, "speed": 30, "position": 20, "initiative_modifier": 2,
        "abilities": {"str": 8, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
        "saving_throws": {"dex": 0, "con": 0, "wis": 0},
        "attacks": [{"id": "s", "name": "S", "attack_bonus": 4, "damage": "1d4",
                     "damage_type": "slashing", "range": 5}],
    }
    started = _resolve(
        engine, instance, type="combat.start", enemies=[enemy],
        player_positions={"gm": 5, "ally": 5},
    )
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    return engine, instance


# --- pure helpers -------------------------------------------------------------


def test_disintegration_cast_events_pure_edges() -> None:
    dmg = [{"type": "resource.changed", "resource": "hp", "target_id": ALLY, "delta": -50}]
    # Non-disintegrate spells never produce dust.
    assert disintegration_cast_events("spell:fireball", dmg, {ALLY: 40}, {ALLY: 0}) == []
    # Already at 0 HP or saved above 0 HP does not dust.
    assert disintegration_cast_events("spell:disintegrate", dmg, {ALLY: 0}, {ALLY: 0}) == []
    assert disintegration_cast_events("spell:disintegrate", dmg, {ALLY: 40}, {ALLY: 1}) == []
    assert disintegration_cast_events(
        "spell:disintegrate", dmg + [dict(dmg[0])], {ALLY: 40}, {ALLY: 0},
    ) == [{"type": DISINTEGRATED_EVENT, "actor_id": ALLY, "source": "spell:disintegrate"}]
    # Missing ledger entry fails safe (never guesses death).
    assert disintegration_cast_events("spell:disintegrate", dmg, {ALLY: 40}, {}) == []


def test_revival_forbidden_refusal_and_magic_row_detection() -> None:
    assert revival_forbidden_refusal({}, "spell:revivify") is None
    ban = {"revival_forbidden": {
        "source": "spell:disintegrate", "allowed_spells": ["spell:true_resurrection"],
    }}
    assert revival_forbidden_refusal(ban, "spell:true_resurrection") is None
    assert revival_forbidden_refusal(ban, "true_resurrection") is None
    for ref in ("spell:revivify", "spell:raise_dead", "spell:resurrection", ""):
        refusal = revival_forbidden_refusal(ban, ref)
        assert refusal is not None and refusal[0] == REVIVAL_FORBIDDEN_CODE

    assert is_magic_item_row(BUNDLE, {"item_ref": "item:dagger"}) is False
    assert is_magic_item_row(BUNDLE, {"item_ref": "item:dagger", "rarity": "none"}) is False
    assert is_magic_item_row(BUNDLE, {"item_ref": "item:potion_of_healing"}) is True
    assert is_magic_item_row(BUNDLE, {"item_ref": "item:custom_cloth"}) is False
    # Enchantment layer row is magic even when its base is mundane.
    layer_id = "armor_of_acid_resistance"
    assert is_magic_item_row(BUNDLE, {
        "item_ref": f"item:{layer_id}", "base_item_ref": "item:chain_mail",
    }) is True


def test_reducer_guard_hp_above_zero_and_idempotence() -> None:
    snapshot = {"ruleset_state": {"combat": {}}, "characters": {
        "ally": {"resources": {"hp": 6}, "conditions": {}},
    }}
    ev = {"type": DISINTEGRATED_EVENT, "actor_id": ALLY, "source": "spell:disintegrate"}
    # Positive HP (e.g. held damage not yet applied) is a no-op.
    reduce_disintegrated(snapshot, ev)
    assert snapshot["characters"]["ally"]["resources"]["hp"] == 6
    assert "revival_forbidden" not in snapshot["characters"]["ally"]

    snapshot["characters"]["ally"]["resources"]["hp"] = 0
    reduce_disintegrated(snapshot, ev)
    once = deepcopy(snapshot)
    reduce_disintegrated(snapshot, ev)
    assert snapshot == once
    assert snapshot["characters"]["ally"]["conditions"]["dead"]["source"] == "spell:disintegrate"
    with pytest.raises(Exception):
        reduce_disintegrated(snapshot, {**ev, "unexpected": 1})


# --- end-to-end spell cast & dust state ---------------------------------------


def test_real_disintegrate_cast_dusts_lethal_target_not_survivor() -> None:
    engine, instance = _start_combat(enemy_hp=1)
    _set_turn(engine, instance)
    cast = _resolve(
        engine, instance, type="cast_spell", actor_id=PLAYER,
        spell_ref="spell:disintegrate", slot_level=6, target_ids=["enemy:goblin-1"],
    )
    assert cast["ok"] is True, cast
    events = cast["event_batch"]["events"]
    assert any(
        e.get("type") == DISINTEGRATED_EVENT and e.get("actor_id") == "enemy:goblin-1"
        for e in events
    ), events
    assert engine.apply_batch(instance, cast["event_batch"])["applied"] is True
    enemy = ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]
    assert enemy["hp"] == 0 and "defeated" in enemy["conditions"]
    assert enemy["revival_forbidden"]["allowed_spells"] == ["spell:true_resurrection"]

    # A healthy target that survives the damage is NOT dusted.
    engine2, instance2 = _start_combat(enemy_hp=400)
    _set_turn(engine2, instance2)
    cast2 = engine2.resolve_intent(instance2, {
        "intent_id": _next_id("cast"), "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance2).get("version", 0) or 0),
        "submitted_by": "gm", "actor_id": PLAYER, "spell_ref": "spell:disintegrate",
        "slot_level": 6, "target_ids": ["enemy:goblin-1"],
    }, _MinRng())
    assert cast2["ok"] is True, cast2
    assert not [e for e in cast2["event_batch"]["events"] if e.get("type") == DISINTEGRATED_EVENT]
    assert engine2.apply_batch(instance2, cast2["event_batch"])["applied"] is True
    enemy2 = ruleset_runtime.state(instance2)["combat"]["enemies"]["goblin-1"]
    assert enemy2["hp"] > 0 and "revival_forbidden" not in enemy2


def test_ignored_dusting_event_preserves_a_surviving_players_items() -> None:
    engine, instance = _start_combat(rich_ally=True)
    before = deepcopy(instance.get_character_sheet("ally"))

    _apply_events(engine, instance, _dust_events(damage=1))

    canonical = _canonical(instance, "ally")
    assert canonical["resources"]["hp"] > 0
    assert "revival_forbidden" not in canonical
    after = instance.get_character_sheet("ally")
    assert after["inventory"] == before["inventory"]
    assert after["equipment"] == before["equipment"]


def test_player_dust_kills_immediately_strips_nonmagical_items_no_corpse() -> None:
    engine, instance = _start_combat(rich_ally=True)
    # Attune to a magic item to verify attunement is also ended on dust-death.
    _apply_events(engine, instance, [
        {"type": "dnd2024.concentration.started", "actor_id": ALLY,
         "spell_ref": "spell:shield_of_faith", "target_ids": [ALLY]},
    ] + _dust_events())

    canonical = _canonical(instance, "ally")
    assert canonical["resources"]["hp"] == 0
    dead = canonical["conditions"]["dead"]
    assert dead["source"] == "spell:disintegrate" and dead["died_at"] == 1000
    for code in ("unconscious", "death_saves", "stable"):
        assert code not in canonical["conditions"]
    assert canonical["revival_forbidden"] == {
        "source": "spell:disintegrate", "allowed_spells": ["spell:true_resurrection"],
    }
    assert not (canonical.get("spellcasting", {}).get("class", {}).get("concentration"))

    sheet = instance.get_character_sheet("ally")
    live_refs = [
        str(row.get("item_ref"))
        for row in (sheet.get("inventory") or []) + (sheet.get("equipment") or [])
        if isinstance(row, dict)
    ]
    assert "item:robe" not in live_refs
    assert "item:dagger" not in live_refs
    assert "item:custom_cloth" not in live_refs
    assert "item:potion_of_healing" in live_refs and "item:amulet_of_health" in live_refs
    eq_refs = [str(r).split("@", 1)[0] for r in canonical["equipment"].get("item_refs") or []]
    assert "item:dagger" not in eq_refs

    # Dust leaves no ordinary revivable/animatable humanoid corpse object.
    scene = ruleset_runtime.state(instance)["combat"].get("scene_objects") or {}
    assert REM_ID not in scene


# --- three revive scenes + Wish + GM override ---------------------------------


def test_combat_revivify_and_wish_duplicate_refused_then_gm_revive_clears() -> None:
    engine, instance = _start_combat()
    _apply_events(engine, instance, _dust_events())
    _set_turn(engine, instance)
    slot3_before = _slots_current(instance)["3"]
    slot9_before = _slots_current(instance)["9"]

    revivify = {
        "type": "cast_spell", "actor_id": PLAYER, "spell_ref": "spell:revivify",
        "slot_level": 3, "target_ids": [ALLY],
    }
    check = engine.validate_intent(instance, {
        "intent_id": _next_id("v"), "expected_version": int(
            ruleset_runtime.state(instance).get("version", 0) or 0,
        ), "submitted_by": "gm", **revivify,
    })
    assert check["ok"] is False and check["code"] == REVIVAL_FORBIDDEN_CODE, check
    refused = _resolve(engine, instance, **revivify)
    assert refused["ok"] is False and refused.get("code") == REVIVAL_FORBIDDEN_CODE, refused
    assert _slots_current(instance)["3"] == slot3_before

    wish_dup = {
        "type": "cast_spell", "actor_id": PLAYER, "spell_ref": "spell:wish",
        "slot_level": 9, "branch": "duplicate_spell",
        "replicate": {"spell_ref": "spell:revivify", "target_id": ALLY},
    }
    refused_wish = _resolve(engine, instance, **wish_dup)
    assert refused_wish["ok"] is False
    assert refused_wish.get("code") == REVIVAL_FORBIDDEN_CODE, refused_wish
    assert _slots_current(instance)["9"] == slot9_before

    # GM-mediated revival (also used to settle a Wish reshape-reality grant)
    # revives and clears the ban; a later ordinary death is revivable again.
    revived = engine.revive_player(instance, "ally", 5)
    assert revived.get("applied") is True or revived.get("ok") is True, revived
    canon_after = _canonical(instance, "ally")
    assert "revival_forbidden" not in canon_after and "dead" not in canon_after["conditions"]
    _apply_events(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY, "condition": "dead",
        "source": "test:normal-death",
    }])
    _set_turn(engine, instance)
    ok_cast = _resolve(engine, instance, **revivify)
    assert ok_cast["ok"] is True, ok_cast


@pytest.mark.parametrize(("spell_ref", "slot"), [
    ("spell:revivify", 3),
    ("spell:raise_dead", 5),
    ("spell:resurrection", 7),
])
def test_field_revive_family_refused_by_dust(spell_ref: str, slot: int) -> None:
    runtime, instance = _field_setup(
        slots={"3": 2, "5": 2, "7": 1, "9": 2}, clock=1000, ally_alive=True,
    )
    magic = _canonical(instance, "gm")["spellcasting"]["class"]
    for ref in ("spell:revivify", "spell:raise_dead", "spell:resurrection", "spell:wish"):
        if ref not in magic["prepared_spell_refs"]:
            magic["prepared_spell_refs"].append(ref)
    field_engine = Dnd2024FieldEngine(BUNDLE)
    _apply_events(field_engine, instance, _dust_events())

    slots_before = dict(_slots_current(instance))
    refused = _field_cast(runtime, instance, spell_ref, slot)
    assert refused["ok"] is False and refused["code"] == REVIVAL_FORBIDDEN_CODE, refused
    assert _slots_current(instance) == slots_before

    if spell_ref == "spell:revivify":
        wish_ref = {
            "intent_id": _next_id("wish"), "type": "cast_spell",
            "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
            "submitted_by": "gm", "actor_id": PLAYER, "spell_ref": "spell:wish",
            "slot_level": 9, "branch": "duplicate_spell",
            "replicate": {"spell_ref": "spell:revivify", "target_id": ALLY},
        }
        wish_out = runtime.resolve_intent(instance, wish_ref, NoRollRng())
        assert wish_out["ok"] is False and wish_out.get("code") == REVIVAL_FORBIDDEN_CODE, wish_out

    # Positive control: once ban is cleared by a real revive, ordinary revivify
    # within 1 minute of death succeeds and consumes the slot (clock is 1000).
    _apply_events(field_engine, instance, [{
        "type": "dnd2024.character.revived", "actor_id": ALLY, "hp": 5,
    }])
    _apply_events(field_engine, instance, [{
        "type": "condition.applied", "target_id": ALLY, "condition": "dead",
        "source": "test:ordinary",
    }])
    ok_revive = _field_cast(runtime, instance, "spell:revivify", 3)
    assert ok_revive["ok"] is True, ok_revive


def test_exploration_preview_and_resolve_refuse_dust() -> None:
    runtime, instance = _field_setup(
        slots={"3": 2, "5": 2}, clock=1000, ally_alive=True,
    )
    # Give ally nonmagical gear to exercise exploration live-sheet strip too.
    sheet = instance.get_character_sheet("ally")
    sheet["inventory"] = [
        {"name": "Rope", "type": "gear", "qty": 1, "item_ref": "item:hempen_rope"},
        {"name": "Potion", "type": "potion", "qty": 1,
         "item_ref": "item:potion_of_healing", "rarity": "common"},
    ]
    instance.set_character_sheet("ally", sheet)

    exploration = Dnd2024ExplorationEngine(BUNDLE)
    _apply_events(exploration, instance, _dust_events())

    after_sheet = instance.get_character_sheet("ally")
    inv_refs = [str(r.get("item_ref")) for r in after_sheet.get("inventory") or []]
    assert "item:hempen_rope" not in inv_refs and "item:potion_of_healing" in inv_refs
    assert "revival_forbidden" in _canonical(instance, "ally")

    for ref, slot in (("spell:revivify", 3), ("spell:raise_dead", 5)):
        version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
        intent = {
            "intent_id": _next_id("exp"), "type": "exploration.cast_spell",
            "expected_version": version, "submitted_by": "gm", "actor_id": PLAYER,
            "spell_ref": ref, "slot_level": slot, "target_ids": [ALLY],
        }
        preview = exploration.validate_intent(instance, intent)
        assert preview["ok"] is False and preview["code"] == REVIVAL_FORBIDDEN_CODE, preview
        out = exploration.resolve_intent(instance, intent, NoRollRng())
        assert out["ok"] is False and out.get("code") == REVIVAL_FORBIDDEN_CODE, out
    assert _slots_current(instance)["3"] == 2 and _slots_current(instance)["5"] == 2
