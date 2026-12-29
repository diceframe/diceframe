"""G3 in-game acceptance: offered mechanics actions surface directly in action_bar.

Uses a synthetic WAT guest compiled in-memory with wasmtime (no committed binary),
installed/enabled through real WebAPI, real GameInstance, real api.game_views and
real api.ruleset_submit_intent mechanics.action routing.
"""
from __future__ import annotations

import dataclasses
import hashlib
from io import BytesIO
import json
from pathlib import Path
from typing import Any
import zipfile

import pytest

wasmtime = pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import ruleset_runtime
from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem
from src.plugin_host.mechanics.payload import canonical_json
from src.rulesets.dnd2024.content.encounter import expand_encounter_enemies
from src.rulesets.dnd2024.mechanics_applier import current_turn_slot
from tests.test_module_install_hardening import _make_api

ROOT = Path(__file__).resolve().parents[1]
RT_ID = "core:dnd2024"
PLUGIN_ID = "g3-mech"
CONTRIB_ID = "core"
PULSE_ACTION = f"module:{PLUGIN_ID}:{CONTRIB_ID}.pulse"
SNIPE_ACTION = f"module:{PLUGIN_ID}:{CONTRIB_ID}.snipe"


def _wat_quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _guest_wasm() -> bytes:
    actions_bytes = canonical_json({
        "ok": True,
        "actions": [
            {
                "id": "pulse",
                "intent_schema": {
                    "type": "object", "properties": {}, "required": [], "additionalProperties": False,
                },
            },
            {
                "id": "snipe",
                "intent_schema": {
                    "type": "object",
                    "properties": {"target": {"type": "string"}},
                    "required": ["target"],
                    "additionalProperties": False,
                },
            },
        ],
    })
    actions_json = actions_bytes.decode("utf-8")
    resolve_bytes = canonical_json({"ok": True, "effects": [], "view": {"note": "pulse"}})
    resolve_json = resolve_bytes.decode("utf-8")
    wat = f"""
(module
  (memory (export "memory") 2)
  (data (i32.const 1024) {_wat_quote(actions_json)})
  (data (i32.const 4096) {_wat_quote(resolve_json)})
  (data (i32.const 8192) "\\"hook\\":\\"")
  (global $req_ptr (mut i32) (i32.const 0))
  (global $req_len (mut i32) (i32.const 0))
  (func (export "df_alloc") (param $size i32) (result i32)
    (i32.const 16384))
  (func $find (param $needle i32) (param $nlen i32) (result i32)
    (local $i i32) (local $j i32) (local $limit i32)
    (local.set $limit (i32.sub (global.get $req_len) (local.get $nlen)))
    (if (i32.lt_s (local.get $limit) (i32.const 0)) (then (return (i32.const -1))))
    (block $found
      (loop $outer
        (br_if $found (i32.gt_s (local.get $i) (local.get $limit)))
        (local.set $j (i32.const 0))
        (block $mismatch
          (loop $inner
            (br_if $mismatch (i32.ge_s (local.get $j) (local.get $nlen)))
            (if (i32.ne
                  (i32.load8_u (i32.add (global.get $req_ptr) (i32.add (local.get $i) (local.get $j))))
                  (i32.load8_u (i32.add (local.get $needle) (local.get $j))))
              (then (br $mismatch)))
            (local.set $j (i32.add (local.get $j) (i32.const 1)))
            (br $inner)))
        (if (i32.eq (local.get $j) (local.get $nlen))
          (then (return (local.get $i))))
        (local.set $i (i32.add (local.get $i) (i32.const 1)))
        (br $outer)))
    (i32.const -1))
  (func (export "df_dispatch") (param $ptr i32) (param $len i32) (result i64)
    (local $offset i32) (local $hook i32)
    (global.set $req_ptr (local.get $ptr))
    (global.set $req_len (local.get $len))
    (local.set $offset (call $find (i32.const 8192) (i32.const 8)))
    (if (i32.lt_s (local.get $offset) (i32.const 0))
      (then (return (i64.const 0))))
    (local.set $hook
      (i32.load8_u (i32.add (local.get $ptr) (i32.add (local.get $offset) (i32.const 8)))))
    (if (i32.eq (local.get $hook) (i32.const 97))
      (then (return (i64.or (i64.shl (i64.const 1024) (i64.const 32)) (i64.const {len(actions_json.encode("utf-8"))})))))
    (if (i32.eq (local.get $hook) (i32.const 114))
      (then (return (i64.or (i64.shl (i64.const 4096) (i64.const 32)) (i64.const {len(resolve_json.encode("utf-8"))})))))
    (i64.const 0))
  (func (export "df_free") (param $ptr i32) (param $len i32))
)
"""
    return bytes(wasmtime.wat2wasm(wat))


