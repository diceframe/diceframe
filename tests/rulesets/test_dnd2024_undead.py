"""S0-SUMMON S4: remains summons (Animate Dead / Create Undead), multi-instance
records, bonus-action command and the 24 hour control leash.
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
    _check_mode_shape,
)
from src.rulesets.dnd2024.combat.effect_items import normalize_spell_effect
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.spell_shapes import SPELL_MODE_SHAPES, shape_of
from src.rulesets.dnd2024.combat.summon_declarations import validate_summon_declaration
from src.rulesets.dnd2024.combat.summoning import (
    validate_summon_cast,
    validate_summon_declaration as _vsd,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from src.rulesets.events import stable_batch_id

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
)

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
ENEMY2 = "enemy:goblin-2"
REMAINS = "remains:enemy:goblin-1"
REMAINS2 = "remains:enemy:goblin-2"
LIVE = "enemy:goblin-9"
BOARD = {
    "id": "scene:yard",
    "width": 12,
    "height": 9,
    "cell_size": 5,
    "distance_metric": "dnd2024",
    "walls": [],
}
GRID_SPATIAL = {PLAYER: {"x": 1, "y": 1}, LIVE: {"x": 11, "y": 8}}


# --- character sheets -------------------------------------------------------


def _choices_for(level: int) -> dict:
    options = Dnd2024SpellSelection(RUNTIME.load_bundle("en")).options(
        "class:cleric", level,
    )
    requirements = options["requirements"]
    leveled = [row["ref"] for row in options["leveled_spells"]]
    wanted = [
        ref for ref in ("spell:animate_dead", "spell:create_undead")
        if ref in leveled
    ]
    prepared = wanted + [
        ref for ref in leveled if ref not in wanted
    ][: requirements["prepared_spell_count"] - len(wanted)]
    return {
        "cantrip_refs": [row["ref"] for row in options["cantrips"]][
            : requirements["cantrip_count"]
        ],
        "prepared_spell_refs": prepared,
        "spellbook_refs": [],
    }


def _advance(sheet: dict, target: int) -> dict:
    while int(sheet["ruleset_character"]["build"]["level"]) < target:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = RUNTIME.preview_advancement(None, sheet, {})
        choices = advancement_choices(preview)
        if any(
            row["id"] == "class_spell_choices"
            for row in preview.get("requirements") or []
        ):
            choices["class_spell_choices"] = _choices_for(next_level)
        preview = RUNTIME.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, preview["errors"]
        sheet = RUNTIME.apply_advancement(None, sheet, choices)
    return sheet


@lru_cache(maxsize=None)
def _sheet(level: int = 17) -> dict:
    draft = monk_draft(RUNTIME)
    draft.update(
        class_ref="class:cleric",
        class_skill_refs=["skill:history", "skill:medicine"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:cleric_a",
        base_abilities={
            "str": 8, "dex": 12, "con": 14, "int": 10, "wis": 15, "cha": 13,
        },
        class_spell_choices=_choices_for(1),
    )
    sheet = RUNTIME.finalize_character(None, draft)
    return _advance(sheet, level)


# --- shared helpers ---------------------------------------------------------


def _instance(sheet: dict, *, bundle=None):
    instance = GameInstance(
        game_key=("test", "dnd2024-undead", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Hero", "character_sheet": deepcopy(sheet),
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    engine = Dnd2024CombatEngine(bundle or BUNDLE, EncounterAccess.sandbox())
    return engine, instance


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _version(instance) -> int:
    return int(_state(instance).get("version", 0) or 0)


def _combat(instance) -> dict:
    return _state(instance)["combat"]


def _summons(instance) -> dict:
    party = _state(instance).get("party") or {}
    return party.get("summons") or {}


def _view(engine, instance, actor_id: str) -> dict:
    return engine._actor_view(instance, _combat(instance), actor_id)


def _current_actor(instance) -> str:
    combat = _combat(instance)
    slots = combat.get("turn_slots") or []
    index = int(combat.get("turn_index", 0) or 0)
    if 0 <= index < len(slots):
        return str(slots[index].get("actor_id") or "")
    return str((combat.get("initiative") or [""])[index])


def _fresh_turn(engine, instance, actor_id: str = PLAYER, *, refill_slot=None) -> None:
    combat = _combat(instance)
    slots = combat.get("turn_slots") or []
    indexes = [
        index for index, slot in enumerate(slots)
        if str(slot.get("actor_id") or "") == actor_id
    ]
    combat["turn_index"] = (
        indexes[0] if indexes else combat["initiative"].index(actor_id)
    )
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, actor_id),
    )
    if refill_slot is not None:
        kind, raw_id = actor_id.split(":", 1)
        assert kind == "player"
        slots_current = _canonical(instance, raw_id)["spellcasting"]["class"].setdefault(
            "slots_current", {},
        )
        slots_current[str(refill_slot)] = 1


def _canonical(instance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _enemy(
    ident: str = "goblin-1", *, position: int = 10, hp: int = 1,
    size: str = "small", creature_type: str = "humanoid", name: str = "Goblin",
) -> dict:
    row = goblin(position=position, hp=hp)
    row.update({
        "id": ident, "name": name, "size": size,
        "creature_type": creature_type,
    })
    return row


def _live() -> dict:
    return _enemy("goblin-9", position=25, hp=50, name="Ogre")


def _start(
    engine, instance, *, enemies=None, positions=None, rolls=(3, 20, 2, 15),
    board=None, spatial=None,
) -> list[dict]:
    payload = {
        "intent_id": f"start-{_version(instance)}",
        "type": "combat.start",
        "expected_version": _version(instance),
        "submitted_by": "gm",
        "enemies": enemies if enemies is not None else [_enemy(), _live()],
        "player_positions": positions or {"gm": 5},
    }
    if board is not None:
        payload["board"] = deepcopy(board)
        payload["spatial_positions"] = deepcopy(spatial or GRID_SPATIAL)
    resolved = engine.resolve_intent(instance, payload, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _combat_ready(*, enemies=None, positions=None, board=None, spatial=None):
    engine, instance = _instance(_sheet())
    _start(
        engine, instance, enemies=enemies, positions=positions,
        board=board, spatial=spatial,
    )
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _grid_ready(*, enemies=None, spatial=None):
    return _combat_ready(
        enemies=enemies, board=BOARD, spatial=spatial or GRID_SPATIAL,
    )


def _intent(instance, kind: str, **extra) -> dict:
    version = _version(instance)
    return {
        "intent_id": f"{kind}:{version}", "type": kind,
        "expected_version": version, "submitted_by": "gm", **extra,
    }


def _resolve_ok(engine, instance, intent: dict, rolls=()) -> list[dict]:
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _resolve_error(engine, instance, intent: dict, rolls=()) -> str:
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _cast_intent(
    engine, instance, *, spell: str, slot: int, targets=None, rolls=(),
    actor: str = PLAYER, submitted_by: str | None = None, **payload,
) -> dict:
    version = _version(instance)
    if submitted_by is None:
        submitted_by = "gm" if actor == PLAYER else actor.split(":", 1)[1]
    intent = {
        "intent_id": f"cast-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": submitted_by,
        "actor_id": actor, "spell_ref": spell, "slot_level": slot,
        "target_ids": list(targets if targets is not None else [actor]),
    }
    intent.update(payload)
    return engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))


def _cast_ok(engine, instance, *, rolls=(), **kwargs) -> dict:
    resolved = _cast_intent(engine, instance, rolls=rolls, **kwargs)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _cast_error(engine, instance, *, rolls=(), **kwargs) -> str:
    resolved = _cast_intent(engine, instance, rolls=rolls, **kwargs)
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _inject(engine, instance, events: list[dict]) -> list[dict]:
    version = _version(instance)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:undead",
    }
    result = engine.apply_batch(instance, batch)
    assert result["applied"] is True
    return result["event_batch"]["events"]


def _add_bones(
    engine, instance, ident: str = ENEMY, *, object_id: str | None = None,
    cell: tuple[int, int] | None = None, position: int | None = None,
    size: str = "small", creature_type: str = "humanoid",
    kind: str = "remains.bones",
) -> str:
    combat = _combat(instance)
    object_id = object_id or f"remains:{ident}"
    spatial = combat.get("spatial_position")
    if isinstance(spatial, dict) and ident in spatial:
        base = spatial[ident]
        x, y = cell if cell is not None else (
            int(base.get("x", 0) or 0), int(base.get("y", 0) or 0),
        )
        location = {"cell": {"x": x, "y": y}}
    else:
        at = int(position) if position is not None else int(combat["positions"][ident])
        location = {"position": at}
    _inject(engine, instance, [{
        "type": "dnd2024.scene_object.created",
        "object": {
            "id": object_id, "kind": kind, "location": location,
            "size": size, "provenance": "authored",
            "attrs": {"creature_type": creature_type},
            "state": "available",
        },
    }])
    return object_id


def _kill(engine, instance, actor_id: str, amount: int = 50) -> None:
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": actor_id,
        "delta": -amount, "amount": amount, "damage_type": "necrotic",
        "critical": False, "rolls": [], "source_actor_id": PLAYER,
    }])


def _events(resolved: dict) -> list[dict]:
    return resolved["event_batch"]["events"]


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event["type"] == kind]


def _catalog() -> Dnd2024CombatCatalog:
    return Dnd2024CombatCatalog.from_bundle(BUNDLE)


def _shipped_effects() -> dict:
    return BUNDLE.get("combat_catalog", "srd_combat_core")["spell_effects"]


def _mutate_effect(spell: str, mutator) -> dict:
    effect = deepcopy(_shipped_effects()[spell])
    mutator(effect)
    return effect


def _set(key, value):
    def mutate(effect: dict) -> None:
        effect[key] = value
    return mutate


def _drop(key):
    def mutate(effect: dict) -> None:
        effect.pop(key)
    return mutate


# --- A. declarations --------------------------------------------------------


def test_a_shipped_remains_effects_are_valid_and_normalize() -> None:
    effects = _shipped_effects()
    catalog = _catalog()
    assert "animate_dead" in catalog.spell_effects
    assert "create_undead" in catalog.spell_effects
    assert shape_of(effects["animate_dead"]).summon_target is True
    assert normalize_spell_effect(effects["animate_dead"])[1] == [
        {"summon": {"kind": "remains"}, "scope": "self"},
    ]
    assert normalize_spell_effect(effects["create_undead"])[1] == [
        {"summon": {"kind": "remains"}, "scope": "self"},
    ]
    assert "summon_remains_forms" in SPELL_MODE_SHAPES["summon"].keys
    assert [
        form["remains_kind"]
        for form in effects["animate_dead"]["summon_remains_forms"]
    ] == ["bones", "corpse"]
    assert "summon_control" in SPELL_MODE_SHAPES["summon"].keys
    _check_mode_shape(effects["animate_dead"], "animate_dead")
    _check_mode_shape(effects["create_undead"], "create_undead")


def test_a_remains_declaration_accepts_shipped_rows() -> None:
    validate_summon_declaration(
        _shipped_effects()["animate_dead"], "animate_dead",
    )
    assert _vsd is validate_summon_declaration


@pytest.mark.parametrize(
    ("spell", "mutator", "message"),
    [
        pytest.param(
            "animate_dead", _drop("summon_remains_forms"),
            "combat spell summon remains kind needs summon_remains_forms: animate_dead",
            id="no-forms",
        ),
        pytest.param(
            "animate_dead", _drop("summon_counts"),
            "combat spell summon remains kind needs summon_counts: animate_dead",
            id="no-counts",
        ),
        pytest.param(
            "animate_dead", _drop("summon_control"),
            "combat spell summon remains kind needs summon_control: animate_dead",
            id="no-control",
        ),
        pytest.param(
            "animate_dead", _set("summon_replaces", True),
            "combat spell summon a remains summon requires summon_replaces to be false: animate_dead",
            id="replaces-true",
        ),
        pytest.param(
            "animate_dead", _set("summon_remains_forms", []),
            "combat spell summon animate_dead remains forms must list 1 to 4 choices",
            id="forms-empty",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_remains_forms", [
                {"id": "skeleton", "name": "Skeleton", "statblock": "skeleton",
                 "remains_kind": "bones"},
            ] * 5),
            "combat spell summon animate_dead remains forms must list 1 to 4 choices",
            id="forms-too-many",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_remains_forms", [
                {"id": "skeleton", "name": "Skeleton", "statblock": "skeleton",
                 "remains_kind": "bones"},
                {"id": "skeleton", "name": "Zombie", "statblock": "zombie",
                 "remains_kind": "corpse"},
            ]),
            "combat spell summon animate_dead remains form id is duplicated: skeleton",
            id="forms-duplicate",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_remains_forms", [
                {"id": "skeleton", "name": "Skeleton", "statblock": "skeleton"},
            ]),
            "combat spell summon animate_dead remains form fields are invalid",
            id="form-missing-kind",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_remains_forms", [
                {"id": "skeleton", "name": "Skeleton", "statblock": "skeleton",
                 "remains_kind": "dust"},
            ]),
            "combat spell summon animate_dead remains form remains_kind must be corpse or bones",
            id="form-bad-kind",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_remains_forms", [
                {"id": "skeleton", "name": "Skeleton", "statblock": "skeleton",
                 "remains_kind": "corpse"},
                {"id": "zombie", "name": "Zombie", "statblock": "zombie",
                 "remains_kind": "corpse"},
            ]),
            "combat spell summon animate_dead remains form remains_kind is duplicated: corpse",
            id="form-duplicate-kind",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_counts", {"animate": {"base": 0, "per_slot": 2},
                                   "reassert": {"base": 4, "per_slot": 2}}),
            "combat spell summon animate_dead summon count animate base is invalid",
            id="counts-base-zero",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_counts", {"animate": {"base": 1, "per_slot": -1},
                                   "reassert": {"base": 4, "per_slot": 2}}),
            "combat spell summon animate_dead summon count animate per_slot is invalid",
            id="counts-negative",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_control", {"cost": "action", "range_ft": 60, "hours": 24}),
            "combat spell summon animate_dead summon control cost is invalid",
            id="control-cost",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_control", {"cost": "bonus_action", "range_ft": 4, "hours": 24}),
            "combat spell summon animate_dead summon control range_ft is invalid",
            id="control-range",
        ),
        pytest.param(
            "animate_dead",
            _set("summon_control", {"cost": "bonus_action", "range_ft": 60, "hours": 25}),
            "combat spell summon animate_dead summon control hours is invalid",
            id="control-hours",
        ),
        pytest.param(
            "create_undead", _set("summon_night_only", "yes"),
            "combat spell summon night_only must be a boolean: create_undead",
            id="night-type",
        ),
        pytest.param(
            "find_familiar", _set("summon_remains_forms", []),
            "combat spell summon summon_remains_forms is only valid for a remains summon: find_familiar",
            id="statblock-remains-key",
        ),
    ],
)
def test_a_invalid_remains_declarations_are_rejected(
    spell: str, mutator, message: str,
) -> None:
    effect = _mutate_effect(spell, mutator)
    with pytest.raises(CombatCatalogError) as excinfo:
        validate_summon_declaration(effect, spell)
    assert str(excinfo.value) == message


# --- B. cast ----------------------------------------------------------------


def test_b_v3_projection_contract_selects_scene_object_ids_without_form() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    view = engine.gameplay_view(instance)
    objects = view["combat"]["scene_objects"]
    assert objects == [{
        "id": REMAINS,
        "kind": "remains.corpse",
        "location": {"position": 10},
        "size": "small",
        "attrs": {"creature_type": "humanoid"},
    }]
    cast_action = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "cast_spell"
    )
    spell_row = next(
        row for row in cast_action["spells"] if row["spell_ref"] == "spell:animate_dead"
    )
    assert spell_row["summon_kind"] == "remains"
    assert {form["remains_kind"] for form in spell_row["summon_forms"]} == {"corpse", "bones"}
    # A payload shaped like V3 buildCastPayload: caster target_id plus the
    # projected scene-object id, never summon_form.
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"cast-{_version(instance)}",
        "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": PLAYER,
        "spell_ref": "spell:animate_dead", "slot_level": 3,
        "target_id": PLAYER,
        "summon_remains": [objects[0]["id"]],
    }, SequenceRng([11]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created[0]["record"]["form_id"] == "zombie"


def test_b_animate_dead_raises_one_zombie_from_a_defeated_goblin() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    resolved = _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    events = _events(resolved)
    created = _of_type(events, "dnd2024.summon.created")
    assert len(created) == 1
    event = created[0]
    assert event["summon_id"] == "animate_dead:gm:1"
    assert event["actor_id"] == "summon:animate_dead:gm:1"
    assert event["replaces"] is False
    record = event["record"]
    assert record["summon_kind"] == "remains"
    assert record["remains_object_id"] == REMAINS
    assert "remains_actor_id" not in record
    assert record["form_id"] == "zombie"
    assert record["command_cost"] == "bonus_action"
    assert record["command_range_ft"] == 60
    assert record["control_expires_at_minute"] == 1440
    assert record["commanded"] is False
    assert record["hp"] == 15
    assert record["derived"]["name"] == "Zombie"
    assert _summons(instance)["animate_dead:gm:1"] == record
    consumed = _of_type(events, "dnd2024.scene_object.consumed")
    assert consumed == [{
        "type": "dnd2024.scene_object.consumed",
        "object_id": REMAINS,
        "consumed_by": "summon:animate_dead:gm:1",
    }]
    assert events.index(consumed[0]) < events.index(created[0])
    stored = _combat(instance)["scene_objects"][REMAINS]
    assert stored["state"] == "consumed"
    assert stored["consumed_by"] == "summon:animate_dead:gm:1"
    assert "remains_used" not in _combat(instance)["enemies"]["goblin-1"]


def test_b_upcast_animates_one_dead_per_slot_and_numbers_them() -> None:
    engine, instance = _combat_ready(
        enemies=[
            _enemy("goblin-1", position=9),
            _enemy("goblin-2", position=10),
            _enemy("goblin-3", position=11),
            _live(),
        ],
    )
    for ident in (ENEMY, ENEMY2, "enemy:goblin-3"):
        _kill(engine, instance, ident)
    resolved = _cast_ok(
        engine, instance, rolls=[11, 12, 13], spell="spell:animate_dead", slot=4,
        summon_remains=[REMAINS, REMAINS2, "remains:enemy:goblin-3"],
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert [event["summon_id"] for event in created] == [
        "animate_dead:gm:1", "animate_dead:gm:2", "animate_dead:gm:3",
    ]
    assert [event["record"]["hp"] for event in created] == [15, 15, 15]


def test_b_create_undead_requires_night_and_defaults_to_ghoul() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    instance.world_state = {"clock": {"day": 1, "minute": 720}}
    error = _cast_error(
        engine, instance, spell="spell:create_undead", slot=6,
        summon_remains=[REMAINS],
    )
    assert error == "this spell can only be cast at night"
    instance.world_state = {"clock": {"day": 1, "minute": 1300}}
    resolved = _cast_ok(
        engine, instance, rolls=[9], spell="spell:create_undead", slot=6,
        summon_remains=[REMAINS],
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert len(created) == 1
    assert created[0]["record"]["derived"]["name"] == "Ghoul"
    assert created[0]["record"]["hp"] == 22


def test_b_reassert_refreshes_the_deadline_without_creating() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=4,
        summon_remains=[REMAINS],
    )
    summon_actor = "summon:animate_dead:gm:1"
    _fresh_turn(engine, instance, PLAYER)
    instance.world_state = {"clock": {"day": 1, "minute": 100}}
    resolved = _cast_ok(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[summon_actor],
    )
    events = _events(resolved)
    reasserted = _of_type(events, "dnd2024.summon.reasserted")
    assert reasserted == [{
        "type": "dnd2024.summon.reasserted",
        "actor_id": PLAYER,
        "spell_ref": "spell:animate_dead",
        "summon_ids": ["animate_dead:gm:1"],
        "control_expires_at_minute": 100 + 1440,
    }]
    assert _of_type(events, "dnd2024.summon.created") == []
    assert _summons(instance)["animate_dead:gm:1"]["control_expires_at_minute"] == 1540


def test_b_cast_refusals_happen_before_a_slot_is_spent() -> None:
    engine, instance = _combat_ready()
    before = deepcopy(_canonical(instance)["spellcasting"]["class"]["slots_current"])
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    assert "unknown scene object" in error
    after = _canonical(instance)["spellcasting"]["class"]["slots_current"]
    assert after == before


# --- D. command -------------------------------------------------------------


def test_d_owner_sees_command_row_and_command_marks_the_servant() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    owner_view = _view(engine, instance, PLAYER)
    assert "commandable_summons" in owner_view
    row = owner_view["commandable_summons"][0]
    assert row["summon_id"] == "animate_dead:gm:1"
    assert row["spell_ref"] == "spell:animate_dead"
    _fresh_turn(engine, instance, PLAYER)
    available = engine.available_intents(instance, "gm")
    rows = [
        action for action in available
        if action.get("capability_id") == "summon_command:spell:animate_dead"
    ]
    assert len(rows) == 1
    assert rows[0]["available"] is True
    assert rows[0]["label"] == "Command Animate Dead"
    events = _resolve_ok(
        engine, instance,
        _intent(
            instance, "class_capability",
            actor_id=PLAYER,
            capability_id="summon_command:spell:animate_dead",
        ),
    )
    commanded = _of_type(events, "dnd2024.summon.commanded")
    assert commanded == [{
        "type": "dnd2024.summon.commanded",
        "actor_id": PLAYER,
        "spell_ref": "spell:animate_dead",
        "summon_ids": ["animate_dead:gm:1"],
        "range_ft": 60,
    }]
    assert _summons(instance)["animate_dead:gm:1"]["commanded"] is True


def test_d_uncommanded_servant_can_only_dodge_move_or_end_turn() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_actor = "summon:animate_dead:gm:1"
    _fresh_turn(engine, instance, summon_actor)
    error = _resolve_error(
        engine, instance,
        _intent(instance, "attack", actor_id=summon_actor, target_id=ENEMY),
    )
    assert error == "this summon has not been commanded this turn"
    _resolve_ok(
        engine, instance,
        _intent(instance, "dodge", actor_id=summon_actor),
    )


# --- B (continued): counts, guards and reassert refusals --------------------


def test_b_animate_dead_rejects_more_remains_than_the_slot_allows() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("goblin-1", position=9), _enemy("goblin-2", position=10), _live(),
    ])
    _kill(engine, instance, ENEMY)
    _kill(engine, instance, ENEMY2)
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS, REMAINS2],
    )
    assert error == "this slot animates at most 1 undead"
    assert _summons(instance) == {}


def test_b_create_undead_upcast_raises_three_or_four_ghouls() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("goblin-1", position=8), _enemy("goblin-2", position=9),
        _enemy("goblin-3", position=10), _enemy("goblin-4", position=11),
        _live(),
    ])
    for ident in (ENEMY, ENEMY2, "enemy:goblin-3", "enemy:goblin-4"):
        _kill(engine, instance, ident)
    instance.world_state = {"clock": {"day": 1, "minute": 0}}
    error = _cast_error(
        engine, instance, spell="spell:create_undead", slot=6,
        summon_remains=[REMAINS, REMAINS2, "remains:enemy:goblin-3", "remains:enemy:goblin-4"],
    )
    assert error == "this slot animates at most 3 undead"
    resolved = _cast_ok(
        engine, instance, rolls=[1, 2, 3, 4], spell="spell:create_undead", slot=7,
        summon_remains=[REMAINS, REMAINS2, "remains:enemy:goblin-3", "remains:enemy:goblin-4"],
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert [event["summon_id"] for event in created] == [
        "create_undead:gm:1", "create_undead:gm:2",
        "create_undead:gm:3", "create_undead:gm:4",
    ]
    assert all(event["record"]["derived"]["name"] == "Ghoul" for event in created)
    assert all(event["record"]["command_range_ft"] == 120 for event in created)
    assert all(event["record"]["hp"] == 22 for event in created)


def test_b_remains_target_guards_refuse_before_spending_a_slot() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("goblin-1", position=10),
        _enemy("wolf-1", position=11, creature_type="beast", name="Wolf"),
        _enemy("ogre-1", position=12, size="large", name="Ogre"),
        _enemy("far-1", position=30),
        _live(),
    ])
    for ident in (ENEMY, "enemy:wolf-1", "enemy:ogre-1", "enemy:far-1"):
        _kill(engine, instance, ident)
    slots_before = deepcopy(
        _canonical(instance)["spellcasting"]["class"]["slots_current"],
    )
    cases = [
        (["remains:enemy:goblin-9"], "unknown scene object: 'remains:enemy:goblin-9'"),
        (["remains:enemy:wolf-1"], "unknown scene object: 'remains:enemy:wolf-1'"),
        (["remains:enemy:ogre-1"], "remains target must be Small or Medium: 'remains:enemy:ogre-1'"),
        ([PLAYER], "unknown scene object: 'player:gm'"),
        (["remains:enemy:far-1"], "that remains is out of this spell's range"),
        ([], "a remains summon needs at least one remains"),
        ([REMAINS, REMAINS], "remains targets must be distinct"),
        ([123], "remains targets must be scene object ids"),
    ]
    for targets, expected in cases:
        error = _cast_error(
            engine, instance, spell="spell:animate_dead", slot=3,
            summon_remains=targets,
        )
        assert error == expected
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"] == slots_before
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    _fresh_turn(engine, instance, PLAYER)
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    assert error == "remains target was already used: 'remains:enemy:goblin-1'"


def test_b_remains_payload_guards() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    actor = engine._actor_view(instance, _combat(instance), PLAYER)
    casts = [
        (
            {"summon_remains": [REMAINS], "summon_form": "skeleton"},
            "a remains summon does not take a summon_form",
        ),
        (
            {"summon_remains": [REMAINS], "form_ref": "bat"},
            "a remains summon does not take a form_ref",
        ),
        (
            {"summon_remains": [REMAINS], "summon_distance": 5},
            "a remains summon does not take a summon_distance",
        ),
        (
            {"summon_remains": [REMAINS], "target_cell": {"x": 1, "y": 1}},
            "a remains summon does not take a target_cell",
        ),
        (
            {"summon_remains": [REMAINS], "area_origin": 1},
            "only area spells take a placement (summon does not)",
        ),
        (
            {"summon_remains": [REMAINS], "summon_reassert": ["summon:animate_dead:gm:1"]},
            "a remains cast cannot both animate and reassert",
        ),
        ({}, "a remains summon needs summon_remains or summon_reassert"),
        (
            {"summon_reassert": ["summon:animate_dead:gm:1"], "summon_form": "skeleton"},
            "a reassert cast does not take a summon_form",
        ),
    ]
    for payload, expected in casts:
        error = _cast_error(
            engine, instance, spell="spell:animate_dead", slot=3, **payload,
        )
        assert error == expected
    error = _cast_error(
        engine, instance, spell="spell:cure_wounds", slot=1, targets=[PLAYER],
        summon_remains=[REMAINS],
    )
    assert error == "this spell does not summon"
    familiar = _shipped_effects()["find_familiar"]
    with pytest.raises(CombatIntentError) as excinfo:
        validate_summon_cast(
            engine, instance, _combat(instance), actor, familiar,
            {
                "spell_ref": "spell:find_familiar",
                "summon_creature_type": familiar["summon_creature_types"][0],
                "summon_remains": [REMAINS],
            },
            range_ft=30,
        )
    assert str(excinfo.value) == "this summon does not raise remains"


def test_b_bones_raise_a_skeleton_and_mix_with_zombies_in_one_cast() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("goblin-1", position=9), _enemy("goblin-2", position=10),
        _enemy("goblin-3", position=11), _live(),
    ])
    _kill(engine, instance, ENEMY)
    _kill(engine, instance, ENEMY2)
    _kill(engine, instance, "enemy:goblin-3")
    bones = _add_bones(engine, instance, "enemy:goblin-3", object_id="remains:test:bones")
    resolved = _cast_ok(
        engine, instance, rolls=[1, 2, 3], spell="spell:animate_dead", slot=5,
        summon_remains=[REMAINS, bones, REMAINS2],
    )
    events = _events(resolved)
    created = _of_type(events, "dnd2024.summon.created")
    assert [event["record"]["form_id"] for event in created] == [
        "zombie", "skeleton", "zombie",
    ]
    assert [event["record"]["derived"]["name"] for event in created] == [
        "Zombie", "Skeleton", "Zombie",
    ]
    assert [event["record"]["hp"] for event in created] == [15, 13, 15]
    assert [event["record"]["remains_object_id"] for event in created] == [
        REMAINS, bones, REMAINS2,
    ]
    consumed = _of_type(events, "dnd2024.scene_object.consumed")
    assert [event["object_id"] for event in consumed] == [REMAINS, bones, REMAINS2]
    # create_undead only animates corpses; a pile of bones is refused.
    _fresh_turn(engine, instance, PLAYER)
    instance.world_state = {"clock": {"day": 1, "minute": 0}}
    bones2 = _add_bones(engine, instance, "enemy:goblin-3", object_id="remains:test:bones2")
    error = _cast_error(
        engine, instance, spell="spell:create_undead", slot=6,
        summon_remains=[bones2],
    )
    assert error == "this spell cannot animate that remains"
    beast = _add_bones(
        engine, instance, "enemy:goblin-3",
        object_id="remains:test:beast", creature_type="beast",
    )
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_remains=[beast],
    )
    assert error == "remains target is not a humanoid: 'remains:test:beast'"
    other = _add_bones(
        engine, instance, "enemy:goblin-3",
        object_id="remains:test:other", kind="remains.other",
    )
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_remains=[other],
    )
    assert error == "this spell cannot animate that remains"


def test_b_reassert_limit_hp_and_refreshed_deadline() -> None:
    enemies = [_enemy(f"goblin-{index}", position=6 + index) for index in range(1, 6)]
    engine, instance = _combat_ready(enemies=[*enemies, _live()])
    for index in range(1, 6):
        _kill(engine, instance, f"enemy:goblin-{index}")
    targets = [f"remains:enemy:goblin-{index}" for index in range(1, 6)]
    _cast_ok(
        engine, instance, rolls=[1, 2, 3, 4, 5], spell="spell:animate_dead",
        slot=5, summon_remains=targets,
    )
    assert len(_summons(instance)) == 5
    summon_actor = "summon:animate_dead:gm:1"
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": summon_actor,
        "delta": -5, "amount": 5, "damage_type": "slashing",
        "critical": False, "rolls": [], "source_actor_id": PLAYER,
    }])
    assert _summons(instance)["animate_dead:gm:1"]["hp"] == 10
    _fresh_turn(engine, instance, PLAYER)
    instance.world_state = {"clock": {"day": 1, "minute": 600}}
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[f"summon:animate_dead:gm:{index}" for index in range(1, 6)],
    )
    assert error == "this slot reasserts control over at most 4 undead"
    resolved = _cast_ok(
        engine, instance, spell="spell:animate_dead", slot=4,
        summon_reassert=[f"summon:animate_dead:gm:{index}" for index in range(1, 6)],
    )
    events = _events(resolved)
    assert _of_type(events, "dnd2024.summon.created") == []
    reasserted = _of_type(events, "dnd2024.summon.reasserted")
    assert len(reasserted) == 1
    assert reasserted[0]["summon_ids"] == [
        f"animate_dead:gm:{index}" for index in range(1, 6)
    ]
    assert reasserted[0]["control_expires_at_minute"] == 600 + 1440
    assert _summons(instance)["animate_dead:gm:1"]["control_expires_at_minute"] == 2040
    assert _summons(instance)["animate_dead:gm:1"]["hp"] == 10


def test_b_reassert_refuses_unknown_foreign_other_owner_out_of_range_and_expired() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_actor = "summon:animate_dead:gm:1"
    summon_id = "animate_dead:gm:1"
    _fresh_turn(engine, instance, PLAYER)

    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=["summon:animate_dead:gm:9"],
    )
    assert error == "unknown summon: 'summon:animate_dead:gm:9'"
    error = _cast_error(
        engine, instance, spell="spell:create_undead", slot=6,
        summon_reassert=[summon_actor],
    )
    assert error == "that summon was not raised by this spell"

    _combat(instance)["positions"][summon_actor] = 50
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[summon_actor],
    )
    assert error == "that summon is out of this spell's range"
    _combat(instance)["positions"][summon_actor] = 10

    record = _summons(instance)[summon_id]
    record["owner_actor_id"] = "player:ally"
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[summon_actor],
    )
    assert error == "that summon belongs to another creature"
    record["owner_actor_id"] = PLAYER

    instance.world_state = {"clock": {"day": 2, "minute": 0}}
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[summon_actor],
    )
    assert error == "that summon's control has expired"


def test_b_two_remains_on_one_position_are_refused() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    twin = _add_bones(engine, instance, ENEMY, object_id="remains:test:twin")
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=4,
        summon_remains=[REMAINS, twin],
    )
    assert error == "two remains cannot share a position"


# --- C. grid ----------------------------------------------------------------


def test_c_grid_remains_land_on_the_corpse_cell() -> None:
    engine, instance = _grid_ready(
        enemies=[_enemy(position=10), _live()],
        spatial={PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 3, "y": 2},
                 LIVE: {"x": 11, "y": 8}},
    )
    _kill(engine, instance, ENEMY)
    resolved = _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created[0]["placement"] == {"cell": {"x": 3, "y": 2}}
    actor = "summon:animate_dead:gm:1"
    assert _combat(instance)["spatial_position"][actor] == {
        "x": 3, "y": 2, "footprint": {"w": 1, "h": 1},
    }


def test_c_grid_out_of_range_remains_are_refused() -> None:
    engine, instance = _grid_ready(
        enemies=[_enemy(position=10), _live()],
        spatial={PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 4, "y": 2},
                 LIVE: {"x": 11, "y": 8}},
    )
    _kill(engine, instance, ENEMY)
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    assert error == "that remains is out of this spell's range"


def test_c_grid_occupied_cell_blocks_the_remains() -> None:
    engine, instance = _grid_ready(
        enemies=[_enemy(position=10), _live()],
        spatial={PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 3, "y": 2},
                 LIVE: {"x": 11, "y": 8}},
    )
    _kill(engine, instance, ENEMY)
    _combat(instance)["spatial_position"][LIVE] = {
        "x": 3, "y": 2, "footprint": {"w": 1, "h": 1},
    }
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    assert error == "another creature occupies that cell"


def test_c_grid_two_remains_on_one_cell_are_refused() -> None:
    engine, instance = _grid_ready(
        spatial={PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 3, "y": 2},
                 LIVE: {"x": 11, "y": 8}},
    )
    _kill(engine, instance, ENEMY)
    twin = _add_bones(engine, instance, ENEMY, object_id="remains:test:twin")
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=4,
        summon_remains=[REMAINS, twin],
    )
    assert error == "two remains cannot share a cell"


def test_c_grid_multiple_remains_use_distinct_cells() -> None:
    engine, instance = _grid_ready(
        enemies=[_enemy(position=10), _enemy("goblin-2", position=10), _live()],
        spatial={PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 3, "y": 2},
                 ENEMY2: {"x": 2, "y": 2}, LIVE: {"x": 11, "y": 8}},
    )
    _kill(engine, instance, ENEMY)
    _kill(engine, instance, ENEMY2)
    resolved = _cast_ok(
        engine, instance, rolls=[11, 12], spell="spell:animate_dead", slot=4,
        summon_remains=[REMAINS, REMAINS2],
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert [event["placement"] for event in created] == [
        {"cell": {"x": 3, "y": 2}}, {"cell": {"x": 2, "y": 2}},
    ]


# --- D. command -------------------------------------------------------------


def test_d_command_row_is_bonus_action_only_and_cannot_repeat_in_a_turn() -> None:
    engine, instance = _combat_ready()
    assert _view(engine, instance, PLAYER).get("commandable_summons") is None
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_actor = "summon:animate_dead:gm:1"
    summon_view = _view(engine, instance, summon_actor)
    assert summon_view["command_cost"] == "bonus_action"
    assert summon_view["commanded"] is False
    _fresh_turn(engine, instance, PLAYER)
    rows = [
        action for action in engine.available_intents(instance, "gm")
        if action.get("capability_id") == "summon_command:spell:animate_dead"
    ]
    assert len(rows) == 1
    assert rows[0]["label"] == "Command Animate Dead"
    assert rows[0]["target_kind"] == "none"
    assert rows[0]["requires_target"] is False
    assert rows[0]["costs"] == [{
        "kind": "bonus_action", "name": "bonus action",
        "amount": 1, "current": 1, "maximum": 1,
    }]
    _resolve_ok(
        engine, instance,
        _intent(instance, "class_capability", actor_id=PLAYER,
                capability_id="summon_command:spell:animate_dead"),
    )
    assert _view(engine, instance, summon_actor)["commanded"] is True
    assert not [
        action for action in engine.available_intents(instance, "gm")
        if action.get("capability_id") == "summon_command:spell:animate_dead"
    ]
    error = _resolve_error(
        engine, instance,
        _intent(instance, "class_capability", actor_id=PLAYER,
                capability_id="summon_command:spell:animate_dead"),
    )
    assert error == "no bonus action left this turn"


def test_d_command_only_reaches_summons_within_range() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("goblin-1", position=9), _enemy("goblin-2", position=10), _live(),
    ])
    _kill(engine, instance, ENEMY)
    _kill(engine, instance, ENEMY2)
    _cast_ok(
        engine, instance, rolls=[11, 12], spell="spell:animate_dead", slot=4,
        summon_remains=[REMAINS, REMAINS2],
    )
    _fresh_turn(engine, instance, PLAYER)
    _combat(instance)["positions"]["summon:animate_dead:gm:2"] = 100
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "class_capability", actor_id=PLAYER,
                capability_id="summon_command:spell:animate_dead"),
    )
    commanded = _of_type(events, "dnd2024.summon.commanded")
    assert commanded[0]["summon_ids"] == ["animate_dead:gm:1"]
    assert _summons(instance)["animate_dead:gm:2"]["commanded"] is False
    _combat(instance)["positions"]["summon:animate_dead:gm:1"] = 100
    _fresh_turn(engine, instance, PLAYER)
    error = _resolve_error(
        engine, instance,
        _intent(instance, "class_capability", actor_id=PLAYER,
                capability_id="summon_command:spell:animate_dead"),
    )
    assert error == "no undead of this spell is within command range"


def test_d_create_undead_command_range_is_120_feet() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[9], spell="spell:create_undead", slot=6,
        summon_remains=[REMAINS],
    )
    ghoul = "summon:create_undead:gm:1"
    _combat(instance)["positions"][ghoul] = 100
    _fresh_turn(engine, instance, PLAYER)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "class_capability", actor_id=PLAYER,
                capability_id="summon_command:spell:create_undead"),
    )
    commanded = _of_type(events, "dnd2024.summon.commanded")
    assert commanded[0]["range_ft"] == 120
    assert commanded[0]["summon_ids"] == ["create_undead:gm:1"]


def test_d_commanded_servant_attacks_and_turn_end_consumes_the_command() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy(), _enemy("goblin-9", position=14, hp=50, name="Ogre"),
    ])
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_id = "animate_dead:gm:1"
    summon_actor = f"summon:{summon_id}"
    _fresh_turn(engine, instance, PLAYER)
    _resolve_ok(
        engine, instance,
        _intent(instance, "class_capability", actor_id=PLAYER,
                capability_id="summon_command:spell:animate_dead"),
    )
    _resolve_ok(
        engine, instance,
        _intent(instance, "end_turn", actor_id=PLAYER, submitted_by="gm"), [1],
    )
    assert _current_actor(instance) == summon_actor
    auto = engine.next_automatic_intent(instance)
    assert auto is not None
    assert auto["type"] == "attack"
    assert auto["actor_id"] == summon_actor
    assert auto["target_id"] == LIVE
    _resolve_ok(engine, instance, auto, [15, 4])
    assert _summons(instance)[summon_id]["commanded"] is True
    _resolve_ok(
        engine, instance,
        _intent(instance, "end_turn", actor_id=summon_actor, submitted_by="gm"), [1],
    )
    assert _summons(instance)[summon_id]["commanded"] is False
    _fresh_turn(engine, instance, summon_actor)
    unlocked = engine.next_automatic_intent(instance)
    assert unlocked is not None
    assert unlocked["type"] == "dodge"
    assert unlocked["intent_id"].endswith(":dodge")
    error = _resolve_error(
        engine, instance,
        _intent(instance, "attack", actor_id=summon_actor, target_id=LIVE,
                attack_id="shortsword-0"),
    )
    assert error == "this summon has not been commanded this turn"


def test_d_uncommanded_servant_rows_move_and_automatic_dodge() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_actor = "summon:animate_dead:gm:1"
    _fresh_turn(engine, instance, summon_actor)
    types = [
        action["type"] for action in engine.available_intents(instance, "gm")
        if action["type"] not in {"combat.message", "combat.end"}
    ]
    assert types == ["dodge", "end_turn"]
    error = _resolve_error(
        engine, instance,
        _intent(instance, "dash", actor_id=summon_actor, submitted_by="gm"),
    )
    assert error == "this summon has not been commanded this turn"
    _resolve_ok(
        engine, instance,
        _intent(instance, "move", actor_id=summon_actor, distance=5,
                submitted_by="gm"),
    )
    _resolve_ok(
        engine, instance,
        _intent(instance, "dodge", actor_id=summon_actor, submitted_by="gm"),
    )
    _resolve_ok(
        engine, instance,
        _intent(instance, "end_turn", actor_id=summon_actor, submitted_by="gm"),
    )


def test_d_new_combat_clears_commanded() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    _fresh_turn(engine, instance, PLAYER)
    _resolve_ok(
        engine, instance,
        _intent(instance, "class_capability", actor_id=PLAYER,
                capability_id="summon_command:spell:animate_dead"),
    )
    assert _summons(instance)["animate_dead:gm:1"]["commanded"] is True
    _resolve_ok(
        engine, instance,
        _intent(instance, "combat.end", actor_id="gm", submitted_by="gm",
                reason="reset"),
    )
    _start(engine, instance, enemies=[_enemy(), _live()], rolls=(5, 15, 2, 3))
    assert _summons(instance)["animate_dead:gm:1"]["commanded"] is False


# --- E. 24h control ---------------------------------------------------------


def test_e_control_deadline_blocks_command_and_reassert_then_sweeps() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_id = "animate_dead:gm:1"
    summon_actor = f"summon:{summon_id}"
    instance.world_state = {"clock": {"day": 1, "minute": 1439}}
    _fresh_turn(engine, instance, PLAYER)
    assert any(
        action.get("capability_id") == "summon_command:spell:animate_dead"
        for action in engine.available_intents(instance, "gm")
    )
    instance.world_state = {"clock": {"day": 2, "minute": 0}}
    _fresh_turn(engine, instance, PLAYER)
    assert not any(
        action.get("capability_id") == "summon_command:spell:animate_dead"
        for action in engine.available_intents(instance, "gm")
    )
    assert "commandable_summons" not in _view(engine, instance, PLAYER)
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[summon_actor],
    )
    assert error == "that summon's control has expired"
    _fresh_turn(engine, instance, summon_actor)
    error = _resolve_error(
        engine, instance,
        _intent(instance, "attack", actor_id=summon_actor, target_id=LIVE,
                attack_id="shortsword-0"),
    )
    assert error == "this summon's control has expired"
    types = [
        action["type"] for action in engine.available_intents(instance, "gm")
        if action["type"] not in {"combat.message", "combat.end"}
    ]
    assert types == ["end_turn"]
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "end_turn", actor_id=summon_actor, submitted_by="gm"),
    )
    dismissed = _of_type(events, "dnd2024.summon.dismissed")
    assert dismissed == [{
        "type": "dnd2024.summon.dismissed",
        "summon_id": summon_id,
        "reason": "control_expired",
    }]
    assert _summons(instance) == {}
    assert summon_actor not in (_combat(instance).get("positions") or {})
    assert summon_actor not in (_combat(instance).get("initiative") or [])
    slot = next(
        slot for slot in _combat(instance)["turn_slots"]
        if slot.get("actor_id") == summon_actor
    )
    assert slot.get("retired") is True


def test_e_reassert_refresh_keeps_the_servant_past_the_old_deadline() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_id = "animate_dead:gm:1"
    summon_actor = f"summon:{summon_id}"
    instance.world_state = {"clock": {"day": 1, "minute": 1000}}
    _fresh_turn(engine, instance, PLAYER, refill_slot=3)
    _cast_ok(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[summon_actor],
    )
    assert _summons(instance)[summon_id]["control_expires_at_minute"] == 2440
    instance.world_state = {"clock": {"day": 2, "minute": 0}}
    _fresh_turn(engine, instance, PLAYER)
    _resolve_ok(
        engine, instance,
        _intent(instance, "end_turn", actor_id=PLAYER, submitted_by="gm"), [1],
    )
    assert summon_id in _summons(instance)
    assert _view(engine, instance, PLAYER)["commandable_summons"][0]["summon_id"] == summon_id
    instance.world_state = {"clock": {"day": 2, "minute": 1000}}
    _fresh_turn(engine, instance, PLAYER)
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=4,
        summon_reassert=[summon_actor],
    )
    assert error == "that summon's control has expired"


def test_b_night_only_is_read_for_other_summon_declarations() -> None:
    engine, instance = _combat_ready()
    instance.world_state = {"clock": {"day": 1, "minute": 720}}
    effect = _mutate_effect("find_familiar", _set("summon_night_only", True))
    actor = engine._actor_view(instance, _combat(instance), PLAYER)
    with pytest.raises(CombatIntentError) as excinfo:
        validate_summon_cast(
            engine, instance, _combat(instance), actor, effect,
            {
                "spell_ref": "spell:find_familiar",
                "summon_creature_type": effect["summon_creature_types"][0],
                "form_ref": "bat", "summon_distance": 5,
            },
            range_ft=30,
        )
    assert str(excinfo.value) == "this spell can only be cast at night"


def test_d_multiple_summons_keep_their_own_slots_across_a_new_combat() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("goblin-1", position=9), _enemy("goblin-2", position=10), _live(),
    ])
    _kill(engine, instance, ENEMY)
    _kill(engine, instance, ENEMY2)
    _cast_ok(
        engine, instance, rolls=[11, 12], spell="spell:animate_dead", slot=4,
        summon_remains=[REMAINS, REMAINS2],
    )
    summon_actors = {"summon:animate_dead:gm:1", "summon:animate_dead:gm:2"}
    slots = [
        slot for slot in _combat(instance)["turn_slots"]
        if slot.get("actor_id") in summon_actors
    ]
    assert {slot["actor_id"] for slot in slots} == summon_actors
    assert len({slot["slot_id"] for slot in slots}) == 2
    _resolve_ok(
        engine, instance,
        _intent(instance, "combat.end", actor_id="gm", submitted_by="gm",
                reason="reset"),
    )
    _start(engine, instance, enemies=[_enemy(), _live()], rolls=(5, 15, 2, 3, 4))
    combat = _combat(instance)
    new_slots = [
        slot for slot in combat["turn_slots"]
        if slot.get("actor_id") in summon_actors
    ]
    assert {slot["actor_id"] for slot in new_slots} == summon_actors
    assert len({slot["slot_id"] for slot in new_slots}) == 2
    rows = [
        row for row in combat["initiative_rolls"]
        if row.get("actor_id") in summon_actors
    ]
    assert {row["actor_id"] for row in rows} == summon_actors
    assert all(row.get("kind") == "summon" for row in rows)
    assert all(combat["positions"][actor] == 5 for actor in summon_actors)


def test_e_remains_cast_row_projects_forms_and_control() -> None:
    engine, instance = _combat_ready()
    row = None
    for action in engine.available_intents(instance, "gm"):
        if action.get("type") != "cast_spell":
            continue
        for spell in action.get("spells") or []:
            if spell.get("spell_ref") == "spell:animate_dead":
                row = spell
    assert row is not None
    assert row["mode"] == "summon"
    assert row["summon_kind"] == "remains"
    assert row["summon_forms"] == [
        {"id": "skeleton", "name": "Skeleton", "remains_kind": "bones"},
        {"id": "zombie", "name": "Zombie", "remains_kind": "corpse"},
    ]
    assert row["summon_control"] == {
        "cost": "bonus_action", "range_ft": 60, "hours": 24,
    }
    assert row["summon_counts"] == {
        "animate": {"base": 1, "per_slot": 2},
        "reassert": {"base": 4, "per_slot": 2},
    }


def test_b_a_second_cast_takes_the_next_instance_ordinal() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("goblin-1", position=9), _enemy("goblin-2", position=10), _live(),
    ])
    _kill(engine, instance, ENEMY)
    _kill(engine, instance, ENEMY2)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    _fresh_turn(engine, instance, PLAYER, refill_slot=3)
    resolved = _cast_ok(
        engine, instance, rolls=[12], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS2],
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert [event["summon_id"] for event in created] == ["animate_dead:gm:2"]
    assert sorted(_summons(instance)) == [
        "animate_dead:gm:1", "animate_dead:gm:2",
    ]


def test_b_a_reassert_cast_ignores_an_empty_summon_form() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_actor = "summon:animate_dead:gm:1"
    _fresh_turn(engine, instance, PLAYER)
    resolved = _cast_ok(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[summon_actor], summon_form="",
    )
    assert _of_type(_events(resolved), "dnd2024.summon.reasserted")
    # A real form on a reassert cast is still refused.
    _fresh_turn(engine, instance, PLAYER, refill_slot=3)
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        summon_reassert=[summon_actor], summon_form="skeleton",
    )
    assert error == "a reassert cast does not take a summon_form"


def test_e_a_duplicate_dismissal_in_one_batch_is_a_noop() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    summon_id = "animate_dead:gm:1"
    summon_actor = f"summon:{summon_id}"
    # The control deadline sweep and the servant dropping to zero HP can name
    # the same record in one batch: the second dismissal must be a no-op.
    version = _version(instance)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": [
            {
                "type": "resource.changed", "resource": "hp",
                "target_id": summon_actor, "delta": -50, "amount": 50,
                "damage_type": "necrotic", "critical": False, "rolls": [],
                "source_actor_id": PLAYER,
            },
            {
                "type": "dnd2024.summon.dismissed",
                "summon_id": summon_id, "reason": "control_expired",
            },
        ],
        "source_ref": "test:undead",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True
    assert _summons(instance) == {}
    assert summon_actor not in (_combat(instance).get("positions") or {})


def test_d_command_row_label_follows_the_game_language() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:animate_dead", slot=3,
        summon_remains=[REMAINS],
    )
    _fresh_turn(engine, instance, PLAYER)
    instance.language = "zh-CN"
    labels = [
        action.get("label") for action in engine.available_intents(instance, "gm")
        if action.get("capability_id") == "summon_command:spell:animate_dead"
    ]
    assert labels == ["指挥 Animate Dead"]
