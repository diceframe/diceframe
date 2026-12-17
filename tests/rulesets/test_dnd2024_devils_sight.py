"""S0-F40: Devil's Sight through the framework's own sense pipeline.

The invocation is the fourth sense code, not a special branch in vision: the
feature declares ``devils_sight_range_ft``, ``sense_declarations`` turns it into
a regular row, ``sense_map`` reads it, and ``effective_level`` peels Dim Light
and Darkness (magical or not) off the cell while leaving its
``non_dark_level`` (fog zones, map marks) in place.  A future magical fog must
still stop it, so the "is this Darkness" fact is an explicit data key.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.species import SENSE_CODES
from src.rulesets.dnd2024.combat import light
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.check_modes import vision_codes
from src.rulesets.dnd2024.combat.effect_items import normalize_spell_effect
from src.rulesets.dnd2024.combat.environment import (
    query_effective_obscurement,
    query_obscurement_row,
)
from src.rulesets.dnd2024.combat.obscurement import (
    SENSE_KINDS,
    cell_obscurement,
    effective_level,
    zone_is_darkness,
)
from src.rulesets.dnd2024.combat.vision import visible_cells
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, monk_instance
import test_dnd2024_free_casting as free_casting
import test_dnd2024_invocation_core as invocation_core
import test_dnd2024_obscurement_levels as levels
import test_dnd2024_visible_cells as visible

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"
CHOICE_ID = "invocations"
BASE_BOARD: dict[str, Any] = {
    "id": "scene:devils-sight", "width": 12, "height": 9, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [], "lights": [],
}


def _at(x: int, y: int, w: int = 1, h: int = 1) -> dict[str, Any]:
    return {"x": x, "y": y, "footprint": {"w": w, "h": h}}


def _warlock_sheet(level: int, invocations: list) -> dict[str, Any]:
    sheet = free_casting._sheet(RUNTIME, WARLOCK, level)
    character = sheet["ruleset_character"]
    character.setdefault("features", {})["feature_choices"] = [{
        "owner": WARLOCK, "feature_id": POOL, "choice_id": CHOICE_ID,
        "selected_refs": list(invocations), "granted_level": level,
    }]
    return sheet


def _grid(
    level: int, invocations: list, *, ambient: str = "dark",
    lights: tuple[dict[str, Any], ...] = (),
    zones: dict[str, dict[str, Any]] | None = None,
    positions: dict[str, dict[str, Any]] | None = None,
):
    engine, instance = monk_instance(
        RUNTIME, deepcopy(_warlock_sheet(level, invocations)), uid="gm",
    )
    board = {**BASE_BOARD, "ambient": ambient, "lights": list(lights)}
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [goblin(position=5)],
        "player_positions": {"gm": 0},
        "board": deepcopy(board),
        "spatial_positions": deepcopy(
            positions or {PLAYER: _at(1, 1), ENEMY: _at(5, 5)}
        ),
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    if zones:
        from test_dnd2024_channel_control import _inject

        events = []
        for zone_id, zone in zones.items():
            events.append({
                "type": "dnd2024.zone.created", "zone_id": zone_id,
                "kind": "sphere", "level": zone.get("level", "heavily"),
                "origin": 0, "radius_ft": zone.get("size_ft", 30),
                "magical": bool(zone.get("magical")),
                "darkness": bool(zone.get("darkness")),
                "spell_ref": zone.get("spell_ref", "spell:darkness"),
                "caster_id": PLAYER, "concentration": False,
                "projection": "grid_2d", "shape": "sphere",
                "size_ft": zone.get("size_ft", 30),
                "origin_point": zone.get("origin_point", {"x": 0.5, "y": 0.5}),
            })
        _inject(engine, instance, events)
    return engine, instance


def _zone(
    zone_id: str = "zone:fog", *, level: str = "heavily",
    magical: bool = False, darkness: bool = False, size_ft: int = 60,
) -> dict[str, dict[str, Any]]:
    return {
        zone_id: {
            "projection": "grid_2d", "shape": "sphere", "size_ft": size_ft,
            "origin_point": {"x": 0.5, "y": 0.5},
            "level": level, "magical": magical, "darkness": darkness,
        },
    }


# ---------------------------------------------------------------------------
# 1. Declaration, pool and the framework vocabulary
# ---------------------------------------------------------------------------


def test_devils_sight_is_complete_and_selectable_at_level_two() -> None:
    runtime = Dnd2024Runtime()
    resolver = Dnd2024ClassFeatureResolver(runtime.load_bundle("en"))
    declared = resolver.catalog.features_by_key[(WARLOCK, "devil_s_sight")]
    assert declared.parameters["invocation_effect_status"] == "complete"
    assert "invocation_unautomated_reason" not in declared.parameters
    assert declared.parameters["devils_sight_range_ft"] == 120

    runtime, sheet = invocation_core._sheet()
    preview, _ = invocation_core._plan(runtime, sheet, picks=[])
    option = invocation_core._option(
        invocation_core._pool_requirement(preview), "feature:devil_s_sight",
    )
    assert option["available"] is True
    picks = [
        "feature:devil_s_sight", "feature:eldritch_mind",
        "feature:fiendish_vigor",
    ]
    preview, _ = invocation_core._plan(runtime, sheet, picks=picks)
    assert preview["ok"] is True, preview["errors"]


def test_the_sense_code_is_combat_only_and_the_row_carries_120_feet() -> None:
    assert "devils_sight" in SENSE_KINDS
    assert "devils_sight" not in SENSE_CODES

    engine, instance = _grid(2, ["feature:devil_s_sight"])
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    assert {
        "code": "devils_sight", "range_ft": 120, "source": "devil_s_sight",
    } in view["senses"]


def test_devils_sight_does_not_become_truesight() -> None:
    engine, instance = _grid(2, ["feature:devil_s_sight"])
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    codes = vision_codes(engine, view, distance=20)
    assert "devils_sight" in codes
    assert "truesight" not in codes


# ---------------------------------------------------------------------------
# 2. Data: Darkness is declared, fog is not
# ---------------------------------------------------------------------------


def test_only_darkness_declares_the_darkness_key() -> None:
    bundle = RUNTIME.load_bundle("en")
    effects = Dnd2024CombatCatalog.from_bundle(bundle).spell_effects
    assert effects["darkness"]["darkness"] is True
    assert "darkness" not in effects["fog_cloud"]

    _, items = normalize_spell_effect(effects["darkness"])
    zone = next(item["zone"] for item in items if "zone" in item)
    assert zone["darkness"] is True

    _, items = normalize_spell_effect(effects["fog_cloud"])
    zone = next(item["zone"] for item in items if "zone" in item)
    assert zone == {"obscurement": "heavily", "radius_ft": 20, "magical": False}


def test_the_darkness_flag_survives_a_real_cast() -> None:
    engine, instance = levels._instance(wizard=True)
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    spellcasting = canonical["spellcasting"]["class"]
    for bucket in spellcasting.values():
        if isinstance(bucket, list) and any(
            isinstance(item, str) and item.startswith("spell:") for item in bucket
        ) and "spell:darkness" not in bucket:
            bucket.append("spell:darkness")
    # The preset is a level-1 wizard; Darkness is a 2nd-level spell.
    spellcasting["slots_current"]["2"] = 1
    levels._start(engine, instance)
    state = levels._state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "cast-darkness", "type": "cast_spell",
        "expected_version": int(state.get("version", 0)),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:darkness", "slot_level": 2,
        "target_ids": ["enemy:goblin-1"],
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    levels._apply(engine, instance, resolved)
    zone = next(iter(levels._zones(instance).values()))
    assert zone["darkness"] is True
    assert zone["magical"] is True
    assert zone_is_darkness(zone) is True


# ---------------------------------------------------------------------------
# 3. effective_level: peel Darkness, keep fog, fail closed on unknown
# ---------------------------------------------------------------------------


def test_devils_sight_sees_normally_in_magical_and_plain_darkness() -> None:
    senses = {"devils_sight": 120}
    assert effective_level(
        "heavily", magical=False, senses=senses, distance_ft=30,
        non_dark_level="none",
    ) == ("none", "devils_sight")
    assert effective_level(
        "heavily", magical=True, senses=senses, distance_ft=30,
        non_dark_level="none",
    ) == ("none", "devils_sight")
    assert effective_level(
        "lightly", magical=False, senses=senses, distance_ft=30,
        non_dark_level="none",
    ) == ("none", "devils_sight")


def test_devils_sight_reaches_120_feet_and_stops_after() -> None:
    senses = {"devils_sight": 120}
    assert effective_level(
        "heavily", magical=False, senses=senses, distance_ft=120,
        non_dark_level="none",
    ) == ("none", "devils_sight")
    assert effective_level(
        "heavily", magical=False, senses=senses, distance_ft=121,
        non_dark_level="none",
    ) == ("heavily", "")
    # Darkvision in the same creature does not downgrade the dark to lightly
    # inside Devil's Sight's range.
    assert effective_level(
        "heavily", magical=False,
        senses={"devils_sight": 120, "darkvision": 60}, distance_ft=30,
        non_dark_level="none",
    ) == ("none", "devils_sight")


def test_devils_sight_does_not_see_through_fog_or_an_unseparated_source() -> None:
    senses = {"devils_sight": 120}
    assert effective_level(
        "heavily", magical=False, senses=senses, distance_ft=30,
        non_dark_level="heavily",
    ) == ("heavily", "")
    assert effective_level(
        "heavily", magical=False, senses=senses, distance_ft=30,
        non_dark_level="lightly",
    ) == ("lightly", "devils_sight")
    # A caller that did not separate sources grants nothing (fail closed).
    assert effective_level(
        "heavily", magical=False, senses=senses, distance_ft=30,
    ) == ("heavily", "")


def test_truesight_and_blindsight_keep_their_priority() -> None:
    senses = {"devils_sight": 120, "truesight": 60}
    assert effective_level(
        "heavily", magical=True, senses=senses, distance_ft=30,
        non_dark_level="none",
    ) == ("none", "truesight")
    senses = {"devils_sight": 120, "blindsight": 30}
    assert effective_level(
        "heavily", magical=True, senses=senses, distance_ft=30,
        non_dark_level="none",
    ) == ("none", "blindsight")


# ---------------------------------------------------------------------------
# 4. cell_obscurement separates Darkness from fog / marks
# ---------------------------------------------------------------------------


def test_cell_obscurement_separates_darkness_from_non_dark_sources() -> None:
    dark = visible._combat(ambient="dark", positions={PLAYER: _at(0, 0)})
    facts = cell_obscurement(dark, (0, 0), lit=light.lit_cells(dark))
    assert (facts.level, facts.non_dark_level) == ("heavily", "none")

    fog = visible._combat(
        ambient="dark", zones=_zone("zone:fog", darkness=False),
        positions={PLAYER: _at(0, 0)},
    )
    facts = cell_obscurement(fog, (0, 0), lit=light.lit_cells(fog))
    assert (facts.level, facts.non_dark_level) == ("heavily", "heavily")

    magic_dark = visible._combat(
        ambient="dark",
        zones=_zone("zone:darkness", magical=True, darkness=True),
        positions={PLAYER: _at(0, 0)},
    )
    facts = cell_obscurement(
        magic_dark, (0, 0), lit=light.lit_cells(magic_dark),
    )
    assert (facts.level, facts.non_dark_level) == ("heavily", "none")

    marked = visible._combat(
        ambient="bright",
        terrain={"obscured": {"heavily": [[0, 0]]}},
        positions={PLAYER: _at(0, 0)},
    )
    facts = cell_obscurement(marked, (0, 0), lit=light.lit_cells(marked))
    assert (facts.level, facts.non_dark_level) == ("heavily", "heavily")

    both = visible._combat(
        ambient="dark",
        zones={
            **_zone("zone:darkness", magical=True, darkness=True),
            **_zone("zone:fog", darkness=False),
        },
        positions={PLAYER: _at(0, 0)},
    )
    facts = cell_obscurement(both, (0, 0), lit=light.lit_cells(both))
    assert (facts.level, facts.non_dark_level) == ("heavily", "heavily")


# ---------------------------------------------------------------------------
# 5. visible_cells uses the row through the same exit
# ---------------------------------------------------------------------------


def test_visible_cells_reads_the_devils_sight_range() -> None:
    combat = visible._combat(
        width=27, height=3, ambient="dark",
        positions={PLAYER: _at(0, 0)},
    )
    seen = visible_cells(combat, visible._observer(PLAYER, devils_sight=120))
    assert (23, 0) in seen  # 115 ft
    assert (24, 0) in seen  # 120 ft, inclusive
    assert (25, 0) not in seen  # 125 ft

    plain = visible_cells(combat, visible._observer(PLAYER))
    assert (1, 0) not in plain


def test_visible_cells_stops_at_fog_marks_and_sight_walls() -> None:
    observer = visible._observer(PLAYER, devils_sight=120)

    magic_dark = visible._combat(
        ambient="dark",
        zones=_zone("zone:darkness", magical=True, darkness=True),
        positions={PLAYER: _at(0, 0)},
    )
    assert (3, 3) in visible_cells(magic_dark, observer)

    fog = visible._combat(
        ambient="dark", zones=_zone("zone:fog", darkness=False),
        positions={PLAYER: _at(0, 0)},
    )
    assert (3, 3) not in visible_cells(fog, observer)

    marked = visible._combat(
        ambient="dark", terrain={"obscured": {"heavily": [[3, 2]]}},
        positions={PLAYER: _at(0, 2)},
    )
    assert (3, 2) not in visible_cells(marked, observer)

    walled = visible._combat(
        ambient="dark", walls=(visible._wall("wall:mid", x=3.0),),
        positions={PLAYER: _at(0, 0)},
    )
    assert (4, 0) not in visible_cells(walled, observer)


# ---------------------------------------------------------------------------
# 6. The real exit and the row carry the remainder
# ---------------------------------------------------------------------------


def test_the_real_exit_answers_with_devils_sight_and_keeps_fog() -> None:
    engine, instance = _grid(2, ["feature:devil_s_sight"])
    combat = ruleset_runtime.state(instance)["combat"]
    answer = engine.effective_obscurement(instance, combat, PLAYER, ENEMY)
    assert answer["level"] == "none"
    assert answer["bypass"] == "devils_sight"
    assert answer["non_dark_level"] == "none"

    engine, instance = _grid(
        2, ["feature:devil_s_sight"],
        zones=_zone("zone:fog", darkness=False, size_ft=60),
        positions={PLAYER: _at(0, 0), ENEMY: _at(3, 3)},
    )
    combat = ruleset_runtime.state(instance)["combat"]
    answer = engine.effective_obscurement(instance, combat, PLAYER, ENEMY)
    assert answer["level"] == "heavily"
    assert answer["bypass"] == ""
    assert answer["non_dark_level"] == "heavily"


def test_a_gm_declaration_counts_as_non_dark_and_is_fail_closed() -> None:
    combat = visible._combat(
        ambient="bright", positions={PLAYER: _at(0, 0)},
    )
    combat["obscurement"] = {PLAYER: {"level": "heavily", "source": "gm"}}
    row = query_obscurement_row(combat, PLAYER)
    assert row["level"] == "heavily"
    assert row["non_dark_level"] == "heavily"

    answer = query_effective_obscurement(
        combat, PLAYER, observer_senses={"devils_sight": 120},
        distance_ft=5,
    )
    assert answer["level"] == "heavily"
    assert answer["bypass"] == ""
    assert answer["non_dark_level"] == "heavily"


def test_query_row_in_darkness_reports_no_non_dark_source() -> None:
    combat = visible._combat(
        ambient="dark", positions={PLAYER: _at(0, 0)},
    )
    row = query_obscurement_row(combat, PLAYER)
    assert row["level"] == "heavily"
    assert row["non_dark_level"] == "none"
