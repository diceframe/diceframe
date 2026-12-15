"""S0-SP8: persistent damage at the holder's turn start (Searing Smite).

The spell is two payments: an extra 1d6 Fire on the hit, then "at the start of
each of its turns ... 1d6 Fire damage and then a Constitution saving throw".
Every case below asserts the *order*, not just the presence: a tick that lands
after its own save is a different rule, and both orders produce the same set of
event types.

The fixture is a level-15 paladin driven through the real intent pipeline --
attack, then cast the hit spell, then turn boundaries -- because the tick lives
in the turn schedule, which no helper can fake.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng
from test_dnd2024_channel_control import (
    MELEE,
    _apply,
    _attack,
    _conditions,
    _enemy,
    _hp,
    _intent,
    _paladin_sheet,
    _setup,
    _start,
)

BURN = "searing_smite_burning"
SPELL = "spell:searing_smite"


class Rolls:
    """Faces by die size, so a d6 payment cannot eat the d20 of its save.

    ``SequenceRng`` is positional: it would hand the 20 a test chose for the
    save to the first d6 it sees, and the tick would quietly deal 6 instead of
    the chosen face.  Recording the calls also lets a case assert *that* a die
    was rolled at all.
    """

    def __init__(self, d20: int = 3, d6: int = 4, d8: int = 3) -> None:
        self.d20 = d20
        self.d6 = d6
        self.d8 = d8
        self.calls: list[int] = []

    def randint(self, minimum: int, maximum: int) -> int:
        self.calls.append(maximum)
        if maximum == 20:
            return self.d20
        if maximum == 8:
            return self.d8
        if maximum == 6:
            return self.d6
        return 1


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def sheet(bundle):
    # Level 15, not 5: the prepared list is `options["leveled_spells"][:N]`
    # in catalog order, and Searing Smite is the twelfth entry in it -- a
    # level-5 paladin prepares six spells and none of them is this one.
    return _paladin_sheet(bundle, 15)


def _combat(instance):
    return ruleset_runtime.state(instance)["combat"]


def _of_type(events, kind: str) -> list[dict]:
    return [row for row in events if row.get("type") == kind]


def _cast(engine, instance, rolls, *, slot_level: int = 1, target="enemy:goblin-1"):
    decision = next(
        row for row in _combat(instance).get("pending_decisions") or []
        if row.get("kind") == "hit_trigger" and row.get("target_id") == target
    )
    resolved = engine.resolve_intent(instance, _intent(
        instance, type="decision.resolve", decision_id=decision["decision_id"],
        option="choice",
        trigger={"trigger_id": SPELL, "slot_level": slot_level},
    ), SequenceRng([]) if rolls is None else rolls)
    return _apply(engine, instance, resolved)


def _end_turn(engine, instance, actor_id: str, rolls) -> list[dict]:
    return _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, actor_id=actor_id, type="end_turn",
    ), rolls))


def _advance_to(engine, instance, actor_id: str, rolls, limit: int = 16) -> list[dict]:
    """End turns until ``actor_id`` is the current actor, keeping the events."""

    events: list[dict] = []
    for _ in range(limit):
        current = str(_combat(instance)["economy"].get("actor_id") or "")
        if current == actor_id:
            return events
        events.extend(_end_turn(engine, instance, current, rolls))
    raise AssertionError(f"{actor_id} never got a turn")


def _next_holder_turn(engine, instance, holder: str, rolls) -> list[dict]:
    """The holder's *next* turn start, crossing the whole round.

    ``_advance_to`` returns immediately when the holder is already current, so
    a second tick needs the holder's own turn to end first -- otherwise the
    case measures the same turn start twice and sees no second payment.
    """

    events = _end_turn(engine, instance, holder, rolls)
    events.extend(_advance_to(engine, instance, holder, rolls))
    return events


def _land_the_spell(sheet, rolls, *, dice=None, target="enemy:goblin-1"):
    engine, instance = _setup(sheet)
    _start(engine, instance)
    _attack(engine, instance, MELEE, dice=dice or [15, 3, 3, 3, 3], decline=False)
    return engine, instance, _cast(engine, instance, rolls, target=target)


# ---------------------------------------------------------------------------
# the declaration
# ---------------------------------------------------------------------------


def test_the_hit_leaves_one_burning_state_carrying_its_tick(sheet) -> None:
    """The state exists to carry a payment, and says so on the instance.

    ``persist`` is the part that distinguishes this from Acid Arrow: its
    condition exists only to pay once, so a reader may delete it after the
    tick.  Searing Smite's survives until its save succeeds or its ten rounds
    run out, and both of those are facts about the *condition*, not about
    whether a tick has fired.
    """

    _engine, _instance, events = _land_the_spell(sheet, Rolls())

    applied = [
        row for row in _of_type(events, "condition.applied")
        if row.get("condition") == BURN
    ]
    assert len(applied) == 1
    row = applied[0]
    assert row["source_spell_ref"] == SPELL
    assert row["source_spell_level"] == 1
    # The caster owns nothing here: Searing Smite is a one-minute spell with no
    # concentration, so ending it must not need a concentration instance.
    assert row["concentration_owner"] == ""
    assert [(t["at"], t["damage"], t["damage_type"], t["persist"])
            for t in row["ticks"]] == [
        ("holder_turn_start", "1d6", "fire", True),
    ]
    # The save's DC is the caster's spell save DC, frozen now: the reader at the
    # turn start has the meta, not the spell.
    assert row["save_repeat"]["ability"] == "con"
    assert row["save_repeat"]["at"] == "holder_turn_start"
    assert int(row["save_repeat"]["dc"]) > 0


def test_the_extra_damage_and_the_tick_are_separate_payments(sheet) -> None:
    """1d6 on the hit plus 1d6 at the turn start, not 2d6 at either one."""

    engine, instance, _events = _land_the_spell(sheet, Rolls(d6=4))
    # The hit itself: longsword 1d8+3 plus the spell's extra 1d6 Fire.
    attack_damage = [
        row for row in _of_type(_events, "resource.changed")
        if row.get("target_id") == "enemy:goblin-1"
    ]
    assert attack_damage
    assert attack_damage[-1]["damage_type"] == "fire"
    assert attack_damage[-1]["amount"] == 4

    hp_before = _hp(instance, "enemy:goblin-1")
    _advance_to(engine, instance, "enemy:goblin-1", Rolls(d6=5))
    assert hp_before - _hp(instance, "enemy:goblin-1") == 5


# ---------------------------------------------------------------------------
# the turn start
# ---------------------------------------------------------------------------


def test_the_burn_pays_before_the_save_is_rolled(sheet) -> None:
    """The text is "takes 1d6 Fire damage *and then* makes a save".

    Both orders emit a damage event and a check event; only their positions
    differ, and the wrong one lets the target escape before it burns.
    """

    engine, instance, _events = _land_the_spell(sheet, Rolls())
    hp_before = _hp(instance, "enemy:goblin-1")
    rolls = Rolls(d20=3, d6=6)  # 3 fails against a level-5 paladin's DC
    events = _advance_to(engine, instance, "enemy:goblin-1", rolls)

    burn = [
        index for index, row in enumerate(events)
        if row.get("type") == "resource.changed"
        and row.get("target_id") == "enemy:goblin-1"
        and row.get("damage_type") == "fire"
    ]
    checks = [
        index for index, row in enumerate(events)
        if row.get("type") == "check.resolved" and row.get("repeat_save") is True
    ]
    assert burn and checks
    assert burn[0] < checks[0]
    assert hp_before - _hp(instance, "enemy:goblin-1") == 6


def test_a_failed_save_keeps_the_burn_for_the_next_turn(sheet) -> None:
    """Two payments, one state -- not a second application."""

    engine, instance, _events = _land_the_spell(sheet, Rolls())
    rolls = Rolls(d20=1, d6=2)  # always fails
    _advance_to(engine, instance, "enemy:goblin-1", rolls)
    first = _hp(instance, "enemy:goblin-1")
    removed = [
        row for row in _of_type(
            _next_holder_turn(engine, instance, "enemy:goblin-1", rolls),
            "condition.removed",
        )
        if row.get("condition") == BURN
    ]
    assert removed == []
    assert first - _hp(instance, "enemy:goblin-1") == 2
    assert BURN in _conditions(instance, "enemy:goblin-1")


def test_a_successful_save_ends_the_burn_but_the_payment_still_happened(sheet) -> None:
    """Succeeding does not refund the damage that came first."""

    engine, instance, _events = _land_the_spell(sheet, Rolls())
    hp_before = _hp(instance, "enemy:goblin-1")
    events = _advance_to(engine, instance, "enemy:goblin-1", Rolls(d20=20, d6=3))
    removed = [
        row for row in _of_type(events, "condition.removed")
        if row.get("condition") == BURN
    ]
    assert len(removed) == 1
    # 20 + 2 (Con) beats a level-5 paladin's DC 13, so the save succeeds...
    assert hp_before - _hp(instance, "enemy:goblin-1") == 3
    # ...but the payment came first.
    assert BURN not in _conditions(instance, "enemy:goblin-1")


def test_only_the_holder_turn_start_pays(sheet) -> None:
    """A tick that fires on every turn would drain the target between turns.

    The fixture has two participants, so the caster's own turn start is only
    reachable *after* the holder's: the spell lands during the caster's turn,
    the caster ends it (the holder's start, one payment), and the payment at
    the caster's start -- one boundary later -- must be nothing.  Advancing
    straight to the already-current caster measures nothing at all.
    """

    engine, instance, _events = _land_the_spell(sheet, Rolls())
    rolls = Rolls(d20=1, d6=4)  # a save that keeps failing, so the state stays
    _advance_to(engine, instance, "enemy:goblin-1", rolls)
    settled = _hp(instance, "enemy:goblin-1")
    events = _end_turn(engine, instance, "enemy:goblin-1", rolls)
    assert _combat(instance)["economy"]["actor_id"] == "player:gm"
    fire = [
        row for row in _of_type(events, "resource.changed")
        if row.get("target_id") == "enemy:goblin-1"
        and row.get("damage_type") == "fire"
    ]
    assert fire == []
    assert _hp(instance, "enemy:goblin-1") == settled
    # It is still burning: "paid nothing this turn start" is not "ended".
    assert BURN in _conditions(instance, "enemy:goblin-1")


# ---------------------------------------------------------------------------
# the second hit
# ---------------------------------------------------------------------------


def test_a_second_smite_refreshes_the_burn_instead_of_stacking_it(sheet) -> None:
    """One state, one escape roll -- so a re-hit may only refresh it.

    ``ticks`` is a list because two Acid Arrows each pay: those rows are
    one-shot coupons.  A ``persist`` row is a *state* -- one duration, one save
    that clears all of it -- so stacking rows would weld "N payments, one save"
    together: three hits would burn for 3d6 a turn and end on a single success.
    The newest cast must still win on the dice, though: an upcast re-hit
    changes what each turn costs, not how many burning states exist.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[_enemy(hp=80)])
    rolls = Rolls(d20=1, d6=1)  # the save keeps failing; every d6 shows one
    _attack(engine, instance, MELEE, dice=[15, 1, 1, 1, 1], decline=False)
    _cast(engine, instance, rolls, slot_level=1)
    # The second smite has to wait for the caster's next turn: the spell spends
    # a Bonus Action on the hit, so one turn cannot hold two of them.
    _advance_to(engine, instance, "enemy:goblin-1", rolls)
    events = _end_turn(engine, instance, "enemy:goblin-1", rolls)
    assert _combat(instance)["economy"]["actor_id"] == "player:gm"
    assert BURN in _conditions(instance, "enemy:goblin-1")  # it is still burning
    _attack(engine, instance, MELEE, dice=[15, 1, 1, 1, 1], decline=False)
    _cast(engine, instance, rolls, slot_level=2)

    meta = _conditions(instance, "enemy:goblin-1")[BURN]
    assert [(t["slot_level"], t["at"]) for t in meta["ticks"]] == [
        (2, "holder_turn_start"),
    ]
    # One clock, not two: the newest cast owns the duration as well.
    assert int(meta["turns_remaining"]) == 10

    hp_before = _hp(instance, "enemy:goblin-1")
    _advance_to(engine, instance, "enemy:goblin-1", rolls)
    # 2d6 at slot 2, once.  Three would mean the level-1 row survived beside it.
    assert hp_before - _hp(instance, "enemy:goblin-1") == 2


