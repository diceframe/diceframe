"""S0-SP10: three ways a state changes a number or a verb.

``longstrider`` is pure data (+10 feet), ``divine_favor`` adds a die to every
weapon hit while it lasts, and ``expeditious_retreat`` grants a verb (Dash as a
Bonus Action) rather than a number.  The three share one question -- "what does
a *carried state* change?" -- and each answers it on a different carrier, which
is why they are one slice and three separate tests below.

Two of them also share a property that is easy to get wrong: the die and the
verb must vanish with the state.  Divine Favor is **not** a concentration spell
in 2024 (2014's was), so its die must survive another concentration being
started; Expeditious Retreat's verb must die with the concentration that granted
it.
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
from src.rulesets.dnd2024.combat.primitives import (
    attack_kind_matches,
    rider_attack_kind,
)

from test_dnd2024_channel_control import (
    MELEE,
    RANGED,
    _apply,
    _attack,
    _enemy,
    _intent,
    _paladin_sheet,
    _setup,
    _start,
)

FAVOR = "spell:divine_favor"
FAVORED = "divine_favored"
RETREAT = "spell:expeditious_retreat"
RETREAT_ACTIVE = "expeditious_retreat_active"
STRIDER = "spell:longstrider"
STRIDER_ACTIVE = "long_strider"
DASH_ID = "spell_expeditious_retreat_dash"

ROLLS = [15, 3, 3, 3, 3]


class Rolls:
    """Only the faces that a cast needs: the attack has its own fixed list."""

    def __init__(self, d20: int = 3) -> None:
        self.d20 = d20

    def randint(self, minimum: int, maximum: int) -> int:
        return self.d20 if maximum == 20 else 1


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def sheet(bundle):
    # The prepared list is a slice of the class list in catalog order, and only
    # Divine Favor is a Paladin spell; the other two belong to other classes but
    # nothing in the cast path re-checks that, so they are prepared here as
    # data.  What this file tests is what the three spells do, not who may cast
    # them.
    sheet = _paladin_sheet(bundle, 9)
    sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"] = [
        "spell:blur", "spell:divine_favor",
        "spell:expeditious_retreat", "spell:longstrider",
    ]
    return sheet


def _combat(instance):
    return ruleset_runtime.state(instance)["combat"]


def _of_type(events, kind: str) -> list[dict]:
    return [row for row in events if row.get("type") == kind]


def _cast(engine, instance, spell_ref: str, rolls, *, slot_level: int = 1,
          target: str = "player:gm") -> list[dict]:
    return _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref=spell_ref,
        target_id=target, slot_level=slot_level,
    ), rolls))


def _end_turn(engine, instance, actor_id: str, rolls) -> list[dict]:
    return _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, actor_id=actor_id, type="end_turn",
    ), rolls))


def _advance_to(engine, instance, actor_id: str, rolls, limit: int = 16) -> None:
    for _ in range(limit):
        if str(_combat(instance)["economy"].get("actor_id") or "") == actor_id:
            return
        _end_turn(
            engine, instance,
            str(_combat(instance)["economy"].get("actor_id") or ""), rolls,
        )
    raise AssertionError(f"{actor_id} never got a turn")


def _applied(events, code: str) -> list[dict]:
    return [
        row for row in _of_type(events, "condition.applied")
        if row.get("condition") == code
    ]


def _rider_rows(events, *, feature: str = "divine_favor") -> list[dict]:
    return [
        row for row in _of_type(events, "resource.changed")
        if row.get("feature_id") == feature
    ]


def _buff_then_hit(sheet, rolls, *, spell_ref: str = FAVOR, slot_level: int = 1,
                   resist: str = "", unarmed: bool = False, ranged: bool = False,
                   dice=None, enemies=None):
    """Cast the buff on self, then make one weapon attack and return its events.

    ``dice`` is the attack's face list -- d20 first, then the weapon die, then
    one face per extra die.  It is spelled out rather than defaulted in the
    cases that care about the rider's own face, because the rider rolls from
    the same sequence as the weapon.

    ``ranged`` needs a target that is actually out of reach: a thrown weapon at
    five feet is a melee attack, and the engine classifies it as one.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=enemies)
    if resist:
        _combat(instance)["enemies"]["goblin-1"]["resist_damage_types"] = [resist]
    _cast(engine, instance, spell_ref, rolls, slot_level=slot_level)
    weapon = "unarmed_strike" if unarmed else RANGED if ranged else MELEE
    events, _declined = _attack(engine, instance, weapon, dice=dice or ROLLS)
    return engine, instance, events


