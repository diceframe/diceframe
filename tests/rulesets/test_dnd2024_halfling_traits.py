"""Creature-space movement and Halfling traits (2024 Moving Around Other Creatures).

The common rule: a move may cross an ally, an Incapacitated creature, a Tiny
creature, or a creature at least two sizes larger or smaller; another
creature's space is Difficult Terrain unless Tiny or an ally; a creature's
space is never a legal stopping place.  Halfling Nimbleness widens the
passable set to any larger creature, and Naturally Stealthy lets Hide succeed
when a creature at least one size larger is the only thing blocking the
enemy's line of sight.  These cases drive the real start/move/hide chain and
also pin that the reachable projection and the visible set stay consistent.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine, spatial, terrain
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
GM = "player:gm"
ALLY = "player:ally"


def _sheet(preset_id: str, name: str = "Hero") -> dict:
    choices = RUNTIME.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    character = RUNTIME.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )
    feats = character["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    return character


def _foe(enemy_id: str, *, size: str = "medium") -> dict:
    entry = goblin()
    entry.update({
        "id": enemy_id, "name": f"Foe {enemy_id}", "size": size, "position": 0,
    })
    return entry


def _start(
    players: dict[str, str],
    positions: dict[str, tuple[int, int]],
    *,
    enemies: list[dict] | None = None,
    width: int = 8,
    height: int = 8,
):
    engine = Dnd2024CombatEngine(BUNDLE, EncounterAccess.sandbox())
    instance = GameInstance(
        game_key=("test", "dnd2024-halfling", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    for index, (uid, preset_id) in enumerate(players.items()):
        sheet = _sheet(preset_id, uid.title())
        instance.players[uid] = {"character_name": uid.title(), "character_sheet": sheet}
    first_sheet = next(iter(instance.players.values()))["character_sheet"]
    assert instance.bind_ruleset_runtime(first_sheet["rule_binding"])
    enemy_list = enemies if enemies is not None else [_foe("goblin-1")]
    enemy_actors = [f"enemy:{enemy['id']}" for enemy in enemy_list]
    spatial_positions = {
        actor_id: {"x": x, "y": y} for actor_id, (x, y) in positions.items()
    }
    total = len(players) + len(enemy_actors)
    rolls = [20] + [18 - index for index in range(max(0, total - 2))] + [2]
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": deepcopy(enemy_list),
        "player_positions": {uid: index for index, uid in enumerate(players)},
        "board": {
            "id": "scene:halfling", "width": width, "height": height,
            "cell_size": 5, "distance_metric": "dnd2024", "walls": [],
        },
        "spatial_positions": spatial_positions,
    }, SequenceRng(rolls))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    if "gm" in players:
        _make_current(engine, instance, GM)
    return engine, instance


def _make_current(engine, instance, actor_id: str) -> None:
    """Put ``actor_id`` at the top of the order for focused movement/hide cases."""

    combat = _combat(instance)
    combat["turn_index"] = list(combat.get("initiative") or []).index(actor_id)
    economy = combat.setdefault("economy", {})
    view = engine._base_actor_view(instance, combat, actor_id)
    economy["actor_id"] = actor_id
    economy["action"] = 1
    economy["bonus_action"] = 1
    economy["reaction"] = 1
    economy["movement"] = int(view.get("speed", 30) or 30)


def _submitter(actor_id: str) -> str:
    return actor_id.removeprefix("player:") if actor_id.startswith("player:") else "gm"


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _move(engine, instance, actor_id: str, x: int, y: int) -> dict:
    version = int(ruleset_runtime.state(instance)["version"])
    return engine.resolve_intent(instance, {
        "intent_id": f"move-{version}", "type": "move",
        "expected_version": version, "submitted_by": _submitter(actor_id),
        "actor_id": actor_id, "target_cell": {"x": x, "y": y},
    }, SequenceRng([]))


def _move_ok(engine, instance, actor_id: str, x: int, y: int) -> dict:
    resolved = _move(engine, instance, actor_id, x, y)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]


def _charged(batch: dict) -> int:
    moved = next(
        event for event in batch["events"]
        if event["type"] == "dnd2024.position.changed"
    )
    return int(moved["movement_cost"])


def _inject(engine, instance, events: list[dict]) -> None:
    from src.rulesets.events import stable_batch_id

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    engine.apply_batch(instance, {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:creature-space",
    })


def _reachable(engine, instance) -> dict[str, int]:
    return engine.gameplay_view(instance)["combat"]["reachable"]["cells"]


def _hide(engine, instance, actor_id: str = GM) -> dict:
    version = int(ruleset_runtime.state(instance)["version"])
    return engine.resolve_intent(instance, {
        "intent_id": f"hide-{version}", "type": "hide",
        "expected_version": version, "submitted_by": _submitter(actor_id),
        "actor_id": actor_id,
    }, SequenceRng([13]))


# --- content and resolver -------------------------------------------------

def test_halfling_declares_both_traits_and_resolver_reads_them() -> None:
    species = BUNDLE.get("species", "halfling")
    assert species is not None
    assert species["automation_level"] == "deterministic"
    levels = {row["id"]: row["automation_level"] for row in species["traits"]}
    assert levels["halfling_nimbleness"] == "deterministic"
    assert levels["naturally_stealthy"] == "deterministic"
    rules = {rule["trait_id"]: rule for rule in species["trait_rules"]}
    assert rules["halfling_nimbleness"]["effects"] == [
        {"kind": "creature_space_passage"},
    ]
    assert rules["naturally_stealthy"]["effects"] == [
        {"kind": "creature_obscurement"},
    ]

    halfling = _sheet("lucky_scout", "Pip")["ruleset_character"]
    human = _sheet("stalwart_guardian", "Arden")["ruleset_character"]
    resolver = SpeciesTraitResolver(BUNDLE)
    assert resolver.creature_space_passage_source(halfling) == (
        "species:halfling:halfling_nimbleness"
    )
    assert resolver.creature_obscurement_source(halfling) == (
        "species:halfling:naturally_stealthy"
    )
    assert resolver.creature_space_passage_source(human) == ""
    assert resolver.creature_obscurement_source(human) == ""


# --- common moving-through-creatures rule -------------------------------

def test_human_cannot_cross_hostile_medium_and_projection_agrees() -> None:
    engine, instance = _start(
        {"gm": "stalwart_guardian"},
        {GM: (0, 2), "enemy:goblin-1": (1, 2)},
        enemies=[_foe("goblin-1", size="medium")],
    )
    resolved = _move(engine, instance, GM, 2, 2)
    assert resolved["ok"] is False
    assert "GRID_MOVE_BLOCKED_BY_CREATURE" in resolved["error"]

    cells = _reachable(engine, instance)
    assert "2,2" not in cells, "门禁会拒的直线穿越，投影不能亮"
    assert "1,2" not in cells, "被占的终点不是合法停留点"


@pytest.mark.parametrize(
    ("size", "expected_cost"),
    [
        ("large", None),   # one size larger is not enough for a Medium human
        ("huge", 15),      # two sizes larger: passable, still Difficult Terrain
        ("gargantuan", 15),
        ("tiny", 10),      # Tiny: passable and not Difficult Terrain
        ("small", None),   # smaller by one size only: not two sizes
    ],
)
def test_common_size_clauses_for_a_medium_mover(
    size: str, expected_cost: int | None,
) -> None:
    engine, instance = _start(
        {"gm": "stalwart_guardian"},
        {GM: (0, 2), "enemy:goblin-1": (1, 2)},
        enemies=[_foe("goblin-1", size=size)],
    )
    resolved = _move(engine, instance, GM, 2, 2)
    if expected_cost is None:
        assert resolved["ok"] is False
        assert "GRID_MOVE_BLOCKED_BY_CREATURE" in resolved["error"]
        return
    assert resolved["ok"] is True, resolved
    batch = resolved["event_batch"]
    assert engine.apply_batch(instance, batch)["applied"] is True
    assert _charged(batch) == expected_cost


def test_ally_space_is_passable_and_free_but_never_a_stop() -> None:
    engine, instance = _start(
        {"gm": "stalwart_guardian", "ally": "stalwart_guardian"},
        {GM: (0, 2), ALLY: (1, 2), "enemy:goblin-1": (6, 6)},
    )
    batch = _move_ok(engine, instance, GM, 2, 2)
    assert _charged(batch) == 10, "盟友空间可穿过且不算困难地形"

    # Fresh table: the destination is the ally's space.
    engine, instance = _start(
        {"gm": "stalwart_guardian", "ally": "stalwart_guardian"},
        {GM: (0, 2), ALLY: (1, 2), "enemy:goblin-1": (6, 6)},
    )
    stopped = _move(engine, instance, GM, 1, 2)
    assert stopped["ok"] is False
    assert "GRID_MOVE_CELL_OCCUPIED" in stopped["error"]

    # Projection prices the same legal pass-through.
    engine, instance = _start(
        {"gm": "stalwart_guardian", "ally": "stalwart_guardian"},
        {GM: (0, 2), ALLY: (1, 2), "enemy:goblin-1": (6, 6)},
    )
    assert _reachable(engine, instance)["2,2"] == 10


def test_incapacitated_hostile_space_is_passable_and_difficult() -> None:
    engine, instance = _start(
        {"gm": "stalwart_guardian"},
        {GM: (0, 2), "enemy:goblin-1": (1, 2)},
        enemies=[_foe("goblin-1", size="medium")],
    )
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:goblin-1",
        "condition": "incapacitated", "source_actor_id": GM,
    }])
    batch = _move_ok(engine, instance, GM, 2, 2)
    assert _charged(batch) == 15, "失能非 Tiny 非盟友：可穿但仍困难"


# --- Halfling Nimbleness ------------------------------------------------

@pytest.mark.parametrize(
    ("size", "expected_cost"),
    [
        ("tiny", 10),
        ("small", None),    # same size is not "larger than you"
        ("medium", 15),     # one size larger is the trait's whole point
        ("large", 15),
        ("huge", 15),
        ("gargantuan", 15),
    ],
)
def test_halfling_nimbleness_passes_any_larger_creature(
    size: str, expected_cost: int | None,
) -> None:
    engine, instance = _start(
        {"gm": "lucky_scout"},
        {GM: (0, 2), "enemy:goblin-1": (1, 2)},
        enemies=[_foe("goblin-1", size=size)],
    )
    resolved = _move(engine, instance, GM, 2, 2)
    if expected_cost is None:
        assert resolved["ok"] is False
        assert "GRID_MOVE_BLOCKED_BY_CREATURE" in resolved["error"]
        return
    assert resolved["ok"] is True, resolved
    batch = resolved["event_batch"]
    assert engine.apply_batch(instance, batch)["applied"] is True
    assert _charged(batch) == expected_cost


def test_halfling_projection_matches_passing_a_medium_creature_and_cannot_stop() -> None:
    engine, instance = _start(
        {"gm": "lucky_scout"},
        {GM: (0, 2), "enemy:goblin-1": (1, 2)},
        enemies=[_foe("goblin-1", size="medium")],
    )
    cells = _reachable(engine, instance)
    assert cells["2,2"] == 15
    assert "1,2" not in cells, "灵巧只准穿越，不准停在对方空间"
    stopped = _move(engine, instance, GM, 1, 2)
    assert stopped["ok"] is False
    assert "GRID_MOVE_CELL_OCCUPIED" in stopped["error"]


# --- Naturally Stealthy -------------------------------------------------

def _hide_table(blocker_preset: str | None = None, *, second_enemy: bool = False):
    players = {"gm": "lucky_scout"}
    positions = {GM: (0, 2), "enemy:goblin-1": (5, 2)}
    if blocker_preset is not None:
        players["ally"] = blocker_preset
        positions[ALLY] = (2, 2)
    enemies = [_foe("goblin-1")]
    if second_enemy:
        enemies.append(_foe("goblin-2"))
        positions["enemy:goblin-2"] = (0, 4)
    return _start(players, positions, enemies=enemies)


def test_halfling_can_hide_behind_a_larger_ally_creature() -> None:
    engine, instance = _hide_table("stalwart_guardian")
    gate = engine.hide_preconditions(instance, _combat(instance), GM)
    assert gate == {"allowed": True, "source": "creature", "reason": ""}
    resolved = _hide(engine, instance)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied


def test_human_cannot_hide_behind_the_same_ally_creature() -> None:
    engine, instance = _start(
        {"gm": "stalwart_guardian", "ally": "stalwart_guardian"},
        {GM: (0, 2), ALLY: (2, 2), "enemy:goblin-1": (5, 2)},
    )
    gate = engine.hide_preconditions(instance, _combat(instance), GM)
    assert gate["allowed"] is False
    assert gate["reason"] == "no heavy obscurement or three-quarters cover"


def test_a_creature_not_larger_than_the_halfling_does_not_obscure() -> None:
    engine, instance = _hide_table("curious_arcanist")  # Small gnome
    gate = engine.hide_preconditions(instance, _combat(instance), GM)
    assert gate["allowed"] is False
    assert gate["reason"] == "no heavy obscurement or three-quarters cover"


def test_a_second_enemy_with_clear_line_still_sees_the_halfling() -> None:
    engine, instance = _hide_table("stalwart_guardian", second_enemy=True)
    gate = engine.hide_preconditions(instance, _combat(instance), GM)
    assert gate["allowed"] is False


def test_creature_obscurement_does_not_change_ordinary_visibility_or_cover() -> None:
    engine, instance = _hide_table("stalwart_guardian")
    combat = _combat(instance)
    enemy = engine._actor_view(instance, combat, "enemy:goblin-1")
    from src.rulesets.dnd2024.combat.vision import visible_cells

    assert (0, 2) in visible_cells(combat, enemy), (
        "生物遮挡只服务躲藏前置，不进入通用可见格"
    )


# --- pure pricing / projection source -----------------------------------

def test_terrain_price_includes_creature_difficult_terrain() -> None:
    combat = {
        "position_mode": "grid",
        "board": {
            "id": "b", "width": 6, "height": 3, "cell_size": 5,
            "distance_metric": "dnd2024", "walls": [],
        },
        "spatial_position": {
            GM: {"x": 0, "y": 1, "footprint": {"w": 1, "h": 1}},
            "enemy:goblin-1": {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
        },
        "zones": {}, "enemies": {}, "economy": {},
    }
    space = {
        GM: {"side": "party", "size": "medium", "incapacitated": False,
             "pass_larger": False},
        "enemy:goblin-1": {"side": "enemy", "size": "medium",
                           "incapacitated": False, "pass_larger": False},
    }
    assert terrain.move_cost_ft(combat, GM, {"x": 2, "y": 1}, space=space) == 15
    ally_space = {
        GM: {"side": "party", "size": "medium", "incapacitated": False,
             "pass_larger": False},
        "enemy:goblin-1": {"side": "party", "size": "medium",
                           "incapacitated": False, "pass_larger": False},
    }
    assert terrain.move_cost_ft(combat, GM, {"x": 2, "y": 1}, space=ally_space) == 10
    # Without facts nothing is known about the occupant: the gate fails closed
    # on passing through an intermediate occupant, and raw pricing charges it.
    assert terrain.move_cost_ft(combat, GM, {"x": 2, "y": 1}) == 10
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.check_move(
            combat, GM, {"target_cell": {"x": 2, "y": 1}},
            budget_ft=30, extra_ft=10,
        )
    assert caught.value.code == "GRID_MOVE_BLOCKED_BY_CREATURE"


def test_projection_and_gate_agree_cell_by_cell_with_creatures() -> None:
    enemy = _foe("goblin-1", size="medium")
    enemy["attacks"] = []  # keep resolve pure: no opportunity-attack window
    engine, instance = _start(
        {"gm": "lucky_scout", "ally": "stalwart_guardian"},
        {GM: (0, 2), ALLY: (2, 2), "enemy:goblin-1": (1, 2)},
        enemies=[enemy],
        width=5, height=4,
    )
    projected = _reachable(engine, instance)
    for x in range(5):
        for y in range(4):
            if (x, y) == (0, 2):
                continue
            key = f"{x},{y}"
            resolved = _move(engine, instance, GM, x, y)
            if not resolved["ok"]:
                assert key not in projected, (key, resolved)
                continue
            moved = next(
                event for event in resolved["event_batch"]["events"]
                if event["type"] == "dnd2024.position.changed"
            )
            assert projected[key] == moved["movement_cost"], key


def test_creature_difficult_terrain_does_not_stack_with_mud_or_ignore_immunity() -> None:
    def combat(*, economy: dict) -> dict:
        return {
            "position_mode": "grid",
            "board": {
                "id": "b", "width": 5, "height": 2, "cell_size": 5,
                "distance_metric": "dnd2024", "walls": [],
            },
            "spatial_position": {
                GM: {"x": 0, "y": 1, "footprint": {"w": 1, "h": 1}},
                "enemy:goblin-1": {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
            },
            "zones": {
                "mud": {
                    "projection": "grid_2d", "shape": "cube", "size_ft": 5,
                    "origin_point": {"x": 1.5, "y": 1.5}, "difficult_terrain": True,
                },
            },
            "enemies": {}, "economy": economy,
        }

    space = {
        GM: {"side": "party", "size": "medium", "incapacitated": False,
             "pass_larger": False},
        "enemy:goblin-1": {"side": "enemy", "size": "medium",
                           "incapacitated": False, "pass_larger": False},
    }
    assert terrain.move_cost_ft(
        combat(economy={}), GM, {"x": 2, "y": 1}, space=space,
    ) == 15, "泥地已是困难地形：生物空间不再叠第二次"
    assert terrain.move_cost_ft(
        combat(economy={
            "actor_id": GM, "speed": 30, "movement": 30,
            "difficult_terrain_immune": True,
        }),
        GM, {"x": 2, "y": 1}, space=space,
    ) == 10, "无视困难地形的角色同样忽略生物空间加价"


# --- review regressions: footprints, corpses, flight, diagonals -----------

def _space_combat(
    positions: dict[str, dict],
    *,
    zones: dict | None = None,
    economy: dict | None = None,
    width: int = 8,
    height: int = 4,
) -> dict:
    return {
        "position_mode": "grid",
        "board": {
            "id": "b", "width": width, "height": height, "cell_size": 5,
            "distance_metric": "dnd2024", "walls": [],
        },
        "spatial_position": positions,
        "zones": zones or {},
        "enemies": {},
        "economy": economy or {},
    }


def _space_facts(
    mover: dict[str, dict], others: dict[str, dict] | None = None,
) -> dict[str, dict]:
    facts = {
        GM: {
            "side": "party", "size": "medium", "incapacitated": False,
            "dead": False, "invisible": False, "pass_larger": False,
            "creature_obscurement": False,
        },
        "enemy:goblin-1": {
            "side": "enemy", "size": "medium", "incapacitated": False,
            "dead": False, "invisible": False, "pass_larger": False,
            "creature_obscurement": False,
        },
    }
    facts.update(others or {})
    facts.update(mover)
    return facts


@pytest.mark.parametrize(
    ("footprint", "mover_size", "enemy_size", "enemy_xy", "target", "base"),
    [
        ({"w": 2, "h": 2}, "large", "medium", (2, 1), {"x": 3, "y": 0}, 15),
        ({"w": 3, "h": 3}, "huge", "large", (1, 3), {"x": 2, "y": 1}, 10),
    ],
)
def test_footprint_mover_checks_the_whole_base_for_blocking_and_price(
    footprint: dict, mover_size: str, enemy_size: str,
    enemy_xy: tuple[int, int], target: dict, base: int,
) -> None:
    combat = _space_combat({
        GM: {"x": 0, "y": 0, "footprint": footprint},
        "enemy:goblin-1": {"x": enemy_xy[0], "y": enemy_xy[1]},
    })
    mover = {"side": "party", "size": mover_size, "incapacitated": False,
             "dead": False, "invisible": False, "pass_larger": False,
             "creature_obscurement": False}
    enemy = {"side": "enemy", "size": enemy_size, "incapacitated": False,
             "dead": False, "invisible": False, "pass_larger": False,
             "creature_obscurement": False}

    blocked = _space_facts({GM: mover}, {"enemy:goblin-1": enemy})
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.check_move(
            combat, GM, {"target_cell": target},
            budget_ft=30, extra_ft=0, space=blocked,
        )
    assert caught.value.code == "GRID_MOVE_BLOCKED_BY_CREATURE"

    passable = _space_facts(
        {GM: mover}, {"enemy:goblin-1": {**enemy, "incapacitated": True}},
    )
    assert terrain.creature_space_extra_ft(
        combat, GM, target, space=passable,
    ) == 5
    assert terrain.move_cost_ft(combat, GM, target, space=passable) == base + 5
    assert spatial.check_move(
        combat, GM, {"target_cell": target},
        budget_ft=base + 5, extra_ft=5, space=passable,
    ) == base


def test_flying_mover_still_pays_creature_space_over_mud() -> None:
    zones = {
        "mud": {
            "projection": "grid_2d", "shape": "cube", "size_ft": 5,
            "origin_point": {"x": 1.5, "y": 1.5}, "difficult_terrain": True,
        },
    }
    combat = _space_combat(
        {
            GM: {"x": 0, "y": 1, "footprint": {"w": 1, "h": 1}},
            "enemy:goblin-1": {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
        },
        zones=zones,
        economy={"actor_id": GM, "speed": 30, "fly_speed": 30, "movement": 30},
        height=2,
    )
    space = _space_facts({})
    assert terrain.creature_space_extra_ft(
        combat, GM, {"x": 2, "y": 1}, space=space,
    ) == 5
    assert terrain.move_cost_ft(combat, GM, {"x": 2, "y": 1}, space=space) == 15

    walking = {**combat, "economy": {
        "actor_id": GM, "speed": 30, "movement": 30,
    }}
    assert terrain.move_cost_ft(
        walking, GM, {"x": 2, "y": 1}, space=space,
    ) == 15, "泥地本身已计困难地形，生物空间不叠第二次"


def test_defeated_enemy_corpse_is_passable_but_still_costs() -> None:
    engine, instance = _start(
        {"gm": "lucky_scout"},
        {GM: (0, 2), "enemy:goblin-1": (1, 2)},
    )
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:goblin-1",
        "condition": "defeated", "source_actor_id": GM,
    }])
    batch = _move_ok(engine, instance, GM, 2, 2)
    assert _charged(batch) == 15


def test_defeated_creature_no_longer_obscures_for_naturally_stealthy() -> None:
    enemies = [_foe("goblin-1"), _foe("goblin-2")]
    engine, instance = _start(
        {"gm": "lucky_scout"},
        {GM: (0, 2), "enemy:goblin-1": (2, 2), "enemy:goblin-2": (6, 2)},
        enemies=enemies,
    )
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:goblin-1",
        "condition": "defeated", "source_actor_id": GM,
    }])
    gate = engine.hide_preconditions(instance, _combat(instance), GM)
    assert gate["allowed"] is False


def test_invisible_creature_does_not_obscure_for_naturally_stealthy() -> None:
    engine, instance = _hide_table("stalwart_guardian")
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY,
        "condition": "invisible", "duration": "combat",
    }])
    gate = engine.hide_preconditions(instance, _combat(instance), GM)
    assert gate["allowed"] is False


def test_diagonal_corner_grazing_does_not_count_as_creature_obscurement() -> None:
    # The enemy at (1,1) is right next to the halfling at (0,0); the ally at
    # (1,0) only touches the diagonal segment at its corner, not across it.
    engine, instance = _start(
        {"gm": "lucky_scout", "ally": "stalwart_guardian"},
        {GM: (0, 0), ALLY: (1, 0), "enemy:goblin-1": (1, 1)},
        width=5, height=5,
    )
    gate = engine.hide_preconditions(instance, _combat(instance), GM)
    assert gate["allowed"] is False


def test_no_enemy_with_line_of_sight_still_allows_hide_behind_creature() -> None:
    engine, instance = _hide_table("stalwart_guardian")
    combat = _combat(instance)
    combat["board"]["walls"] = [
        {"x0": 1.0, "y0": 0.0, "x1": 1.0, "y1": 9.0},
    ]
    gate = engine.hide_preconditions(instance, combat, GM)
    assert gate == {"allowed": True, "source": "creature", "reason": ""}


def test_size_comparison_ignores_case_and_whitespace() -> None:
    from src.rulesets.dnd2024.combat.movement_space import size_at_least_one_larger

    assert size_at_least_one_larger(" Medium ", "small") is True
    assert size_at_least_one_larger("Small", " small ") is False


def test_reachable_projection_only_walks_cells_inside_the_budget_box() -> None:
    engine, instance = _start(
        {"gm": "lucky_scout"},
        {GM: (0, 2), "enemy:goblin-1": (15, 15)},
        width=16, height=16,
    )
    cells = _reachable(engine, instance)
    for key in cells:
        x, y = (int(part) for part in key.split(","))
        assert abs(x - 0) <= 6 and abs(y - 2) <= 6, key


def test_resumed_move_keeps_creature_space_cost_after_declining_oa() -> None:
    engine, instance = _start(
        {"gm": "lucky_scout"},
        {
            GM: (0, 2),
            "enemy:goblin-1": (1, 2),
            "enemy:goblin-2": (0, 3),
        },
        enemies=[_foe("goblin-1"), _foe("goblin-2")],
    )
    resolved = _move(engine, instance, GM, 2, 2)
    assert resolved["ok"] is True, resolved
    assert resolved["pending_decision"]["kind"] == "opportunity_attack"
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    decision = _combat(instance)["pending_decisions"][0]
    version = int(ruleset_runtime.state(instance)["version"])
    decided = engine.resolve_intent(instance, {
        "intent_id": f"decide-{version}", "type": "decision.resolve",
        "expected_version": version, "submitted_by": "gm",
        "decision_id": decision["decision_id"], "option": "decline",
    }, SequenceRng([]))
    assert decided["ok"] is True, decided
    assert engine.apply_batch(instance, decided["event_batch"])["applied"] is True
    moved = next(
        event for event in decided["event_batch"]["events"]
        if event["type"] == "dnd2024.position.changed"
    )
    assert moved["movement_cost"] == 15
