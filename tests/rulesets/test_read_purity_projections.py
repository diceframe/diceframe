"""Mandatory regression tests: pure read projections & queries never mutate live state."""

from __future__ import annotations

from copy import deepcopy
from typing import Any
import pytest

from src.engine.game_instance import GameInstance
from src.engine.module_state import ModuleStateError
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024 import advancement_access
from src.rulesets.dnd2024.runtime import Dnd2024Runtime, project_combat_view
from src.rulesets.dnd2024.combat.engine import CombatIntentError
from src.rulesets.dnd2024.campaign.engine import CampaignIntentError
from src.rulesets.dnd2024.exploration.engine import ExplorationIntentError


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict[str, Any]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _create_bound_game() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "read-purity", "game1"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    sheet_gm = _character(runtime, "stalwart_guardian", "Arden")
    sheet_p1 = _character(runtime, "curious_arcanist", "Mira")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet_gm}
    instance.players["p1"] = {"character_name": "Mira", "character_sheet": sheet_p1}
    assert instance.bind_ruleset_runtime(sheet_gm["rule_binding"])
    return runtime, instance


def _assert_live_state_unmutated(
    instance: GameInstance,
    before_modules: dict[str, Any],
    before_state: dict[str, Any],
    before_ledger: list[dict[str, Any]],
    before_dict: dict[str, Any],
) -> None:
    current_modules = deepcopy(instance.modules)
    current_state = deepcopy(ruleset_runtime.state(instance)) if "ruleset_runtime" in instance.modules else {}
    current_ledger = deepcopy(ruleset_runtime.event_ledger(instance)) if "ruleset_runtime" in instance.modules else []
    current_dict = deepcopy(instance.to_dict())

    assert current_modules == before_modules, "instance.modules was mutated by read query!"
    assert current_state == before_state, "ruleset_runtime.state was mutated by read query!"
    assert current_ledger == before_ledger, "ruleset_runtime.event_ledger was mutated by read query!"
    assert current_dict == before_dict, "instance.to_dict() was mutated by read query!"


def test_pure_read_projections_on_fresh_current_state():
    runtime, instance = _create_bound_game()

    before_modules = deepcopy(instance.modules)
    before_state = deepcopy(ruleset_runtime.state(instance))
    before_ledger = deepcopy(ruleset_runtime.event_ledger(instance))
    before_dict = deepcopy(instance.to_dict())

    campaign_engine = runtime._campaign_engine(instance, "en")
    access = runtime._encounter_access(instance, campaign_engine.gameplay_view(instance))
    combat_engine = runtime._combat_engine(instance, access, "en")
    exploration_engine = runtime._exploration_engine("en")

    # Call read projections & queries repeatedly
    for _ in range(3):
        # 1. runtime.gameplay_view (both GM and player)
        gm_view = runtime.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
        assert isinstance(gm_view, dict)
        p1_view = runtime.gameplay_view(instance, viewer_id="p1", viewer_is_gm=False)
        assert isinstance(p1_view, dict)

        # 2. runtime.available_intents
        gm_intents = runtime.available_intents(instance, "gm")
        assert isinstance(gm_intents, list)
        p1_intents = runtime.available_intents(instance, "player:p1")
        assert isinstance(p1_intents, list)

        # 3. AI context & query helpers
        llm_view = runtime.build_llm_view(instance)
        assert isinstance(llm_view, dict)
        proposal = runtime.director_proposal(instance)
        assert isinstance(proposal, dict)
        combat_view = project_combat_view(instance)
        assert combat_view is None or isinstance(combat_view, dict)
        auto_intent = runtime.next_automatic_intent(instance)
        hosted_context = runtime.hosted_intent_context(instance, "p1")
        scene_ctx_gm = runtime.scene_objective_context(instance, viewer_is_gm=True)
        scene_ctx_player = runtime.scene_objective_context(instance, viewer_is_gm=False)

        # 4. Engine-level gameplay_view & available_intents
        assert isinstance(combat_engine.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True), dict)
        assert isinstance(combat_engine.gameplay_view(instance, viewer_id="p1", viewer_is_gm=False), dict)
        assert isinstance(combat_engine.available_intents(instance, "player:p1"), list)

        assert isinstance(campaign_engine.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True), dict)
        assert isinstance(campaign_engine.gameplay_view(instance, viewer_id="p1", viewer_is_gm=False), dict)
        assert isinstance(campaign_engine.available_intents(instance, "player:p1"), list)

        assert isinstance(exploration_engine.available_intents(instance, "player:p1"), list)

        # Verify zero live mutation after every iteration
        _assert_live_state_unmutated(instance, before_modules, before_state, before_ledger, before_dict)