def _hit_without_the_buff(sheet, dice=None):
    """The same attack with nothing cast first -- the baseline for the weapon row.

    Its damage arrives in the *second* batch, not the first: with an
    unconsumed hit-trigger candidate the engine opens the ``hit_trigger``
    window and holds the damage until it is finished with ``done``.  Casting
    the buff spends the slot (one per turn), so there the same damage lands in
    the attack batch.  Two batches, one number -- which is exactly what this
    test has to prove.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance)
    events, declined = _attack(engine, instance, MELEE, dice=dice or ROLLS)
    return engine, instance, [*events, *declined]


def _slashing(events) -> list[dict]:
    return [
        row for row in _of_type(events, "resource.changed")
        if row.get("damage_type") == "slashing"
    ]


# ---------------------------------------------------------------------------
# longstrider: a number, and no new machinery
# ---------------------------------------------------------------------------


def test_longstrider_raises_the_speed_of_the_next_turn(sheet) -> None:
    """``speed_modifier`` is read once, when the turn budget is built.

    Casting mid-turn therefore cannot retroactively widen this turn's budget --
    and that is the honest answer rather than a bug: the economy's speed is a
    snapshot, and a state that lands after it was taken is next turn's business.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance)
    before = int(_combat(instance)["economy"]["speed"])
    assert before == 30

    _cast(engine, instance, STRIDER, Rolls())

    assert int(_combat(instance)["economy"]["speed"]) == before, "this turn is a snapshot"
    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())
    assert int(_combat(instance)["economy"]["speed"]) == before + 10


def test_longstrider_expires_on_the_world_clock(sheet) -> None:
    """An hour is not a turn counter.  The stamp puts the ending on the world
    clock so it survives turn changes, and the event says when."""

    engine, instance = _setup(sheet)
    _start(engine, instance)
    events = _cast(engine, instance, STRIDER, Rolls())

    row = _applied(events, STRIDER_ACTIVE)[0]
    assert row["source_spell_ref"] == STRIDER
    assert row["duration"] == "1_hour"
    # 世界时钟从 0 起算，所以"一小时后"是**具体的 60**。只断言 > 0 会让
    # "抄成 1 分钟"也绿——那是一条长休前就该掉的状态。
    assert row["expires_at_minute"] == 60


def test_longstrider_upcasts_to_a_second_target(sheet) -> None:
    """"one more creature per slot level" -- and the gate counts it.

    ``upcast_target_count`` is read by the intent validator, not by the effect
    itself, so a wrong declaration shows up as a cast that is refused rather
    than as a silently single-target buff.
    """

    engine, instance = _setup(sheet)
    instance.players["ally"] = {
        "character_name": "Bryn", "character_sheet": deepcopy(sheet),
    }
    _start(engine, instance, rolls=(3, 20, 2))
    assert _combat(instance)["economy"]["actor_id"] == "player:gm"

    events = _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref=STRIDER, slot_level=2,
        target_ids=["player:gm", "player:ally"],
    ), Rolls()))

    assert sorted(row["target_id"] for row in _applied(events, STRIDER_ACTIVE)) == [
        "player:ally", "player:gm",
    ]