def _mech_pack() -> bytes:
    wasm = _guest_wasm()
    manifest = {
        "schema_version": 1, "id": PLUGIN_ID, "name": "G3 Mechanics Only", "version": "1.0.0",
        "plugin_type": "content-pack", "config_schema": "config.schema.json",
        "permissions": ["mechanics.execute"], "default_locale": "en",
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
        "declared_contributions": [{
            "kind": "mechanics", "contribution_id": CONTRIB_ID,
            "entry": "mechanics/core.wasm",
            "sha256": "sha256:" + hashlib.sha256(wasm).hexdigest(),
            "api_version": 1, "hooks": ["available_actions", "resolve"],
            "capabilities": [], "state_schema_version": 1,
            "limits": {"fuel_per_call": 1000000, "timeout_ms": 250},
        }],
    }
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{PLUGIN_ID}/plugin.json", json.dumps(manifest).encode("utf-8"))
        zf.writestr(
            f"{PLUGIN_ID}/config.schema.json",
            json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}).encode("utf-8"),
        )
        zf.writestr(f"{PLUGIN_ID}/mechanics/core.wasm", wasm)
    return buf.getvalue()


async def _install_enabled(api: Any) -> None:
    payload = _mech_pack()
    pv = api.preview_module_import(payload)
    assert pv["blockers"] == [], pv["blockers"]
    res = await api.import_module(payload)
    assert res.get("ok", True) is not False, res
    en = await api.update_plugin_config(PLUGIN_ID, {"enabled": True, "confirm_sandbox": True})
    assert en.get("ok") is True, en


def _make_game(api: Any, game_key: tuple[str, str, str]) -> GameInstance:
    dnd_rt = api._ruleset_registry.get(RT_ID)
    rule = RuleSystem(RuleBundleLoader().load_rule(ROOT / "templates" / "rules", "dnd2024_srd", "en"))
    api._ruleset_gameplay_dependencies = dataclasses.replace(
        api._ruleset_gameplay_dependencies, load_rule_for_game=lambda inst: rule,
    )
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    sheet_gm = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Arden"})
    sheet_p1 = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Bryn"})
    instance = GameInstance(game_key=game_key, rule_id="dnd2024_srd", gm_uid="gm", language="en")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet_gm}
    instance.players["p1"] = {"character_name": "Bryn", "character_sheet": sheet_p1}
    assert instance.bind_ruleset_runtime(sheet_gm["rule_binding"])
    instance.state = GameState.ACTIVE_ACTION
    api._reg.register(instance)
    return instance


