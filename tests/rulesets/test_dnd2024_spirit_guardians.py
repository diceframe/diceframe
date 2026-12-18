"""S0-SP zone_cells S5: Spirit Guardians — the first aura that follows its caster.

Until this slice no stored zone moved with its caster, no zone changed a
creature's Speed, and no cast could name creatures its area should spare.
Spirit Guardians asks for all three:

* a 15-foot Emanation anchored on the caster (``origin_mode: "self"``,
  ``anchor: "follows_caster"``) that moves with them and settles ``enter``
  for creatures it newly covers;
* ``speed_halved: true`` -- "Any other creature's Speed is halved in the
  Emanation" (the caster and the cast-time ``unaffected`` list are exempt);
* ``designates_unaffected: true`` -- "you can designate creatures to be
  unaffected by it", fed by the intent's ``unaffected_ids``;
* the 3d8 WIS save whose damage type is radiant for good/neutral casters and
  necrotic for evil ones, half on a success, +1d8 per slot above three.

The slice pins the declaration, both projections, the alignment-driven damage
type, the speed economy at turn start, the unaffected list, the following
emanation's new-cover settlements, load-time refusals and the new payload key.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.effect_items import (
    normalize_spell_effect,
    validate_effect_item,
)
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
    _check_mode_shape,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng

from test_dnd2024_combat import (
    _companion,
    _goblin,
    _instance,
    _seed_companion,
    _set_turn,
)

RUNTIME = Dnd2024Runtime()
MIRA = "companion:mira"
LYRA = "companion:lyra"
GM = "player:gm"
GOBLIN = "enemy:goblin-1"
SECOND = "enemy:goblin-2"
SPELL = "spell:spirit_guardians"
SAVE_DC = 17
# The caster's 1x1 footprint spans 30-35 ft on x; an Emanation extends 15 ft
# from its edge, so (9,10) (45-50 ft, 10 ft away) is inside and (10,10)
# (50-55 ft, exactly 15 ft away) is outside.
CASTER_CELL = (6, 10)
ALLY_CELL = (8, 10)
INSIDE_CELL = (9, 10)
OUTSIDE_CELL = (10, 10)
FAR_CELL = (11, 10)


def _catalog() -> Dnd2024CombatCatalog:
    return Dnd2024CombatCatalog.from_bundle(RUNTIME.load_bundle("en"))


def _grid_setup(
    *, goblin_cells: tuple[tuple[int, int], ...] = (INSIDE_CELL,),
    alignment: str | None = None,
    slots: dict[int, int] | None = None,
    prepared: list[str] | None = None,
    with_ally: bool = False,
):
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots=slots or {3: 2, 4: 1},
        prepared=prepared or [SPELL],
    )
    if alignment is not None:
        companion["ruleset_character"]["identity"] = {"alignment": alignment}
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    if with_ally:
        ally = _companion(
            "lyra", "Lyra", hp=400, slots={1: 1},
            prepared=["spell:expeditious_retreat"],
        )
        ally["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
        _seed_companion(instance, ally)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-guardians", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [
            {**_goblin(), "id": f"goblin-{index + 1}"}
            for index in range(len(goblin_cells))
        ],
    }, SequenceRng([20] + [1] * 80))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:guardians", "width": 24, "height": 20, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    positions = {MIRA: CASTER_CELL, GM: (0, 0), **{
        f"enemy:goblin-{index + 1}": cell
        for index, cell in enumerate(goblin_cells)
    }, **({LYRA: ALLY_CELL} if with_ally else {})}
    combat["spatial_position"] = {
        actor_id: {"x": cell[0], "y": cell[1], "footprint": {"w": 1, "h": 1}}
        for actor_id, cell in positions.items()
    }
    _set_turn(engine, instance, MIRA)
    return engine, instance


def _cast(
    engine, instance, *, intent_id: str = "cast-guardians",
    spell: str = SPELL, slot_level: int = 3,
    rolls: list[int] | None = None, **extra,
):
    state = ruleset_runtime.state(instance)
    intent = {
        "intent_id": intent_id, "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": spell, "slot_level": slot_level,
        "expected_version": int(state["version"]),
    }
    intent.update(extra)
    return engine.resolve_intent(
        instance, intent, SequenceRng(list(rolls or [1] * 400)),
    )


def _combat(
    *, goblin_cells: tuple[tuple[int, int], ...] = (INSIDE_CELL,),
    alignment: str | None = None, slot_level: int = 3,
    rolls: list[int] | None = None, **extra,
):
    engine, instance = _grid_setup(
        goblin_cells=goblin_cells, alignment=alignment,
    )
    resolved = _cast(
        engine, instance, slot_level=slot_level, rolls=rolls, **extra,
    )
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return engine, instance, resolved["event_batch"]["events"]


def _theater_combat(
    *, positions: dict[str, int] | None = None, rolls: list[int] | None = None,
):
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots={3: 2, 4: 1}, prepared=[SPELL],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-guardians", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [{**_goblin(), "id": "goblin-1"}, {**_goblin(), "id": "goblin-2"}],
    }, SequenceRng([20] + [1] * 80))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"] = positions or {MIRA: 0, GOBLIN: 5, SECOND: 20}
    _set_turn(engine, instance, MIRA)
    resolved = _cast(engine, instance, rolls=rolls)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return engine, instance, resolved["event_batch"]["events"]


def _zone(instance) -> tuple[str, dict]:
    zones = ruleset_runtime.state(instance)["combat"]["zones"]
    assert len(zones) == 1, zones
    zone_id, zone = next(iter(zones.items()))
    return zone_id, zone


def _of(events: list[dict], event_type: str, **match) -> list[dict]:
    return [
        event for event in events
        if event["type"] == event_type
        and all(event.get(key) == value for key, value in match.items())
    ]


def _saved(events: list[dict]) -> dict[str, bool]:
    return {
        str(event["actor_id"]): bool(event.get("success"))
        for event in events
        if event["type"] == "check.resolved" and str(event.get("kind")) == "saving_throw"
    }


def _hit(events: list[dict]) -> list[tuple[str, int, str, int]]:
    return [
        (event["target_id"], int(event["amount"]),
         str(event.get("damage_type") or ""), len(event.get("rolls") or []))
        for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    ]


def _turn_economy(events: list[dict], actor_id: str) -> dict:
    rows = _of(events, "dnd2024.turn.advanced", actor_id=actor_id)
    assert len(rows) == 1, rows
    return rows[0]["economy"]


def _end_turn(engine, instance, *, rolls: list[int] | None = None):
    state = ruleset_runtime.state(instance)
    combat = state["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    result = engine.resolve_intent(instance, {
        "intent_id": f"end:{actor}:{state['version']}", "type": "end_turn",
        "submitted_by": "gm", "actor_id": actor,
        "expected_version": state["version"],
    }, SequenceRng(list(rolls or [])))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return actor, result["event_batch"]["events"]


def _reach_turn_start(
    engine, instance, target: str, *, rolls: list[int] | None = None,
) -> list[dict]:
    for _ in range(12):
        actor, events = _end_turn(engine, instance, rolls=rolls)
        state = ruleset_runtime.state(instance)
        combat = state["combat"]
        next_actor = str(combat["initiative"][int(combat["turn_index"])])
        if next_actor == target and actor != target:
            return events
    raise AssertionError(f"turn start of {target} never happened")


def _move(engine, instance, *, actor_id: str, **movement):
    state = ruleset_runtime.state(instance)
    return engine.resolve_intent(instance, {
        "intent_id": f"move:{actor_id}:{state['version']}", "type": "move",
        "submitted_by": "gm", "actor_id": actor_id,
        "expected_version": state["version"], **movement,
    }, SequenceRng([1] * 200))


# --- the declaration says what the spell text says ---------------------------


def test_the_declaration_says_what_the_spell_text_says() -> None:
    effect = _catalog().spell_effects["spirit_guardians"]
    assert effect["mode"] == "area"
    assert effect["shape"] == "emanation" and effect["size_ft"] == 15
    assert effect["origin_mode"] == "self"
    assert effect["range_kind"] == "self" and effect["range"] == 15
    assert effect["anchor"] == "follows_caster"
    assert effect["speed_halved"] is True
    assert effect["designates_unaffected"] is True
    assert effect["once_per_turn"] is True
    assert effect["concentration"] is True
    assert effect["duration_rounds"] == 100
    assert effect["upcast_damage"] == "1d8"
    _, items = normalize_spell_effect(effect)
    area = next(item["area"] for item in items if "area" in item)
    assert area["shape"] == "emanation" and area["size_ft"] == 15
    assert area["anchor"] == "follows_caster"
    assert area["speed_halved"] is True
    assert area["designates_unaffected"] is True
    assert area["once_per_turn"] is True
    rules = {rule["at"]: rule for rule in effect["settlements"]}
    assert set(rules) == {"on_create", "enter", "holder_turn_end"}
    for rule in rules.values():
        assert rule["subject"] == "others" and rule["save"] == "wis"
        assert rule["effect_items"] == [{
            "damage": {
                "dice": "3d8",
                "type_by_alignment": {
                    "good": "radiant", "neutral": "radiant", "evil": "necrotic",
                },
                "half_on_success": True, "shared_roll": True,
            },
        }]


# --- the cast: an emanation centred on the caster ----------------------------


def test_the_cast_emanates_from_the_caster_and_spares_them() -> None:
    _, instance, events = _combat(goblin_cells=(INSIDE_CELL, OUTSIDE_CELL))
    _, zone = _zone(instance)
    assert zone["shape"] == "emanation" and zone["size_ft"] == 15
    assert zone["anchor"] == "follows_caster"
    assert zone["speed_halved"] is True
    assert zone["once_per_turn"] is True
    assert zone["unaffected"] == []
    assert zone["origin_point"] == {"x": 6.5, "y": 10.5}
    assert zone["origin_footprint"] == {"w": 1, "h": 1}
    # (10,10) sits exactly 15 ft from the caster's edge: outside the emanation.
    assert _saved(events) == {GOBLIN: False}
    assert _hit(events) == [(GOBLIN, 3, "radiant", 3)]
    assert MIRA not in _saved(events)
    assert [target for target, _, _, _ in _hit(events)] == [GOBLIN]


def test_a_successful_save_halves_the_shared_roll() -> None:
    # The shared 3d8 is taken first (all ones = 3), then the WIS save (20 - 1 = 19).
    _, _, events = _combat(rolls=[1, 1, 1, 20])
    assert _saved(events) == {GOBLIN: True}
    assert _hit(events) == [(GOBLIN, 1, "radiant", 3)]


def test_the_emanation_is_measured_from_the_casters_bases_edge() -> None:
    # (9,7) is 14.14 ft from the caster's base (inside) but 17.68 ft from its
    # centre: a 2024 Emanation extends from the base, not a disc at the centre.
    engine, instance, events = _combat(goblin_cells=((9, 7),))
    assert _saved(events) == {GOBLIN: False}
    assert _hit(events) == [(GOBLIN, 3, "radiant", 3)]
    # The stored zone keeps the base: a later query covers the same cell.
    _reach_turn_start(engine, instance, GOBLIN, rolls=[1] * 50)
    _, ended = _end_turn(engine, instance, rolls=[1] * 50)
    settled = _of(ended, "dnd2024.zone.settled", boundary="holder_turn_end")
    assert [event["actor_id"] for event in settled] == [GOBLIN]


def test_upcasting_adds_one_d8_per_slot_above_three() -> None:
    _, _, events = _combat(slot_level=4, rolls=[1] * 400)
    assert _hit(events) == [(GOBLIN, 4, "radiant", 4)]


@pytest.mark.parametrize("alignment, kind", [
    (None, "radiant"),
    ("lawful_good", "radiant"),
    ("neutral", "radiant"),
    ("neutral_evil", "necrotic"),
    ("chaotic_evil", "necrotic"),
])
def test_the_damage_type_follows_the_casters_ethics(
    alignment: str | None, kind: str,
) -> None:
    engine, instance, events = _combat(alignment=alignment)
    assert _hit(events) == [(GOBLIN, 3, kind, 3)]
    combat = ruleset_runtime.state(instance)["combat"]
    assert engine._actor_view(instance, combat, MIRA)["alignment"] == (
        alignment or "neutral"
    )


def test_ending_a_turn_in_the_emanation_settles_again() -> None:
    engine, instance, _ = _combat(rolls=[1] * 400)
    _reach_turn_start(engine, instance, GOBLIN, rolls=[1] * 50)
    _, ended = _end_turn(engine, instance, rolls=[1] * 50)
    settled = _of(ended, "dnd2024.zone.settled", boundary="holder_turn_end")
    assert [event["actor_id"] for event in settled] == [GOBLIN]
    assert _saved(ended) == {GOBLIN: False}
    assert _hit(ended) == [(GOBLIN, 3, "radiant", 3)]


def test_entering_then_ending_the_turn_settles_only_once() -> None:
    engine, instance, cast_events = _combat(goblin_cells=(OUTSIDE_CELL,))
    assert not _of(cast_events, "check.resolved", kind="saving_throw")

    _reach_turn_start(engine, instance, GOBLIN, rolls=[1] * 50)
    moved = _move(engine, instance, actor_id=GOBLIN, target_cell={"x": 9, "y": 10})
    assert moved["ok"] is True, moved
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True
    walk = moved["event_batch"]["events"]
    assert _of(walk, "dnd2024.zone.settled", boundary="enter")
    assert _saved(walk) == {GOBLIN: False}
    assert _hit(walk) == [(GOBLIN, 3, "radiant", 3)]

    _, ended = _end_turn(engine, instance, rolls=[1] * 50)
    # The goblin ends its turn inside the emanation, but it already made this
    # save on this very turn: no second save, no second `holder_turn_end`.
    assert not _of(ended, "check.resolved", kind="saving_throw")
    assert not _of(ended, "dnd2024.zone.settled", boundary="holder_turn_end")
    assert _hit(ended) == []


def test_the_cast_settles_and_books_the_on_create_boundary() -> None:
    _, instance, cast_events = _combat()
    assert _hit(cast_events) == [(GOBLIN, 3, "radiant", 3)]
    settled = _of(cast_events, "dnd2024.zone.settled", boundary="on_create")
    assert [event["actor_id"] for event in settled] == [GOBLIN]
    _, zone = _zone(instance)
    assert zone["settled_boundaries"][GOBLIN]["on_create"]


def test_reentering_the_emanation_in_the_same_turn_settles_only_once() -> None:
    """Moving away and back is still one turn: the on_create save owns it."""

    engine, instance, cast_events = _combat(goblin_cells=(INSIDE_CELL,))
    assert _hit(cast_events) == [(GOBLIN, 3, "radiant", 3)]

    away = _move(engine, instance, actor_id=MIRA, target_cell={"x": 4, "y": 10})
    assert away["ok"] is True, away
    assert engine.apply_batch(instance, away["event_batch"])["applied"] is True
    assert not _hit(away["event_batch"]["events"])

    back = _move(engine, instance, actor_id=MIRA, target_cell={"x": 6, "y": 10})
    assert back["ok"] is True, back
    assert engine.apply_batch(instance, back["event_batch"])["applied"] is True
    events = back["event_batch"]["events"]
    assert _of(events, "dnd2024.zone.moved")
    assert not _of(events, "dnd2024.zone.settled", boundary="enter")
    assert not _of(events, "check.resolved", kind="saving_throw")
    assert _hit(events) == []


# --- the emanation follows the caster ----------------------------------------


def test_the_emanation_follows_the_caster_and_settles_newcomers() -> None:
    # The goblin at (11,10) is 20 ft from the caster's edge at (6,10) and 10 ft
    # from it once the caster steps to (8,10): the move covers it and it settles
    # `enter`, while the goblin already inside (9,10) is not settled again.
    engine, instance, cast_events = _combat(goblin_cells=(INSIDE_CELL, FAR_CELL))
    assert _saved(cast_events) == {GOBLIN: False}
    assert _hit(cast_events) == [(GOBLIN, 3, "radiant", 3)]
    _, zone = _zone(instance)
    expires = (zone["expires_at_round"], zone["expires_at_minute"])

    moved = _move(engine, instance, actor_id=MIRA, target_cell={"x": 8, "y": 10})
    assert moved["ok"] is True, moved
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True
    walk = moved["event_batch"]["events"]

    shifts = _of(walk, "dnd2024.zone.moved")
    assert len(shifts) == 1
    assert shifts[0]["origin_point"] == {"x": 8.5, "y": 10.5}
    assert "origin" not in shifts[0]
    settled = _of(walk, "dnd2024.zone.settled", boundary="enter")
    assert [event["actor_id"] for event in settled] == [SECOND]
    assert _saved(walk) == {SECOND: False}
    assert _hit(walk) == [(SECOND, 3, "radiant", 3)]

    _, zone_after = _zone(instance)
    assert zone_after["origin_point"] == {"x": 8.5, "y": 10.5}
    # Moving only changes the origin: the spell's deadlines are untouched.
    assert (zone_after["expires_at_round"], zone_after["expires_at_minute"]) == expires


def test_in_theater_the_emanation_moves_with_the_caster() -> None:
    engine, instance, cast_events = _theater_combat()
    # Cast at 0: the goblin at 5 ft is inside, the one at 20 ft is outside.
    assert _saved(cast_events) == {GOBLIN: False}
    _, zone = _zone(instance)
    assert zone["origin"] == 0
    expires = (zone["expires_at_round"], zone["expires_at_minute"])

    moved = _move(engine, instance, actor_id=MIRA, distance=10)
    assert moved["ok"] is True, moved
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True
    events = moved["event_batch"]["events"]

    shifts = _of(events, "dnd2024.zone.moved")
    assert len(shifts) == 1 and shifts[0]["origin"] == 10
    assert "origin_point" not in shifts[0]
    # SECOND at 20 ft was outside (0 + 15) and is now 10 ft from the origin.
    settled = _of(events, "dnd2024.zone.settled", boundary="enter")
    assert [event["actor_id"] for event in settled] == [SECOND]
    assert _saved(events)[SECOND] is False
    assert _hit(events) == [(SECOND, 3, "radiant", 3)]

    _, zone_after = _zone(instance)
    assert zone_after["origin"] == 10
    assert (zone_after["expires_at_round"], zone_after["expires_at_minute"]) == expires


# --- Speed is halved for other creatures, behind the caster ------------------


def test_the_emanation_halves_other_creatures_speed_only() -> None:
    engine, instance, _ = _combat(goblin_cells=(INSIDE_CELL,))
    goblin_turn = _reach_turn_start(engine, instance, GOBLIN, rolls=[1] * 50)
    economy = _turn_economy(goblin_turn, GOBLIN)
    assert economy["speed"] == 15 and economy["movement"] == 15

    # The aura is an "others" emanation: the caster's own speed is untouched.
    caster_turn = _reach_turn_start(engine, instance, MIRA, rolls=[1] * 200)
    caster_economy = _turn_economy(caster_turn, MIRA)
    assert caster_economy["speed"] == 30 and caster_economy["movement"] == 30


def test_a_speed_halving_aura_also_halves_a_granted_dash() -> None:
    """A Dash spells grants Speed worth of movement: inside the aura that is
    the halved Speed, not the unmodified one (Expeditious Retreat's cast_dash
    must read the same `effective_speed` as the turn economy)."""

    engine, instance = _grid_setup(with_ally=True)
    resolved = _cast(engine, instance)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    ally_turn = _reach_turn_start(engine, instance, LYRA, rolls=[1] * 400)
    assert _turn_economy(ally_turn, LYRA)["speed"] == 15

    state = ruleset_runtime.state(instance)
    result = engine.resolve_intent(instance, {
        "intent_id": "lyra-dash", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": LYRA, "spell_ref": "spell:expeditious_retreat",
        "target_id": LYRA, "slot_level": 1,
        "expected_version": int(state["version"]),
    }, SequenceRng([1] * 400))
    assert result["ok"] is True, result
    granted = _of(
        result["event_batch"]["events"], "dnd2024.movement.granted",
        actor_id=LYRA,
    )
    assert [int(row["amount"]) for row in granted] == [15]


# --- designated creatures are unaffected -------------------------------------


def test_a_designated_creature_is_spared_by_the_emanation() -> None:
    engine, instance, cast_events = _combat(
        goblin_cells=(INSIDE_CELL, FAR_CELL), unaffected_ids=[GOBLIN],
    )
    _, zone = _zone(instance)
    assert zone["unaffected"] == [GOBLIN]
    assert not _of(cast_events, "check.resolved", kind="saving_throw")
    assert _hit(cast_events) == []

    # Moving the caster covers the second goblin; the first one, already inside
    # and designated unaffected, is still spared.
    moved = _move(engine, instance, actor_id=MIRA, target_cell={"x": 8, "y": 10})
    assert moved["ok"] is True, moved
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True
    walk = moved["event_batch"]["events"]
    settled = _of(walk, "dnd2024.zone.settled", boundary="enter")
    assert [event["actor_id"] for event in settled] == [SECOND]
    assert _saved(walk) == {SECOND: False}
    assert _hit(walk) == [(SECOND, 3, "radiant", 3)]

    # The designated goblin's Speed is not halved and ending its turn inside
    # the emanation settles nothing for it.
    goblin_turn = _reach_turn_start(engine, instance, GOBLIN, rolls=[1] * 200)
    assert _turn_economy(goblin_turn, GOBLIN)["speed"] == 30
    _, ended = _end_turn(engine, instance, rolls=[1] * 50)
    assert not _of(ended, "check.resolved", kind="saving_throw")
    assert not _of(ended, "dnd2024.zone.settled", actor_id=GOBLIN)
    assert _hit(ended) == []


# --- intent-time refusals -----------------------------------------------------


def test_unaffected_ids_are_checked_before_a_slot_is_spent() -> None:
    engine, instance = _grid_setup(goblin_cells=(INSIDE_CELL,))
    version = int(ruleset_runtime.state(instance)["version"])

    bad_shape = _cast(engine, instance, intent_id="u1", unaffected_ids=GOBLIN)
    assert bad_shape["ok"] is False
    assert "unaffected_ids must be a list of actor ids" in bad_shape["error"]

    repeated = _cast(
        engine, instance, intent_id="u2", unaffected_ids=[GOBLIN, GOBLIN],
    )
    assert repeated["ok"] is False
    assert "unaffected_ids must not repeat an actor" in repeated["error"]

    ghost = _cast(
        engine, instance, intent_id="u3", unaffected_ids=["enemy:ghost"],
    )
    assert ghost["ok"] is False
    assert "does not exist" in ghost["error"]

    targets = _cast(engine, instance, intent_id="u4", target_ids=[GOBLIN])
    assert targets["ok"] is False
    assert "not target_ids" in targets["error"]

    assert int(ruleset_runtime.state(instance)["version"]) == version


def test_a_spell_without_the_declaration_refuses_unaffected_ids() -> None:
    engine, instance = _grid_setup(
        goblin_cells=(INSIDE_CELL,), slots={5: 2}, prepared=["spell:cloudkill"],
    )
    refused = _cast(
        engine, instance, spell="spell:cloudkill", slot_level=5,
        unaffected_ids=[GOBLIN], area_origin={"x": 12.5, "y": 10.5},
    )
    assert refused["ok"] is False
    assert "does not designate unaffected creatures" in refused["error"]


# --- load-time refusals and payload vocabulary -------------------------------


def _area(**extra) -> dict:
    return {
        "mode": "area", "shape": "emanation", "size_ft": 15,
        "origin_mode": "self", "anchor": "follows_caster",
        "settlements": [{
            "at": "enter", "subject": "others", "save": "wis",
            "effect_items": [{
                "damage": {"dice": "3d8", "type": "radiant"},
            }],
        }],
        **extra,
    }


def test_the_loader_accepts_follows_caster_with_the_aura_flags() -> None:
    Dnd2024CombatCatalog._validate_area_effect(
        _area(speed_halved=True, designates_unaffected=True), "spell:test",
    )


@pytest.mark.parametrize("extra, match", [
    ({"anchor": "move_action"}, "anchor is invalid"),
    ({"speed_halved": "yes"}, "speed_halved must be a boolean"),
    ({"designates_unaffected": "yes"}, "designates_unaffected must be a boolean"),
    ({
        "speed_halved": True,
        "settlements": [{
            "at": "on_create", "subject": "others", "save": "wis",
            "effect_items": [{"damage": {"dice": "3d8", "type": "radiant"}}],
        }],
    }, "speed_halved needs a lasting zone"),
])
def test_the_loader_refuses_invalid_aura_flags(extra: dict, match: str) -> None:
    with pytest.raises(CombatCatalogError, match=match):
        Dnd2024CombatCatalog._validate_area_effect(_area(**extra), "spell:test")


def test_only_an_area_may_carry_the_aura_flags() -> None:
    with pytest.raises(CombatCatalogError, match="not part of the saving_throw shape"):
        _check_mode_shape(
            {"mode": "saving_throw", "save": "wis", "speed_halved": True},
            "spell:test",
        )


def test_type_by_alignment_must_name_all_three_ethics_with_real_damage_types() -> None:
    def item(**damage) -> dict:
        return {"damage": {"dice": "3d8", **damage}}

    validate_effect_item(item(type_by_alignment={
        "good": "radiant", "neutral": "radiant", "evil": "necrotic",
    }), "spell:test")
    invalid = [
        {"type_by_alignment": {"good": "radiant", "neutral": "radiant"}},
        {"type_by_alignment": {
            "good": "radiant", "neutral": "radiant", "evil": "sparkly",
        }},
        {"type_by_alignment": ["radiant", "necrotic"]},
        {"type": "radiant", "type_by_alignment": {
            "good": "radiant", "neutral": "radiant", "evil": "necrotic",
        }},
        {"type_choice": ["radiant"], "type_by_alignment": {
            "good": "radiant", "neutral": "radiant", "evil": "necrotic",
        }},
    ]
    for damage in invalid:
        with pytest.raises(CombatIntentError, match="type_by_alignment is invalid"):
            validate_effect_item(item(**damage), "spell:test")
