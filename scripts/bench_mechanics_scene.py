#!/usr/bin/env python3
"""Scene-level benchmark for the mechanics sandbox (L3c2, ABI v1 §10).

Measures hook call counts, wall-clock time and fuel for three synthetic scenes
driven through the real hook service and the dnd2024 effect binding:

* ``combat_3_rounds`` -- 4 players x 3 rounds of ``available_actions`` +
  ``resolve`` + ``on_event``;
* ``character_creation`` -- 4 characters each calling ``derive`` +
  ``available_actions``;
* ``single_turn`` -- one player: ``available_actions`` + ``resolve`` +
  ``on_event``.

The benchmark is informational (not a CI gate): wall-clock numbers vary with
the machine.  Run with the optional ``wasmtime`` dependency installed:

    python scripts/bench_mechanics_scene.py
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.engine.game_instance import GameInstance  # noqa: E402
from src.engine.game_state import GameState  # noqa: E402
from src.engine.modules import ruleset_runtime  # noqa: E402
from src.plugin_host.mechanics import (  # noqa: E402
    MechanicsCatalog,
    MechanicsHookService,
    wasmtime_available,
)
from src.plugin_host.mechanics import hooks as hooks_module  # noqa: E402
from src.plugin_host.mechanics.budget import (  # noqa: E402
    ACTION_MAX_ELAPSED_MS,
    ACTION_MAX_FUEL,
    ACTION_MAX_HOOK_CALLS,
    ROUND_MAX_ELAPSED_MS,
    ROUND_MAX_FUEL,
    ROUND_MAX_HOOK_CALLS,
    read_instance_round_usage,
    usage_to_mapping,
)
from src.plugin_host.mechanics.catalog import MechanicsSource  # noqa: E402
from src.rulesets.dnd2024.mechanics_binding import Dnd2024MechanicsBinding  # noqa: E402
from src.rulesets.dnd2024.runtime import Dnd2024Runtime  # noqa: E402

EXAMPLE_PACK = ROOT / "plugins" / "examples" / "mechanics-demo"
PLUGIN_ID = "mechanics-demo"
CONTRIB_ID = "demo-mechanics"
PACK_NS = f"module:{PLUGIN_ID}:{CONTRIB_ID}"
PLAYERS = ("hero-1", "hero-2", "hero-3", "hero-4")


@cache
def _character_sheet() -> dict[str, Any]:
    runtime = Dnd2024Runtime()
    preset = next(
        option for option in runtime.builder_choices(None, {"locale": "en"})["quick_presets"]
        if option["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Hero"})
    resources = sheet["ruleset_character"]["resources"]
    resources.update({"hp": 12, "max_hp": 12})
    resources.setdefault("class", {})["action_surge"] = {
        "current": 1, "maximum": 2, "source_ref": "class:fighter",
    }
    return sheet


def _instance(run_id: str) -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id=run_id)
    instance.state = GameState.ACTIVE_ACTION
    base_sheet = _character_sheet()
    assert instance.bind_ruleset_runtime(base_sheet["rule_binding"])
    for player_id in PLAYERS:
        sheet = copy.deepcopy(base_sheet)
        sheet["name"] = player_id
        instance.players[player_id] = {"name": player_id, "character_sheet": sheet}
    state = ruleset_runtime.state(instance)
    state["dice"] = {"seed": "d" * 64}
    state["combat"] = {
        "status": "active",
        "round": 1,
        "turn_index": 0,
        "initiative": [f"player:{hero}" for hero in PLAYERS] + ["enemy:goblin", "enemy:orc"],
        "enemies": {
            "goblin": {"hp": 60, "max_hp": 60, "temp_hp": 0, "conditions": {}},
            "orc": {"hp": 30, "max_hp": 30, "temp_hp": 0, "conditions": {}},
        },
    }
    return instance


def _service() -> MechanicsHookService:
    manifest = json.loads((EXAMPLE_PACK / "plugin.json").read_text(encoding="utf-8"))
    catalog = MechanicsCatalog.from_sources([
        MechanicsSource(plugin_id=PLUGIN_ID, directory=EXAMPLE_PACK, manifest=manifest, enabled=True),
    ])
    return MechanicsHookService(catalog)


class _Recorder:
    """Wraps the transaction runners to capture per-call hook, fuel and time."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._orig_ro = hooks_module.run_mechanics_readonly
        self._orig_action = hooks_module.run_mechanics_action

    def __enter__(self) -> "_Recorder":
        def ro(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            outcome = self._orig_ro(*args, **kwargs)
            self.calls.append({
                "hook": kwargs.get("hook", ""),
                "fuel": int(outcome.fuel_used),
                "elapsed_ms": (time.perf_counter() - started) * 1000.0,
            })
            return outcome

        def action(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            outcome = self._orig_action(*args, **kwargs)
            self.calls.append({
                "hook": kwargs.get("hook", ""),
                "fuel": int(outcome.fuel_used),
                "elapsed_ms": (time.perf_counter() - started) * 1000.0,
            })
            return outcome

        hooks_module.run_mechanics_readonly = ro
        hooks_module.run_mechanics_action = action
        return self

    def __exit__(self, *exc: object) -> None:
        hooks_module.run_mechanics_readonly = self._orig_ro
        hooks_module.run_mechanics_action = self._orig_action

    def summary(self) -> dict[str, Any]:
        by_hook: dict[str, int] = {}
        for call in self.calls:
            hook = call["hook"] or "unknown"
            by_hook[hook] = by_hook.get(hook, 0) + 1
        elapsed = [call["elapsed_ms"] for call in self.calls] or [0.0]
        fuel = [call["fuel"] for call in self.calls] or [0]
        return {
            "hook_calls": dict(sorted(by_hook.items())),
            "total_calls": len(self.calls),
            "total_fuel": sum(fuel),
            "max_call_fuel": max(fuel),
            "total_elapsed_ms": round(sum(elapsed), 3),
            "max_call_elapsed_ms": round(max(elapsed), 3),
        }


def _resolve(service: MechanicsHookService, instance: GameInstance, *,
             hero: str, action_id: str, round_index: int, binding: Dnd2024MechanicsBinding,
             target: str = "npc:goblin") -> Any:
    return service.resolve_action(
        instance,
        intent={
            "type": "mechanics.action",
            "action": f"{PACK_NS}.strike",
            "action_id": action_id,
            "params": {"target": target},
        },
        actor_ref=hero,
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(instance, actor_ref=hero),
        effect_applier=binding.effect_applier(),
        round_index=round_index,
    )


def _event(service: MechanicsHookService, instance: GameInstance, *,
           hero: str, event_id: str, round_index: int,
           binding: Dnd2024MechanicsBinding, payload: dict[str, Any]) -> Any:
    return service.dispatch_event(
        instance,
        event_id=event_id,
        event_type="damage_applied",
        payload=payload,
        actor_ref=hero,
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(instance, actor_ref=hero),
        effect_applier=binding.effect_applier(),
        round_index=round_index,
    )


def _scene_combat_3_rounds(service: MechanicsHookService, binding: Dnd2024MechanicsBinding) -> dict[str, Any]:
    instance = _instance("bench-combat")
    with _Recorder() as recorder:
        for round_index in (1, 2, 3):
            ruleset_runtime.state(instance)["combat"]["round"] = round_index
            for hero in PLAYERS:
                offered = service.available_actions(
                    instance, subject_ref=f"player:{hero}", round_index=round_index,
                )
                assert offered.diagnostics == () and offered.actions
                outcome = _resolve(
                    service, instance, hero=f"player:{hero}",
                    action_id=f"r{round_index}-{hero}", round_index=round_index,
                    binding=binding,
                )
                assert outcome.replayed is False
                event = _event(
                    service, instance, hero=f"player:{hero}",
                    event_id=f"evt-r{round_index}-{hero}", round_index=round_index,
                    binding=binding, payload={"target": "npc:goblin"},
                )
                assert event.diagnostics == () and event.outcomes
    summary = recorder.summary()
    summary["rounds"] = 3
    summary["round_usage"] = usage_to_mapping(read_instance_round_usage(instance, 3))
    return summary


def _scene_character_creation(service: MechanicsHookService) -> dict[str, Any]:
    instance = _instance("bench-creation")
    with _Recorder() as recorder:
        for hero in PLAYERS:
            derived = service.derive_overlay(instance, subject_ref=f"player:{hero}")
            assert derived.diagnostics == () and derived.derived
            offered = service.available_actions(instance, subject_ref=f"player:{hero}")
            assert offered.diagnostics == () and offered.actions
    summary = recorder.summary()
    summary["characters"] = len(PLAYERS)
    return summary


def _scene_single_turn(service: MechanicsHookService, binding: Dnd2024MechanicsBinding) -> dict[str, Any]:
    instance = _instance("bench-turn")
    hero = PLAYERS[0]
    with _Recorder() as recorder:
        offered = service.available_actions(instance, subject_ref=f"player:{hero}", round_index=1)
        assert offered.diagnostics == () and offered.actions
        outcome = _resolve(
            service, instance, hero=f"player:{hero}", action_id="turn-1", round_index=1,
            binding=binding,
        )
        assert outcome.replayed is False
        event = _event(
            service, instance, hero=f"player:{hero}", event_id="evt-turn-1", round_index=1,
            binding=binding, payload={"target": "npc:goblin"},
        )
        assert event.diagnostics == () and event.outcomes
    return recorder.summary()


def run_benchmark() -> dict[str, Any]:
    service = _service()
    binding = Dnd2024MechanicsBinding()
    return {
        "package": PLUGIN_ID,
        "scenes": {
            "combat_3_rounds": _scene_combat_3_rounds(service, binding),
            "character_creation": _scene_character_creation(service),
            "single_turn": _scene_single_turn(service, binding),
        },
        "budget_limits": {
            "action": {
                "max_calls": ACTION_MAX_HOOK_CALLS,
                "max_fuel": ACTION_MAX_FUEL,
                "max_elapsed_ms": ACTION_MAX_ELAPSED_MS,
            },
            "round": {
                "max_calls": ROUND_MAX_HOOK_CALLS,
                "max_fuel": ROUND_MAX_FUEL,
                "max_elapsed_ms": ROUND_MAX_ELAPSED_MS,
            },
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print only the JSON report")
    args = parser.parse_args(argv)
    if not wasmtime_available():
        print(
            "wasmtime is required for the scene benchmark: pip install wasmtime==51.0.0",
            file=sys.stderr,
        )
        return 2
    report = run_benchmark()
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        print(text)
    else:
        print(text)
        print("\nSummary: hook calls, total fuel, wall-clock ms per scene", file=sys.stderr)
        for name, scene in report["scenes"].items():
            print(
                f"  {name}: calls={scene['total_calls']} "
                f"fuel={scene['total_fuel']} ms={scene['total_elapsed_ms']}",
                file=sys.stderr,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
