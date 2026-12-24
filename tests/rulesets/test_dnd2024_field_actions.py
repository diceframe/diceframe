"""PR-3: out-of-combat (field) settlement -- the combat engine outside initiative.

Every assertion goes through ``resolve_intent`` -> ``apply_batch`` and lands on
the event stream or the canonical state, the same two calls the web layer
makes.  The field path shares the combat builders and reducer, so the tests
also pin what the absence of combat must remove: no action economy, no battle
map, no initiative, and a stable refusal code for hostile targets.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_channel_healing as healing
import test_dnd2024_failed_d20_windows as windows
import test_dnd2024_spellbook_items as spellbook
from dnd2024_monk_common import SequenceRng
from src.engine import world_state
from src.engine.game_instance import GameInstance
from src.engine.world_events import advance_game_time
from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control as set_seat_control
from src.engine.world_state import clock_to_minutes
from src.rulesets.dnd2024.combat.engine import Dnd2024CombatEngine
from src.rulesets.dnd2024.field.engine import (
    RITUAL_SURCHARGE_SECONDS,
    Dnd2024FieldEngine,
)
from src.rulesets.dnd2024.field.scope import (
    FIELD_ACTION_UNSUPPORTED,
    HOSTILE_ACTION_REQUIRES_COMBAT,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_transactions
from src.webui.services.ruleset_gameplay import _automatic_segment
from src.webui.services.ruleset_transactions import execute_intent_transaction

POTION = "item:potion_of_healing"

#: Test-local narrative entry for a long-cast sample outside batch 1.
_SCRYING_ENTRY = {
    "schema_version": 1, "kind": "spell_narrative", "id": "scrying",
    "source_ref": "srd-5.2.1:p1:scrying", "automation_level": "guided",
    "spell": "scrying", "summary": "test narrative entry",
    "targets": {"kind": "self", "required": False, "max": 1},
    "auto_facts": [],
}


def _ensure_scrying(runtime: Dnd2024Runtime) -> None:
    loaded = runtime.load_bundle("en")
    loaded.entities.setdefault("spell_narrative", {}).setdefault("scrying", _SCRYING_ENTRY)

POTION_DEFINITION = {
    "schema_version": 1, "kind": "item", "id": "potion_of_healing",
    "source_ref": "test:item:potion_of_healing", "automation_level": "deterministic",
    "item_type": "potion", "consumable": True,
    "activation": {
        "cost": "action", "target": "self",
        "effect": {"mode": "healing", "healing": "2d4+2"},
    },
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    loaded = runtime.load_bundle("en")
    loaded.entities["item"].setdefault("potion_of_healing", deepcopy(POTION_DEFINITION))
    # Test-local narrative entry: the field timing tests use Scrying as a
    # long-cast sample; the shipped narrative directory only carries batch 1.
    loaded.entities.setdefault("spell_narrative", {}).setdefault("scrying", _SCRYING_ENTRY)
    return loaded


@pytest.fixture(scope="module")
def sheets(runtime: Dnd2024Runtime, bundle) -> dict[str, dict]:
    return {
        "fighter2": windows._fighter(runtime, 2),
        "fighter5": windows._fighter(runtime, 5),
        "paladin5": healing._paladin_sheet(bundle, 5),
        "cleric5": healing._cleric_sheet(bundle, 5),
        "wizard1": spellbook._wizard_sheet(runtime),
        "wizard5": spellbook._wizard_sheet(runtime, level=5, prepared=True),
        "bard7": windows._bard(runtime, 7),
    }


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _instance(
    sheet: dict, *, uid: str = "gm", others: dict[str, dict] | None = None,
) -> GameInstance:
    instance = GameInstance(
        game_key=("test", "dnd2024-field", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    sheet = deepcopy(sheet)
    instance.players[uid] = {"character_name": "Hero", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    for other_uid, other_sheet in (others or {}).items():
        instance.players[other_uid] = {
            "character_name": "Ally", "character_sheet": deepcopy(other_sheet),
        }
    return instance


def _setup(
    bundle, sheet: dict, *, uid: str = "gm", others: dict[str, dict] | None = None,
) -> tuple[Dnd2024FieldEngine, GameInstance]:
    instance = _instance(sheet, uid=uid, others=others)
    return Dnd2024FieldEngine(bundle, EncounterAccess.sandbox()), instance


def _state(instance: GameInstance) -> dict[str, Any]:
    return ruleset_runtime.state(instance)


def _combat(instance: GameInstance) -> dict[str, Any]:
    return _state(instance)["combat"]


def _canonical(instance: GameInstance, uid: str = "gm") -> dict[str, Any]:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _version(instance: GameInstance) -> int:
    return int(_state(instance).get("version", 0) or 0)


def _intent(instance: GameInstance, intent_type: str, **fields: Any) -> dict[str, Any]:
    return {
        "intent_id": f"field-{intent_type}-{_version(instance)}",
        "type": intent_type,
        "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        **fields,
    }


def _resolve(
    engine, instance: GameInstance, intent: dict[str, Any], *,
    rolls: list[int] | None = None,
) -> dict[str, Any]:
    return engine.resolve_intent(instance, intent, SequenceRng(list(rolls or [])))


def _apply(engine, instance: GameInstance, resolved: dict[str, Any]) -> list[dict[str, Any]]:
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _reserve(engine, instance: GameInstance, **fields: Any):
    """Submit a narrative reserve intent, apply it and return its record."""

    resolved = _resolve(
        engine, instance,
        _intent(instance, "cast_spell", narrative_stage="reserve", **fields),
    )
    events = _apply(engine, instance, resolved)
    record = next(
        event for event in events if event["type"] == "dnd2024.spell.narrative_reserved"
    )
    return resolved, events, record


def _confirm(engine, instance: GameInstance, record: dict[str, Any], **fields: Any):
    params: dict[str, Any] = {
        "spell_ref": record["spell_ref"], "slot_level": record["slot_level"],
        "ritual": record["ritual"], "narrative_stage": "confirm",
        "reservation_id": record["reservation_id"], "material_confirmed": True,
    }
    params.update(fields)
    return _resolve(engine, instance, _intent(instance, "cast_spell", **params))


def _narrative_cast(engine, instance: GameInstance, **fields: Any):
    _, _, record = _reserve(engine, instance, **fields)
    resolved = _confirm(engine, instance, record)
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)
    return resolved, events


def _of_type(events: list[dict[str, Any]], event_type: str) -> list[dict[str, Any]]:
    return [event for event in events if event.get("type") == event_type]


def _field_clean(instance: GameInstance) -> None:
    """No active combat, no initiative, no action economy was minted."""

    combat = _combat(instance)
    assert str(combat.get("status") or "") != "active"
    assert not combat.get("initiative")
    assert combat.get("economy") == {}


def _seconds(result: dict[str, Any]) -> int:
    return int(result["time_cost_seconds"])


def _druid_sheet(runtime: Dnd2024Runtime, level: int = 2) -> dict:
    """A druid built through the real chain with a legal known form (wolf)."""

    from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

    draft = windows.monk_draft(runtime, "en")
    draft.update(
        class_ref="class:druid",
        class_skill_refs=["skill:animal_handling", "skill:nature"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:druid_a",
        base_abilities={"str": 10, "dex": 13, "con": 14, "int": 8, "wis": 15, "cha": 12},
    )
    choices = runtime.builder_choices(None, draft)
    taken = set(draft["class_skill_refs"])
    draft["species_skill_refs"] = [
        item["ref"] for item in choices["species_skills"] if item["ref"] not in taken
    ][: choices["species_skill_count"]]
    draft["class_tool_refs"] = [
        item["ref"] for item in choices["class_tools"]
    ][: choices["class_tool_count"]]

    def _spell_choices(level_number: int) -> dict:
        options = Dnd2024SpellSelection(runtime.load_bundle("en")).options(
            "class:druid", level_number,
        )
        need = options["requirements"]
        return {
            "cantrip_refs": [
                row["ref"] for row in options["cantrips"]
            ][: int(need["cantrip_count"])],
            "prepared_spell_refs": [
                row["ref"] for row in options["leveled_spells"]
            ][: int(need["prepared_spell_count"])],
            "spellbook_refs": [
                row["ref"] for row in options["leveled_spells"]
            ][: int(need.get("spellbook_minimum") or 0)],
        }

    draft["class_spell_choices"] = _spell_choices(1)
    sheet = runtime.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < level:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        picks: dict[str, Any] = {"class_spell_choices": _spell_choices(next_level)}
        preview = runtime.preview_advancement(None, sheet, picks)
        options = (preview.get("form_requirements") or {}).get("known_form_options")
        if options:
            count = int(preview["form_requirements"]["known_form_count"])
            refs = [row["ref"] for row in options]
            preferred = ["wolf"] if "wolf" in refs else []
            picks["known_form_refs"] = (
                preferred + [ref for ref in refs if ref not in preferred]
            )[:count]
            preview = runtime.preview_advancement(None, sheet, picks)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, picks)
    return sheet


# ---------------------------------------------------------------------------
# transaction helpers (the service layer owns the world clock)
# ---------------------------------------------------------------------------


async def _no_preflight() -> None:
    return None


async def _no_save(instance: Any) -> None:
    return None


def _active(instance: Any) -> bool:
    combat = ruleset_runtime.read_state(instance).get("combat") or {}
    return str(combat.get("status") or "") == "active"


async def _submit(
    instance: GameInstance, runtime: Dnd2024Runtime, intent: dict[str, Any],
    *, advance_adventure_world: Any = None,
) -> Any:
    return await execute_intent_transaction(
        instance, runtime, intent,
        effective_requester="gm", requester_is_gm=True,
        preflight=_no_preflight,
        bind_grid_start=lambda *_args, **_kwargs: None,
        project_public_batch=lambda *_args, **_kwargs: None,
        automatic_segment=_automatic_segment,
        save_instance=_no_save,
        rng_factory=lambda: SequenceRng([4, 4, 4, 4, 4]),
        is_combat_active=_active,
        advance_adventure_world=advance_adventure_world,
    )


async def _submit_reserve(instance: GameInstance, runtime: Dnd2024Runtime, **fields: Any):
    return await _submit(
        instance, runtime,
        _intent(instance, "cast_spell", narrative_stage="reserve", **fields),
    )


async def _submit_confirm(
    instance: GameInstance, runtime: Dnd2024Runtime, record: dict[str, Any],
    *, advance_adventure_world: Any = None, **fields: Any,
):
    params: dict[str, Any] = {
        "spell_ref": record["spell_ref"], "slot_level": record["slot_level"],
        "ritual": record["ritual"], "narrative_stage": "confirm",
        "reservation_id": record["reservation_id"], "material_confirmed": True,
    }
    params.update(fields)
    extra = (
        {} if advance_adventure_world is None
        else {"advance_adventure_world": advance_adventure_world}
    )
    return await _submit(
        instance, runtime, _intent(instance, "cast_spell", **params), **extra,
    )


def _clock(instance: GameInstance) -> int:
    return clock_to_minutes(instance.world_state["clock"])


# ---------------------------------------------------------------------------
# 1. non-hostile capabilities settle outside combat
# ---------------------------------------------------------------------------


def test_second_wind_settles_out_of_combat_and_spends_the_use(
    bundle, sheets,
) -> None:
    engine, instance = _setup(bundle, sheets["fighter2"])
    canonical = _canonical(instance)
    canonical["resources"]["hp"] = 5
    before_uses = int(canonical["resources"]["class"]["second_wind"]["current"])

    resolved = _resolve(engine, instance, _intent(instance, "class_capability", capability_id="second_wind"))
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    assert _seconds(resolved) == 6
    assert int(_canonical(instance)["resources"]["class"]["second_wind"]["current"]) == before_uses - 1
    hp = int(_canonical(instance)["resources"]["hp"])
    assert hp > 5
    assert _of_type(events, "resource.changed")
    assert not _of_type(events, "dnd2024.action.spent")
    assert _of_type(events, "intent.submitted")[0]["context"] == "field"
    assert not _of_type(events, "dnd2024.combat.started")


def test_lay_on_hands_spends_only_the_declared_pool(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["paladin5"])
    canonical = _canonical(instance)
    canonical["resources"]["hp"] = 10
    before_pool = int(canonical["resources"]["class"]["lay_on_hands"]["current"])

    intent = _intent(
        instance, "class_capability", capability_id="lay_on_hands",
        target_id="player:gm", healing_amount=7,
    )
    resolved = _resolve(engine, instance, intent)
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    assert _seconds(resolved) == 6
    assert int(_canonical(instance)["resources"]["class"]["lay_on_hands"]["current"]) == before_pool - 7
    assert int(_canonical(instance)["resources"]["hp"]) == 17
    spent = _of_type(events, "dnd2024.class_resource.spent")
    assert [row.get("amount") for row in spent] == [7]
    assert not _of_type(events, "dnd2024.action.spent")


def test_a_creature_target_capability_requires_a_named_target(bundle, sheets) -> None:
    """The shared gate refuses a creature-target capability with no target."""

    engine, instance = _setup(bundle, sheets["paladin5"])
    intent = _intent(
        instance, "class_capability", capability_id="lay_on_hands",
        healing_amount=7,
    )
    refusal = engine.validate_intent(instance, intent)
    assert refusal == {
        "ok": False,
        "code": "INVALID_INTENT",
        "error": "this capability requires a creature target",
    }


def test_a_creature_target_capability_rejects_an_unknown_actor(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["paladin5"])
    intent = _intent(
        instance, "class_capability", capability_id="lay_on_hands",
        target_id="player:nobody", healing_amount=7,
    )
    refusal = engine.validate_intent(instance, intent)
    assert refusal["ok"] is False
    assert refusal["code"] == "INVALID_INTENT"
    assert "player actor does not exist" in refusal["error"]


def test_healing_spell_targets_an_ally_and_spends_a_slot(bundle, sheets) -> None:
    engine, instance = _setup(
        bundle, sheets["cleric5"], others={"ally": sheets["fighter2"]},
    )
    _canonical(instance, "ally")["resources"]["hp"] = 4
    _canonical(instance)["resources"]["hp"] = 20
    before_slots = dict(_canonical(instance)["spellcasting"]["class"]["slots_current"])

    intent = _intent(
        instance, "cast_spell", spell_ref="spell:cure_wounds", slot_level=1,
        target_id="player:ally",
    )
    resolved = _resolve(engine, instance, intent, rolls=[3, 4])
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    assert _seconds(resolved) == 6
    slots = _canonical(instance)["spellcasting"]["class"]["slots_current"]
    assert int(slots["1"]) == int(before_slots["1"]) - 1
    assert int(_canonical(instance, "ally")["resources"]["hp"]) > 4
    cast = _of_type(events, "dnd2024.spell.cast")[0]
    assert cast["context"] == "field"
    assert not _of_type(events, "dnd2024.action.spent")
    assert _of_type(events, "resource.changed")


def test_temp_hp_spell_settles_out_of_combat(bundle, sheets) -> None:
    sheet = deepcopy(sheets["wizard5"])
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:false_life")
    block["spellbook_refs"].append("spell:false_life")
    engine, instance = _setup(bundle, sheet)

    intent = _intent(
        instance, "cast_spell", spell_ref="spell:false_life", slot_level=1,
        target_id="self",
    )
    resolved = _resolve(engine, instance, intent, rolls=[3, 3])
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    assert _seconds(resolved) == 6
    grants = _of_type(events, "resource.changed")
    assert any(row.get("resource") == "temp_hp" for row in grants)
    assert int(_canonical(instance)["resources"].get("temp_hp", 0) or 0) > 0


def test_item_activation_heals_without_consuming_an_action(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["fighter2"])
    sheet = deepcopy(sheets["fighter2"])
    sheet["inventory"] = [{"name": POTION, "item_ref": POTION, "type": "potion", "qty": 1}]
    sheet["ruleset_character"]["inventory"] = list(sheet["inventory"])
    engine, instance = _setup(bundle, sheet)
    _canonical(instance)["resources"]["hp"] = 4

    intent = _intent(
        instance, "activate_item", item_ref=POTION, target_id="player:gm",
    )
    resolved = _resolve(engine, instance, intent, rolls=[2, 2])
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    assert _seconds(resolved) == 6
    assert int(_canonical(instance)["resources"]["hp"]) > 4
    assert _of_type(events, "dnd2024.item.activated")
    assert _of_type(events, "dnd2024.item.consumed")
    assert not _of_type(events, "dnd2024.action.spent")


# ---------------------------------------------------------------------------
# 2. hostile intents are refused with a stable snake_case code
# ---------------------------------------------------------------------------


def test_hostile_target_is_refused_and_state_is_untouched(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["cleric5"])
    before = deepcopy(_state(instance))

    intent = _intent(
        instance, "cast_spell", spell_ref="spell:cure_wounds", slot_level=1,
        target_id="enemy:goblin-1",
    )
    resolved = _resolve(engine, instance, intent)

    assert resolved["ok"] is False
    assert resolved["code"] == HOSTILE_ACTION_REQUIRES_COMBAT
    assert resolved["code"] not in ("INVALID_INTENT", "INTENT_REJECTED")
    assert _state(instance) == before


def test_hostile_intent_types_are_refused_out_of_combat(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["fighter2"])
    before = deepcopy(_state(instance))

    resolved = _resolve(
        engine, instance,
        _intent(
            instance, "attack", target_id="enemy:goblin-1",
            weapon_ref="item:greatsword",
        ),
    )

    assert resolved["ok"] is False
    assert resolved["code"] == HOSTILE_ACTION_REQUIRES_COMBAT
    assert _state(instance) == before


def test_hostile_class_capability_is_refused(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["paladin5"])
    before = deepcopy(_state(instance))

    resolved = _resolve(
        engine, instance,
        _intent(instance, "class_capability", capability_id="turn_undead"),
    )

    assert resolved["ok"] is False
    assert resolved["code"] == HOSTILE_ACTION_REQUIRES_COMBAT
    assert _state(instance) == before


# ---------------------------------------------------------------------------
# 3. standing effects settle out of combat with a world-clock ending
# ---------------------------------------------------------------------------


def test_buff_spell_gets_a_field_deadline(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["wizard5"])
    now = _clock(instance)

    resolved = _resolve(
        engine, instance,
        _intent(
            instance, "cast_spell", spell_ref="spell:mage_armor", slot_level=1,
            target_id="self",
        ),
    )
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    applied = _of_type(events, "condition.applied")
    assert len(applied) == 1
    assert applied[0]["expires_at_minute"] == now + 480
    assert _canonical(instance)["conditions"]["mage_armored"]["expires_at_minute"] == now + 480


def test_bardic_grant_settles_out_of_combat_with_expiry(bundle, sheets) -> None:
    engine, instance = _setup(
        bundle, sheets["bard7"], others={"ally": sheets["fighter2"]},
    )
    now = _clock(instance)

    resolved = _resolve(
        engine, instance,
        _intent(
            instance, "class_capability", capability_id="bardic_inspiration",
            target_id="player:ally",
        ),
    )
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    granted = _of_type(events, "dnd2024.bardic.granted")
    assert len(granted) == 1
    assert granted[0]["expires_at_minute"] == now + 60
    assert _combat(instance)["bardic_instances"]


def test_reaction_casting_is_not_available_out_of_combat(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["wizard5"])

    resolved = _resolve(
        engine, instance,
        _intent(
            instance, "cast_spell", spell_ref="spell:feather_fall", slot_level=1,
            target_id="self",
        ),
    )

    assert resolved["ok"] is False
    assert resolved["code"] == FIELD_ACTION_UNSUPPORTED


def test_item_spell_list_activation_is_refused_out_of_combat(bundle, sheets) -> None:
    """A spell-list item casts in combat only: the field path refuses it."""

    engine, instance = _setup(bundle, sheets["wizard5"])
    before = deepcopy(_state(instance))

    resolved = _resolve(
        engine, instance,
        _intent(
            instance, "activate_item", item_ref="item:staff_of_the_magi",
            spell="invisibility", target_id="player:gm",
        ),
    )

    assert resolved["ok"] is False
    assert resolved["code"] == FIELD_ACTION_UNSUPPORTED
    assert _state(instance) == before


def test_wild_shape_assume_settles_out_of_combat(runtime, bundle) -> None:
    engine, instance = _setup(bundle, _druid_sheet(runtime, 2))

    resolved = _resolve(
        engine, instance,
        _intent(instance, "class_capability", capability_id="wild_shape_assume",
                form_ref="wolf"),
    )
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    assumed = _of_type(events, "dnd2024.form.assumed")
    assert len(assumed) == 1
    assert assumed[0]["form"]["form_ref"] == "wolf"
    assert _canonical(instance)["forms"]["active"]["form_ref"] == "wolf"


def test_font_of_magic_slot_creation_settles_out_of_combat(runtime, bundle) -> None:
    import test_dnd2024_spell_grants as grants

    engine, instance = _setup(bundle, grants._sheet(runtime, "class:sorcerer", 2))
    canonical = _canonical(instance)
    before_points = int(canonical["resources"]["class"]["sorcery_points"]["current"])

    resolved = _resolve(
        engine, instance,
        _intent(instance, "class_capability", capability_id="font_create_slot",
                slot_level=1),
    )
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    assert _seconds(resolved) == 6
    canonical = _canonical(instance)
    # A 1st-level slot costs 2 Sorcery Points in the 2024 table.
    assert int(canonical["resources"]["class"]["sorcery_points"]["current"]) == before_points - 2
    assert int((canonical["spellcasting"]["class"].get("font_slots") or {}).get("1", 0)) == 1
    assert _of_type(events, "dnd2024.spell.font_slot_created")
    assert not _of_type(events, "dnd2024.action.spent")


# ---------------------------------------------------------------------------
# 4. narrative spells cost no combat turn and still pay their resource
# ---------------------------------------------------------------------------


def test_narrative_cantrip_emits_narrative_events_and_cost(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["wizard5"])
    before = deepcopy(_canonical(instance)["spellcasting"]["class"]["slots_current"])

    reserve, _, record = _reserve(
        engine, instance, spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "cave wall"}],
    )
    assert reserve["time_cost_seconds"] is None
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"] == before

    resolved = _confirm(engine, instance, record)
    events = _apply(engine, instance, resolved)

    _field_clean(instance)
    assert _seconds(resolved) == 6
    cast = _of_type(events, "dnd2024.spell.cast")[0]
    assert cast["context"] == "field"
    narrative = _of_type(events, "dnd2024.spell.narrative")
    assert narrative and narrative[0]["spell_ref"] == "spell:light"
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"] == before


def test_narrative_levelled_spell_spends_its_slot_and_starts_concentration(
    bundle, sheets,
) -> None:
    engine, instance = _setup(bundle, sheets["wizard5"])
    before = int(_canonical(instance)["spellcasting"]["class"]["slots_current"]["1"])
    now = _clock(instance)

    resolved, events = _narrative_cast(
        engine, instance, spell_ref="spell:detect_magic", slot_level=1,
    )

    _field_clean(instance)
    assert _seconds(resolved) == 6
    assert int(_canonical(instance)["spellcasting"]["class"]["slots_current"]["1"]) == before - 1
    assert _of_type(events, "dnd2024.spell.narrative")
    started = _of_type(events, "dnd2024.concentration.started")
    assert len(started) == 1
    assert started[0]["expires_at_minute"] == now + 10
    holder = _canonical(instance)["spellcasting"]["class"]["concentration"]
    assert holder["spell_ref"] == "spell:detect_magic"
    assert holder["expires_at_minute"] == started[0]["expires_at_minute"]


# ---------------------------------------------------------------------------
# 5. time cost on the result, world clock in the transaction
# ---------------------------------------------------------------------------


def test_casting_time_bills_one_minute_for_a_minute_long_spell(bundle, sheets) -> None:
    sheet = deepcopy(sheets["wizard5"])
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:identify")
    block["spellbook_refs"].append("spell:identify")
    engine, instance = _setup(bundle, sheet)

    resolved, _ = _narrative_cast(
        engine, instance, spell_ref="spell:identify", slot_level=1,
        declarations=[{"kind": "object", "label": "a strange idol"}],
    )

    assert resolved["ok"] is True, resolved
    assert _seconds(resolved) == 60


def test_casting_time_bills_ten_minutes_for_a_ten_minute_spell(bundle, sheets) -> None:
    runtime = Dnd2024Runtime()
    sheet = spellbook._wizard_sheet(runtime, level=9, prepared=True)
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:scrying")
    block["spellbook_refs"].append("spell:scrying")
    engine, instance = _setup(bundle, sheet)

    resolved, _ = _narrative_cast(
        engine, instance, spell_ref="spell:scrying", slot_level=5,
    )
    assert _seconds(resolved) == 600


def test_ritual_casting_adds_the_surcharge(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["wizard1"])

    resolved, _ = _narrative_cast(
        engine, instance, spell_ref="spell:detect_magic",
        slot_level=0, ritual=True,
    )

    assert resolved["ok"] is True, resolved
    assert _seconds(resolved) == 6 + RITUAL_SURCHARGE_SECONDS
    _field_clean(instance)


def _holder(instance: GameInstance) -> dict[str, Any]:
    spellcasting = _canonical(instance).get("spellcasting") or {}
    holder = spellcasting.get("class")
    if not isinstance(holder, dict):
        holder = spellcasting
    return holder.get("concentration") or {}


@pytest.mark.asyncio
async def test_ten_minute_cast_keeps_concentration_until_ten_minutes_after_it_lands(
    bundle,
) -> None:
    runtime = Dnd2024Runtime()
    _ensure_scrying(runtime)
    sheet = spellbook._wizard_sheet(runtime, level=9, prepared=True)
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:scrying")
    block["spellbook_refs"].append("spell:scrying")
    instance = _instance(sheet)
    before_clock = _clock(instance)

    reserve = await _submit_reserve(
        instance, runtime, spell_ref="spell:scrying", slot_level=5,
    )
    assert reserve.ok is True, reserve.error
    outcome = await _submit_confirm(
        instance, runtime, reserve.result["reservation"],
    )

    assert outcome.ok is True, outcome.error
    assert outcome.result["time_advanced_minutes"] == 10
    assert _clock(instance) == before_clock + 10
    # The cast's own ten minutes must not eat the spell's ten-minute duration.
    assert outcome.result["world_expiry_batches"] == []
    assert _holder(instance).get("spell_ref") == "spell:scrying"
    assert _holder(instance).get("expires_at_minute") == before_clock + 10 + 10
    assert not [
        event for event in outcome.result["resolved_event_batches"][0]["events"]
        if event.get("type") == "dnd2024.concentration.ended"
    ]

    # Nine minutes later it is still running; the tenth minute ends it.
    advance_game_time(instance, 9)
    assert runtime.expire_world_clock(instance)["applied"] is False
    assert _holder(instance).get("spell_ref") == "spell:scrying"
    advance_game_time(instance, 1)
    swept = runtime.expire_world_clock(instance)
    assert swept["applied"] is True
    ended = _of_type(swept["event_batches"][0]["events"], "dnd2024.concentration.ended")
    assert any(event.get("reason") == "duration expired" for event in ended)
    assert not _holder(instance)


@pytest.mark.asyncio
async def test_ritual_concentration_survives_its_own_casting_time(bundle, sheets) -> None:
    runtime = Dnd2024Runtime()
    instance = _instance(sheets["wizard1"])
    before_clock = _clock(instance)

    reserve = await _submit_reserve(
        instance, runtime, spell_ref="spell:detect_magic",
        slot_level=0, ritual=True,
    )
    assert reserve.ok is True, reserve.error
    assert _clock(instance) == before_clock
    outcome = await _submit_confirm(
        instance, runtime, reserve.result["reservation"],
    )

    assert outcome.ok is True, outcome.error
    assert outcome.result["time_cost_seconds"] == 6 + RITUAL_SURCHARGE_SECONDS
    assert outcome.result["time_advanced_minutes"] == 11
    assert _clock(instance) == before_clock + 11
    assert outcome.result["world_expiry_batches"] == []
    assert _holder(instance).get("spell_ref") == "spell:detect_magic"
    assert _holder(instance).get("expires_at_minute") == before_clock + 11 + 10


@pytest.mark.asyncio
async def test_transaction_moves_the_world_clock_for_a_long_cast(bundle, sheets) -> None:
    runtime = Dnd2024Runtime()
    sheet = deepcopy(sheets["wizard5"])
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:identify")
    block["spellbook_refs"].append("spell:identify")
    instance = _instance(sheet)
    before_clock = _clock(instance)

    reserve = await _submit_reserve(
        instance, runtime, spell_ref="spell:identify", slot_level=1,
        declarations=[{"kind": "object", "label": "a sealed letter"}],
    )
    assert reserve.ok is True, reserve.error
    assert _clock(instance) == before_clock
    outcome = await _submit_confirm(
        instance, runtime, reserve.result["reservation"],
    )

    assert outcome.ok is True, outcome.error
    assert outcome.committed is True
    assert outcome.result["time_cost_seconds"] == 60
    assert outcome.result["time_advanced_minutes"] == 1
    assert _clock(instance) == before_clock + 1


@pytest.mark.asyncio
async def test_exploration_cast_that_crosses_a_deadline_sweeps_after_the_advance(
    bundle, sheets,
) -> None:
    """An exploration cast now moves the clock; due effects must go with it."""

    runtime = Dnd2024Runtime()
    sheet = deepcopy(sheets["wizard5"])
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:identify")
    block["spellbook_refs"].append("spell:identify")
    instance = _instance(sheet)
    before_clock = _clock(instance)
    canonical = _canonical(instance)
    canonical.setdefault("conditions", {})["mage_armor"] = {
        "duration": "one_hour", "expires_at_minute": before_clock + 1,
        "armor_class_minimum": 13,
    }

    reserve = await _submit(
        instance, runtime,
        _intent(instance, "exploration.cast_spell", spell_ref="spell:identify",
                slot_level=1, narrative_stage="reserve",
                declarations=[{"kind": "object", "label": "a rune"}],
                target_ids=["player:gm"]),
    )
    assert reserve.ok is True, reserve.error
    record = next(
        event for event in reserve.result["resolved_event_batches"][0]["events"]
        if event.get("type") == "dnd2024.spell.narrative_reserved"
    )
    outcome = await _submit(
        instance, runtime,
        _intent(instance, "exploration.cast_spell", spell_ref="spell:identify",
                slot_level=1, narrative_stage="confirm",
                reservation_id=record["reservation_id"],
                material_confirmed=True, target_ids=["player:gm"]),
    )

    assert outcome.ok is True, outcome.error
    assert outcome.result["time_advanced_minutes"] == 1
    assert _clock(instance) == before_clock + 1
    expiry = outcome.result["world_expiry_batches"]
    assert len(expiry) == 1
    assert any(
        event.get("type") == "condition.removed"
        and event.get("target_id") == "player:gm"
        and event.get("condition") == "mage_armor"
        for event in expiry[0]["events"]
    )
    assert "mage_armor" not in (_canonical(instance).get("conditions") or {})


@pytest.mark.asyncio
async def test_transaction_does_not_move_the_clock_below_a_minute(bundle, sheets) -> None:
    runtime = Dnd2024Runtime()
    instance = _instance(sheets["fighter2"])
    before_clock = _clock(instance)

    outcome = await _submit(
        instance, runtime,
        _intent(instance, "class_capability", capability_id="second_wind"),
    )

    assert outcome.ok is True, outcome.error
    assert outcome.result["time_cost_seconds"] == 6
    assert outcome.result["time_advanced_minutes"] == 0
    assert _clock(instance) == before_clock


@pytest.mark.asyncio
async def test_replayed_field_intent_does_not_bill_its_minute_twice(bundle, sheets) -> None:
    runtime = Dnd2024Runtime()
    sheet = deepcopy(sheets["wizard5"])
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:identify")
    block["spellbook_refs"].append("spell:identify")
    instance = _instance(sheet)
    before_clock = _clock(instance)
    reserve = await _submit_reserve(
        instance, runtime, spell_ref="spell:identify", slot_level=1,
        declarations=[{"kind": "object", "label": "a sealed letter"}],
    )
    assert reserve.ok is True, reserve.error
    record = reserve.result["reservation"]
    intent = _intent(
        instance, "cast_spell", spell_ref="spell:identify", slot_level=1,
        narrative_stage="confirm", reservation_id=record["reservation_id"],
        material_confirmed=True, target_ids=["player:gm"],
    )

    first = await _submit(instance, runtime, deepcopy(intent))
    assert first.ok is True, first.error
    after_first = _clock(instance)
    assert after_first == before_clock + 1

    second = await _submit(instance, runtime, deepcopy(intent))
    assert second.ok is True, second.error
    assert second.committed is False
    assert second.replayed is True
    assert _clock(instance) == after_first


@pytest.mark.asyncio
async def test_refused_hostile_intent_leaves_clock_and_state_alone(bundle, sheets) -> None:
    runtime = Dnd2024Runtime()
    instance = _instance(sheets["cleric5"])
    before_clock = _clock(instance)
    before_state = deepcopy(instance.players["gm"]["character_sheet"]["ruleset_character"])

    outcome = await _submit(
        instance, runtime,
        _intent(instance, "cast_spell", spell_ref="spell:cure_wounds", slot_level=1,
                target_id="enemy:goblin-1"),
    )

    assert outcome.ok is False
    assert outcome.committed is False
    assert outcome.error["code"] == HOSTILE_ACTION_REQUIRES_COMBAT
    assert _clock(instance) == before_clock
    assert instance.players["gm"]["character_sheet"]["ruleset_character"] == before_state


@pytest.mark.asyncio
async def test_transaction_rolls_back_when_the_clock_refuses(
    bundle, sheets, monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = Dnd2024Runtime()
    sheet = deepcopy(sheets["wizard5"])
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:identify")
    block["spellbook_refs"].append("spell:identify")
    instance = _instance(sheet)
    reserve = await _submit_reserve(
        instance, runtime, spell_ref="spell:identify", slot_level=1,
        declarations=[{"kind": "object", "label": "a sealed letter"}],
    )
    assert reserve.ok is True, reserve.error
    record = reserve.result["reservation"]
    before_clock = _clock(instance)
    before_state = deepcopy(instance.players["gm"]["character_sheet"]["ruleset_character"])

    def _refuse(*_args: Any, **_kwargs: Any) -> int:
        raise world_state.WorldStateError("clock is frozen")

    monkeypatch.setattr(ruleset_transactions, "advance_game_time", _refuse)
    outcome = await _submit_confirm(instance, runtime, record)

    assert outcome.ok is False
    assert outcome.committed is False
    assert outcome.error["code"] == "INTENT_REJECTED"
    assert _clock(instance) == before_clock
    assert instance.players["gm"]["character_sheet"]["ruleset_character"] == before_state


@pytest.mark.asyncio
async def test_transaction_hands_the_adventure_world_hook_to_the_advance(
    bundle, sheets,
) -> None:
    runtime = Dnd2024Runtime()
    sheet = deepcopy(sheets["wizard5"])
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"].append("spell:identify")
    block["spellbook_refs"].append("spell:identify")
    instance = _instance(sheet)
    seen: list[Any] = []

    reserve = await _submit_reserve(
        instance, runtime, spell_ref="spell:identify", slot_level=1,
        declarations=[{"kind": "object", "label": "a sealed letter"}],
    )
    assert reserve.ok is True, reserve.error
    assert seen == []
    outcome = await _submit_confirm(
        instance, runtime, reserve.result["reservation"],
        advance_adventure_world=seen.append,
    )

    assert outcome.ok is True, outcome.error
    assert len(seen) == 1
    assert clock_to_minutes(seen[0].world_state["clock"]) == _clock(instance)


# ---------------------------------------------------------------------------
# 6. routing: the runtime hands out the field-aware engine
# ---------------------------------------------------------------------------


def test_runtime_combat_engine_is_field_aware(bundle, sheets) -> None:
    runtime = Dnd2024Runtime()
    instance = _instance(sheets["fighter2"])

    assert isinstance(runtime._combat_engine(instance), Dnd2024FieldEngine)
    resolved = runtime.resolve_intent(
        instance,
        _intent(instance, "class_capability", capability_id="second_wind"),
        SequenceRng([1]),
    )
    assert resolved["ok"] is True, resolved
    assert resolved["time_cost_seconds"] == 6


def test_field_validation_refuses_a_player_acting_for_another_seat(bundle, sheets) -> None:
    engine, instance = _setup(
        bundle, sheets["fighter2"], others={"ally": sheets["fighter2"]},
    )
    intent = _intent(instance, "class_capability", capability_id="second_wind")
    intent.update(submitted_by="ally", actor_id="player:gm")

    resolved = _resolve(engine, instance, intent)

    assert resolved["ok"] is False
    assert resolved["code"] == "INVALID_INTENT"
    assert "own character" in str(resolved["error"])


def test_field_validation_allows_the_gm_to_host_an_ai_seat(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["fighter2"])
    set_seat_control(instance, "gm", "ai")
    _canonical(instance)["resources"]["hp"] = 6

    resolved = _resolve(
        engine, instance,
        _intent(instance, "class_capability", capability_id="second_wind"),
    )

    assert resolved["ok"] is True, resolved
    _apply(engine, instance, resolved)
    _field_clean(instance)


def test_field_validation_refuses_a_dead_or_unconscious_actor(bundle, sheets) -> None:
    engine, instance = _setup(bundle, sheets["fighter2"])
    _canonical(instance)["resources"]["hp"] = 0

    resolved = _resolve(
        engine, instance,
        _intent(instance, "class_capability", capability_id="second_wind"),
    )

    assert resolved["ok"] is False
    assert resolved["code"] == "INVALID_INTENT"


# ---------------------------------------------------------------------------
# 7. active combat behaviour is unchanged
# ---------------------------------------------------------------------------


def test_active_combat_keeps_the_combat_path_byte_for_byte(bundle, sheets) -> None:
    combat_engine, combat_instance = _setup(bundle, sheets["fighter5"])
    field_engine, field_instance = _setup(bundle, sheets["fighter5"])
    start = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [windows.goblin(position=5, hp=60)],
    }
    for engine, instance in (
        (combat_engine, combat_instance), (field_engine, field_instance),
    ):
        resolved = _resolve(engine, instance, start, rolls=[20, 1])
        assert resolved["ok"] is True, resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    combat_intent = _intent(
        field_instance, "class_capability", capability_id="second_wind",
    )
    combat_intent["intent_id"] = "active-second-wind"
    base_resolved = _resolve(
        Dnd2024CombatEngine(bundle, EncounterAccess.sandbox()),
        combat_instance, deepcopy(combat_intent),
    )
    field_resolved = _resolve(field_engine, field_instance, deepcopy(combat_intent))

    assert base_resolved["ok"] is True, base_resolved
    assert "time_cost_seconds" not in field_resolved
    assert field_resolved["event_batch"] == base_resolved["event_batch"]
    assert _of_type(field_resolved["event_batch"]["events"], "dnd2024.action.spent")
