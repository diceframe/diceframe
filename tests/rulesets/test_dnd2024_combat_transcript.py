"""G8 integration: combat transcript, AI-hosted speech, GM beats and archive dialogue."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.engine import combat_narrative
from src.engine.modules import combat_transcript, ruleset_runtime
from src.rulesets import combat_narration as combat_narration_service
from src.rulesets.dnd2024.play.combat_narration import combat_narrative_projection
from tests.rulesets.test_dnd2024_combat_narration import (
    _attack_body,
    _goblin,
    _submit,
    _table,
)
from tests.test_ai_player_combat import _setup, _start, _set_turn
from src.engine.player_control import set_control
from src.rulesets.dnd2024.combat import hosted_choices


class _FakeClient:
    def __init__(self, reply: str = "The goblin reels."):
        self.reply = reply
        self.systems: list[str] = []
        self.contexts: list[str] = []

    async def call(self, system, context, **_kwargs):
        self.systems.append(system)
        self.contexts.append(context)
        return SimpleNamespace(content=self.reply, narration="")


@pytest.mark.asyncio
async def test_human_combat_message_enters_transcript_without_touching_log_or_ledger():
    table = _table(language="zh-CN")
    instance = table.instance
    started = await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=80)],
    }, rolls=[20, 1])
    assert started["ok"] is True, started
    log_length = len(instance.log)
    ledger_length = len(ruleset_runtime.read_event_ledger(instance))
    sent = await _submit(table, {
        "type": "combat.message", "intent_id": "msg-1", "text": "我来挡住它！",
    })
    assert sent["ok"] is True, sent
    rows = combat_transcript.entries(instance)
    assert len(rows) == 1
    assert rows[0]["kind"] == "speech"
    assert rows[0]["speaker_id"] == "player:gm"
    assert rows[0]["speaker_name"] == ("阿登" if table.instance.language == "zh-CN" else "Arden")
    assert rows[0]["text"] == "我来挡住它！"
    assert len(instance.log) == log_length
    assert len(ruleset_runtime.read_event_ledger(instance)) == ledger_length + 1
    batch = ruleset_runtime.read_event_ledger(instance)[-1]
    assert [event["type"] for event in batch["events"]] == ["intent.submitted", "dnd2024.combat.message"]
    assert sent["gameplay"]["combat_transcript"][0]["text"] == "我来挡住它！"
    assert combat_narrative.pending_events(instance) == []


def test_internal_combat_message_events_never_enter_the_transcript():
    table = _table()
    batch = {
        "intent_type": "attack",
        "events": [{
            "type": "dnd2024.combat.message", "target_id": "player:gm",
            "condition": "frightened", "blocked_by_feature": "brave",
        }],
    }
    assert combat_narrative_projection(table.runtime, table.instance, batch, "en") is None
    assert combat_transcript.entries(table.instance) == []


@pytest.mark.asyncio
async def test_combat_start_resets_the_transcript_and_previous_battle_does_not_bleed():
    table = _table()
    await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=80)],
    }, rolls=[20, 1])
    combat_transcript.append_line(
        table.instance, speaker_id="player:gm", speaker_name="Arden", kind="speech", text="old battle",
    )
    combat_transcript.record_beat_call(table.instance, 1)
    started = combat_narrative_projection(
        table.runtime, table.instance,
        {"intent_type": "combat.start", "events": [{"type": "dnd2024.combat.started"}]}, "en",
    )
    assert started == {"transcript_reset": True}
    assert combat_transcript.entries(table.instance)
    batch = ruleset_runtime.read_event_ledger(table.instance)[0]
    combat_narration_service.project_applied_batch(table.runtime, table.instance, batch)
    assert combat_transcript.entries(table.instance) == []
    assert combat_transcript.beat_available(table.instance, 1)


@pytest.mark.asyncio
async def test_ending_archives_dialogue_hands_it_off_and_clears_the_transcript():
    table = _table(language="zh-CN")
    instance = table.instance
    started = await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=10)],
    }, rolls=[20, 1])
    assert started["ok"] is True
    sent = await _submit(table, {
        "type": "combat.message", "intent_id": "msg-1", "text": "为了曙光！",
    })
    assert sent["ok"] is True
    combat_transcript.append_line(
        instance, speaker_id="player:ai1", speaker_name="米拉娜", kind="ally_line",
        text="我会拖住它！", round_number=1, turn_index=0,
    )
    combat_transcript.append_line(
        instance, speaker_id="gm", speaker_name="GM", kind="gm_narration",
        text="哥布林低吼着扑来。", round_number=1, turn_index=0,
    )
    finish = await _submit(table, _attack_body("finish-1"), rolls=[15, 4, 5])
    assert finish["ok"] is True, finish
    assert ruleset_runtime.state(instance)["combat"]["status"] == "ended"
    assert combat_transcript.entries(instance) == []
    last_entry = instance.log[-1]
    gm_response = str(last_entry.get("gm_response") or "")
    assert len(gm_response) <= 800
    assert "战斗结束" in gm_response
    assert "为了曙光！" in gm_response and "我会拖住它！" in gm_response
    pending = combat_narrative.pending_events(instance)
    assert len(pending) == 1
    item = pending[0]
    assert "dialogue" in item
    assert len(item["dialogue"]) == 3
    assert item["dialogue"][0]["speaker"] == "阿登"
    assert len(item["events"]) <= 12
    assert len(json.dumps(item["events"], ensure_ascii=False)) <= 1500
    assert len(json.dumps(item["dialogue"], ensure_ascii=False)) <= 700
    block = combat_narrative.format_pending_events(instance)
    assert '"dialogue"' in block and "为了曙光！" in block


@pytest.mark.asyncio
async def test_ending_without_transcript_matches_g3_short_archive():
    table = _table(language="zh-CN")
    instance = table.instance
    started = await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=10)],
    }, rolls=[20, 1])
    assert started["ok"] is True
    finish = await _submit(table, _attack_body("finish-1"), rolls=[15, 4, 5])
    assert finish["ok"] is True
    gm_response = str(instance.log[-1].get("gm_response") or "")
    assert len(gm_response) <= 500
    item = combat_narrative.pending_events(instance)[0]
    assert "dialogue" not in item


@pytest.mark.asyncio
async def test_gm_beat_narration_is_budgeted_and_visible_in_response_and_transcript():
    table = _table()
    fake = _FakeClient()
    table.deps = replace(table.deps, resolve_llm_client=lambda: fake)
    instance = table.instance
    started = await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=80)],
    }, rolls=[20, 1])
    assert started["ok"] is True
    assert fake.contexts == []
    hit = await _submit(table, _attack_body("crit-1"), rolls=[20])
    assert hit["ok"] is True, hit
    assert len(fake.contexts) == 1
    payload = json.loads(fake.contexts[0])
    assert payload["settled_facts"] and len(json.dumps(payload, ensure_ascii=False)) <= 1200
    rows = [row for row in combat_transcript.entries(instance) if row["kind"] == "gm_narration"]
    assert len(rows) == 1 and rows[0]["text"] == "The goblin reels."
    assert rows[0]["speaker_id"] == "gm"
    assert any(row["kind"] == "gm_narration" for row in hit["gameplay"]["combat_transcript"])
    # Same round: a second beat projection must not spend another call.
    batch = ruleset_runtime.read_event_ledger(instance)[-1]
    from src.llm.combat_beat_narration import narrate_combat_beats
    again = await narrate_combat_beats(
        fake, table.runtime, instance, [batch], language="en",
    )
    assert again is None
    assert instance.modules["combat_transcript"]["beat_calls"] == 1


@pytest.mark.asyncio
async def test_gm_beat_skips_misses_and_survives_failed_calls_while_counting_the_attempt():
    table = _table()
    fake = _FakeClient()
    table.deps = replace(table.deps, resolve_llm_client=lambda: fake)
    instance = table.instance
    await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=80)],
    }, rolls=[20, 1])
    miss = await _submit(table, _attack_body("miss-1"), rolls=[1])
    assert miss["ok"] is True
    assert fake.contexts == []
    assert combat_transcript.entries(instance) == []

    failing = _FakeClient()

    async def broken(*_args, **_kwargs):
        raise TimeoutError("slow")

    failing.call = broken  # type: ignore[method-assign]
    second = _table()
    second.deps = replace(second.deps, resolve_llm_client=lambda: failing)
    second_instance = second.instance
    started = await _submit(second, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin(hp=80)],
    }, rolls=[20, 1])
    assert started["ok"] is True
    crit = await _submit(second, _attack_body("crit-2"), rolls=[20])
    assert crit["ok"] is True
    assert second_instance.modules["combat_transcript"]["beat_calls"] == 1
    assert [row for row in combat_transcript.entries(second_instance) if row["kind"] == "gm_narration"] == []


def test_hosted_context_is_perceptual_and_hides_panel_values():
    runtime, engine, instance = _setup()
    _start(engine, instance, rolls=[18, 10, 1], enemy_hp=200)
    _set_turn(engine, instance, "player:ai1")
    sheet = instance.players["ai1"]["character_sheet"]
    canonical = sheet["ruleset_character"]
    canonical.setdefault("conditions", {})["poisoned"] = {"source": "test"}
    canonical["profile"] = {"personality": "Watchful and patient.", "notes": "NOTES-SECRET"}
    instance.players["gm"]["character_sheet"]["ruleset_character"]["resources"]["hp"] = 0
    canonical_gm = instance.players["gm"]["character_sheet"]["ruleset_character"]
    canonical_gm.setdefault("conditions", {})["unconscious"] = {"source": "zero_hp"}
    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["goblin-1"]["hp"] = 2
    combat["enemies"]["goblin-1"]["max_hp"] = 200
    context = runtime.hosted_intent_context(instance, "ai1")
    assert set(context) >= {"battlefield", "ACTOR_PROFILE", "SELF_STATUS", "OTHERS", "STATUS_GLOSSARY"}
    assert "actors" not in context["battlefield"]
    assert context["ACTOR_PROFILE"] == {"personality": "Watchful and patient."}
    assert "NOTES-SECRET" not in json.dumps(context, ensure_ascii=False)
    own = context["SELF_STATUS"]
    assert own["hp"] == 12 and own["max_hp"] == 12 and own["temp_hp"] == 0
    assert own["conditions"] == ["poisoned"]
    assert own["class_resources"] == [{"id": "second_wind", "current": 2, "maximum": 2}]
    assert len(json.dumps(own, ensure_ascii=False)) <= 300
    others = {row["actor_id"]: row for row in context["OTHERS"]}
    assert others["enemy:goblin-1"]["health"] == "bloodied"
    assert others["enemy:goblin-1"].get("health_note")
    assert others["player:gm"]["health"] == "downed"
    for row in others.values():
        assert not ({"hp", "max_hp", "temp_hp", "armor_class", "speed", "class_resources", "spells", "death_saves"} & set(row))
        assert len(json.dumps(row, ensure_ascii=False)) <= 160
    assert "poisoned" in context["STATUS_GLOSSARY"]
    gloss = context["STATUS_GLOSSARY"]["poisoned"]
    assert gloss["name"] and gloss["summary"]
    assert "OTHER-SEAT-SECRET" not in json.dumps(context, ensure_ascii=False)
    assert "GM-SECRET" not in json.dumps(context, ensure_ascii=False)


def test_health_bands_and_unknown_condition_glossary_fallback():
    assert hosted_choices._health_band({"hp": 11, "max_hp": 20}) == "healthy"
    assert hosted_choices._health_band({"hp": 10, "max_hp": 20}) == "bloodied"
    assert hosted_choices._health_band({"hp": 0, "max_hp": 20}) == "downed"
    assert hosted_choices._health_band({"hp": 0, "max_hp": 20, "conditions": {"dead": {}}}) == "dead"
    assert hosted_choices._health_band({"hp": 20, "max_hp": 20, "is_dead": True}) == "dead"


@pytest.mark.asyncio
async def test_public_roll_feedback_and_team_observed_defenses_reach_the_hosted_context():
    table = _table()
    instance = table.instance
    enemy = _goblin(hp=80)
    enemy["resist_damage_types"] = ["slashing"]
    started = await _submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [enemy],
    }, rolls=[20, 1])
    assert started["ok"] is True
    hit = await _submit(table, _attack_body("atk-1"), rolls=[15, 4, 5])
    assert hit["ok"] is True, hit
    set_control(instance, "gm", "ai")
    context = table.runtime.hosted_intent_context(instance, "gm")
    feedback = context["ACTION_FEEDBACK"]
    assert feedback and feedback[0]["kind"] == "attack_result"
    assert feedback[0]["roll"] == {"d20": 15, "modifier": 5, "total": 20, "hit": True, "critical": False}
    assert feedback[0]["damage"]["defense"] == "resistance"
    assert feedback[0]["damage"]["applied"] == 6
    assert feedback[0]["damage"]["rolls"] == [4, 5]
    assert feedback[0]["target_health"] == "healthy"
    since = context["SINCE_YOUR_LAST_TURN"]
    assert any(row["kind"] == "attack_result" and row["damage"]["defense"] == "resistance" for row in since)
    known = context["KNOWN_TARGETS"]
    assert known["enemy:goblin-1"]["damage_defenses"]["slashing"] == "resistance"
    assert "fire" not in known["enemy:goblin-1"]["damage_defenses"]
    assert "save_bonus" not in known["enemy:goblin-1"] or known["enemy:goblin-1"]["save_bonus"] == {}
    feed = table.runtime.gameplay_view(instance, "gm", False)["recent_combat_events"]
    damaged = next(row for row in feed if row.get("type") == "resource.changed" and row.get("delta"))
    assert damaged["resistance"] == "statblock:resist" and damaged["resisted"] is True


def test_known_targets_only_store_observations_and_ignore_masked_or_unseen_defenses():
    records = [
        {"kind": "attack", "actor": "player:ally", "target": "enemy:orc", "damage": {
            "type": "fire", "defense": "immunity", "applied": 0}},
        {"kind": "save", "source": "player:ally", "target": "enemy:orc", "ability": "dex",
         "modifier": 3, "success": True, "damage": {"masked": True}},
        {"kind": "damage", "actor": "player:ally", "target": "enemy:troll", "masked": True,
         "damage": {"masked": True}},
        {"kind": "attack", "actor": "enemy:orc", "target": "player:ally", "damage": {
            "type": "slashing", "defense": "resistance", "applied": 2}},
    ]
    known = hosted_choices._known_targets(records, {})
    assert known == {"enemy:orc": {"damage_defenses": {"fire": "immunity"}, "save_bonus": {"dex": 3}}}
    assert hosted_choices._damage_payload({"conceal_damage": True, "delta": -9, "rolls": [4, 5]}) == {"masked": True}
    assert hosted_choices._defense("statblock:vulnerable") == "vulnerability"
    assert hosted_choices._defense("statblock:immune") == "immunity"
    assert hosted_choices._defense("item_immunity:fire") == "immunity"
    assert hosted_choices._defense("statblock:resist") == "resistance"
    assert hosted_choices._defense("raging") == "resistance"