# ---------------------------------------------------------------------------
# resistance
# ---------------------------------------------------------------------------


def test_resistance_halves_the_tick(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[_enemy(hp=80)])
    _combat(instance)["enemies"]["goblin-1"]["resist_damage_types"] = ["fire"]
    _attack(engine, instance, MELEE, decline=False)
    _cast(engine, instance, Rolls(d6=4))
    hp_before = _hp(instance, "enemy:goblin-1")
    events = _advance_to(engine, instance, "enemy:goblin-1", Rolls(d20=1, d6=6))
    burn = [
        row for row in _of_type(events, "resource.changed")
        if row.get("target_id") == "enemy:goblin-1" and row.get("damage_type") == "fire"
    ]
    assert burn and burn[-1].get("resisted") is True
    assert hp_before - _hp(instance, "enemy:goblin-1") == 3


def test_the_hit_damage_is_resisted_too(sheet) -> None:
    """Both payments are Fire, so a resistant target halves both.

    The bug this pins is a hit segment that rolls its own damage and forgets
    the target's resistance: the same spell then deals full damage on impact
    and half at the turn start, and nothing in either place looks wrong.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[_enemy(hp=80)])
    _combat(instance)["enemies"]["goblin-1"]["resist_damage_types"] = ["fire"]
    _attack(engine, instance, MELEE, decline=False)
    events = _cast(engine, instance, Rolls(d6=4))
    fire = [
        row for row in _of_type(events, "resource.changed")
        if row.get("target_id") == "enemy:goblin-1"
        and row.get("damage_type") == "fire"
    ]
    assert len(fire) == 1
    assert fire[0].get("resisted") is True
    assert fire[0]["amount"] == 2  # 4 halved, and the event says so


# ---------------------------------------------------------------------------
# the declarations that would load and do nothing
# ---------------------------------------------------------------------------


def _effects(bundle) -> dict:
    return Dnd2024CombatCatalog.from_bundle(bundle).spell_effects


def _mutated(bundle, spell_id: str, changes: dict, *, conditions=None, drop=()):
    """A catalog with one spell's declaration changed, everything else equal."""

    entities = deepcopy(bundle.entities)
    catalog = entities["combat_catalog"]["srd_combat_core"]
    catalog["spell_effects"][spell_id].update(changes)
    # Setting a key to ``null`` is not the same as not declaring it: the
    # validators distinguish "absent" from "present and empty", so a case that
    # means "this declaration is missing" has to delete it.
    for key in drop:
        catalog["spell_effects"][spell_id].pop(key, None)
    if conditions:
        for code, entry in conditions.items():
            catalog["condition_effects"][code].update(entry)
    return Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"save_repeat_at": "holder_turn_begin"}, "repeat save at is invalid"),
        ({"save_repeat": None}, "repeat save at needs a repeat save"),
        ({"condition": None}, "repeat save at needs a condition"),
    ],
)
def test_a_repeat_save_at_that_cannot_run_is_refused(
    bundle, changes, message,
) -> None:
    with pytest.raises(CombatCatalogError, match=message):
        _mutated(bundle, "searing_smite", changes)