def test_pure_read_projections_on_incomplete_legacy_state():
    """State missing campaign, combat, party, or character ruleset_character must not be mutated on read."""
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "read-purity", "incomplete"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    # Minimal player sheets without ruleset_character
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": {"hp": 10}}
    instance.players["p1"] = {"character_name": "Mira", "character_sheet": {"hp": 8}}

    # Module state has minimal ruleset_runtime with empty state (missing campaign, combat, party)
    instance.modules["ruleset_runtime"] = {
        "schema_version": 1,
        "binding": {"id": "core:dnd2024", "version": 1, "state_schema_version": 1},
        "state": {"state_schema_version": 1},
        "event_ledger": [],
    }

    before_modules = deepcopy(instance.modules)
    before_state = deepcopy(ruleset_runtime.state(instance))
    before_ledger = deepcopy(ruleset_runtime.event_ledger(instance))
    before_dict = deepcopy(instance.to_dict())

    campaign_engine = runtime._campaign_engine(instance, "en")
    combat_engine = runtime._combat_engine(instance, None, "en")
    exploration_engine = runtime._exploration_engine("en")

    for _ in range(3):
        # 1. runtime.gameplay_view
        view = runtime.gameplay_view(instance, viewer_id="p1", viewer_is_gm=False)
        assert isinstance(view, dict)
        assert "campaign" in view
        assert "combat" in view

        # 2. runtime.available_intents
        intents = runtime.available_intents(instance, "player:p1")
        assert isinstance(intents, list)

        # 3. AI context & query helpers
        llm_view = runtime.build_llm_view(instance)
        assert isinstance(llm_view, dict)
        proposal = runtime.director_proposal(instance)
        assert isinstance(proposal, dict)
        combat_view = project_combat_view(instance)
        assert combat_view is None or isinstance(combat_view, dict)

        # 4. Engine-level views & available_intents
        assert isinstance(combat_engine.gameplay_view(instance), dict)
        assert isinstance(combat_engine.available_intents(instance, "player:p1"), list)
        assert isinstance(campaign_engine.gameplay_view(instance), dict)
        assert isinstance(campaign_engine.available_intents(instance, "player:p1"), list)
        assert isinstance(exploration_engine.available_intents(instance, "player:p1"), list)

        # Verify live authoritative state remained 100% identical!
        _assert_live_state_unmutated(instance, before_modules, before_state, before_ledger, before_dict)
        # Ensure character sheets were NOT mutated with setdefault("ruleset_character", ...)
        assert "ruleset_character" not in instance.players["p1"]["character_sheet"]
        assert "ruleset_character" not in instance.players["gm"]["character_sheet"]
        # Ensure ruleset_state was NOT populated with live campaign/combat/party sub-dicts
        assert "campaign" not in ruleset_runtime.state(instance)
        assert "combat" not in ruleset_runtime.state(instance)
        assert "party" not in ruleset_runtime.state(instance)


