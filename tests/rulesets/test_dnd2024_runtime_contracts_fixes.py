"""Regression tests for PR 3: CoC7 & D&D 2024 runtime contracts, composition & LLM views."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from src.engine import module_hooks
from src.engine.game_instance import GameInstance
from src.engine.modules import legacy_combat, ruleset_runtime
from src.engine.participant_view import Viewer
from src.rulesets.dnd2024.character.authoring import runtime_mixin
from src.rulesets.dnd2024.character.item_condition import (
    clear_instance_broken,
    mark_instance_broken,
    sync_live_row_conditions,
)
from src.rulesets.dnd2024.combat.hosted_choices import hosted_intent_choices
from src.rulesets.dnd2024.content.catalog import catalog_from_sources
from src.rulesets.dnd2024.content.rewards import reward_intent_from_ref
from src.rulesets.dnd2024.mechanics_applier import apply_dnd2024_effect
from src.rulesets.dnd2024.mechanics_binding import Dnd2024MechanicsBinding
from src.rulesets.dnd2024.play import combat_narration
from src.rulesets.dnd2024.play.llm_projection import project_authority_extras
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui import content_sources
from src.webui.services import content_pack_lock
from src.webui.services.tactical_scene_ops import (
    TacticalSceneOpDependencies,
    create_quick_battle_scene,
)


# ---------- 3. N-A12: Character workbench uses _content_bundle ----------


def test_na12_workbench_routes_through_content_bundle() -> None:
    calls: list[tuple[str, Any]] = []
    real = Dnd2024Runtime()
    sentinel_inst = object()

    class SpyRuntime:
        def _content_bundle(self, locale: str = "", instance: Any = None):
            calls.append((locale, instance))
            return real.load_bundle(locale)

        def load_bundle(self, locale: str = ""):
            raise AssertionError(f"load_bundle({locale!r}) must not be called directly")

        def builder_choices(self, rule: Any, draft: dict[str, Any]):
            return real.builder_choices(rule, draft)

        def validate_character(self, rule: Any, draft: dict[str, Any]):
            return ["incomplete"]

    spy = SpyRuntime()
    res = runtime_mixin._plan(
        spy,
        {"rule_id": "dnd2024_srd"},
        {"mode": "creation", "draft": {"locale": "en"}},
        None,
        instance=sentinel_inst,
    )
    assert res["ok"] is True
    assert calls == [("en", sentinel_inst)]


# ---------- 4. N-A13: Narrative item without item_ref clears stale broken flag ----------


def test_na13_sync_live_row_conditions_clears_broken_narrative_item() -> None:
    runtime = Dnd2024Runtime()
    sheet: dict[str, Any] = {
        "inventory": [
            {"instance_id": "nar-1", "name": "Old Lantern"},
            {"instance_id": "nar-2", "name": "Fresh Rope"},
            {"instance_id": "nar-3", "name": "Cracked Seal", "broken": True},
        ],
        "ruleset_character": {"equipment": {}},
    }
    assert mark_instance_broken(sheet["ruleset_character"], "nar-1", "cracked glass") is True
    assert sync_live_row_conditions(sheet) is True
    assert sheet["inventory"][0]["broken"] is True
    assert sheet["inventory"][0]["broken_reason"] == "cracked glass"
    assert "broken" not in sheet["inventory"][1]
    # Pure narrative damage without a canonical entry stays intact on reconciliation.
    assert sheet["inventory"][2]["broken"] is True

    # Repairing through runtime clears both canonical entry and live row flags on nar-1.
    assert runtime.repair_item(sheet, "nar-1") is True
    assert "broken" not in sheet["inventory"][0]
    assert "broken_reason" not in sheet["inventory"][0]
    assert "broken" not in sheet["inventory"][1]
    assert sheet["inventory"][2]["broken"] is True

    # Direct clear + explicit cleared_instance_ids also clears narrative row flags.
    assert mark_instance_broken(sheet["ruleset_character"], "nar-2", "frayed") is True
    assert sync_live_row_conditions(sheet) is True
    assert sheet["inventory"][1]["broken"] is True
    assert clear_instance_broken(sheet["ruleset_character"], "nar-2") is True
    assert sync_live_row_conditions(sheet, cleared_instance_ids=("nar-2",)) is True
    assert "broken" not in sheet["inventory"][1]
    assert "broken_reason" not in sheet["inventory"][1]


# ---------- 5. N-A14: combat_narration._spell_label uses _content_bundle + spell_catalog ----------


def test_na14_spell_label_uses_content_bundle_and_spell_catalog() -> None:
    real = Dnd2024Runtime()
    calls: list[tuple[str, Any]] = []
    fake_inst = SimpleNamespace(language="en")

    class SpyRuntime:
        def _content_bundle(self, locale: str = "", instance: Any = None):
            calls.append((locale, instance))
            return real.load_bundle(locale)

        def load_bundle(self, locale: str = ""):
            raise AssertionError("should use _content_bundle")

    label = combat_narration._spell_label(SpyRuntime(), "spell:fireball", "en", instance=fake_inst)
    assert label == "Fireball"
    assert calls == [("en", fake_inst)]

    # Unknown spell gracefully falls back to bare ID.
    assert combat_narration._spell_label(SpyRuntime(), "spell:nonexistent_xyz", "en", instance=fake_inst) == "nonexistent_xyz"


# ---------- 6. T3-S1: Dnd2024Runtime.build_llm_view preserves off-combat systems ----------


def test_t3s1_project_authority_extras_bounds_and_omits_empty() -> None:
    assert project_authority_extras({
        "scene_facts": {"scene_id": "default", "label": "", "facts": {}},
        "adjudications": [],
        "world_effects": {"effects": [], "options": [{"id": "opt"}]},
        "communications": {"messages": [], "links": [], "party": [{"actor_id": "p1"}], "is_gm": True},
        "dead_times": [],
    }) == {}

    populated = {
        "scene_facts": {"scene_id": "s1", "label": "Tavern", "facts": {"ambient_light": {"value": "dim"}}},
        "adjudications": [{"adjudication_id": f"a{i}"} for i in range(20)],
        "world_effects": {"effects": [{"effect_id": f"e{i}"} for i in range(20)], "options": [{"id": "gm_only"}]},
        "communications": {
            "messages": [{"id": f"m{i}"} for i in range(15)],
            "links": [{"id": "l1"}],
            "planes": ["material"],
            "party": [{"actor_id": "p1"}],
        },
        "dead_times": [{"target_id": f"player:p{i}"} for i in range(20)],
    }
    extras = project_authority_extras(populated)
    assert extras["scene_facts"]["scene_id"] == "s1"
    assert len(extras["adjudications"]) == 15
    assert extras["adjudications"][-1]["adjudication_id"] == "a19"
    assert len(extras["world_effects"]["effects"]) == 15
    assert "options" not in extras["world_effects"]
    assert len(extras["communications"]["messages"]) == 10
    assert extras["communications"]["links"] == [{"id": "l1"}]
    assert extras["communications"]["planes"] == ["material"]
    assert len(extras["dead_times"]) == 15


# ---------- 7. N-A15: Dnd2024MechanicsBinding display sync & runtime injection ----------


def test_na15_mechanics_applier_syncs_display_and_uses_injected_runtime() -> None:
    inst = GameInstance(
        game_key=("test", "mech-sync", "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
        language="en",
    )
    inst.players["p1"] = {
        "character_name": "Hero",
        "character_sheet": {
            "hp": 0, "max_hp": 20, "status": "downed", "deceased": False,
            "ruleset_character": {
                "resources": {"hp": 0, "max_hp": 20, "temp_hp": 0},
                "conditions": {"unconscious": {"source": "hp_zero"}},
            },
        },
    }
    ruleset_runtime.replace_binding(inst, {"id": "core:dnd2024", "version": 1, "content_version": "test", "state_schema_version": 1})
    ruleset_runtime.replace_state(inst, {"state_schema_version": 1, "version": 0, "combat": {"status": "none"}})

    # Heal syncs display fields.
    apply_dnd2024_effect(inst, {"op": "heal", "target": {"kind": "player", "id": "p1"}, "amount": 8})
    sheet = inst.players["p1"]["character_sheet"]
    assert sheet["hp"] == 8
    assert sheet["status"] == "active"
    assert sheet["deceased"] is False

    # apply_condition("dead") & remove_condition("dead") sync deceased + status.
    apply_dnd2024_effect(inst, {"op": "apply_condition", "target": {"kind": "player", "id": "p1"}, "condition": "dead"})
    assert sheet["deceased"] is True
    assert sheet["status"] == "dead"
    apply_dnd2024_effect(inst, {"op": "remove_condition", "target": {"kind": "player", "id": "p1"}, "condition": "dead"})
    assert sheet["deceased"] is False
    assert sheet["status"] == "active"

    # Injected runtime is used by deal_damage.
    used: list[str] = []

    class FakeCombatEngine:
        def read_state(self, _inst):
            return {"version": 0, "combat": {"status": "none"}}

        def _actor_view(self, _inst, _combat, _tid):
            return {}

        def _resist_damage(self, _target, amount, _dtype):
            return amount, None

    class FakeRuntime:
        def _combat_engine(self, _inst, locale=""):
            used.append("combat_engine")
            return FakeCombatEngine()

        def apply_event_batch(self, _inst, batch):
            used.append("apply_event_batch")
            return {"applied": True}

    binding = Dnd2024MechanicsBinding(runtime=FakeRuntime())
    binding.effect_applier()(inst, {"op": "deal_damage", "target": {"kind": "player", "id": "p1"}, "amount": 3})
    assert used == ["combat_engine", "apply_event_batch"]


# ---------- 8. N-A16: Generic combat_roster hook & quick battle tokens ----------


@pytest.mark.asyncio
async def test_na16_quick_battle_uses_combat_roster_for_dnd() -> None:
    dnd_inst = GameInstance(
        game_key=("web", "dnd-qb", "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
        language="en",
    )
    dnd_inst.players["gm-1"] = {"character_name": "Paladin"}
    ruleset_runtime.replace_binding(dnd_inst, {"id": "core:dnd2024", "version": 1, "content_version": "t", "state_schema_version": 1})
    ruleset_runtime.replace_state(dnd_inst, {
        "state_schema_version": 1,
        "combat": {
            "status": "active",
            "initiative": ["player:gm-1", "enemy:gob-1"],
            "turn_index": 0,
            "enemies": {
                "gob-1": {"id": "gob-1", "name": "Goblin", "hp": 7, "conditions": {}},
                "gob-dead": {"id": "gob-dead", "name": "Fallen Goblin", "hp": 0, "conditions": {"dead": {}}},
            },
        },
    })

    # legacy_combat.view stays untouched (no retired/extra enemies key).
    assert "enemies" not in legacy_combat.view(dnd_inst)
    roster = module_hooks.combat_roster(dnd_inst)
    assert [r["id"] for r in roster] == ["gob-1"]

    async def _save(_inst) -> None:
        return None

    deps = TacticalSceneOpDependencies(get_instance=lambda _k: dnd_inst, save_instance=_save)
    res = await create_quick_battle_scene(deps, "web|dnd-qb|bot", Viewer("gm", "gm-1"), name="Ambush")
    assert res["ok"] is True
    assert res["token_count"] == 2  # 1 player + 1 alive enemy
    kinds = sorted(t["actor_ref"]["kind"] for t in res["scene"]["placeables"]["tokens"].values())
    assert kinds == ["enemy", "player"]

# ---------- 9. N-A17 & T3-S5: Disabled/failed pack filtering & drift detection ----------


def test_na17_t3s5_content_sources_filter_and_lock_drift_detection(tmp_path: Path) -> None:
    adv_dir = tmp_path / "adv"
    adv_dir.mkdir()
    cat_dir = tmp_path / "cat"
    cat_dir.mkdir()

    def _rt(pid: str, *, status: str = "enabled", config: dict[str, Any] | None = None):
        return SimpleNamespace(
            manifest={"id": pid, "plugin_type": "content-pack", "version": "1.0.0"},
            status=status,
            config=config if config is not None else {},
            adventure_packages_root=adv_dir,
            adventure_package_directories=(),
            ruleset_catalogs_root=cat_dir,
            ruleset_catalog_directories=(".",),
        )

    captured: list[Any] = []
    registry = SimpleNamespace(sync_plugin_sources=lambda s: captured.extend(s))
    runtimes = [
        _rt("ok-pack", status="enabled"),
        _rt("disabled-pack", status="disabled"),
        _rt("failed-pack", status="failed"),
        _rt("cfg-off-pack", status="enabled", config={"enabled": False}),
    ]
    content_sources.sync_plugin_adventure_sources(registry, runtimes)
    assert [s.source_id for s in captured] == ["ok-pack"]

    loaded_labels: list[str] = []
    fake_source = SimpleNamespace(label="module:ok-pack", records={})
    with patch("src.rulesets.dnd2024.content.catalog.load_catalog_dir", side_effect=lambda _p, source_label="": (loaded_labels.append(source_label), fake_source)[1]):
        content_sources.load_module_catalogs(runtimes)
    assert loaded_labels == ["module:ok-pack"]

    # T3-S5: _environment_drift detects unstamped ruleset_catalogs & mechanics packs matching save_rt.
    inst = GameInstance(game_key=("test", "drift", "bot"), world_id="w1", rule_id="dnd2024_srd", gm_uid="gm-1")
    ruleset_runtime.replace_binding(inst, {"id": "core:dnd2024", "version": 1, "content_version": "t", "state_schema_version": 1})

    cat_pack = SimpleNamespace(
        manifest={"id": "new-cat-pack", "plugin_type": "content-pack", "version": "2.0.0", "ruleset_catalogs": ["catalogs"], "requires": {"rulesets": [{"id": "core:dnd2024"}]}},
        status="enabled", config={}, directory=str(tmp_path),
    )
    mech_pack = SimpleNamespace(
        manifest={"id": "new-mech-pack", "plugin_type": "content-pack", "version": "1.1.0", "declared_contributions": [{"kind": "mechanics", "target": {"scope": "ruleset", "runtime_id": "core:dnd2024"}}]},
        status="enabled", config={}, directory=str(tmp_path),
    )
    other_pack = SimpleNamespace(
        manifest={"id": "other-rt-pack", "plugin_type": "content-pack", "version": "1.0.0", "ruleset_catalogs": ["catalogs"], "requires": {"rulesets": [{"id": "coc7:advanced"}]}},
        status="enabled", config={}, directory=str(tmp_path),
    )
    with patch.object(content_pack_lock, "_service_get_runtimes", lambda: (cat_pack, mech_pack, other_pack)), \
         patch.object(content_pack_lock, "_service_default_rt", lambda: "core:dnd2024"), \
         patch.object(content_pack_lock, "_service_composition_checker", None):
        diffs = content_pack_lock._environment_drift(inst, set())
    diff_ids = {d["id"] for d in diffs}
    assert "new-cat-pack" in diff_ids
    assert "new-mech-pack" in diff_ids
    assert "other-rt-pack" not in diff_ids


# ---------- 10. N-A18 & T3-S3: Hosted grid move choices & custom reward description ----------


def test_na18_hosted_choices_emits_target_cell_in_grid_mode() -> None:
    inst = GameInstance(game_key=("test", "hosted-grid", "bot"), world_id="w1", rule_id="dnd2024_srd", gm_uid="gm-1")
    inst.players["p1"] = {"character_name": "Fighter", "control_mode": "ai"}
    ruleset_runtime.replace_binding(inst, {"id": "core:dnd2024", "version": 1, "content_version": "t", "state_schema_version": 1})
    ruleset_runtime.replace_state(inst, {
        "state_schema_version": 1,
        "version": 1,
        "combat": {
            "status": "active",
            "position_mode": "grid",
            "board": {"width": 6, "height": 6, "cell_size": 5},
            "spatial_position": {"player:p1": {"x": 1, "y": 1}},
        },
    })

    class FakeEngine:
        def next_automatic_intent(self, _inst):
            return {"intent_id": "fb", "type": "end_turn", "actor_id": "player:p1", "submitted_by": "gm-1", "expected_version": 1}

        def available_intents(self, _inst, _uid):
            return [{"type": "move", "movement_remaining": 10}]

        def validate_intent(self, _inst, candidate):
            if candidate["type"] == "move":
                return {"ok": "target_cell" in candidate and "distance" not in candidate}
            return {"ok": True}

    with patch("src.rulesets.dnd2024.combat.hosted_choices.is_ai_controlled", return_value=True):
        choices = hosted_intent_choices(FakeEngine(), inst, "p1", limit=24)
    move_choices = [c for c in choices if c["type"] == "move"]
    assert move_choices, "expected grid move intents"
    assert all("target_cell" in c and "distance" not in c for c in move_choices)


def test_t3s3_reward_intent_passes_bounded_description() -> None:
    long_desc = "A" * 700
    catalog = catalog_from_sources([
        ("module:test", {
            "item": {
                "relic_ring": {
                    "item_id": "relic_ring",
                    "name": "Relic Ring",
                    "category": "key_item",
                    "description": long_desc,
                    "source_ref": "module:test",
                },
                "plain_gem": {
                    "item_id": "plain_gem",
                    "name": "Plain Gem",
                    "category": "treasure",
                    "source_ref": "module:test",
                },
            },
        }),
    ])
    intent = reward_intent_from_ref(catalog, "item:relic_ring", default_source="module:test", recipient_uid="p1")
    assert intent["description"] == "A" * 500
    plain = reward_intent_from_ref(catalog, "item:plain_gem", default_source="module:test", recipient_uid="p1")
    assert "description" not in plain