def test_a_condition_with_no_duration_is_refused(bundle) -> None:
    """Without a duration there is no way out but the save's own success."""

    with pytest.raises(CombatCatalogError, match="condition needs a duration"):
        _mutated(bundle, "searing_smite", {}, drop=("condition_duration",))


def test_a_start_tick_without_a_declared_save_at_is_refused(bundle) -> None:
    """The default save moment is turn end; a turn-start tick must say so.

    Left at the default, the target pays at its turn start and only gets its
    save a whole round later -- both halves valid on their own, and the text's
    "and then" reversed.
    """

    with pytest.raises(CombatCatalogError, match="must name its moment beside a tick"):
        _mutated(bundle, "searing_smite", {}, drop=("save_repeat_at",))


def test_a_tick_whose_other_half_names_a_different_moment_is_refused(
    bundle,
) -> None:
    """A start save with an end tick rewinds the order the text prints."""

    with pytest.raises(CombatCatalogError, match="disagree on when"):
        _mutated(
            bundle, "searing_smite",
            {"save_repeat_at": "holder_turn_start"},
            conditions={BURN: {"tick": {
                "at": "holder_turn_end", "damage": "1d6",
                "damage_type": "fire", "upcast_damage": "1d6", "persist": True,
            }}},
        )


@pytest.mark.parametrize("persist", ["true", 1, "yes"])
def test_a_tick_persist_that_is_not_a_boolean_is_refused(bundle, persist) -> None:
    with pytest.raises(CombatCatalogError, match="persist is invalid"):
        _mutated(
            bundle, "searing_smite", {},
            conditions={BURN: {"tick": {
                "at": "holder_turn_start", "damage": "1d6",
                "damage_type": "fire", "upcast_damage": "1d6", "persist": persist,
            }}},
        )


def test_a_tick_at_an_unknown_edge_is_refused(bundle) -> None:
    with pytest.raises(CombatCatalogError, match="tick at is invalid"):
        _mutated(
            bundle, "searing_smite", {},
            conditions={BURN: {"tick": {
                "at": "caster_turn_start", "damage": "1d6", "damage_type": "fire",
            }}},
        )


def test_the_shipped_declaration_is_the_one_this_slice_measured(bundle) -> None:
    """Pin the facts the other cases rely on, so a data edit cannot fake them."""

    effect = _effects(bundle)["searing_smite"]
    assert effect["mode"] == "triggered_damage"
    assert effect["trigger"] == "melee_hit"
    assert effect["damage"] == "1d6"
    assert effect["upcast_damage"] == "1d6"
    assert effect["condition"] == BURN
    assert effect["save_repeat"] == "con"
    assert effect["save_repeat_at"] == "holder_turn_start"