def test_pure_read_projections_fail_closed_on_unknown_future_schema():
    """Future unknown schema version must fail closed and remain untouched."""
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "read-purity", "future"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    instance.players["p1"] = {"character_name": "Mira", "character_sheet": {}}

    # Case A: Unknown ruleset_state schema version
    unknown_state = {
        "state_schema_version": 99,
        "future_field": "do_not_overwrite",
        "custom_list": [1, 2, 3],
    }
    instance.modules["ruleset_runtime"] = {
        "schema_version": 1,
        "binding": {"id": "core:dnd2024", "version": 1, "state_schema_version": 1},
        "state": deepcopy(unknown_state),
        "event_ledger": [],
    }

    before_modules = deepcopy(instance.modules)
    campaign_engine = runtime._campaign_engine(instance, "en")
    combat_engine = runtime._combat_engine(instance, None, "en")
    exploration_engine = runtime._exploration_engine("en")

    # Read queries must fail closed and NOT overwrite or mutate the unknown state
    with pytest.raises(CampaignIntentError, match="unsupported D&D 2024 campaign state schema"):
        campaign_engine.gameplay_view(instance)
    with pytest.raises(CampaignIntentError, match="unsupported D&D 2024 campaign state schema"):
        campaign_engine.available_intents(instance, "player:p1")

    with pytest.raises(CombatIntentError, match="unsupported D&D 2024 combat state schema"):
        combat_engine.gameplay_view(instance)
    with pytest.raises(CombatIntentError, match="unsupported D&D 2024 combat state schema"):
        combat_engine.available_intents(instance, "player:p1")

    with pytest.raises(ExplorationIntentError, match="unsupported D&D 2024 exploration state schema"):
        exploration_engine.available_intents(instance, "player:p1")

    # Authoritative state is 100% untouched
    assert instance.modules["ruleset_runtime"]["state"] == unknown_state
    assert instance.modules == before_modules

    # Case B: Unknown ruleset_runtime module slot schema version
    unknown_slot = {
        "schema_version": 99,
        "future_slot_payload": {"alpha": 1},
    }
    instance.modules["ruleset_runtime"] = deepcopy(unknown_slot)
    before_unknown_slot = deepcopy(instance.modules)

    # An unknown *module slot* schema is a runtime-level fail-closed signal.
    # It must not be downgraded to a domain intent error, which callers treat
    # as an ordinary business rejection.
    with pytest.raises(ModuleStateError):
        campaign_engine.gameplay_view(instance)
    with pytest.raises(ModuleStateError):
        combat_engine.gameplay_view(instance)
    with pytest.raises(ModuleStateError):
        exploration_engine.available_intents(instance, "player:p1")

    # Authoritative slot is 100% untouched
    assert instance.modules["ruleset_runtime"] == unknown_slot
    assert instance.modules == before_unknown_slot


def test_private_and_gm_visibility_boundaries():
    """Verify GM-only data is strictly excluded from player projections."""
    runtime, instance = _create_bound_game()

    gm_view = runtime.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    player_view = runtime.gameplay_view(instance, viewer_id="p1", viewer_is_gm=False)

    # GM view includes encounter_presets catalog, player view strictly excludes it
    assert "encounter_presets" in gm_view
    assert "encounter_presets" not in player_view

    # Condition catalog is available to GM only
    combat_engine = runtime._combat_engine(instance, None, "en")
    gm_combat = combat_engine.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    player_combat = combat_engine.gameplay_view(instance, viewer_id="p1", viewer_is_gm=False)

    assert len(gm_combat["combat"]["condition_catalog"]) > 0
    assert len(player_combat["combat"]["condition_catalog"]) == 0


