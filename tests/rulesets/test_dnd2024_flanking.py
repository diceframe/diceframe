"""Flanking (table rule): predicate, payoff, and preview/resolution agreement.

Flanking is a **table setting**, not a condition and not a feature, so the value
lives in ``ruleset_state.options``.  These tests write that slot directly: the
write path (``rules.option.set``) has its own suite, and routing every predicate
test through it would make a broken intent surface look like a broken rule.

The default is ``off``, and "off" means the 5.5e baseline: no flanking at all.
Every test that reads a source list therefore has a sibling asserting the same
position produces nothing when the option is not set.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.check_modes import policy
from src.rulesets.dnd2024.combat.flanking import flanking_active
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, monk_instance, with_equipment

MODE = "dnd2024.combat.flanking.mode"
PAYOFF = "dnd2024.combat.flanking.payoff"
DIE = "dnd2024.combat.flanking.die"


def _hero_sheet(runtime: Dnd2024Runtime, *equipment: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "lucky_scout")
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Hero"},
    )
    return with_equipment(runtime, sheet, *equipment) if equipment else sheet


def _companion(sheet: dict, *, hp: int = 40) -> dict:
    canonical = deepcopy(sheet["ruleset_character"])
    canonical["resources"] = {**canonical.get("resources", {}), "hp": hp, "max_hp": hp}
    return {
        "id": "mira", "name": "Mira", "controller": "ai", "active": True,
        "ruleset_character": canonical,
    }


def _goblin(enemy_id: str, *, position: int, hp: int = 60) -> dict:
    return {
        "id": enemy_id, "name": "Goblin", "hp": hp, "armor_class": 12,
        "speed": 30, "position": position, "initiative_modifier": 2,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "saving_throws": {"dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }


def _instance(
    *, equipment: tuple[str, ...] = (), ally: bool = True, ally_hp: int = 40,
    enemies: list[dict] | None = None,
) -> tuple[Dnd2024Runtime, Dnd2024CombatEngine, object]:
    runtime = Dnd2024Runtime()
    sheet = _hero_sheet(runtime, *equipment)
    engine, instance = monk_instance(runtime, sheet)
    if ally:
        party = ruleset_runtime.state(instance).setdefault("party", {"companions": {}})
        party.setdefault("companions", {})["mira"] = _companion(
            _hero_sheet(runtime), hp=ally_hp,
        )
    row = enemies if enemies is not None else [_goblin("goblin-1", position=5)]
    companions = ruleset_runtime.state(instance).get("party", {}).get("companions", {})
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": row,
    }, SequenceRng([20] + [1] * (len(companions) + len(row))))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return runtime, engine, instance


def _set_flanking(
    instance, *, mode: str = "adjacent_ally", payoff: str | None = None,
    die: int | None = None,
) -> None:
    """Write the option slot directly: the rule is a table setting, not an intent."""

    state = ruleset_runtime.state(instance)
    options = state.setdefault(
        "options", {"schema_version": 1, "revision": 0, "values": {}},
    )
    values = options.setdefault("values", {})
    values[MODE] = mode
    if payoff is not None:
        values[PAYOFF] = payoff
    if die is not None:
        values[DIE] = die


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _attack(
    engine: Dnd2024CombatEngine, instance, *, rolls, weapon: str = "item:dagger",
    target_id: str = "enemy:goblin-1",
) -> list[dict]:
    batch = engine.resolve_intent(instance, {
        "intent_id": f"attack-{ruleset_runtime.state(instance)['version']}",
        "type": "attack", "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": target_id, "weapon_ref": weapon,
    }, SequenceRng(list(rolls)))
    assert batch["ok"] is True, batch
    assert engine.apply_batch(instance, batch["event_batch"])["applied"] is True
    return batch["event_batch"]["events"]


def _check(events: list[dict]) -> dict:
    return next(event for event in events if event["type"] == "check.resolved")


def _codes(check: dict) -> list[str]:
    return [str(row["code"]) for row in check.get("advantage_sources") or []]


def test_flanking_is_off_by_default() -> None:
    """The default must reproduce 5.5e exactly: no source, no die."""

    _, engine, instance = _instance()
    check = _check(_attack(engine, instance, rolls=[12, 3]))
    assert check["advantage_mode"] == ""
    assert "flanking" not in _codes(check)
    assert check["check_bonus_rolls"] == []


def test_surrounded_target_grants_advantage() -> None:
    _, engine, instance = _instance()
    _set_flanking(instance)
    check = _check(_attack(engine, instance, rolls=[12, 15, 3]))
    assert check["advantage_mode"] == "advantage"
    assert _codes(check) == ["flanking"]
    assert check["advantage_sources"][0]["origin"] == "option"


def test_ranged_attack_is_never_flanked() -> None:
    """A bow at point-blank range is still a ranged attack: the range row of the
    weapon profile does not turn it into a melee weapon."""

    _, engine, instance = _instance(equipment=("item:longbow",))
    _set_flanking(instance)
    check = _check(_attack(engine, instance, rolls=[12, 3], weapon="item:longbow"))
    assert "flanking" not in _codes(check)


def test_down_ally_does_not_flank() -> None:
    _, engine, instance = _instance(ally_hp=1)
    ruleset_runtime.state(instance)["party"]["companions"]["mira"][
        "ruleset_character"
    ]["resources"]["hp"] = 0
    _set_flanking(instance)
    check = _check(_attack(engine, instance, rolls=[12, 3]))
    assert "flanking" not in _codes(check)


def test_missing_positions_do_not_flank() -> None:
    """No recorded position is not the same as "zero feet away": theater mode
    with an empty position map must fall back to "no spatial judgement"."""

    _, engine, instance = _instance()
    _set_flanking(instance)
    _combat(instance)["positions"] = {}
    check = _check(_attack(engine, instance, rolls=[12, 3]))
    assert "flanking" not in _codes(check)


def test_ally_without_a_recorded_position_does_not_flank() -> None:
    """Only the attacker and the target being positioned is not enough: an
    unpositioned ally reads as 0 feet, so a target standing at the origin would
    "measure" as flanked.  Flanking is a claim about where everyone stands."""

    _, engine, instance = _instance(enemies=[_goblin("goblin-1", position=0)])
    combat = _combat(instance)
    combat["positions"]["player:gm"] = 0
    combat["positions"]["enemy:goblin-1"] = 0
    _set_flanking(instance)
    attacker = engine._actor_view(instance, combat, "player:gm")
    target = engine._actor_view(instance, combat, "enemy:goblin-1")

    combat["positions"].pop("companion:mira")
    assert not flanking_active(engine, instance, combat, attacker, target, melee=True)

    # 同一局面，只把盟友的位置填回来：差别必须只来自那一个位置。
    combat["positions"]["companion:mira"] = 0
    assert flanking_active(engine, instance, combat, attacker, target, melee=True)


def test_attacker_out_of_reach_does_not_flank() -> None:
    """The ally is beside the target, but the attacker is not: that is Sneak
    Attack's predicate, not flanking's."""

    _, engine, instance = _instance()
    _set_flanking(instance)
    _combat(instance)["positions"]["player:gm"] = 20
    check = _check(_attack(engine, instance, rolls=[12, 3]))
    assert "flanking" not in _codes(check)


def test_enemy_can_flank_the_party() -> None:
    """Flanking is a fact about sides, not a player-only benefit."""

    _, engine, instance = _instance(
        enemies=[
            _goblin("goblin-1", position=5),
            _goblin("goblin-2", position=0),
        ],
    )
    _set_flanking(instance)
    combat = _combat(instance)
    # ``combat.start`` treats ``position: 0`` on an enemy as "unset" and writes
    # the default 30, so the neighbouring enemy is placed explicitly here.
    combat["positions"]["enemy:goblin-2"] = 0
    attacker = engine._actor_view(instance, combat, "enemy:goblin-1")
    target = engine._actor_view(instance, combat, "player:gm")
    assert flanking_active(engine, instance, combat, attacker, target, melee=True)
    assert not flanking_active(engine, instance, combat, attacker, target, melee=False)


def test_preview_agrees_with_resolution() -> None:
    """The panel and the roll must ask the same function; a preview that says
    "no advantage" while the roll has it is the failure this test pins."""

    _, engine, instance = _instance()
    _set_flanking(instance)
    previews = policy(engine, instance, "gm")["previews"]
    attack_preview = next(row for row in previews if row.get("weapon_ref"))
    assert attack_preview["mode"] == "advantage"
    assert "flanking" in [row["code"] for row in attack_preview["sources"]]

    check = _check(_attack(engine, instance, rolls=[12, 15, 3]))
    assert check["advantage_mode"] == attack_preview["mode"]


def test_bonus_die_payoff_adds_exactly_one_die() -> None:
    """``bonus_die`` pays with a die instead of Advantage: one die, and no
    Advantage source on top (that would pay the table twice)."""

    _, engine, instance = _instance()
    _set_flanking(instance, payoff="bonus_die", die=6)
    check = _check(_attack(engine, instance, rolls=[12, 4, 2]))
    assert check["advantage_mode"] == ""
    assert check["check_bonus_rolls"] == [
        {"condition": "flanking", "die": 6, "roll": 4, "origin": "option"},
    ]
    assert check["check_bonus"] == 4


def test_bonus_die_is_once_per_attack_not_per_ally() -> None:
    """Three companions around one target still grant one die to each attacker."""

    _, engine, instance = _instance()
    party = ruleset_runtime.state(instance)["party"]
    party["companions"]["jo"] = _companion(_hero_sheet(Dnd2024Runtime()))
    # 新同伴必须在先攻表里，否则它不存在于战场。
    combat = _combat(instance)
    combat["initiative"].append("companion:jo")
    combat["positions"]["companion:jo"] = 0
    _set_flanking(instance, payoff="bonus_die", die=4)
    check = _check(_attack(engine, instance, rolls=[12, 2, 1]))
    assert len(check["check_bonus_rolls"]) == 1


def test_option_value_degrades_instead_of_raising() -> None:
    """A save written by a newer build must stay openable."""

    from src.rulesets.dnd2024.options import degraded_options, option_value

    _, _, instance = _instance()
    _set_flanking(instance, mode="opposite_sides")
    assert option_value(instance, MODE) == "off"
    assert degraded_options(instance) == [MODE]


@pytest.mark.parametrize("mode", ["off", "adjacent_ally"])
def test_supported_modes_keep_the_source_off_or_on(mode: str) -> None:
    _, engine, instance = _instance()
    _set_flanking(instance, mode=mode)
    rolls = [12, 15, 3] if mode == "adjacent_ally" else [12, 3]
    check = _check(_attack(engine, instance, rolls=rolls))
    assert ("flanking" in _codes(check)) is (mode == "adjacent_ally")
