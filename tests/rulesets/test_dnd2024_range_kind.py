"""S0-RG1: `range_kind` says what a range means; `range` says how far.

The old code decided "is this Touch or Self?" by reading prose (`range_text`
or the spell catalog's display string).  That put mechanics in a display
field: editing a translation or a label could change whether Distant Spell
doubled a spell.  This slice makes the semantic a closed, required
declaration on every `spell_effects` entry and makes both consumers read it.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.rulesets.dnd2024 import Dnd2024Runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.effect_items import (
    SPELL_RANGE_KINDS,
    normalize_spell_effect,
)
from src.rulesets.dnd2024.combat.spell_shapes import SPELL_MODE_SHAPES
from src.rulesets.dnd2024.spells import metamagic

SHIPPED_TOUCH = frozenset({
    "barkskin", "chill_touch", "cure_wounds", "fly", "freedom_of_movement",
    "greater_invisibility", "heroism", "inflict_wounds", "invisibility",
    "longstrider", "mage_armor", "protection_from_energy",
    "protection_from_poison", "revivify", "shocking_grasp", "stoneskin",
    "gentle_repose", "lesser_restoration",
})


def _effects() -> dict[str, dict]:
    runtime = Dnd2024Runtime()
    return Dnd2024CombatCatalog.from_bundle(runtime.load_bundle("en")).spell_effects


def _with_effect(spell_id: str, mutate) -> Dnd2024CombatCatalog:
    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    entities = deepcopy(bundle.entities)
    effects = entities["combat_catalog"]["srd_combat_core"]["spell_effects"]
    mutate(effects[spell_id])
    return Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))


def _engine():
    from src.engine.modules import ruleset_runtime
    from tests.rulesets.dnd2024_monk_common import (
        monk_instance, monk_sheet, start_combat,
    )

    runtime = Dnd2024Runtime()
    sheet = monk_sheet(runtime)
    engine, instance = monk_instance(runtime, sheet)
    start_combat(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, "player:gm")
    return engine, view


# ---------------------------------------------------------------------------
# 数据与装载期守卫
# ---------------------------------------------------------------------------


def test_every_shipped_effect_declares_one_closed_range_kind() -> None:
    effects = _effects()
    # S0-HT1 removed Eldritch Smite from `spell_effects`; every remaining row
    # is a catalog spell (77 after the rebase, 80 after S0-SP-ACC3 lands
    # charm_monster / mass_healing_word / phantasmal_killer, 81 after the
    # S0-SP fill lands Animal Friendship, 82 with insect_plague, 83 with sleet_storm,
    # 84 with cloudkill, 87 with entangle / web / black_tentacles, 88 with
    # spirit_guardians, 89 with S0-MV S1 speed vocabulary (fly), 91 with
    # S0-MV S2 haste / slow, 92 with S0-MV S1 tail (freedom_of_movement),
    # 93 with S0-MV S3 dimension_door, 94 with S0-MV S4 polymorph,
    # 97 with S0-SUMMON S1 find_familiar / find_steed / summon_dragon,
    # 98 with S0-SUMMON S2 giant_insect, 100 with S0-SP heal /
    # power_word_heal, 103 with S0-SUMMON S3 constructs, 105 with
    # S0-SUMMON S4 animate_dead / create_undead.
    assert len(effects) == 109
    assert {effect["range_kind"] for effect in effects.values()} <= SPELL_RANGE_KINDS
    touches = frozenset(
        name for name, effect in effects.items()
        if effect["range_kind"] == "touch"
    )
    assert touches == SHIPPED_TOUCH
    assert all(effects[name]["range"] == 5 for name in touches)


def test_every_mode_shape_admits_the_range_semantic() -> None:
    for mode, shape in SPELL_MODE_SHAPES.items():
        assert "range_kind" in shape.keys, mode


def test_normalizing_keeps_the_semantic_in_the_targeting_section() -> None:
    casting, _items = normalize_spell_effect(_effects()["cure_wounds"])
    assert casting["targeting"] == {"range": 5, "range_kind": "touch"}


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda effect: effect.__setitem__("range_kind", "meters"),
         "range kind is invalid: fireball"),
        (lambda effect: effect.pop("range_kind"),
         "range kind is invalid: fireball"),
        (lambda effect: effect.update(range_kind="touch", range=10),
         "touch range must be 5 feet: cure_wounds"),
    ],
)
def test_the_loader_refuses_a_bad_or_missing_range_kind(
    mutate, message: str,
) -> None:
    spell_id = "cure_wounds" if "cure_wounds" in message else "fireball"
    with pytest.raises(CombatCatalogError, match=message):
        _with_effect(spell_id, mutate)


# ---------------------------------------------------------------------------
# 两个消费者都不读散文
# ---------------------------------------------------------------------------


def test_distant_spell_effective_range_comes_from_range_kind_not_prose() -> None:
    engine, view = _engine()
    effects = engine.catalog.spell_effects
    distant = SimpleNamespace(has=lambda code: code == "distant_spell")

    # Touch: prose says Self (would keep 5) and naive doubling would give 10;
    # range_kind gives 30.
    assert engine._spell_effective_range(
        view, {"id": "cure_wounds", "level": 1, "range": "Self"},
        effects["cure_wounds"], distant,
    ) == 30
    # Feet: prose says Touch (would give 30); range_kind gives 2 × range.
    assert engine._spell_effective_range(
        view, {"id": "fireball", "level": 3, "range": "Touch"},
        effects["fireball"], distant,
    ) == 300
    # Self: prose says 60 feet (would double to 120); Self stays base.
    assert engine._spell_effective_range(
        view, {"id": "shield", "level": 1, "range": "60 feet"},
        effects["shield"], distant,
    ) == 5
    # A Self area spell keeps the shape length it encodes in `range`.
    assert engine._spell_effective_range(
        view, {"id": "thunderwave", "level": 1, "range": "60 feet"},
        effects["thunderwave"], distant,
    ) == 15


def test_metamagic_range_helpers_read_range_kind_only() -> None:
    assert metamagic._range_ft({"range_kind": "feet", "range": 60}) == 60
    assert metamagic._range_ft({"range_kind": "touch", "range": 5}) == 5
    assert metamagic._range_ft({"range_kind": "self", "range": 15}) == 0
    assert metamagic._range_ft({"range_kind": "sight", "range": 60}) == 0


def test_distant_spell_accepts_cure_wounds_as_touch_from_the_declaration() -> None:
    effects = _effects()
    # A misleading display range must not turn Touch into Self.
    plan = metamagic.plan(
        {"metamagic": [{"option_id": "distant_spell"}]},
        spell={"id": "cure_wounds", "level": 1, "range": "10 feet",
               "casting_time": "Action"},
        effect=effects["cure_wounds"],
        known={"distant_spell": {}}, points=5,
        incarnate=False, apotheosis=False,
        free_used_this_turn=False, cast_level_one_plus_this_turn=False,
    )
    assert plan.has("distant_spell")


def test_distant_spell_refuses_self_even_when_prose_says_feet() -> None:
    with pytest.raises(metamagic.MetamagicError, match="range is Self"):
        metamagic.plan(
            {"metamagic": [{"option_id": "distant_spell"}]},
            spell={"id": "probe", "level": 1, "range": "60 feet",
                   "casting_time": "Action"},
            effect={"mode": "buff", "range": 15, "range_kind": "self",
                    "range_text": "60 feet"},
            known={"distant_spell": {}}, points=5,
            incarnate=False, apotheosis=False,
            free_used_this_turn=False, cast_level_one_plus_this_turn=False,
        )


def test_distant_spell_accepts_feet_even_when_prose_says_self() -> None:
    plan = metamagic.plan(
        {"metamagic": [{"option_id": "distant_spell"}]},
        spell={"id": "probe", "level": 1, "range": "Self",
               "casting_time": "Action"},
        effect={"mode": "buff", "range": 30, "range_kind": "feet"},
        known={"distant_spell": {}}, points=5,
        incarnate=False, apotheosis=False,
        free_used_this_turn=False, cast_level_one_plus_this_turn=False,
    )
    assert plan.has("distant_spell")