def test_a_first_level_slot_still_takes_one_target(sheet) -> None:
    """升环多出来的那个目标不能白送：一环槽只认一个。

    单独一个实例，因为"再施一次"会先撞上"动作已经花掉"，那样断言的就不是
    目标数这条门禁了。
    """

    engine, instance = _setup(sheet)
    instance.players["ally"] = {
        "character_name": "Bryn", "character_sheet": deepcopy(sheet),
    }
    _start(engine, instance, rolls=(3, 20, 2))

    resolved = engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref=STRIDER, slot_level=1,
        target_ids=["player:gm", "player:ally"],
    ), Rolls())
    assert resolved["ok"] is False
    assert "unique targets" in str(resolved.get("error") or "")


# ---------------------------------------------------------------------------
# divine favor: a die on every weapon hit
# ---------------------------------------------------------------------------


def test_the_hit_carries_the_weapon_damage_and_one_more_radiant_die(sheet) -> None:
    """Two instances, not one: Radiant resistance must be able to halve the
    extra die alone while the sword keeps its full damage.

    The faces are chosen so the two instances cannot be confused: the longsword's
    die is a 3 and the d4 is a 4, so a rider folded into the weapon row (or a
    weapon row that grew by one die) changes a number this test reads.
    """

    dice = [15, 3, 4, 3, 3]
    _engine, _instance, events = _buff_then_hit(sheet, Rolls(), dice=dice)

    riders = _rider_rows(events)
    assert len(riders) == 1
    assert riders[0]["damage_type"] == "radiant"
    assert riders[0]["amount"] == 4
    assert riders[0]["rolls"] == [4]
    assert riders[0]["owner_ref"] == FAVOR
    # 武器那一笔必须与**没施法时**逐字相同：这是两个伤害实例，不是把武器
    # 那一笔改大。原先只断言 `feature_id` 是空的，而空值也是"没有键"，
    # 等于什么都没断言——把附伤写进武器实例照样绿。
    slashing = _slashing(events)
    assert slashing, "武器伤害是独立的一笔"
    _b_engine, _b_instance, baseline_events = _hit_without_the_buff(sheet, dice)
    baseline = _slashing(baseline_events)
    assert [row["amount"] for row in slashing] == [row["amount"] for row in baseline]
    assert [row["rolls"] for row in slashing] == [row["rolls"] for row in baseline]
    assert "feature_id" not in slashing[0]


def test_the_extra_die_does_not_scale_with_the_slot(sheet) -> None:
    """Divine Favor has no higher-level entry in either edition.

    Casting it from a third-level slot therefore still adds one d4 -- the
    printed text says "an extra 1d4", full stop.  A declaration that grows the
    die per slot is a silent over-grant, and the only place to catch it is here.
    """

    _engine, _instance, events = _buff_then_hit(sheet, Rolls(), slot_level=3)
    assert _rider_rows(events)[0]["amount"] == 3

    _engine, _instance, events = _buff_then_hit(sheet, Rolls(), slot_level=1)
    assert _rider_rows(events)[0]["amount"] == 3


