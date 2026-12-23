"""Species static passives, long-rest grant and check consumers (S2).

The S2 slice wires the declared ``species.trait_rules`` into the existing
authoritative consumers:

* static damage resistance in ``_resist_damage`` (once, with a species source);
* saving-throw Advantage by ability or by the condition a save avoids/ends;
* Advantage on saving throws to avoid or end the Grappled condition on
  yourself (Goliath Powerful Build);
* effective base Speed (Wood Elf 35) and senses (Drow Darkvision 120);
* the Long Rest Heroic Inspiration grant (Human Resourceful) via the shared
  grant helper.

Every check goes through the real character chain and the real combat/rest
authority with a deterministic RNG, so a wrong layer cannot pass by accident.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat.effect_items import declared_condition_codes
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, advance, monk_draft
from test_dnd2024_combat import _instance_with_sheet, _start


_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")


def _sheet(species_id: str, answers: dict | None = None) -> dict:
    """A real level-1 Monk character of ``species_id`` through the real chain.

    Species with choices get the first declared option unless ``answers``
    overrides it; species with no skill/feat choice must not receive the human
    preset's refs or validation fails for the wrong reason.
    """

    species = _BUNDLE.get("species", species_id) or {}
    draft = monk_draft(_RUNTIME)
    draft["species_ref"] = f"species:{species_id}"
    draft["species_size"] = (species.get("size_options") or ["medium"])[0]
    skill_choice = species.get("skill_choice")
    if isinstance(skill_choice, dict):
        used = set(draft.get("class_skill_refs") or [])
        background_ref = str(draft.get("background_ref") or "")
        background = _BUNDLE.get(
            "background", background_ref.removeprefix("background:"),
        ) or {}
        used.update(background.get("skill_refs") or [])
        allowed = [
            str(ref) for ref in skill_choice.get("allowed_refs") or []
            if str(ref) not in used
        ]
        count = int(skill_choice.get("count") or 0)
        draft["species_skill_refs"] = allowed[:count]
    else:
        draft.pop("species_skill_refs", None)
    if not species.get("feat_choice"):
        draft.pop("species_feat_refs", None)
    specs = species.get("choice_specs") or []
    if not specs:
        draft.pop("species_choice_answers", None)
    else:
        chosen = {
            str(spec["id"]): (
                (spec.get("option_ids") or spec.get("option_refs") or [""])[0]
            )
            for spec in specs if isinstance(spec, dict) and spec.get("id")
        }
        chosen.update(answers or {})
        draft["species_choice_answers"] = chosen
    return _RUNTIME.finalize_character(None, draft)


def _started(sheet: dict) -> tuple[object, object, dict]:
    engine, instance = _instance_with_sheet(sheet)
    _start(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    return engine, instance, combat


def _view(engine, instance, combat) -> dict:
    return engine._actor_view(instance, combat, "player:gm")


def _save_check(
    engine, instance, combat, ability: str, *, purpose="",
    rolls: tuple[int, ...] = (3, 18),
) -> dict:
    actor = _view(engine, instance, combat)
    return engine._saving_throw_check(
        instance, combat, actor, "player:gm", ability, 15, "", [],
        SequenceRng(list(rolls)), purpose=purpose,
    )


# ---------------------------------------------------------------------------
# 1. damage_resistance: static layer, single halving, event source
# ---------------------------------------------------------------------------


def test_dragonborn_ancestry_resistance_halves_once_and_names_the_rule() -> None:
    red = _sheet("dragonborn", {"draconic_ancestry": "red"})
    engine, instance, combat = _started(red)
    view = _view(engine, instance, combat)

    assert engine._resist_damage(view, 11, "fire") == (
        5, "species:dragonborn:damage_resistance_red",
    )
    assert engine._resist_damage(view, 11, "cold") == (11, "")

    event, damage = engine._damage_instance_event(
        "1d8", "fire", view, False, SequenceRng([7]),
    )
    assert damage == 3
    assert event is not None
    assert event["amount"] == 3
    assert event["resisted"] is True
    assert event["resistance"] == "species:dragonborn:damage_resistance_red"


def test_draconic_ancestry_choice_selects_a_different_resistance() -> None:
    black = _sheet("dragonborn", {"draconic_ancestry": "black"})
    engine, instance, combat = _started(black)
    view = _view(engine, instance, combat)

    assert engine._resist_damage(view, 10, "acid") == (
        5, "species:dragonborn:damage_resistance_black",
    )
    assert engine._resist_damage(view, 10, "fire") == (10, "")


def test_dwarf_resists_poison_and_its_save_advantage_is_purpose_gated() -> None:
    dwarf = _sheet("dwarf")
    engine, instance, combat = _started(dwarf)
    view = _view(engine, instance, combat)

    assert engine._resist_damage(view, 9, "poison") == (
        4, "species:dwarf:dwarven_resilience",
    )
    assert engine._resist_damage(view, 9, "fire") == (9, "")

    poisoned = _save_check(engine, instance, combat, "con", purpose="poisoned")
    assert poisoned["advantage_mode"] == "advantage"
    assert {"code": "species:dwarf:dwarven_resilience", "mode": "advantage"} in (
        poisoned["advantage_sources"]
    )
    assert poisoned["rolls"] == [3, 18]
    assert poisoned["natural"] == 18

    unrelated = _save_check(engine, instance, combat, "con", purpose="frightened")
    assert "advantage_mode" not in unrelated
    assert unrelated["rolls"] == [3]


# ---------------------------------------------------------------------------
# 2. save_advantage: against_condition vs abilities
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("species_id", "purpose", "ability", "expected_source"),
    [
        ("elf", "charmed", "wis", "species:elf:fey_ancestry"),
        ("elf", "charmed", "str", "species:elf:fey_ancestry"),
        ("elf", "frightened", "wis", None),
        ("elf", "", "wis", None),
        ("dwarf", "poisoned", "con", "species:dwarf:dwarven_resilience"),
        ("dwarf", "charmed", "con", None),
        ("halfling", "frightened", "wis", "species:halfling:brave"),
        ("halfling", "poisoned", "wis", None),
    ],
)
def test_against_condition_advantage_applies_only_to_its_purpose(
    species_id: str, purpose: str, ability: str, expected_source: str | None,
) -> None:
    engine, instance, combat = _started(_sheet(species_id))
    check = _save_check(engine, instance, combat, ability, purpose=purpose)

    if expected_source is None:
        assert "advantage_mode" not in check
        assert check["rolls"] == [3]
        return
    assert check["advantage_mode"] == "advantage"
    assert {"code": expected_source, "mode": "advantage"} in check["advantage_sources"]
    assert check["rolls"] == [3, 18]
    assert check["natural"] == 18


def test_gnomish_cunning_advantages_int_wis_cha_saves_only() -> None:
    engine, instance, combat = _started(_sheet("gnome"))

    for ability in ("int", "wis", "cha"):
        check = _save_check(engine, instance, combat, ability)
        assert check["advantage_mode"] == "advantage", ability
        assert {
            "code": "species:gnome:gnomish_cunning", "mode": "advantage",
        } in check["advantage_sources"]
        assert check["rolls"] == [3, 18]

    for ability in ("str", "dex", "con"):
        check = _save_check(engine, instance, combat, ability)
        assert "advantage_mode" not in check, ability
        assert check["rolls"] == [3], ability


def test_declared_condition_codes_reads_the_authoritative_effect_item_shape() -> None:
    assert declared_condition_codes([
        {"condition": {"code": "charmed"}},
        {"damage": {"dice": "1d6", "type": "fire"}},
    ]) == ["charmed"]
    assert declared_condition_codes([{"condition": "frightened"}]) == ["frightened"]
    assert declared_condition_codes([]) == []


# ---------------------------------------------------------------------------
# 3. Powerful Build: saves to avoid/end Grappled, not escape ability checks
# ---------------------------------------------------------------------------


def _escape_events(
    sheet: dict, condition: str, *, rolls: tuple[int, ...] = (3, 18),
) -> tuple[dict, list[dict]]:
    sheet = deepcopy(sheet)
    sheet["ruleset_character"].setdefault("conditions", {})[condition] = {
        "escape_dc": 12, "source_actor_id": "",
    }
    engine, instance, combat = _started(sheet)
    actor = _view(engine, instance, combat)
    events = engine._escape_events(
        instance, combat, {"condition": condition, "check": "str"},
        actor, SequenceRng(list(rolls)),
    )
    check = next(item for item in events if item["type"] == "check.resolved")
    return check, events


def test_goliath_save_to_avoid_or_end_grappled_has_advantage_only() -> None:
    goliath = _sheet("goliath")
    engine, instance, combat = _started(goliath)
    grappled = _save_check(engine, instance, combat, "str", purpose="grappled")
    assert grappled["advantage_mode"] == "advantage"
    assert {
        "code": "species:goliath:powerful_build", "mode": "advantage",
    } in grappled["advantage_sources"]
    assert grappled["rolls"] == [3, 18]
    assert grappled["natural"] == 18

    restrained = _save_check(engine, instance, combat, "str", purpose="restrained")
    assert "advantage_mode" not in restrained
    assert restrained["rolls"] == [3]

    # 2024 Powerful Build is a saving-throw advantage, not the old escape
    # ability-check advantage: the escape check stays a single d20.
    escape, _events = _escape_events(goliath, "grappled")
    assert "advantage_mode" not in escape
    assert escape["rolls"] == [3]


def test_human_has_no_grapple_save_advantage() -> None:
    engine, instance, combat = _started(_sheet("human"))
    check = _save_check(engine, instance, combat, "str", purpose="grappled")
    assert "advantage_mode" not in check
    assert check["rolls"] == [3]


# ---------------------------------------------------------------------------
# 4. speed_set and sense_override: max with the base value
# ---------------------------------------------------------------------------


def test_wood_elf_speed_is_35_and_stacks_with_feature_bonus_after_the_max() -> None:
    wood = _sheet("elf", {"elven_lineage": "wood_elf"})
    high = _sheet("elf", {"elven_lineage": "high_elf"})

    assert wood["ruleset_character"]["derived"]["speed"] == 35
    assert high["ruleset_character"]["derived"]["speed"] == 30

    engine, instance, combat = _started(wood)
    assert _view(engine, instance, combat)["speed"] == 35

    # Monk level 2 adds Unarmored Movement +10: the maximum is taken first,
    # then the feature bonus is added once (never both a 30 and a 35 base).
    advanced = advance(_RUNTIME, wood, 2)
    assert advanced["ruleset_character"]["derived"]["speed"] == 45
    assert advance(_RUNTIME, high, 2)["ruleset_character"]["derived"]["speed"] == 40

    canonical = deepcopy(wood["ruleset_character"])
    Dnd2024CharacterStateReconciler(_BUNDLE).reconcile_canonical(canonical)
    assert canonical["derived"]["speed"] == 35


def test_drow_darkvision_override_wins_and_names_the_rule() -> None:
    drow = _sheet("elf", {"elven_lineage": "drow"})
    high = _sheet("elf", {"elven_lineage": "high_elf"})

    engine, instance, combat = _started(drow)
    assert _view(engine, instance, combat)["senses"] == [{
        "code": "darkvision", "range_ft": 120, "source": "species:elf:drow_darkvision",
    }]

    engine, instance, combat = _started(high)
    assert _view(engine, instance, combat)["senses"] == [{
        "code": "darkvision", "range_ft": 60, "source": "species:elf",
    }]


# ---------------------------------------------------------------------------
# 5. grant_heroic_inspiration on long rest
# ---------------------------------------------------------------------------


def test_human_resourceful_long_rest_grants_once_and_does_not_stack() -> None:
    engine = Dnd2024RestEngine(_BUNDLE)
    human = _sheet("human")["ruleset_character"]

    first = engine.complete_long_rest({"ruleset_character": deepcopy(human)})
    grants = [
        event for event in first["events"]
        if event["type"] == "dnd2024.heroic_inspiration.changed"
    ]
    assert grants == [{
        "type": "dnd2024.heroic_inspiration.changed",
        "granted": True,
        "feature_id": "species:human:resourceful",
    }]
    assert first["character"]["heroic_inspiration"] == {
        "granted": True, "source": "species:human:resourceful",
    }

    second = engine.complete_long_rest(
        {"ruleset_character": deepcopy(first["character"])},
    )
    assert [
        event for event in second["events"]
        if event["type"] == "dnd2024.heroic_inspiration.changed"
    ] == []
    assert second["character"]["heroic_inspiration"] == {
        "granted": True, "source": "species:human:resourceful",
    }


def test_non_resourceful_species_long_rest_grants_nothing() -> None:
    engine = Dnd2024RestEngine(_BUNDLE)
    dwarf = _sheet("dwarf")["ruleset_character"]

    result = engine.complete_long_rest({"ruleset_character": deepcopy(dwarf)})
    assert not any(
        event["type"] == "dnd2024.heroic_inspiration.changed"
        for event in result["events"]
    )
    assert result["character"].get("heroic_inspiration") is None