def _call_all_reads(runtime: Dnd2024Runtime, instance: Any) -> None:
    """Invoke every read entry point; domain errors are acceptable, mutation is not."""
    campaign_engine = runtime._campaign_engine(instance, "en")
    combat_engine = runtime._combat_engine(instance, None, "en")
    exploration_engine = runtime._exploration_engine("en")
    intent = {
        "intent_id": "probe", "type": "end_turn", "expected_version": 0,
        "submitted_by": "p1", "actor_id": "player:p1",
    }
    calls = [
        lambda: runtime.gameplay_view(instance, viewer_id="p1", viewer_is_gm=False),
        lambda: runtime.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True),
        lambda: runtime.available_intents(instance, "player:p1"),
        lambda: runtime.build_llm_view(instance),
        lambda: runtime.director_proposal(instance),
        lambda: project_combat_view(instance),
        lambda: runtime.next_automatic_intent(instance),
        lambda: runtime.validate_rest_context(instance, "p1", "short"),
        lambda: runtime._rules_outcome(instance, "combat_ended"),
        lambda: runtime.check_mode_policy(instance, None, "p1"),
        lambda: combat_engine.validate_intent(instance, intent),
        lambda: combat_engine.find_check_advantage_sources(instance, "p1", "perception", "player:gm"),
        lambda: combat_engine.available_intents(instance, "player:p1"),
        lambda: campaign_engine.validate_intent(instance, intent),
        lambda: exploration_engine.available_intents(instance, "player:p1"),
        lambda: advancement_access.project(instance),
    ]
    for call in calls:
        try:
            call()
        except (CombatIntentError, CampaignIntentError, ExplorationIntentError,
                ModuleStateError, ValueError, KeyError, TypeError, AttributeError):
            pass


def test_reads_without_ruleset_runtime_slot_do_not_materialize_it():
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "read-purity", "noslot"),
        world_id="default_fantasy", rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["p1"] = {"character_name": "Mira", "character_sheet": {}}
    instance.modules.pop("ruleset_runtime", None)
    before = deepcopy(instance.modules)
    for _ in range(2):
        _call_all_reads(runtime, instance)
        assert instance.modules == before
        assert "ruleset_runtime" not in instance.modules


def test_direct_queries_do_not_mutate_incomplete_state():
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "read-purity", "direct"),
        world_id="default_fantasy", rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["p1"] = {"character_name": "Mira", "character_sheet": {"hp": 8}}
    instance.modules["ruleset_runtime"] = {
        "schema_version": 1,
        "binding": {"id": "core:dnd2024", "version": 1, "state_schema_version": 1},
        "state": {"state_schema_version": 1},
        "event_ledger": [],
    }
    before_modules = deepcopy(instance.modules)
    before_dict = deepcopy(instance.to_dict())
    for _ in range(2):
        _call_all_reads(runtime, instance)
        assert instance.modules == before_modules
        assert instance.to_dict() == before_dict


@pytest.mark.parametrize("bad_version", [True, "v2", 99, 1.5])
def test_non_integer_or_bool_schema_versions_fail_closed(bad_version):
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "read-purity", "badver"),
        world_id="default_fantasy", rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["p1"] = {"character_name": "Mira", "character_sheet": {}}
    for scope in ("state", "campaign"):
        state: dict[str, Any] = {"state_schema_version": 1}
        if scope == "state":
            state["state_schema_version"] = bad_version
        else:
            state["campaign"] = {"schema_version": bad_version, "keep": "me"}
        instance.modules["ruleset_runtime"] = {
            "schema_version": 1,
            "binding": {"id": "core:dnd2024", "version": 1, "state_schema_version": 1},
            "state": deepcopy(state),
            "event_ledger": [],
        }
        before = deepcopy(instance.modules)
        campaign_engine = runtime._campaign_engine(instance, "en")
        with pytest.raises(CampaignIntentError):
            campaign_engine.gameplay_view(instance)
        with pytest.raises(CampaignIntentError):
            campaign_engine.available_intents(instance, "player:p1")
        assert campaign_engine.validate_intent(
            instance, {"intent_id": "x", "type": "session_zero.propose",
                       "expected_version": 0, "submitted_by": "p1"},
        )["ok"] is False
        if scope == "state":
            with pytest.raises(CombatIntentError):
                runtime._combat_engine(instance, None, "en").gameplay_view(instance)
            with pytest.raises(ExplorationIntentError):
                runtime._exploration_engine("en").available_intents(instance, "player:p1")
        assert instance.modules == before
