"""S0-F40: One with Shadows -- a free Invisibility only in Dim Light or Darkness.

The light precondition is declared on the feature that pays for the cast
(``invocation_free_cast_light``), the tier comes from the framework's one light
exit (``obscurement.actor_light_tier``), and validation, the panel's offer list
and its blocked reason share the same pure decisions in ``invocation_effects``.
Exploration has no light fact, so the framework exit returns ``None`` and the
cast fails closed -- it is never an invocation-specific exemption.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.invocation_effects import (
    cast_route_refusal,
    free_cast_blocked_reason,
    free_cast_light_requirement,
    free_cast_offered,
)
from src.rulesets.dnd2024.combat.obscurement import actor_light_tier
from src.rulesets.dnd2024.features.errors import ClassFeatureError
from src.rulesets.dnd2024.features.models import _validate_option_parameters
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng
from test_dnd2024_armor_of_shadows import _FeatureBook
from test_dnd2024_devils_sight import (
    ENEMY,
    PLAYER,
    RUNTIME,
    WARLOCK,
    _at,
    _grid,
    _warlock_sheet,
    _zone,
)
import test_dnd2024_failed_d20_windows as failed
import test_dnd2024_free_casting as free_casting
import test_dnd2024_invocation_core as invocation_core
import test_dnd2024_visible_cells as visible

LOCALE = "en"
POOL = "eldritch_invocations"
INVOCATION = "feature:one_with_shadows"
INVISIBILITY = "spell:invisibility"
BRIGHT_REFUSAL = "this free cast can only be used in dim light or darkness"
UNKNOWN_REFUSAL = "the caster's light is unknown, so this free cast cannot be used"


def _light(
    x: float, y: float, *, bright: float = 5.0, dim: float = 20.0,
) -> dict[str, Any]:
    return {
        "id": "light:torch", "x": x, "y": y,
        "bright_radius": bright, "dim_radius": dim, "angle": 360.0,
        "provides_vision": False, "blocked_by_walls": False,
    }


def _cast(engine, instance, **intent: Any) -> dict[str, Any]:
    return invocation_core._cast(engine, instance, {
        "type": "cast_spell", "spell_ref": INVISIBILITY, "slot_level": 0,
        "target_id": PLAYER, **intent,
    })


def _actor_spells(engine, instance) -> list[dict[str, Any]]:
    view = engine.gameplay_view(instance, viewer_id="gm")
    actor = next(
        row for row in view["combat"]["actors"]
        if str(row.get("actor_id") or row.get("id") or "") == PLAYER
    )
    return list(actor.get("spells") or [])


def _cast_spell_rows(engine, instance) -> list[dict[str, Any]]:
    for item in engine.available_intents(instance, "gm"):
        if item.get("type") == "cast_spell":
            return list(item.get("spells") or [])
    return []


# ---------------------------------------------------------------------------
# 1. Declaration, pool, and the model's closed vocabulary
# ---------------------------------------------------------------------------


def test_one_with_shadows_declares_the_light_precondition_and_is_selectable() -> None:
    resolver = Dnd2024ClassFeatureResolver(RUNTIME.load_bundle(LOCALE))
    declared = resolver.catalog.features_by_key[(WARLOCK, "one_with_shadows")]
    params = declared.parameters
    assert params["invocation_effect_status"] == "complete"
    assert "invocation_unautomated_reason" not in params
    assert params["free_cast_slots"] == [
        "one_with_shadows:2:unlimited:0:spell:invisibility",
    ]
    assert params["invocation_free_cast_self_only"] is True
    assert params["invocation_free_cast_light"] == "dim_or_dark"

    runtime, sheet = invocation_core._sheet(4)
    preview, _ = invocation_core._plan(runtime, sheet, picks=[])
    option = invocation_core._option(
        invocation_core._pool_requirement(preview), INVOCATION,
    )
    assert option["available"] is True, option["unavailable_reasons"]


def test_the_light_vocabulary_is_closed_at_load() -> None:
    resolver = Dnd2024ClassFeatureResolver(RUNTIME.load_bundle(LOCALE))
    declared = resolver.catalog.features_by_key[(WARLOCK, "one_with_shadows")]
    bad = replace(
        declared,
        parameters={**declared.parameters, "invocation_free_cast_light": "bright"},
    )
    with pytest.raises(ClassFeatureError, match="invocation_free_cast_light"):
        _validate_option_parameters(bad)
    unknown = replace(
        declared,
        parameters={**declared.parameters, "no_such_light_key": True},
    )
    with pytest.raises(ClassFeatureError, match="unknown invocation key"):
        _validate_option_parameters(unknown)


# ---------------------------------------------------------------------------
# 2. Combat: light decides, and only the caster's own cell matters
# ---------------------------------------------------------------------------


def test_a_dark_cell_lets_the_caster_turn_invisible_for_free() -> None:
    engine, instance = _grid(5, [INVOCATION], ambient="dark")
    resolved = _cast(engine, instance)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert "invisible" in (canonical.get("conditions") or {})
    events = resolved["event_batch"]["events"]
    assert not any(
        event["type"] == "dnd2024.free_cast.spent" for event in events
    )
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 0


def test_dim_ambient_and_a_dim_lit_cell_both_allow_the_cast() -> None:
    engine, instance = _grid(5, [INVOCATION], ambient="dim")
    assert _cast(engine, instance)["ok"] is True

    engine, instance = _grid(
        5, [INVOCATION], ambient="dark",
        lights=(_light(2.5, 0.5, bright=5.0, dim=20.0),),
        positions={PLAYER: _at(0, 0), ENEMY: _at(5, 5)},
    )
    assert _cast(engine, instance)["ok"] is True


def test_bright_light_refuses_and_charges_nothing() -> None:
    engine, instance = _grid(5, [INVOCATION], ambient="bright")
    resolved = _cast(engine, instance)
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == BRIGHT_REFUSAL
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 1
    assert not economy.get("slot_spell_cast")
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert "invisible" not in (canonical.get("conditions") or {})


def test_a_lamp_brightens_the_casters_cell_even_under_dark_ambient() -> None:
    engine, instance = _grid(
        5, [INVOCATION], ambient="dark",
        lights=(_light(2.5, 0.5, bright=20.0, dim=25.0),),
        positions={PLAYER: _at(0, 0), ENEMY: _at(5, 5)},
    )
    resolved = _cast(engine, instance)
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == BRIGHT_REFUSAL

    # Same board and lamp, but the caster stands outside the lamp's reach:
    # the answer follows the caster's cell, not the board's ambient alone.
    engine, instance = _grid(
        5, [INVOCATION], ambient="dark",
        lights=(_light(2.5, 0.5, bright=20.0, dim=25.0),),
        positions={PLAYER: _at(8, 0), ENEMY: _at(5, 5)},
    )
    assert _cast(engine, instance)["ok"] is True


def test_a_darkness_zone_counts_as_darkness_but_fog_does_not() -> None:
    engine, instance = _grid(
        5, [INVOCATION], ambient="bright",
        zones=_zone("zone:darkness", magical=True, darkness=True),
        positions={PLAYER: _at(1, 1), ENEMY: _at(5, 5)},
    )
    assert _cast(engine, instance)["ok"] is True

    engine, instance = _grid(
        5, [INVOCATION], ambient="bright",
        zones=_zone("zone:fog", magical=False, darkness=False),
        positions={PLAYER: _at(1, 1), ENEMY: _at(5, 5)},
    )
    resolved = _cast(engine, instance)
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == BRIGHT_REFUSAL


def test_the_panel_offers_the_free_slot_only_when_the_light_allows_it() -> None:
    engine, instance = _grid(
        5, [INVOCATION], ambient="dark",
        zones=_zone("zone:darkness", magical=True, darkness=True),
        positions={PLAYER: _at(1, 1), ENEMY: _at(5, 5)},
    )
    row = next(
        row for row in _cast_spell_rows(engine, instance)
        if row["spell_ref"] == INVISIBILITY
    )
    assert row["available_slot_levels"] == [0]
    assert row["target_scope"] == "self"
    status = next(
        r for r in _actor_spells(engine, instance)
        if r["spell_ref"] == INVISIBILITY
    )
    assert status["blocked_reason"] == ""

    engine, instance = _grid(5, [INVOCATION], ambient="bright")
    rows = [
        row for row in _cast_spell_rows(engine, instance)
        if row["spell_ref"] == INVISIBILITY
    ]
    assert all(0 not in row["available_slot_levels"] for row in rows)
    status = next(
        r for r in _actor_spells(engine, instance)
        if r["spell_ref"] == INVISIBILITY
    )
    assert status["blocked_reason"] == "requires_dim_light"


def test_the_caster_target_check_comes_before_the_light_check() -> None:
    engine, instance = _grid(5, [INVOCATION], ambient="dark")
    resolved = _cast(engine, instance, target_id=ENEMY)
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == (
        "this free cast can only target the caster"
    )

    engine, instance = _grid(5, [INVOCATION], ambient="bright")
    resolved = _cast(engine, instance, target_id=ENEMY)
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == (
        "this free cast can only target the caster"
    )


def test_the_granted_spell_has_no_spell_slot_route() -> None:
    engine, instance = _grid(5, [INVOCATION], ambient="dark")
    # A level-5 Warlock's Pact Magic slots are 3rd level, so this is a slot
    # the actor really holds -- the refusal is about the route, not the slot.
    resolved = _cast(engine, instance, slot_level=3)
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == "this spell has no spell-slot route"
    engine, instance = _grid(5, [INVOCATION], ambient="dark")
    rows = [
        row for row in _cast_spell_rows(engine, instance)
        if row["spell_ref"] == INVISIBILITY
    ]
    assert rows and all(
        0 in row["available_slot_levels"]
        and not [lv for lv in row["available_slot_levels"] if lv > 0]
        for row in rows
    )


# ---------------------------------------------------------------------------
# 3. Theater / unplaced / exploration: the framework has no light fact
# ---------------------------------------------------------------------------


def test_theater_combat_fails_closed_withan_unknown_light_reason() -> None:
    engine, instance = invocation_core._combat([INVOCATION], level=5)
    combat = ruleset_runtime.state(instance)["combat"]
    assert actor_light_tier(combat, PLAYER) is None

    resolved = _cast(engine, instance)
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == UNKNOWN_REFUSAL

    status = next(
        r for r in _actor_spells(engine, instance)
        if r["spell_ref"] == INVISIBILITY
    )
    assert status["blocked_reason"] == "light_unknown"
    rows = [
        row for row in _cast_spell_rows(engine, instance)
        if row["spell_ref"] == INVISIBILITY
    ]
    assert all(0 not in row["available_slot_levels"] for row in rows)


def test_exploration_fails_closed_and_no_longer_lists_an_unpayable_slot() -> None:
    _, instance = failed.monk_instance(
        RUNTIME, _warlock_sheet(5, [INVOCATION]),
    )
    engine = RUNTIME._exploration_engine(LOCALE)
    option = next(
        item for item in engine.available_intents(instance, "gm")
        if item["type"] == "exploration.cast_spell"
    )
    assert all(
        row["spell_ref"] != INVISIBILITY for row in option["spells"]
    )

    state = ruleset_runtime.state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "ow-shadow-exploration",
        "type": "exploration.cast_spell",
        "submitted_by": "gm", "actor_id": "player:gm",
        "expected_version": state.get("version", 0),
        "spell_ref": INVISIBILITY, "slot_level": 0,
        "target_ids": [PLAYER],
    }, failed.SequenceRng([4] * 16))
    assert resolved["ok"] is False
    assert UNKNOWN_REFUSAL in str(resolved.get("error") or "")


def test_exploration_keeps_an_unrestricted_free_cast_offered_without_slots() -> None:
    # Armor of Shadows has no light precondition: its free slot stays offered
    # even though the granted spell has no payable slot route here.
    _, instance = failed.monk_instance(
        RUNTIME, _warlock_sheet(5, ["feature:armor_of_shadows"]),
    )
    engine = RUNTIME._exploration_engine(LOCALE)
    option = next(
        item for item in engine.available_intents(instance, "gm")
        if item["type"] == "exploration.cast_spell"
    )
    row = next(
        row for row in option["spells"] if row["spell_ref"] == "spell:mage_armor"
    )
    assert row["available_slot_levels"] == [0]


# ---------------------------------------------------------------------------
# 4. Pure decisions and the framework light exit
# ---------------------------------------------------------------------------


def _free_actor(feature_id: str = "feature:one_with_shadows") -> dict[str, Any]:
    return {
        "free_cast_slots": [{
            "slot_id": "one_with_shadows:2:unlimited:0:spell:invisibility",
            "spell_ref": INVISIBILITY, "spell_level": 2,
            "recharge": "unlimited", "valid": True, "feature_id": feature_id,
        }],
        "spell_refs": [INVISIBILITY],
    }


def test_the_pure_light_decisions_share_one_answer() -> None:
    gated = _FeatureBook({
        "feature:one_with_shadows": {"invocation_free_cast_light": "dim_or_dark"},
    })
    open_book = _FeatureBook({"feature:open": {}})
    rows = [{
        "spell_ref": INVISIBILITY,
        "slot_id": "one_with_shadows:2:unlimited:0:spell:invisibility",
        "feature_id": "feature:one_with_shadows",
    }]
    assert free_cast_light_requirement(
        gated, None, rows, INVISIBILITY,
    ) == "dim_or_dark"
    assert free_cast_light_requirement(
        gated, None, rows, "spell:mage_armor",
    ) == ""
    assert free_cast_light_requirement(
        open_book, None, rows, INVISIBILITY,
    ) == ""

    actor = _free_actor()
    assert free_cast_offered(gated, None, actor, INVISIBILITY, 2, "dim") is True
    assert free_cast_offered(gated, None, actor, INVISIBILITY, 2, "dark") is True
    assert free_cast_offered(gated, None, actor, INVISIBILITY, 2, "bright") is False
    assert free_cast_offered(gated, None, actor, INVISIBILITY, 2, None) is False
    assert free_cast_offered(
        open_book, None, actor, INVISIBILITY, 2, "bright",
    ) is True

    assert free_cast_blocked_reason(
        gated, None, actor, INVISIBILITY, 2, "bright",
    ) == "requires_dim_light"
    assert free_cast_blocked_reason(
        gated, None, actor, INVISIBILITY, 2, None,
    ) == "light_unknown"
    assert free_cast_blocked_reason(
        gated, None, actor, INVISIBILITY, 2, "dim",
    ) == ""
    assert free_cast_blocked_reason(
        gated, None, {"free_cast_slots": [], "spell_refs": []},
        INVISIBILITY, 2, None,
    ) == ""

    casting = {
        "free_cast_slots": list(rows),
        "spell_refs": [INVISIBILITY],
        "class_spell_refs": [],
    }
    paid = {
        "kind": "free_slot",
        "free_slot_id": "one_with_shadows:2:unlimited:0:spell:invisibility",
        "spell_level": 2,
    }
    assert cast_route_refusal(
        gated, None, casting, 0, INVISIBILITY, paid, [PLAYER], PLAYER,
        light_tier="dim",
    ) == ""
    assert cast_route_refusal(
        gated, None, casting, 0, INVISIBILITY, paid, [PLAYER], PLAYER,
        light_tier="bright",
    ) == BRIGHT_REFUSAL
    assert cast_route_refusal(
        gated, None, casting, 0, INVISIBILITY, paid, [PLAYER], PLAYER,
        light_tier=None,
    ) == UNKNOWN_REFUSAL

    open_casting = {
        "free_cast_slots": [{
            **rows[0], "feature_id": "feature:open",
        }],
        "spell_refs": [INVISIBILITY],
        "class_spell_refs": [],
    }
    for tier in (None, "bright"):
        assert cast_route_refusal(
            open_book, None, open_casting, 0, INVISIBILITY, paid,
            [PLAYER], PLAYER, light_tier=tier,
        ) == ""


def test_actor_light_tier_reads_ambient_lamps_and_darkness_zones() -> None:
    dark = visible._combat(
        ambient="dark", positions={PLAYER: _at(0, 0)},
    )
    assert actor_light_tier(dark, PLAYER) == "dark"
    assert actor_light_tier(
        visible._combat(ambient="dim", positions={PLAYER: _at(0, 0)}), PLAYER,
    ) == "dim"
    assert actor_light_tier(
        visible._combat(
            ambient="dark",
            lights=(_light(2.5, 0.5, bright=20.0, dim=30.0),),
            positions={PLAYER: _at(0, 0)},
        ),
        PLAYER,
    ) == "bright"
    assert actor_light_tier(
        visible._combat(
            ambient="dark",
            lights=(_light(2.5, 0.5, bright=5.0, dim=20.0),),
            positions={PLAYER: _at(0, 0)},
        ),
        PLAYER,
    ) == "dim"

    zone = {
        "projection": "grid_2d", "shape": "sphere", "size_ft": 60,
        "origin_point": {"x": 0.5, "y": 0.5},
        "level": "heavily", "magical": True, "darkness": True,
    }
    covered = visible._combat(
        ambient="bright", zones={"zone:darkness": zone},
        positions={PLAYER: _at(1, 1)},
    )
    assert actor_light_tier(covered, PLAYER) == "dark"

    # A dark zone touching only a corner of a Large footprint still counts.
    corner = {
        "projection": "grid_2d", "shape": "sphere", "size_ft": 5,
        "origin_point": {"x": 11.5, "y": 11.5},
        "level": "heavily", "magical": True, "darkness": True,
    }
    large = visible._combat(
        ambient="bright", width=14, height=14, zones={"zone:corner": corner},
        positions={PLAYER: _at(10, 10, 2, 2)},
    )
    assert actor_light_tier(large, PLAYER) == "dark"

    assert actor_light_tier({"position_mode": "theater"}, PLAYER) is None
    assert actor_light_tier({}, PLAYER) is None
    assert actor_light_tier(
        {
            "position_mode": "grid",
            "board": {"ambient": "dark"},
            "spatial_position": {},
        },
        PLAYER,
    ) is None


def test_the_light_requirement_is_not_written_on_the_shared_spell() -> None:
    effects = Dnd2024CombatCatalog.from_bundle(
        RUNTIME.load_bundle(LOCALE),
    ).spell_effects
    effect = effects["invisibility"]
    assert "target_scope" not in effect
    assert "invocation_free_cast_light" not in effect
    assert "darkness" not in effect
