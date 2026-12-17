"""S0-RG3: in-hand vs thrown/ranged form is one positional answer.

A weapon with a melee reach and a thrown or ranged form uses the far form only
past its reach.  ``thrown_at_range`` is the single exit for that question, so
the riders, Flanking/RG2's melee flag, and the reaction windows cannot drift.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.combat.check_modes import policy
from src.rulesets.dnd2024.combat.primitives import (
    rider_attack_kind,
    thrown_at_range,
    weapon_attack_is_ranged,
)
from src.rulesets.dnd2024.combat.reaction_spells import attack_is_ranged
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, with_equipment
from test_dnd2024_channel_control import (
    _attack as _paladin_attack,
    _enemy,
    _paladin_sheet,
    _setup,
    _start,
)
from test_dnd2024_damage_reactions import (
    _hit,
    _instance as _monk_instance,
    _pending,
    _resolve,
    _second_goblin,
)
from test_dnd2024_flanking import _attack, _check, _codes, _goblin, _instance

JAVELIN = {"range": 5, "long_range": 120, "thrown_range": 30}
DAGGER = {"range": 5, "long_range": 60, "thrown_range": 20}
HYBRID = {"range": 5, "long_range": 60, "ranged": {"range": 20, "long_range": 60}}
REACH_HYBRID = {"range": 10, "long_range": 60, "ranged": {"range": 20, "long_range": 60}}

CLOSE_SOURCE = "ranged_in_close_combat"


# ---------------------------------------------------------------------------
# the single exit
# ---------------------------------------------------------------------------

def test_thrown_form_starts_past_the_melee_reach() -> None:
    assert thrown_at_range(JAVELIN, 5) is False
    assert thrown_at_range(JAVELIN, 6) is True
    assert thrown_at_range(JAVELIN, 30) is True
    assert thrown_at_range(DAGGER, 5) is False
    assert thrown_at_range(DAGGER, 10) is True
    assert thrown_at_range(HYBRID, 5) is False
    assert thrown_at_range(HYBRID, 20) is True
    assert thrown_at_range(REACH_HYBRID, 10) is False
    assert thrown_at_range(REACH_HYBRID, 15) is True


def test_thrown_at_range_only_answers_dual_form_weapons() -> None:
    assert thrown_at_range({"ranged": True, "range": 5, "thrown_range": 20}, 30) is False
    assert thrown_at_range({"range": 80, "long_range": 320}, 30) is False
    assert thrown_at_range({"range": 5}, 30) is False
    assert thrown_at_range({"unarmed": True}, 30) is False


def test_missing_distance_fails_closed_to_in_hand() -> None:
    assert thrown_at_range(JAVELIN, None) is False
    assert thrown_at_range(HYBRID, None) is False


def test_rider_kind_splits_in_hand_from_thrown() -> None:
    assert rider_attack_kind(JAVELIN) == "melee_weapon"
    assert rider_attack_kind(JAVELIN, 5) == "melee_weapon"
    assert rider_attack_kind(JAVELIN, 30) == "ranged_weapon"
    assert rider_attack_kind(HYBRID) == "melee_weapon"
    assert rider_attack_kind(HYBRID, 5) == "melee_weapon"
    assert rider_attack_kind(HYBRID, 30) == "ranged_weapon"
    assert rider_attack_kind({"ranged": True, "range": 25}) == "ranged_weapon"
    assert rider_attack_kind({"range": 5}, 30) == "melee_weapon"
    assert rider_attack_kind({"range": 5, "ranged": {"range": 0}}, 30) == "melee_weapon"
    assert rider_attack_kind({"range": 80, "long_range": 320}, 5) == "ranged_weapon"
    assert rider_attack_kind({"unarmed": True, "range": 5}, 30) == "unarmed_strike"


def test_riders_close_combat_gate_and_reactions_share_one_answer() -> None:
    """RG2's gate, RG3's rider kind and the reaction window cannot disagree.

    A stat-block bow without a ``ranged`` flag is a ranged weapon in every
    consumer, a dual-form weapon follows the reach boundary everywhere, and an
    unknown distance fails closed to the in-hand form except for weapons that
    are inherently ranged.
    """

    weapons = [
        JAVELIN,
        DAGGER,
        HYBRID,
        REACH_HYBRID,
        {"ranged": True, "range": 5, "thrown_range": 20},
        {"range": 80, "long_range": 320},
        {"range": 10, "long_range": 10},
        {"range": 5, "ranged": {"range": 0}},
        {"unarmed": True, "range": 50},
    ]
    for weapon in weapons:
        for distance in (None, 5, 10, 20, 30):
            expected = weapon_attack_is_ranged(weapon, distance)
            assert attack_is_ranged(weapon, distance) is expected
            assert (
                rider_attack_kind(weapon, distance) == "ranged_weapon"
            ) is expected
    assert weapon_attack_is_ranged({"range": 80, "long_range": 320}) is True
    assert weapon_attack_is_ranged(JAVELIN) is False


# ---------------------------------------------------------------------------
# melee-only hit riders stop at the reach boundary
# ---------------------------------------------------------------------------

def _paladin_with_javelin():
    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    sheet = with_equipment(runtime, _paladin_sheet(bundle, 11), "item:javelin")
    engine, instance = _setup(sheet)
    return engine, instance


def _radiant_rows(events: list[dict]) -> list[dict]:
    return [
        row for row in events
        if row.get("type") == "resource.changed"
        and row.get("feature_id") == "radiant_strikes"
    ]


def test_a_thrown_javelin_does_not_get_radiant_strikes() -> None:
    engine, instance = _paladin_with_javelin()
    _start(engine, instance, enemies=[_enemy(position=30)])
    events, declined = _paladin_attack(engine, instance, "item:javelin", dice=[15, 3, 4])
    combined = [*events, *declined]
    assert any(
        row.get("type") == "check.resolved" and row.get("success") for row in combined
    )
    assert _radiant_rows(combined) == []


def test_an_in_hand_javelin_still_gets_radiant_strikes() -> None:
    engine, instance = _paladin_with_javelin()
    _start(engine, instance, enemies=[_enemy(position=5)])
    events, declined = _paladin_attack(engine, instance, "item:javelin", dice=[15, 3, 4])
    rows = _radiant_rows([*events, *declined])
    assert len(rows) == 1
    assert rows[0]["damage_type"] == "radiant"
    assert len(rows[0]["rolls"]) == 1


# ---------------------------------------------------------------------------
# RG2: the same boundary makes a thrown attack a ranged attack
# ---------------------------------------------------------------------------

def test_a_thrown_javelin_next_to_an_enemy_takes_close_combat_disadvantage() -> None:
    _, engine, instance = _instance(
        equipment=("item:javelin",),
        enemies=[
            _goblin("goblin-1", position=30),
            _goblin("goblin-2", position=5),
        ],
    )
    check = _check(_attack(engine, instance, rolls=[12, 3, 4], weapon="item:javelin"))
    assert check["advantage_mode"] == "disadvantage"
    assert check["rolls"] == [12, 3]
    assert CLOSE_SOURCE in _codes(check)


def test_an_in_hand_javelin_at_five_feet_is_melee_and_has_no_close_penalty() -> None:
    _, engine, instance = _instance(
        equipment=("item:javelin",),
        enemies=[_goblin("goblin-1", position=5)],
    )
    check = _check(_attack(engine, instance, rolls=[12, 4], weapon="item:javelin"))
    assert check["advantage_mode"] == ""
    assert CLOSE_SOURCE not in _codes(check)


def test_policy_preview_uses_the_thrown_distance_for_a_javelin() -> None:
    _, engine, instance = _instance(
        equipment=("item:javelin",),
        enemies=[
            _goblin("goblin-1", position=30),
            _goblin("goblin-2", position=5),
        ],
    )
    preview = policy(engine, instance, "gm")
    row = next(
        item for item in preview["previews"]
        if str(item.get("weapon_ref") or "").startswith("item:javelin")
    )
    assert row["mode"] == "disadvantage"
    assert CLOSE_SOURCE in [source["code"] for source in row["sources"]]


# ---------------------------------------------------------------------------
# reaction windows: Parry's melee-only gate and Deflect's redirect range
# ---------------------------------------------------------------------------

def test_reaction_ranged_check_uses_the_thrown_form() -> None:
    assert attack_is_ranged(JAVELIN, 30) is True
    assert attack_is_ranged(JAVELIN, 5) is False
    assert attack_is_ranged(DAGGER, 10) is True
    assert attack_is_ranged(HYBRID, 20) is True
    assert attack_is_ranged(HYBRID, 5) is False
    assert attack_is_ranged({"ranged": True, "range": 5}, 5) is True
    assert attack_is_ranged({"range": 80, "long_range": 320}, 30) is True
    assert attack_is_ranged({"range": 10, "long_range": 10}, 10) is False
    assert attack_is_ranged({"range": 5}, 30) is False


@pytest.mark.parametrize(
    ("position", "ranged", "redirect_range"),
    [(5, False, 5), (20, True, 60)],
)
def test_a_hybrid_attack_is_ranged_only_past_its_reach(
    position: int, ranged: bool, redirect_range: int,
) -> None:
    attacker = goblin(position=position)
    attacker["attacks"][0].update({
        "range": 5, "long_range": 60,
        "ranged": {"range": 20, "long_range": 60},
    })
    engine, instance, _sheet = _monk_instance(
        level=3, focus=3, enemy=[attacker, _second_goblin()],
    )

    _hit(engine, instance, [15, 4])
    first = _pending(instance)
    assert first is not None
    assert first["attack_ranged"] is ranged
    _resolve(engine, instance, {
        "option": "feature", "feature_id": "deflect_attacks",
    }, SequenceRng([10]))
    window = _pending(instance)
    assert window is not None
    assert window["redirect"]["range_ft"] == redirect_range
