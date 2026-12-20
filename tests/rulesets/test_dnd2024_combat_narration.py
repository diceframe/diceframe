"""G3: deterministic combat-ending narration, handoff and completion hints.

Ongoing combat batches stay out of the public story log and the narrator
context (the player-facing feed is projected separately).  The closing batch
writes a bounded handoff for the next GM turn, replaces the ending milestone
text with a deterministic summary plus the old hint, and — for a victory that
matches an active v2 encounter node — records a non-authoritative completion
suggestion.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.adventures import AdventureResolver
from src.engine import combat_narrative, progression
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import (
    adventure_runtime_state,
    ruleset_runtime,
)
from src.rulesets.contracts import CombatNarrativeRuntime
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets import combat_narration as combat_narration_service
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.services import (
    adventure_materialization,
    adventure_runtime,
)
from src.webui.services.ruleset_gameplay import (
    RulesetGameplayDependencies,
    submit_intent,
)

_PLAYER_WEAPON = "item:greatsword"


class _Rolls:
    def __init__(self, values):
        self.values = list(values)

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum, (minimum, value, maximum)
        return value


class _PoolRng:
    def __init__(self, pool: list[int]):
        self.pool = pool

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.pool.pop(0) if self.pool else minimum
        assert minimum <= value <= maximum, (minimum, value, maximum)
        return value


def _sheet(runtime: Dnd2024Runtime, locale: str = "en") -> dict:
    choices = runtime.builder_choices(None, {"locale": locale})
    preset = next(
        (item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"),
        choices["quick_presets"][0],
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": locale, "name": "Arden"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    items = sheet["ruleset_character"]["equipment"].setdefault("item_refs", [])
    if _PLAYER_WEAPON not in items:
        items.append(_PLAYER_WEAPON)
    return sheet


def _goblin(*, hp: int = 10) -> dict:
    return {
        "id": "goblin-1", "name": "Goblin", "hp": hp, "max_hp": hp,
        "armor_class": 8, "speed": 30, "position": 5, "initiative_modifier": 0,
        "abilities": {"str": 8, "dex": 8, "con": 8, "int": 8, "wis": 8, "cha": 8},
        "saving_throws": {},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 0,
            "damage": "1d6", "damage_type": "slashing", "range": 5,
        }],
    }


def _deps(runtime, instance, pool, saved, flags):
    async def save(target):
        if flags["fail_save"]:
            raise OSError("save unavailable")
        saved.append(deepcopy(target.to_dict()))

    return RulesetGameplayDependencies(
        get_instance=lambda _key: instance,
        parse_game_key=lambda _key: instance.game_key,
        load_rule_for_game=lambda _inst: SimpleNamespace(
            rule_id="dnd2024_srd",
            template={"runtime": {
                "id": runtime.runtime_id, "minimum_version": runtime.runtime_version,
            }},
        ),
        ruleset_registry=RulesetRuntimeRegistry([runtime]),
        resolve_adventure_binding=lambda *_: {},
        save_instance=save,
        apply_memory_delta=None,
        seat_runtime=None,
        rng_factory=lambda: _PoolRng(pool),
    )


def _table(*, language: str = "en"):
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-combat-narration", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language=language,
    )
    sheet = _sheet(runtime, language)
    instance.players["gm"] = {
        "character_name": "Arden" if language == "en" else "阿登",
        "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    instance.state = GameState.ACTIVE_ACTION
    pool: list[int] = []
    saved: list[dict] = []
    flags = {"fail_save": False}
    deps = _deps(runtime, instance, pool, saved, flags)
    return SimpleNamespace(
        runtime=runtime, instance=instance, deps=deps,
        pool=pool, saved=saved, flags=flags,
    )


async def _submit(table, body: dict, rolls: list[int] | tuple[int, ...] = ()):
    table.pool.extend(rolls)
    version = int(ruleset_runtime.state(table.instance).get("version", 0) or 0)
    return await submit_intent(
        table.deps, "game", "gm", True, {"expected_version": version, **body},
    )


def _attack_body(intent_id: str = "attack-1") -> dict:
    return {
        "type": "attack", "intent_id": intent_id, "actor_id": "player:gm",
        "target_id": "enemy:goblin-1", "weapon_ref": _PLAYER_WEAPON,
    }


async def _fight_to_victory(table, *, hp: int = 10):
    started = await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=hp)],
    }, rolls=[20, 1])
    assert started["ok"] is True, started
    finish = await _submit(table, _attack_body("finish-1"), rolls=[15, 4, 5])
    assert finish["ok"] is True, finish
    assert ruleset_runtime.state(table.instance)["combat"]["status"] == "ended"


# ---------------------------------------------------------------- 1. ongoing combat

@pytest.mark.asyncio
async def test_ongoing_combat_batches_project_no_story_or_handoff():
    table = _table()
    instance = table.instance
    started = await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=80)],
    }, rolls=[20, 1])
    assert started["ok"] is True, started
    log_after_start = len(instance.log)
    round_after_start = progression.current_round(instance)
    ledger_after_start = len(ruleset_runtime.read_event_ledger(instance))
    assert log_after_start == 1  # the existing encounter milestone entry

    hit = await _submit(table, _attack_body("attack-1"), rolls=[15, 4, 5])
    assert hit["ok"] is True, hit
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["enemies"]["goblin-1"]["hp"] < 80
    assert len(instance.log) == log_after_start
    assert progression.current_round(instance) == round_after_start

    ended_turn = await _submit(table, {
        "type": "end_turn", "intent_id": "end-1", "actor_id": "player:gm",
    })
    assert ended_turn["ok"] is True, ended_turn
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["status"] == "active"
    assert combat["round"] == 2
    hit2 = await _submit(table, _attack_body("attack-2"), rolls=[15, 4, 5])
    assert hit2["ok"] is True, hit2

    assert len(instance.log) == log_after_start
    assert progression.current_round(instance) == round_after_start
    assert combat_narrative.pending_events(instance) == []
    assert adventure_runtime_state.progress(instance).get("completion_suggestions") in (None, [])

    new_types = [
        str(event.get("type") or "")
        for batch in ruleset_runtime.read_event_ledger(instance)[ledger_after_start:]
        for event in batch.get("events") or []
        if isinstance(event, dict)
    ]
    assert new_types
    assert not any("summary" in event_type.lower() for event_type in new_types)

    # The player-facing feed still projects every ongoing event from the ledger.
    feed = table.runtime.gameplay_view(instance, "gm", True)["recent_combat_events"]
    assert any(event.get("type") == "check.resolved" for event in feed)
    assert any(event.get("type") == "resource.changed" for event in feed)


# ---------------------------------------------------------------- 2. handoff

@pytest.mark.asyncio
async def test_closing_batch_queues_bounded_handoff_and_prompt_block():
    table = _table(language="zh-CN")
    await _fight_to_victory(table)
    instance = table.instance

    pending = combat_narrative.pending_events(instance)
    assert len(pending) == 1
    item = pending[0]
    assert item["intent_id"].startswith("combat-summary:")
    assert item["intent_id"] == "combat-summary:" + str(
        ruleset_runtime.read_event_ledger(instance)[-1].get("batch_id")
    )
    assert item["action"] == {"id": "combat.summary", "name": "战斗结束：胜利（共 1 轮）"}
    assert item["events"][-1] == {
        "type": "combat_ended", "reason": "victory", "outcome": "victory", "rounds": 1,
    }
    assert "enemy:goblin-1" in item["target_ids"]
    assert len(item["events"]) <= 12
    assert len(json.dumps(item["events"], ensure_ascii=False)) <= 1500

    block = combat_narrative.format_pending_events(instance)
    assert "已结算战斗事实" in block
    assert item["intent_id"] in block
    assert '"type":"attack_hit"' in block
    assert '"outcome":"victory"' in block


# ---------------------------------------------------------------- 3. consumption

@pytest.mark.asyncio
async def test_handoff_is_consumed_once_by_the_next_narration():
    table = _table(language="zh-CN")
    await _fight_to_victory(table)
    instance = table.instance

    ids = combat_narrative.pending_event_ids(instance)
    assert len(ids) == 1
    block = combat_narrative.format_pending_events(instance)
    assert ids[0] in block

    combat_narrative.consume_pending_events(instance, ids)
    assert combat_narrative.pending_events(instance) == []
    assert combat_narrative.format_pending_events(instance) == ""
    # A later narration turn does not resurrect the already-described battle.
    assert combat_narrative.pending_event_ids(instance) == []


# ---------------------------------------------------------------- 4. ending entry

@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "outcome_word", "old_hint", "old_start", "ending_action", "start_action"), [
    (
        "en", "Victory",
        "Encounter ended: return to the current adventure.",
        "Encounter started: the current story has entered combat.",
        "Finish the story encounter",
        "Enter the story encounter",
    ),
    (
        "zh-CN", "胜利",
        "遭遇战结束：可以回到当前冒险继续剧情。",
        "遭遇战开始：当前剧情已进入战斗。",
        "结束剧情遭遇战",
        "进入剧情遭遇战",
    ),
])
async def test_ending_entry_summarises_and_keeps_the_old_hint(
    language, outcome_word, old_hint, old_start, ending_action, start_action,
):
    table = _table(language=language)
    started = await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin()],
    }, rolls=[20, 1])
    assert started["ok"] is True, started
    start_entry = table.instance.log[0]
    assert start_entry["actions"][0]["text"] == start_action
    assert start_entry["gm_response"] == old_start

    finish = await _submit(table, _attack_body("finish-1"), rolls=[15, 4, 5])
    assert finish["ok"] is True, finish
    ending = table.instance.log[-1]
    assert ending["actions"][0]["text"] == ending_action
    text = ending["gm_response"]
    assert outcome_word in text
    assert old_hint in text
    assert "Goblin" in text
    assert "Arden" in text or "阿登" in text
    assert len(text) <= 500


# ---------------------------------------------------------------- 5. hidden damage

def test_hidden_decision_damage_never_reaches_summary_or_handoff():
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-combat-narration-hidden", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Arden",
        "character_sheet": {"ruleset_character": {"resources": {"hp": 12}}},
    }
    ruleset_runtime.replace_state(instance, {
        "combat": {
            "status": "ended", "outcome": "victory", "round": 2,
            "enemies": {"goblin-1": {"name": "Goblin", "hp": 0}},
        },
    })
    start_batch = {
        "batch_id": "b0", "intent_type": "combat.start",
        "events": [{"type": "intent.submitted", "submitted_by": "gm", "actor_id": "player:gm"}],
    }
    ended_batch = {
        "batch_id": "b1", "intent_id": "i1", "intent_type": "attack",
        "events": [
            {"type": "intent.submitted", "submitted_by": "gm", "actor_id": "player:gm"},
            {
                "type": "check.resolved", "kind": "attack", "actor_id": "player:gm",
                "target_id": "enemy:goblin-1", "success": True, "critical": False,
            },
            {
                "type": "resource.changed", "resource": "hp", "target_id": "enemy:goblin-1",
                "delta": -7, "amount": 7, "damage_type": "slashing",
            },
            {
                "type": "dnd2024.decision.pending", "kind": "savage_attacker",
                "actor_id": "player:gm", "target_id": "enemy:goblin-1",
                "conceal_damage": True,
                "damage_event": {
                    "type": "resource.changed", "resource": "hp",
                    "target_id": "enemy:goblin-1", "delta": -9999, "amount": 9999,
                    "damage_type": "force",
                },
            },
            {"type": "dnd2024.combat.ended", "reason": "victory"},
        ],
    }
    ruleset_runtime.replace_event_ledger(instance, [start_batch, ended_batch])

    projection = runtime.combat_narrative_projection(instance, ended_batch, "en")

    assert projection is not None
    blob = json.dumps(projection, ensure_ascii=False)
    assert "9999" not in blob
    assert "force" not in blob
    assert "conceal_damage" not in blob
    summary = projection["timeline_entry"]["gm_response"]
    assert "Arden hits Goblin" in summary
    assert "7 slashing damage" in summary


def test_companion_facts_use_the_companions_display_name():
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-combat-narration-companion", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Arden",
        "character_sheet": {"ruleset_character": {"resources": {"hp": 12}}},
    }
    ruleset_runtime.replace_state(instance, {
        "combat": {
            "status": "ended", "outcome": "victory", "round": 2,
            "enemies": {"goblin-1": {"name": "Goblin", "hp": 0}},
        },
        "party": {"companions": {
            "mira": {"id": "mira", "name": "Mira", "active": True},
        }},
    })
    start_batch = {"batch_id": "b0", "intent_type": "combat.start", "events": []}
    ended_batch = {
        "batch_id": "b1", "intent_id": "i1", "intent_type": "attack",
        "events": [
            {"type": "intent.submitted", "submitted_by": "gm", "actor_id": "companion:mira"},
            {
                "type": "check.resolved", "kind": "attack", "actor_id": "companion:mira",
                "target_id": "enemy:goblin-1", "success": True, "critical": False,
            },
            {
                "type": "resource.changed", "resource": "hp", "target_id": "enemy:goblin-1",
                "delta": -7, "amount": 7, "damage_type": "slashing",
            },
            {"type": "dnd2024.combat.ended", "reason": "victory"},
        ],
    }
    ruleset_runtime.replace_event_ledger(instance, [start_batch, ended_batch])

    projection = runtime.combat_narrative_projection(instance, ended_batch, "en")

    assert projection is not None
    summary = projection["timeline_entry"]["gm_response"]
    assert "Mira hits Goblin" in summary
    assert "companion:" not in summary


# ---------------------------------------------------------------- 6/7. completion hint (v2)

def _install_v2_adventure(tmp_path: Path) -> AdventureResolver:
    graph = {
        "id": "g3_quest",
        "format": "diceframe:adventure-graph-v2",
        "chapters": [{"id": "ch1", "name": "Chapter"}],
        "nodes": [{
            "id": "arena", "type": "encounter", "chapter_id": "ch1",
            "encounter_ref": "encounter_profile:cellar_pack",
            "transitions": [], "on_complete": [],
        }],
        "objectives": [],
        "milestones": [],
        "start_node_ids": ["arena"],
    }
    package = tmp_path / "adventures" / "g3_quest"
    files = {
        "manifest.json": json.dumps({
            "schema_version": 1, "adventure_id": "user:g3_quest", "version": "1.0.0",
            "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
            "recommended_world_id": "greymoor",
            "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
            "default_locale": "zh-CN", "supported_locales": ["zh-CN"],
        }, ensure_ascii=False).encode("utf-8"),
        "adventure.json": json.dumps({
            "schema_version": 1, "kind": "adventure", "id": "g3_quest",
            "source_ref": "diceframe-test:g3-quest",
            "recommended_world_id": "greymoor", "automation_level": "guided", **graph,
        }, ensure_ascii=False).encode("utf-8"),
        "locales/zh-CN/adventure.json": json.dumps({
            "locale_schema_version": 1, "locale": "zh-CN",
            "target": {"kind": "adventure", "id": "g3_quest"},
            "fields": {"tutorial": {"name": "G3 冒险", "summary": "测试用。"}},
        }, ensure_ascii=False).encode("utf-8"),
    }
    for name, payload in files.items():
        target = package / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    return AdventureResolver.single_directory(tmp_path / "adventures", source_kind="user")


def _v2_table(tmp_path: Path):
    resolver = _install_v2_adventure(tmp_path)
    runtime = Dnd2024Runtime()
    runtime.set_adventure_resolver(resolver)
    runtime.set_module_content_sources(lambda _instance: [(
        "module:test-module",
        {
            "monster": {
                "clockwork_rat": {
                    "kind": "monster", "profile_id": "clockwork_rat", "name": "Clockwork Rat",
                    "source_ref": "module:test-module", "hp": 11, "armor_class": 13, "speed": 30,
                    "abilities": {"str": 6, "dex": 14, "con": 10, "int": 3, "wis": 10, "cha": 3},
                    "attacks": [{"id": "bite", "damage": "1d4+1", "attack_bonus": 4}],
                },
            },
            "encounter_profile": {
                "cellar_pack": {
                    "kind": "encounter_profile", "encounter_id": "cellar_pack",
                    "name": "Cellar Pack", "source_ref": "module:test-module",
                    "difficulty": "standard",
                    "enemies": [{
                        "ref": {
                            "source": "module:test-module", "kind": "monster", "id": "clockwork_rat",
                        },
                        "count": 2,
                    }],
                },
            },
        },
    )])
    instance = GameInstance(
        game_key=("test", "dnd2024-combat-narration-v2", "bot"),
        world_id="greymoor", rule_id="dnd2024_srd", language="zh-CN", gm_uid="gm",
    )
    binding = resolver.resolve_with_source("user:g3_quest", "zh-CN").binding("greymoor")
    assert instance.bind_adventure(binding) is True
    sheet = _sheet(runtime, "zh-CN")
    instance.players["gm"] = {"character_name": "阿登", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    instance.state = GameState.ACTIVE_ACTION
    runtime.initialize_new_run(instance, preserve_characters=True)
    adventure_runtime.initialize_adventure_run(
        adventure_runtime.AdventureRuntimeDependencies(
            resolve_binding=lambda inst: resolver.resolve_binding(inst.adventure_binding, "zh-CN"),
            materialize_world_seed=adventure_materialization.materialize_world_seed,
        ),
        instance,
    )
    return runtime, instance, resolver


def _apply_v2(runtime: Dnd2024Runtime, instance, intent: dict, rolls: list[int]):
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    resolved = runtime.resolve_intent(
        instance, {"expected_version": version, **intent}, _Rolls(rolls),
    )
    assert resolved["ok"] is True, resolved
    applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    if applied.get("applied"):
        combat_narration_service.project_applied_batch(runtime, instance, resolved["event_batch"])
    return resolved["event_batch"]


def _fight_v2_to_victory(runtime: Dnd2024Runtime, instance) -> None:
    campaign = runtime.gameplay_view(instance, "gm", True)["campaign"]
    access = runtime._encounter_access(instance, campaign)
    _apply_v2(runtime, instance, {
        "intent_id": "v2-start", "type": "combat.start", "submitted_by": "gm",
        "encounter_preset_id": "cellar_pack",
        "encounter_instance_id": access.encounter_instance_id,
    }, [20, 1, 1])
    counter = 0
    for _ in range(20):
        combat = ruleset_runtime.state(instance).get("combat") or {}
        if combat.get("status") != "active":
            break
        slots = combat.get("turn_slots") or []
        index = int(combat.get("turn_index") or 0)
        actor = slots[index]["actor_id"] if slots and index < len(slots) else combat["initiative"][index]
        if actor == "player:gm":
            economy = combat.get("economy") or {}
            alive = [
                key for key, value in (combat.get("enemies") or {}).items()
                if (value.get("hp") or 0) > 0
            ]
            if not alive:
                break
            target = alive[0]
            positions = combat.get("positions") or {}
            gm_pos = int(positions.get("player:gm", 0) or 0)
            enemy_pos = int(positions.get(f"enemy:{target}", 0) or 0)
            if abs(gm_pos - enemy_pos) > 5 and int(economy.get("movement") or 0) >= abs(gm_pos - enemy_pos):
                counter += 1
                _apply_v2(runtime, instance, {
                    "intent_id": f"v2-move-{counter}", "type": "move", "submitted_by": "gm",
                    "actor_id": "player:gm", "distance": enemy_pos - gm_pos,
                }, [])
                combat = ruleset_runtime.state(instance).get("combat") or {}
                economy = combat.get("economy") or {}
            if int(economy.get("action") or 0) > 0:
                counter += 1
                _apply_v2(runtime, instance, {
                    "intent_id": f"v2-attack-{counter}", "type": "attack", "submitted_by": "gm",
                    "actor_id": "player:gm", "target_id": f"enemy:{target}",
                    "weapon_ref": _PLAYER_WEAPON,
                }, [20, 6, 6, 6, 6])
            else:
                counter += 1
                _apply_v2(runtime, instance, {
                    "intent_id": f"v2-end-{counter}", "type": "end_turn", "submitted_by": "gm",
                    "actor_id": "player:gm",
                }, [])
        else:
            intent = runtime.next_automatic_intent(instance)
            assert intent is not None
            _apply_v2(runtime, instance, intent, [])
    combat = ruleset_runtime.state(instance).get("combat") or {}
    assert combat.get("status") == "ended"
    assert combat.get("outcome") == "victory"


def test_victory_with_matching_v2_encounter_records_completion_suggestion(tmp_path):
    runtime, instance, _resolver = _v2_table(tmp_path)
    _fight_v2_to_victory(runtime, instance)

    suggestions = adventure_runtime_state.progress(instance).get("completion_suggestions") or []
    assert len(suggestions) == 1
    row = suggestions[0]
    assert row["node_id"] == "arena"
    assert row["reason"] and len(row["reason"]) <= 500
    assert row["evidence_rounds"] == [instance.log[-1]["round"]]
    # Advisory only: the node stays active until the existing confirm flow runs.
    assert "arena" in adventure_runtime_state.progress(instance)["active_nodes"]
    assert len(combat_narrative.pending_events(instance)) == 1


def test_completion_suggestion_boundaries(tmp_path):
    runtime, instance, _resolver = _v2_table(tmp_path)
    ended_batch = {
        "batch_id": "b-end", "intent_id": "end-attack", "intent_type": "attack",
        "events": [
            {"type": "intent.submitted", "submitted_by": "gm", "actor_id": "player:gm"},
            {
                "type": "check.resolved", "kind": "attack", "actor_id": "player:gm",
                "target_id": "enemy:rat_1", "success": True, "critical": False,
            },
            {
                "type": "resource.changed", "resource": "hp", "target_id": "enemy:rat_1",
                "delta": -12, "amount": 12, "damage_type": "slashing",
            },
            {"type": "dnd2024.combat.ended", "reason": "victory"},
        ],
    }
    start_batch = {
        "batch_id": "b0", "intent_type": "combat.start",
        "events": [{"type": "intent.submitted", "submitted_by": "gm", "actor_id": "player:gm"}],
    }
    ruleset_runtime.replace_event_ledger(instance, [start_batch, ended_batch])
    state = ruleset_runtime.state(instance)
    progress = adventure_runtime_state.progress(instance)

    def _project(*, outcome="victory", encounter_id="adventure:g3_quest:arena",
                 active=None, ignored=None, binding="keep"):
        saved_binding = instance.adventure_binding
        saved_active = deepcopy(progress.get("active_nodes"))
        saved_ignored = deepcopy(progress.get("ignored_completion_nodes"))
        try:
            state["combat"] = {
                "status": "ended", "outcome": outcome, "round": 2,
                "encounter_instance_id": encounter_id,
                "enemies": {"rat_1": {"name": "Rat", "hp": 0}},
            }
            progress["active_nodes"] = active if active is not None else ["arena"]
            if ignored is None:
                progress.pop("ignored_completion_nodes", None)
            else:
                progress["ignored_completion_nodes"] = ignored
            if binding is None:
                instance.adventure_binding = None
            return runtime.combat_narrative_projection(instance, ended_batch, "zh-CN")
        finally:
            instance.adventure_binding = saved_binding
            progress["active_nodes"] = saved_active
            if saved_ignored is None:
                progress.pop("ignored_completion_nodes", None)
            else:
                progress["ignored_completion_nodes"] = saved_ignored

    baseline = _project()
    assert baseline is not None and baseline["completion"]["node_id"] == "arena"

    for kwargs in (
        {"outcome": "party_defeated"},
        {"encounter_id": "adventure:g3_quest:other"},
        {"active": ["other"]},
        {"ignored": ["arena"]},
        {"binding": None},
    ):
        projection = _project(**kwargs)
        assert projection is not None, kwargs
        assert "completion" not in projection, kwargs


# ---------------------------------------------------------------- 8. rollback

@pytest.mark.asyncio
async def test_failed_commit_rolls_back_ending_entry_handoff_and_suggestion(tmp_path):
    runtime, instance, resolver = _v2_table(tmp_path)
    pool: list[int] = []
    saved: list[dict] = []
    flags = {"fail_save": False}

    async def save(target):
        if flags["fail_save"]:
            raise OSError("save unavailable")
        saved.append(deepcopy(target.to_dict()))

    deps = RulesetGameplayDependencies(
        get_instance=lambda _key: instance,
        parse_game_key=lambda _key: instance.game_key,
        load_rule_for_game=lambda _inst: SimpleNamespace(
            rule_id="dnd2024_srd",
            template={"runtime": {
                "id": runtime.runtime_id, "minimum_version": runtime.runtime_version,
            }},
        ),
        ruleset_registry=RulesetRuntimeRegistry([runtime]),
        resolve_adventure_binding=lambda adventure_id, _runtime, world_id, language, *_: (
            resolver.resolve_with_source(adventure_id, language or "zh-CN").binding(world_id)
        ),
        save_instance=save,
        apply_memory_delta=None,
        seat_runtime=None,
        rng_factory=lambda: _PoolRng(pool),
    )

    async def submit(body: dict, rolls: list[int] | tuple[int, ...] = ()):
        pool.extend(rolls)
        version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
        return await submit_intent(
            deps, "game", "gm", True, {"expected_version": version, **body},
        )

    campaign = runtime.gameplay_view(instance, "gm", True)["campaign"]
    access = runtime._encounter_access(instance, campaign)
    started = await submit({
        "type": "combat.start", "intent_id": "v2-start", "encounter_preset_id": "cellar_pack",
        "encounter_instance_id": access.encounter_instance_id,
    }, rolls=[20, 1, 1])
    assert started["ok"] is True, started
    moved = await submit({
        "type": "move", "intent_id": "v2-move", "actor_id": "player:gm", "distance": 30,
    })
    assert moved["ok"] is True, moved
    killed = await submit({
        "type": "attack", "intent_id": "v2-attack-1", "actor_id": "player:gm",
        "target_id": "enemy:clockwork_rat_1", "weapon_ref": _PLAYER_WEAPON,
    }, rolls=[20, 6, 6, 6, 6])
    assert killed["ok"] is True, killed
    passed = await submit({
        "type": "end_turn", "intent_id": "v2-end-1", "actor_id": "player:gm",
    })
    assert passed["ok"] is True, passed
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["status"] == "active" and combat["round"] == 2
    before = deepcopy(instance.to_dict())

    flags["fail_save"] = True
    with pytest.raises(OSError):
        await submit({
            "type": "attack", "intent_id": "v2-ending", "actor_id": "player:gm",
            "target_id": "enemy:clockwork_rat_2", "weapon_ref": _PLAYER_WEAPON,
        }, rolls=[20, 6, 6, 6, 6])

    assert instance.to_dict() == before
    assert combat_narrative.pending_events(instance) == []
    assert adventure_runtime_state.progress(instance).get("completion_suggestions") in (None, [])

    flags["fail_save"] = False
    retried = await submit({
        "type": "attack", "intent_id": "v2-ending", "actor_id": "player:gm",
        "target_id": "enemy:clockwork_rat_2", "weapon_ref": _PLAYER_WEAPON,
    }, rolls=[20, 6, 6, 6, 6])
    assert retried["ok"] is True, retried
    assert ruleset_runtime.state(instance)["combat"]["status"] == "ended"
    assert len(combat_narrative.pending_events(instance)) == 1
    suggestions = adventure_runtime_state.progress(instance).get("completion_suggestions") or []
    assert len(suggestions) == 1 and suggestions[0]["node_id"] == "arena"


# ---------------------------------------------------------------- 9. legacy runtimes

class _LegacyOnlyRuntime:
    def is_public_story_milestone(self, batch: dict) -> bool:
        return True

    def public_timeline_projection(self, batch: dict, locale: str) -> dict[str, str]:
        return {"action_text": "Legacy action", "gm_response": "Legacy narration"}


class _RaisingNarrativeRuntime(_LegacyOnlyRuntime):
    def combat_narrative_projection(self, instance, batch, locale):
        raise RuntimeError("projection exploded")


def test_non_protocol_runtime_and_projection_failure_keep_the_legacy_milestone():
    table = _table()
    instance = table.instance
    ended_batch = {
        "batch_id": "b1", "intent_id": "i1", "intent_type": "attack",
        "events": [{"type": "dnd2024.combat.ended", "reason": "victory"}],
    }

    legacy = _LegacyOnlyRuntime()
    assert not isinstance(legacy, CombatNarrativeRuntime)
    combat_narration_service.project_applied_batch(legacy, instance, ended_batch)
    assert combat_narrative.pending_events(instance) == []
    assert instance.log[-1]["actions"][0]["text"] == "Legacy action"
    assert instance.log[-1]["gm_response"] == "Legacy narration"

    raising = _RaisingNarrativeRuntime()
    assert isinstance(raising, CombatNarrativeRuntime)
    combat_narration_service.project_applied_batch(raising, instance, ended_batch)
    assert combat_narrative.pending_events(instance) == []
    assert len(instance.log) == 2
    assert instance.log[-1]["actions"][0]["text"] == "Legacy action"
    assert instance.log[-1]["gm_response"] == "Legacy narration"