def test_the_reader_trusts_the_instance_not_the_catalog(sheet) -> None:
    """The die is copied onto the state at cast time; the reader never looks back.

    Proven by rewriting the catalog *after* the cast: a hit must still roll the
    die the state was stamped with.  Anything that reads `catalog.effects` on
    each hit would follow the edit and hand back 2d6 here.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, FAVOR, Rolls())

    hazard = engine.catalog.effects[FAVORED]["hit_extra_damage"]
    original = hazard["dice"]
    hazard["dice"] = "2d6"
    try:
        events, _declined = _attack(engine, instance, MELEE, dice=[15, 3, 3, 3, 3])
    finally:
        hazard["dice"] = original
    rider = _rider_rows(events)[0]
    assert rider["amount"] == 3
    assert rider["rolls"] == [3]


def test_radiant_resistance_only_shrinks_the_extra_die(sheet) -> None:
    _engine, _instance, events = _buff_then_hit(
        sheet, Rolls(), resist="radiant", dice=[15, 3, 4, 3, 3],
    )

    rider = _rider_rows(events)[0]
    assert rider["amount"] == 2, "4 halved, and only this instance"
    assert rider.get("resisted") is True
    slashing = _slashing(events)
    assert slashing and slashing[0]["amount"] == 6, "6 就是这一击的 3 + 3"
    assert not slashing[0].get("resisted")


def test_an_unarmed_strike_gets_nothing(sheet) -> None:
    """"attacks with weapons" is not "attacks": a fist is not a weapon."""

    _engine, _instance, events = _buff_then_hit(sheet, Rolls(), unarmed=True)
    assert _rider_rows(events) == []


def test_a_thrown_weapon_at_thirty_feet_carries_it_too(sheet) -> None:
    """Distance does not drop the rider -- and the vocabulary half is unit-tested below.

    A thrown javelin past its reach now classifies as ``ranged_weapon``, and
    Divine Favor declares the ``weapon`` family (melee and ranged), so this case
    proves the family covers a thrown use at 30 feet; the vocabulary unit test
    below pins the ranged kind itself.
    """

    _engine, _instance, events = _buff_then_hit(
        sheet, Rolls(), ranged=True, enemies=[_enemy(position=30)],
    )
    rider = _rider_rows(events)[0]
    assert rider["damage_type"] == "radiant"
    assert rider["amount"] == 3
    assert [row["damage_type"] for row in _slashing(events)] == [], "远程那一笔是穿刺"


def test_the_attack_kind_vocabulary_has_exactly_one_reading() -> None:
    """"weapon" is a family name: melee *and* ranged, never Unarmed Strike.

    Pinned as a unit because no shipped rider declares `ranged_weapon`, and the
    fixture's javelin only becomes ranged when thrown past its melee reach.
    """

    assert rider_attack_kind({"ranged": True}) == "ranged_weapon"
    assert rider_attack_kind({"ranged": False}) == "melee_weapon"
    assert rider_attack_kind({"unarmed": True, "ranged": True}) == "unarmed_strike"
    assert attack_kind_matches({"weapon"}, "ranged_weapon") is True
    assert attack_kind_matches({"weapon"}, "melee_weapon") is True
    assert attack_kind_matches({"weapon"}, "unarmed_strike") is False
    assert attack_kind_matches({"melee_weapon"}, "ranged_weapon") is False
    assert attack_kind_matches(set(), "melee_weapon") is False


def test_every_hit_in_one_turn_carries_the_die(sheet) -> None:
    """``once_per_turn`` is False for this rider, and that has to be observable.

    A level-9 Paladin attacks twice per action, so one turn is two rolls.  If the
    row ever said "once per turn", the second hit would silently lose its d4.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, FAVOR, Rolls())

    first, _declined = _attack(engine, instance, MELEE, dice=[15, 3, 3, 3])
    second, _declined = _attack(engine, instance, MELEE, dice=[15, 4, 4, 4])

    assert [row["amount"] for row in _rider_rows(first)] == [3]
    assert [row["amount"] for row in _rider_rows(second)] == [4]


