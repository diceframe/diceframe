"""End-to-end check that the official mechanics-demo pack runs in a real DND game.

Installs and enables the committed example pack through WebAPI, starts real DND
combat through the gameplay intent route, and submits the demo's ``strike``
action with a real combat enemy ref. Uses the real ``Dnd2024MechanicsBinding``
(no mock binding or fake target resolver) so a guest that hardcodes an invalid
target cannot pass.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path
import zipfile
from io import BytesIO

import pytest

pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import ruleset_runtime
from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem
from src.rulesets.dnd2024.content.encounter import expand_encounter_enemies
from src.rulesets.dnd2024.mechanics_applier import current_turn_slot
from tests.test_module_install_hardening import _make_api

ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / "plugins" / "examples" / "mechanics-demo"
ACTION = "module:mechanics-demo:demo-mechanics.strike"


def _pack_zip() -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(PACK_DIR.rglob("*")):
            if path.is_file():
                rel = str(path.relative_to(PACK_DIR)).replace("\\", "/")
                zf.writestr(f"mechanics-demo/{rel}", path.read_bytes())
    return buf.getvalue()


async def _start_dnd_game_with_combat(api: object, tmp_path: Path) -> tuple[GameInstance, str]:
    dnd_rt = api._ruleset_registry.get("core:dnd2024")
    rule = RuleSystem(RuleBundleLoader().load_rule(ROOT / "templates" / "rules", "dnd2024_srd", "en"))
    api._ruleset_gameplay_dependencies = dataclasses.replace(
        api._ruleset_gameplay_dependencies, load_rule_for_game=lambda inst: rule,
    )

    instance = GameInstance(
        game_key=("web", f"demo-e2e-{tmp_path.name[-6:]}", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    sheet_gm = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Arden"})
    sheet_p1 = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Bryn"})
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet_gm}
    instance.players["p1"] = {"character_name": "Bryn", "character_sheet": sheet_p1}
    assert instance.bind_ruleset_runtime(sheet_gm["rule_binding"])
    instance.state = GameState.ACTIVE_ACTION
    api._reg.register(instance)
    game_key = "|".join(instance.game_key)

    enemies = expand_encounter_enemies(
        dnd_rt.content_catalog(instance),
        [{"ref": "monster:baboon"}, {"ref": "monster:baboon"}],
        default_source="core:srd",
    )
    # Give each entry a distinct id so combat state holds two separate enemies.
    for idx, entry in enumerate(enemies, start=1):
        entry["id"] = f"demo_baboon_{idx}"
    started = await api.ruleset_submit_intent(game_key, "gm", True, {
        "type": "combat.start", "intent_id": "demo-e2e-start", "expected_version": 0,
        "submitted_by": "gm", "mode": "sandbox", "enemies": enemies,
        "player_positions": {"gm": 0, "p1": 5},
    })
    assert started.get("ok") is True, started
    assert (ruleset_runtime.state(instance).get("combat") or {}).get("status") == "active"
    return instance, game_key


@pytest.mark.asyncio
async def test_mechanics_demo_strike_deals_damage_to_chosen_enemy_and_replays_safely(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        payload = _pack_zip()
        pv = api.preview_module_import(payload)
        assert pv["blockers"] == [], pv["blockers"]
        imported = await api.import_module(payload)
        assert imported.get("ok", True) is not False, imported
        enabled = await api.update_plugin_config(
            "mechanics-demo", {"enabled": True, "confirm_sandbox": True},
        )
        assert enabled.get("ok") is True, enabled

        instance, game_key = await _start_dnd_game_with_combat(api, tmp_path)
        enemies = ruleset_runtime.state(instance)["combat"]["enemies"]
        eid1, eid2 = sorted(enemies)[:2]
        hp1_before = enemies[eid1]["hp"]
        hp2_before = enemies[eid2]["hp"]
        assert hp2_before >= 2

        # Submit on the current combat turn: human player for their own seat, GM proxy
        # for a non-player current actor. Target the SECOND enemy specifically.
        combat_state = ruleset_runtime.state(instance)["combat"]
        slot = current_turn_slot(combat_state)
        actor_id = str(slot.get("actor_id") or "")
        kind, _, raw_id = actor_id.partition(":")
        if kind == "player":
            req_id, is_gm = raw_id, False
        else:
            req_id, is_gm = "gm", True

        res = await api.ruleset_submit_intent(game_key, req_id, is_gm, {
            "type": "mechanics.action",
            "action": ACTION,
            "action_id": "demo-strike-hit",
            "params": {"target": f"enemy:{eid2}"},
        })
        assert res.get("ok") is True, res

        after = ruleset_runtime.state(instance)["combat"]["enemies"]
        assert after[eid2]["hp"] == hp2_before - 2, (hp2_before, after[eid2])
        assert after[eid1]["hp"] == hp1_before  # untouched other enemy

        # Idempotent replay with the same action_id must not apply damage twice.
        replay = await api.ruleset_submit_intent(game_key, req_id, is_gm, {
            "type": "mechanics.action",
            "action": ACTION,
            "action_id": "demo-strike-hit",
            "params": {"target": f"enemy:{eid2}"},
        })
        after_replay = ruleset_runtime.state(instance)["combat"]["enemies"]
        assert after_replay[eid2]["hp"] == hp2_before - 2
        assert replay.get("replayed") is True or replay.get("ok") is True

        # Unknown enemy target must fail closed without mutating any HP.
        bad = await api.ruleset_submit_intent(game_key, req_id, is_gm, {
            "type": "mechanics.action",
            "action": ACTION,
            "action_id": "demo-strike-bad-target",
            "params": {"target": "enemy:does_not_exist"},
        })
        assert bad.get("ok") is False, bad
        after_bad = ruleset_runtime.state(instance)["combat"]["enemies"]
        assert after_bad[eid1]["hp"] == hp1_before
        assert after_bad[eid2]["hp"] == hp2_before - 2
    finally:
        store.close()