def _walk_nodes(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def visit(n: Any) -> None:
        if isinstance(n, dict):
            found.append(n)
            for v in n.values():
                visit(v)
        elif isinstance(n, list):
            for item in n:
                visit(item)

    visit(node)
    return found


async def _actionbar_nodes(api: Any, inst: GameInstance, requester: str, is_gm: bool) -> list[dict[str, Any]]:
    res = await api.game_views(
        "|".join(inst.game_key), requester, is_gm, surface="action_bar", language="en",
    )
    assert res.get("ok") is True, res
    return _walk_nodes(res.get("surfaces") or [])


@pytest.mark.asyncio
async def test_offered_mechanics_action_appears_without_views_contribution(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api)
        inst = _make_game(api, ("web", "g3-auto-bar", "bot"))
        nodes = await _actionbar_nodes(api, inst, "gm", True)

        buttons = [n for n in nodes if n.get("component") == "button" and isinstance(n.get("action"), dict)]
        pulse_buttons = [b for b in buttons if b["action"].get("action") == PULSE_ACTION]
        assert len(pulse_buttons) == 1, buttons
        assert pulse_buttons[0]["action"]["type"] == "mechanics.action"
        assert pulse_buttons[0]["action"].get("params") == {}

        # Required-param action must never get a fabricated params.target button.
        assert all(b["action"].get("action") != SNIPE_ACTION for b in buttons), buttons
        texts = [str(n.get("text")) for n in nodes if n.get("component") == "text"]
        assert "snipe" in texts, texts

        # target.kind is "mechanics" on the synthesized projection row.
        res = await api.game_views("|".join(inst.game_key), "gm", True, surface="action_bar", language="en")
        mech_rows = [r for r in res["surfaces"] if (r.get("target") or {}).get("kind") == "mechanics"]
        assert mech_rows, res["surfaces"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_actionbar_button_not_authorized_when_viewer_not_admitted(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api)
        inst = _make_game(api, ("web", "g3-not-admitted", "bot"))
        gk = "|".join(inst.game_key)
        dnd_rt = api._ruleset_registry.get(RT_ID)
        enemies = expand_encounter_enemies(
            dnd_rt.content_catalog(inst),
            [{"ref": "monster:baboon"}, {"ref": "monster:baboon"}],
            default_source="core:srd",
        )
        for idx, e in enumerate(enemies, start=1):
            e["id"] = f"g3_baboon_{idx}"
        started = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "combat.start", "intent_id": "g3-bar-start", "expected_version": 0,
            "submitted_by": "gm", "mode": "sandbox", "enemies": enemies,
            "player_positions": {"gm": 0, "p1": 5},
        })
        assert started.get("ok") is True, started

        combat = ruleset_runtime.state(inst)["combat"]
        actor_id = str(current_turn_slot(combat).get("actor_id") or "")
        # A non-GM player who does not hold the current combat turn cannot be admitted.
        if actor_id == "player:p1":
            req_id, is_gm = "gm", True  # GM cannot proxy a human-controlled player's turn
        else:
            req_id, is_gm = "p1", False  # p1 cannot act during another seat's turn

        binding = api._ruleset_gameplay_dependencies.mechanics_binding(RT_ID)
        admission = binding.admit_action(inst, requester_id="gm" if is_gm else req_id, requester_is_gm=is_gm)
        assert str(getattr(admission, "error_code", "") or ""), admission

        nodes = await _actionbar_nodes(api, inst, req_id, is_gm)
        buttons = [n for n in nodes if n.get("component") == "button"]
        assert not buttons, buttons
    finally:
        store.close()


@pytest.mark.asyncio
async def test_synthesized_button_executes_real_mechanics_intent_and_replay(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api)
        inst = _make_game(api, ("web", "g3-click-e2e", "bot"))
        gk = "|".join(inst.game_key)
        nodes = await _actionbar_nodes(api, inst, "gm", True)
        buttons = [
            n for n in nodes
            if n.get("component") == "button"
            and isinstance(n.get("action"), dict)
            and n["action"].get("action") == PULSE_ACTION
        ]
        assert len(buttons) == 1, nodes
        action = buttons[0]["action"]

        sent = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "mechanics.action", "action": action["action"],
            "action_id": "g3-pulse-click-1", "params": action.get("params", {}),
        })
        assert sent.get("ok") is True, sent

        replay = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "mechanics.action", "action": action["action"],
            "action_id": "g3-pulse-click-1", "params": action.get("params", {}),
        })
        assert replay.get("ok") is True, replay

        unoffered = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "mechanics.action", "action": f"module:{PLUGIN_ID}:{CONTRIB_ID}.unoffered",
            "action_id": "g3-unoffered-1", "params": {},
        })
        assert unoffered.get("ok") is False, unoffered
    finally:
        store.close()


def test_docs_state_dnd_only_mechanics_binding() -> None:
    cn = (ROOT / "docs/plugins/EXTENDING_CN.md").read_text(encoding="utf-8")
    en = (ROOT / "docs/plugins/EXTENDING_EN.md").read_text(encoding="utf-8")
    cn_13 = next(line for line in cn.splitlines() if line.startswith("13. "))
    en_13 = next(line for line in en.splitlines() if line.startswith("13. "))
    for text in (cn_13, en_13):
        assert "core:dnd2024" in text
        assert "action_bar" in text