def test_divine_favor_does_not_take_concentration(sheet) -> None:
    """2024 removed the concentration requirement; 2014's had one.

    Starting another concentration must therefore leave the die in place --
    the two states coexist because only one of them owns an upkeep.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, FAVOR, Rolls())
    assert _combat(instance)["economy"]["bonus_action"] == 0

    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())
    _cast(engine, instance, "spell:blur", Rolls(), slot_level=2)

    carried = engine._actor_view(instance, _combat(instance), "player:gm")["conditions"]
    assert FAVORED in carried
    # 空串而不是缺键：施放路径总会写下这个键，没有人为它付专注时值是空的。
    assert not carried[FAVORED].get("concentration_owner")
    assert "blurred" in carried


# ---------------------------------------------------------------------------
# expeditious retreat: a verb
# ---------------------------------------------------------------------------


def _dash_row(engine, instance) -> dict | None:
    for row in engine.available_intents(instance, "gm"):
        if row.get("action_id") == DASH_ID:
            return row
    return None


def test_casting_it_gives_that_dash_immediately(sheet) -> None:
    """The printed first sentence is "You take the Dash action", and the cast
    itself spent the Bonus Action -- so this one has to come for free.

    Longstrider goes first so the granted amount is not the bare 30: the two
    slices meet here, and a grant that read `speed` instead of `effective_speed`
    would still say 30.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, STRIDER, Rolls())
    # 一回合只能花一个法术位，所以 Longstrider 要等到下一回合再放 Retreat。
    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())
    events = _cast(engine, instance, RETREAT, Rolls())

    granted = _of_type(events, "dnd2024.movement.granted")
    assert granted and granted[0]["amount"] == 40
    assert _applied(events, RETREAT_ACTIVE)


def test_the_next_turn_offers_dash_as_a_bonus_action(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, RETREAT, Rolls())
    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())

    row = _dash_row(engine, instance)
    assert row is not None
    assert row["type"] == "dash"
    assert row["cost"] == "bonus_action"
    assert row["actor_id"] == "player:gm"


def test_the_granted_dash_spends_the_bonus_action_and_grants_movement(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, RETREAT, Rolls())
    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())

    events = _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, type="dash", action_id=DASH_ID,
    ), Rolls()))

    spent = [row["resource"] for row in _of_type(events, "dnd2024.action.spent")]
    assert spent == ["bonus_action"], "转换不占动作池"
    economy = _combat(instance)["economy"]
    assert economy["action"] == 1
    assert economy["bonus_action"] == 0
    granted = _of_type(events, "dnd2024.movement.granted")
    assert granted and granted[0]["amount"] == 30


