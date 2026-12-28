"""End-to-end on_event dispatch after a real dnd2024 settlement commit (L3c1b)."""

from __future__ import annotations

import asyncio
import hashlib
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import ruleset_runtime
from src.plugin_host.mechanics import (
    MechanicsCatalog,
    MechanicsCatalogEntry,
    MechanicsHookService,
)
from src.rulesets.dnd2024.mechanics_binding import Dnd2024MechanicsBinding
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.services.ruleset_gameplay import (
    RulesetGameplayDependencies,
    submit_intent,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "mechanics"
PLUGIN = "example-pack"
CONTRIB = "core-mechanics"
_PLAYER_WEAPON = "item:greatsword"


class _PoolRng:
    def __init__(self, pool: list[int]):
        self.pool = pool

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.pool.pop(0) if self.pool else minimum
        assert minimum <= value <= maximum, (minimum, value, maximum)
        return value


def _entry() -> MechanicsCatalogEntry:
    guest = (FIXTURES / "guest_hook_event.wasm").read_bytes()
    return MechanicsCatalogEntry(
        plugin_id=PLUGIN,
        contribution_id=CONTRIB,
        version="1.0.0",
        digest="sha256:" + hashlib.sha256(guest).hexdigest(),
        hooks=("on_event",),
        capabilities=("state",),
        state_schema_version=1,
        limits={},
        directory=FIXTURES,
        entry_path=FIXTURES / "guest_hook_event.wasm",
        guest=guest,
    )


def _sheet(runtime: Dnd2024Runtime) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        (item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"),
        choices["quick_presets"][0],
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    items = sheet["ruleset_character"]["equipment"].setdefault("item_refs", [])
    if _PLAYER_WEAPON not in items:
        items.append(_PLAYER_WEAPON)
    return sheet


def _goblin() -> dict:
    return {
        "id": "goblin-1", "name": "Goblin", "hp": 10, "max_hp": 10,
        "armor_class": 8, "speed": 30, "position": 5, "initiative_modifier": 0,
        "abilities": {"str": 8, "dex": 8, "con": 8, "int": 8, "wis": 8, "cha": 8},
        "saving_throws": {},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 0,
            "damage": "1d6", "damage_type": "slashing", "range": 5,
        }],
    }


def _table():
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-mechanics-events", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    sheet = _sheet(runtime)
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    instance.state = GameState.ACTIVE_ACTION
    pool: list[int] = []
    saved: list[dict] = []

    async def save(target) -> None:
        saved.append(deepcopy(target.to_dict()))

    service = MechanicsHookService(MechanicsCatalog(entries=(_entry(),)))
    binding = Dnd2024MechanicsBinding()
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
        resolve_adventure_binding=lambda *_: {},
        save_instance=save,
        apply_memory_delta=None,
        seat_runtime=None,
        rng_factory=lambda: _PoolRng(pool),
        mechanics=service,
        mechanics_binding=lambda runtime_id: binding if runtime_id == "core:dnd2024" else None,
    )
    return SimpleNamespace(
        runtime=runtime, instance=instance, deps=deps, pool=pool, saved=saved,
    )


async def _submit(table, body: dict, rolls: list[int]) -> dict:
    table.pool.extend(rolls)
    version = int(ruleset_runtime.state(table.instance).get("version", 0) or 0)
    return await submit_intent(
        table.deps, "game", "gm", True, {"expected_version": version, **body},
    )


def test_attack_settlement_dispatches_mapped_events_to_enabled_packs() -> None:
    table = _table()
    started = asyncio.run(_submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin()],
    }, rolls=[20, 1]))
    assert started["ok"] is True, started
    ledger = ruleset_runtime.read_event_ledger(table.instance)
    start_batch = str(ledger[-1].get("batch_id") or "")
    start_slot = table.instance.modules["mechanics"][PLUGIN][CONTRIB]
    # combat.started announces the first actor as a turn_started event.
    assert start_slot["scopes"] == {"game": {"seen": 1}}
    assert any(
        key.startswith(f"on_event:{start_batch}:")
        and key.endswith(f":started:{PLUGIN}:{CONTRIB}")
        for key in start_slot["actions"]
    )
    saves_before_attack = len(table.saved)

    hit = asyncio.run(_submit(table, {
        "type": "attack", "intent_id": "attack-1", "actor_id": "player:gm",
        "target_id": "enemy:goblin-1", "weapon_ref": _PLAYER_WEAPON,
    }, rolls=[15, 4, 5]))
    assert hit["ok"] is True, hit
    ledger = ruleset_runtime.read_event_ledger(table.instance)
    batch_id = str(ledger[-1].get("batch_id") or "")
    slot = table.instance.modules["mechanics"][PLUGIN][CONTRIB]
    assert len(slot["actions"]) == 2
    assert any(key.startswith(f"on_event:{batch_id}:") for key in slot["actions"])
    assert len(table.saved) > saves_before_attack
    persisted = table.saved[-1]
    assert len(persisted["modules"]["mechanics"][PLUGIN][CONTRIB]["actions"]) == 2


def test_resume_authoritative_combat_dispatches_automatic_batches() -> None:
    from src.engine.player_control import set_control
    from src.webui.services.ruleset_gameplay import resume_authoritative_combat

    from dataclasses import replace

    class _MaxRng:
        def randint(self, minimum: int, maximum: int) -> int:
            return maximum

    table = _table()
    started = asyncio.run(_submit(table, {
        "type": "combat.start", "intent_id": "start-1", "enemies": [_goblin()],
    }, rolls=[20, 1]))
    assert started["ok"] is True, started
    table.deps = replace(table.deps, rng_factory=lambda: _MaxRng())
    set_control(table.instance, "gm", "ai")
    actions_before = set(table.instance.modules["mechanics"][PLUGIN][CONTRIB]["actions"])
    saves_before = len(table.saved)

    resumed = asyncio.run(resume_authoritative_combat(table.deps, "game", "gm"))

    assert resumed["ok"] is True, resumed
    assert resumed.get("resumed") is True, resumed
    assert len(table.saved) > saves_before
    slot = table.instance.modules["mechanics"][PLUGIN][CONTRIB]
    assert set(slot["actions"]) - actions_before, "automatic resume batches must reach on_event"
