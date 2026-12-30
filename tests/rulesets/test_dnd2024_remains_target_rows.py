"""GAP-92 residual: summon target rows carry owner_actor_id and source_spell_ref."""

from __future__ import annotations

from copy import deepcopy

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from src.rulesets.events import stable_batch_id

from dnd2024_monk_common import SequenceRng, advancement_choices, goblin, monk_draft

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
REMAINS = "remains:enemy:goblin-1"


def _choices_for(level: int) -> dict:
    options = Dnd2024SpellSelection(BUNDLE).options("class:cleric", level)
    requirements = options["requirements"]
    leveled = [row["ref"] for row in options["leveled_spells"]]
    wanted = ["spell:animate_dead"] if "spell:animate_dead" in leveled else []
    prepared = wanted + [
        ref for ref in leveled if ref not in wanted
    ][: requirements["prepared_spell_count"] - len(wanted)]
    return {
        "cantrip_refs": [row["ref"] for row in options["cantrips"]][
            : requirements["cantrip_count"]
        ],
        "prepared_spell_refs": prepared,
        "spellbook_refs": [],
    }


def _sheet() -> dict:
    draft = monk_draft(RUNTIME)
    draft.update(
        class_ref="class:cleric",
        class_skill_refs=["skill:history", "skill:medicine"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:cleric_a",
        base_abilities={"str": 8, "dex": 12, "con": 14, "int": 10, "wis": 15, "cha": 13},
        class_spell_choices=_choices_for(1),
    )
    sheet = RUNTIME.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < 9:
        preview = RUNTIME.preview_advancement(None, sheet, {})
        choices = advancement_choices(preview)
        if any(
            row["id"] == "class_spell_choices"
            for row in preview.get("requirements") or []
        ):
            next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
            choices["class_spell_choices"] = _choices_for(next_level)
        preview = RUNTIME.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, preview["errors"]
        sheet = RUNTIME.apply_advancement(None, sheet, choices)
    return sheet


def _fresh_turn(engine: Dnd2024CombatEngine, instance: GameInstance) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    slots = combat.get("turn_slots") or []
    combat["turn_index"] = next(
        index for index, slot in enumerate(slots)
        if str(slot.get("actor_id")) == PLAYER
    )
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, PLAYER),
    )


def _start_and_cast() -> tuple[Dnd2024CombatEngine, GameInstance]:
    sheet = _sheet()
    instance = GameInstance(
        game_key=("test", "dnd2024-remains-target-rows", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Hero", "character_sheet": deepcopy(sheet)}
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    engine = Dnd2024CombatEngine(BUNDLE, EncounterAccess.sandbox())

    def apply(intent: dict, rolls: list[int]) -> None:
        resolved = engine.resolve_intent(instance, intent, SequenceRng(rolls))
        assert resolved["ok"] is True, resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    apply({
        "intent_id": f"start-{version}", "type": "combat.start",
        "expected_version": version, "submitted_by": "gm",
        "enemies": [goblin(position=10, hp=1)], "player_positions": {"gm": 5},
    }, [3, 20, 2, 15])

    version = int(ruleset_runtime.state(instance)["version"])
    batch = {
        "batch_id": stable_batch_id({"intent_id": f"kill-{version}"}, version),
        "intent_id": f"kill-{version}", "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "source_ref": "test:remains-target-rows",
        "events": [{
            "type": "resource.changed", "resource": "hp", "target_id": ENEMY,
            "delta": -50, "amount": 50, "damage_type": "necrotic",
            "critical": False, "rolls": [], "source_actor_id": PLAYER,
        }],
    }
    assert engine.apply_batch(instance, batch)["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    assert REMAINS in (combat.get("scene_objects") or {})

    _fresh_turn(engine, instance)
    version = int(ruleset_runtime.state(instance)["version"])
    apply({
        "intent_id": f"cast-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": "gm", "actor_id": PLAYER,
        "spell_ref": "spell:animate_dead", "slot_level": 3,
        "target_ids": [PLAYER], "summon_remains": [REMAINS],
    }, [11])
    return engine, instance


def test_summon_rows_project_owner_and_spell_across_all_target_lists() -> None:
    engine, instance = _start_and_cast()
    _fresh_turn(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    summon_id = next(iter((ruleset_runtime.state(instance).get("party") or {}).get("summons") or {}))
    expected_actor_id = f"summon:{summon_id}"

    cast_action = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "cast_spell"
    )
    sources = {
        "_all_targets": engine._all_targets(instance, combat),
        "gameplay_view": engine.gameplay_view(instance)["combat"]["actors"],
        "cast_action": cast_action["targets"],
    }
    for label, rows in sources.items():
        summons = [row for row in rows if row["kind"] == "summon"]
        assert [row["actor_id"] for row in summons] == [expected_actor_id], label
        assert summons[0]["owner_actor_id"] == PLAYER, label
        assert summons[0]["source_spell_ref"] == "spell:animate_dead", label
        others = [row for row in rows if row["kind"] != "summon"]
        assert others, label
        for row in others:
            assert "owner_actor_id" not in row, label
            assert "source_spell_ref" not in row, label