def test_the_granted_dash_is_only_good_for_one_bonus_action(sheet) -> None:
    """"as a Bonus Action" still means *a* Bonus Action, not a standing permission.

    The state lasts a minute, so it is offered again next turn -- but inside one
    turn the pool is what refuses a second one, not the state.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, RETREAT, Rolls())
    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())

    first = engine.resolve_intent(instance, _intent(
        instance, type="dash", action_id=DASH_ID,
    ), Rolls())
    assert first["ok"] is True
    _apply(engine, instance, first)

    second = engine.resolve_intent(instance, _intent(
        instance, type="dash", action_id=DASH_ID,
    ), Rolls())
    assert second["ok"] is False
    assert second["code"] == "INVALID_INTENT"
    assert second["error"] == "the bonus action has already been spent"


def test_the_verb_dies_with_the_concentration(sheet) -> None:
    """The state is the authorization.  When another concentration replaces it,
    the same action id becomes illegal again -- nothing else changes."""

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, RETREAT, Rolls())
    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())
    assert _dash_row(engine, instance) is not None

    _cast(engine, instance, "spell:blur", Rolls(), slot_level=2)

    assert _dash_row(engine, instance) is None
    resolved = engine.resolve_intent(instance, _intent(
        instance, type="dash", action_id=DASH_ID,
    ), Rolls())
    assert resolved["ok"] is False
    assert resolved["code"] == "INVALID_INTENT"
    assert resolved["error"] == "this action profile is not available to the actor"


def test_an_action_id_nobody_declared_is_still_refused(sheet) -> None:
    """The fallback must not turn the action lookup into "anything goes"."""

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, RETREAT, Rolls())
    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())

    resolved = engine.resolve_intent(instance, _intent(
        instance, type="dash", action_id="made-up-dash",
    ), Rolls())
    assert resolved["ok"] is False
    assert resolved["code"] == "INVALID_INTENT"
    assert resolved["error"] == "this action profile is not available to the actor"


# ---------------------------------------------------------------------------
# the declarations that would load and do nothing
# ---------------------------------------------------------------------------


def _mutated(bundle, conditions: dict, *, spells: dict | None = None):
    entities = deepcopy(bundle.entities)
    catalog = entities["combat_catalog"]["srd_combat_core"]
    for code, entry in conditions.items():
        catalog["condition_effects"][code].update(entry)
    for spell_id, entry in (spells or {}).items():
        catalog["spell_effects"][spell_id].update(entry)
    return Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))


@pytest.mark.parametrize("bad", ["1d4+", "d4", "0d4", "1d4 "])
def test_a_hit_extra_die_must_be_a_real_formula(bundle, bad) -> None:
    with pytest.raises(CombatCatalogError, match="hit extra damage is invalid"):
        _mutated(bundle, {FAVORED: {"hit_extra_damage": {"dice": bad, "damage_type": "radiant", "attack_kinds": ["weapon"]}}})


def test_a_hit_extra_die_must_name_a_damage_type(bundle) -> None:
    with pytest.raises(CombatCatalogError, match="hit extra damage type is invalid"):
        _mutated(bundle, {FAVORED: {"hit_extra_damage": {
            "dice": "1d4", "damage_type": "holy", "attack_kinds": ["weapon"],
        }}})


def test_a_hit_extra_die_must_name_known_attack_kinds(bundle) -> None:
    with pytest.raises(CombatCatalogError, match="hit extra attack kinds are invalid"):
        _mutated(bundle, {FAVORED: {"hit_extra_damage": {
            "dice": "1d4", "damage_type": "radiant", "attack_kinds": ["spell"],
        }}})


def test_a_granted_verb_must_be_one_the_engine_can_settle(bundle) -> None:
    with pytest.raises(CombatCatalogError, match="convert action grants are invalid"):
        _mutated(bundle, {RETREAT_ACTIVE: {"convert_actions": [
            {"id": "x", "grants": ["fly"], "cost": "bonus_action"},
        ]}})


def test_a_granted_verb_cannot_cost_something_else(bundle) -> None:
    with pytest.raises(CombatCatalogError, match="convert action cost is invalid"):
        _mutated(bundle, {RETREAT_ACTIVE: {"convert_actions": [
            {"id": "x", "grants": ["dash"], "cost": "reaction"},
        ]}})


def test_a_hit_extra_die_takes_no_upcast_field(bundle) -> None:
    """Divine Favor has no higher-level entry, so the field itself is refused.

    Declaring one would not fail anywhere at cast time -- it would simply add a
    die per slot, quietly, for every hit.  The load-time key set is the only
    place that can say "this spell does not scale".
    """

    with pytest.raises(CombatCatalogError, match="hit extra damage is invalid"):
        _mutated(bundle, {FAVORED: {"hit_extra_damage": {
            "dice": "1d4", "upcast_damage": "1d4",
            "damage_type": "radiant", "attack_kinds": ["weapon"],
        }}})


@pytest.mark.parametrize("row", [
    {"id": "x", "name": 7, "grants": ["dash"], "cost": "bonus_action"},
    {"id": "", "grants": ["dash"], "cost": "bonus_action"},
    {"id": 7, "grants": ["dash"], "cost": "bonus_action"},
])
def test_a_granted_verb_needs_an_id_and_a_text_label(bundle, row) -> None:
    """The id is a handle and the name is text a table reads; neither is free-form."""

    with pytest.raises(CombatCatalogError, match="convert action has unknown fields"):
        _mutated(bundle, {RETREAT_ACTIVE: {"convert_actions": [row]}})


def test_a_granted_verb_id_cannot_repeat_inside_one_state(bundle) -> None:
    """The id is the handle the projection and the dispatch both key on."""

    with pytest.raises(CombatCatalogError, match="convert action id is duplicated"):
        _mutated(bundle, {RETREAT_ACTIVE: {"convert_actions": [
            {"id": "dup", "grants": ["dash"], "cost": "bonus_action"},
            {"id": "dup", "grants": ["dodge"], "cost": "bonus_action"},
        ]}})


def test_a_granted_verb_id_cannot_repeat_across_states(bundle) -> None:
    """Two states offering the same id would make the winner depend on dict order."""

    with pytest.raises(CombatCatalogError, match="convert action id is duplicated"):
        _mutated(bundle, {"blurred": {"convert_actions": [
            {"id": DASH_ID, "grants": ["dodge"], "cost": "bonus_action"},
        ]}})


@pytest.mark.parametrize(("field", "change", "match"), [
    ("target_count", 2, "cast_dash needs a single self buff"),
    # `spell_attack` 现在由形状表先拦下来：`cast_dash` 只登记在 `buff` 那一格
    # （`spell_shapes.SPELL_MODE_SHAPES`）。main 这条校验里的 `mode != "buff"`
    # 分支因此不再可达——不是它错了，是更早的一道守卫说了同样的话，只是措辞
    # 不同。两项都留着：一份守卫被另一份遮住，不等于可以删掉它。
    ("mode", "spell_attack", "cast_dash is not part of the spell_attack shape"),
])
def test_the_cast_dash_needs_a_single_self_buff(bundle, field, change, match) -> None:
    """Two clauses are testable: a dash handed to a multi-target or a non-buff
    would move people who never cast anything.

    The third clause (`target_scope == "self"`) is unreachable from a catalog --
    the loader refuses every other scope before this check runs -- so it is a
    guard for the day other scopes exist, not something a test can pin.
    """

    with pytest.raises(CombatCatalogError, match=match):
        _mutated(bundle, {}, spells={RETREAT.removeprefix("spell:"): {field: change}})


def test_the_shipped_catalog_carries_the_three_spells(bundle) -> None:
    """数据侧回归：引擎用例全绿而目录少一条，是导入器最安静的失败方式。"""

    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    for spell_id in ("divine_favor", "expeditious_retreat", "longstrider"):
        assert spell_id in catalog.spell_effects
    # 计数兜底：覆盖率脚本在本检出缺内部矩阵时会跳过，能在这里钉住条数的
    # 就只剩这一条。main 落到 78，S0-HT1 把 Eldritch Smite 从法术效果表移除
    # （特性触发）后是 77；S0-SP-ACC3 三条（charm_monster / mass_healing_word /
    # phantasmal_killer）+3 → 80；S0-SP 填量动物交友 +1 → 81；insect_plague +1
    # → 82；sleet_storm +1 → 83；cloudkill +1 → 84；entangle / web /
    # black_tentacles +3 → 87；spirit_guardians +1 → 88；S0-MV S1 速度词汇与贯通
    # （fly）+1 → 89；S0-MV S2 的 haste / slow +2 → 91；S0-MV S1 tail
    # freedom_of_movement +1 → 92；S0-MV S3 dimension_door +1 → 93；S0-MV S4
    # polymorph +1 → 94；S0-SUMMON S1 的 find_familiar / find_steed /
    # summon_dragon +3 → 97；S0-SUMMON S2 的 giant_insect +1 → 98；
    # S0-SP 的 heal / power_word_heal +2 → 100；S0-SUMMON S3 三条造物 +3 → 103；
    # S0-SUMMON S4 的 animate_dead / create_undead +2 → 105。
    # 每落一条法术都要跟着抬（`S0SP_PLAN.md` §3）。
    assert len(catalog.spell_effects) == 106
    assert catalog.effects[FAVORED]["hit_extra_damage"] == {
        "dice": "1d4", "damage_type": "radiant", "attack_kinds": ["weapon"],
    }
    assert catalog.effects[RETREAT_ACTIVE]["convert_actions"][0]["grants"] == ["dash"]
    assert catalog.effects[STRIDER_ACTIVE]["speed_modifier"] == 10
