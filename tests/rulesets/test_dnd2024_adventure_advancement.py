"""D&D 2024 milestone advancement binding end-to-end (T08)."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import pytest

from src.adventures import AdventureResolver
from src.adventures.bundle import AdventureBundleError
from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import adventure_runtime_state, ruleset_runtime, run_finale
from src.rules.rule_system import RuleSystem
from src.rulesets.dnd2024 import advancement_access
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.legacy_adapter import LegacyRulesetAdapter
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.services import adventure_runtime, ruleset_advancement
from src.webui.services.adventure_materialization import materialize_world_seed

PACKAGE_ID = "t08_dnd_quest"
ADVENTURE_ID = "user:t08_dnd_quest"
WORLD_ID = "dnd-world"
RULE_ID = "dnd2024_srd"


def _graph() -> dict[str, Any]:
    return {
        "id": PACKAGE_ID,
        "format": "diceframe:adventure-graph-v2",
        "chapters": [{"id": "ch1", "name": "Chapter 1"}],
        "nodes": [
            {
                "id": "act1", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "interlude"}],
                "on_complete": [
                    {"type": "progress_event", "kind": "milestone_reached", "id": "ms_act1"},
                ],
            },
            {
                "id": "interlude", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "finale"}],
                "on_complete": [
                    {"type": "progress_event", "kind": "milestone_reached", "id": "ms_act1"},
                ],
            },
            {
                "id": "finale", "type": "ending", "chapter_id": "ch1",
                "transitions": [],
                "on_complete": [
                    {"type": "progress_event", "kind": "milestone_reached", "id": "ms_finale"},
                ],
            },
        ],
        "objectives": [],
        "milestones": [
            {"id": "ms_act1", "name": "Act I done", "node_ids": ["act1", "interlude"]},
            {"id": "ms_finale", "name": "Finale done", "node_ids": ["finale"]},
            {"id": "ms_lore", "name": "Lore only", "node_ids": []},
        ],
        "start_node_ids": ["act1"],
    }


def _advancement_entity(rows: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "advancement_table", "id": "advancement",
        "source_ref": "test:t08-dnd", "automation_level": "deterministic",
        "milestones": rows, **extra,
    }


def _install(
    tmp_path: Path,
    rows: list[dict[str, Any]] | None,
    *,
    extra_tables: dict[str, dict[str, Any]] | None = None,
    extra_entity_keys: dict[str, Any] | None = None,
) -> AdventureResolver:
    package = tmp_path / "adventures" / PACKAGE_ID
    graph = _graph()
    files: dict[str, Any] = {
        "manifest.json": {
            "schema_version": 1, "adventure_id": ADVENTURE_ID, "version": "1.0.0",
            "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
            "recommended_world_id": WORLD_ID,
            "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
            "default_locale": "en", "supported_locales": ["en"],
        },
        "adventure.json": {
            "schema_version": 1, "kind": "adventure", "id": PACKAGE_ID,
            "source_ref": "test:t08-dnd", "automation_level": "deterministic",
            "recommended_world_id": WORLD_ID, **graph, **(extra_entity_keys or {}),
        },
        "locales/en/adventure.json": {
            "locale_schema_version": 1, "locale": "en",
            "target": {"kind": "adventure", "id": PACKAGE_ID},
            "fields": {"tutorial": {"name": "T08 DnD", "summary": "D&D milestone test"}},
        },
    }
    if rows is not None:
        files["content/advancement.json"] = _advancement_entity(rows)
    for name, table in (extra_tables or {}).items():
        files[f"content/{name}.json"] = table
    for name, payload in files.items():
        target = package / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload), encoding="utf-8")
    return AdventureResolver.single_directory(tmp_path / "adventures", source_kind="user")


def _load_bundle(resolver: AdventureResolver) -> Any:
    return resolver.resolve_binding(
        resolver.resolve_with_source(ADVENTURE_ID, "en").binding(WORLD_ID), "en",
    )


@pytest.mark.asyncio
async def test_create_game_uses_the_bound_adventure_advancement_policy(tmp_path: Path) -> None:
    from tools.df_import.smoke import _make_api

    _install(tmp_path / "templates", [{"milestone_id": "ms_act1", "target_level": 2}])
    api, _host, lorebook = _make_api(tmp_path)
    try:
        sheet = _character(Dnd2024Runtime(), "Harbor Guide")
        result = await api.create_game(
            "custom_test", rule_id=RULE_ID, solo=True, players=[{**sheet, "character_name": "Harbor Guide"}],
            custom_world=True, language="en", adventure_id=ADVENTURE_ID, adventure_source_kind="user",
            advancement_mode="xp", advancement_authority="ai_gm",
        )
        assert result.get("ok"), result
        policy = advancement_access.view(api.get_game_instance(result["game_key"]))
        assert (policy["mode"], policy["authority"]) == ("milestone", "gm")
    finally:
        lorebook.close()


def _deps(
    runtime: Dnd2024Runtime, resolver: AdventureResolver, **overrides: Any,
) -> adventure_runtime.AdventureRuntimeDependencies:
    values: dict[str, Any] = {
        "resolve_binding": lambda instance: resolver.resolve_binding(
            instance.adventure_binding, "en",
        ),
        "materialize_world_seed": materialize_world_seed,
        "milestone_hook": lambda inst: runtime.adventure_milestone_hook(inst),
    }
    values.update(overrides)
    return adventure_runtime.AdventureRuntimeDependencies(**values)


class _LiveEnv:
    def __init__(self, instance: GameInstance, runtime: Dnd2024Runtime) -> None:
        self.instance = instance
        self.runtime = runtime
        self.rule = RuleSystem({
            "rule_id": RULE_ID,
            "runtime": {"id": "core:dnd2024", "minimum_version": 1},
        })
        self.registry = RulesetRuntimeRegistry([LegacyRulesetAdapter(), runtime])
        self.saves = 0
        self.fail_save = False

        async def save(_inst: GameInstance) -> None:
            if self.fail_save:
                raise RuntimeError("simulated save failure")
            self.saves += 1

        key_str = "|".join(str(part) for part in instance.game_key)
        self.game_key = key_str
        self.deps = ruleset_advancement.LiveAdvancementDependencies(
            get_instance=lambda k: instance if tuple(str(p) for p in k) == tuple(instance.game_key) else None,
            parse_game_key=lambda s: tuple(s.split("|")),
            save_instance=save,
            load_rule_for_game=lambda _inst: self.rule,
            ruleset_registry=self.registry,
        )

    def choices_for(self, user_id: str) -> dict[str, Any]:
        preview = ruleset_advancement.preview_live(
            self.deps, self.game_key, user_id, {"choices": {"hp_method": "fixed"}},
        )
        choices: dict[str, Any] = {"hp_method": "fixed"}
        if not preview["ok"]:
            return choices
        for req in (preview.get("advancement") or {}).get("requirements") or []:
            if req.get("required") and req.get("options") and req.get("kind") == "single":
                choices[str(req["id"])] = req["options"][0]["value"]
        return choices

    async def apply_one(self, user_id: str, op_id: str) -> dict[str, Any]:
        char = self.instance.get_character_sheet(user_id)
        return await ruleset_advancement.apply_live(
            self.deps, self.game_key, user_id,
            {
                "choices": self.choices_for(user_id),
                "expected_revision": int(char.get("ruleset_revision", 0) or 0),
                "operation_id": op_id,
            },
        )


@pytest.fixture()
def dnd_runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _character(runtime: Dnd2024Runtime, name: str) -> dict[str, Any]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    return runtime.finalize_character(None, {**preset["draft"], "locale": "en", "name": name})


def _instance(resolver: AdventureResolver, runtime: Dnd2024Runtime, uids: tuple[str, ...] = ("p1",)) -> GameInstance:
    instance = GameInstance(
        game_key=("test", "t08-dnd", "bot"),
        world_id=WORLD_ID, rule_id=RULE_ID, language="en", gm_uid="gm",
    )
    binding = resolver.resolve_with_source(ADVENTURE_ID, "en").binding(WORLD_ID)
    assert instance.bind_adventure(binding) is True
    for uid in uids:
        sheet = _character(runtime, f"Hero {uid}")
        assert instance.bind_ruleset_runtime(sheet["rule_binding"])
        instance.players[uid] = {"character_name": sheet["character_name"], "character_sheet": deepcopy(sheet)}
    return instance


def _row(instance: GameInstance, uid: str) -> dict[str, Any]:
    players = advancement_access.view(instance)["players"]
    return next(row for row in players if row["user_id"] == uid)


# ---- bundle contract ---------------------------------------------------------


def test_advancement_table_bundle_loads_cleanly(tmp_path: Path, dnd_runtime: Dnd2024Runtime) -> None:
    resolver = _install(tmp_path, [{"milestone_id": "ms_act1", "target_level": 3}])
    resolution = _load_bundle(resolver)
    table = resolution.bundle.entities["advancement_table"]["advancement"]
    assert table["milestones"] == [{"milestone_id": "ms_act1", "target_level": 3}]


@pytest.mark.parametrize("rows", [
    [{"milestone_id": "ms_missing", "target_level": 3}],
    [
        {"milestone_id": "ms_act1", "target_level": 3},
        {"milestone_id": "ms_act1", "target_level": 4},
    ],
    [{"milestone_id": "ms_act1", "target_level": 0}],
    [{"milestone_id": "ms_act1", "target_level": 21}],
    [{"milestone_id": "ms_act1", "target_level": True}],
    [{"milestone_id": "ms_act1", "target_level": 3.5}],
    [{"milestone_id": "", "target_level": 3}],
    [{"milestone_id": "ms_act1"}],
    [{"milestone_id": "ms_act1", "target_level": 3, "bonus": 1}],
    [],
])
def test_advancement_table_rejects_invalid_rows(tmp_path: Path, rows: list[dict[str, Any]]) -> None:
    resolver = _install(tmp_path, rows)
    with pytest.raises(AdventureBundleError):
        _load_bundle(resolver)


def test_advancement_table_rejects_extra_entity_keys_and_duplicate_tables(tmp_path: Path) -> None:
    resolver_bad = _install(
        tmp_path / "bad", [{"milestone_id": "ms_act1", "target_level": 3}],
    )
    pkg = tmp_path / "bad" / "adventures" / PACKAGE_ID / "content"
    (pkg / "second.json").write_text(
        json.dumps(_advancement_entity(
            [{"milestone_id": "ms_finale", "target_level": 4}], id="advancement_2",
        )),
        encoding="utf-8",
    )
    with pytest.raises(AdventureBundleError):
        _load_bundle(resolver_bad)

    pkg2 = tmp_path / "bad2"
    _install(pkg2, [{"milestone_id": "ms_act1", "target_level": 3}])
    path2 = pkg2 / "adventures" / PACKAGE_ID / "content" / "advancement.json"
    payload = json.loads(path2.read_text(encoding="utf-8"))
    payload["advancement"] = {"ms_act1": 3}
    path2.write_text(json.dumps(payload), encoding="utf-8")
    resolver_extra = AdventureResolver.single_directory(pkg2 / "adventures", source_kind="user")
    with pytest.raises(AdventureBundleError):
        _load_bundle(resolver_extra)


# ---- entitlement cap semantics ----------------------------------------------


def test_grant_to_target_cap_idempotency_and_level_bounds(dnd_runtime: Dnd2024Runtime) -> None:
    instance = GameInstance(game_key=("t", "cap", "b"), gm_uid="gm")
    sheet = _character(dnd_runtime, "Cap Hero")
    instance.bind_ruleset_runtime(sheet["rule_binding"])
    instance.players["hero"] = {"character_name": "Cap Hero", "character_sheet": sheet}

    assert advancement_access.grant_to_target(instance, "hero", 3, source="ms") is True
    assert advancement_access.grant_to_target(instance, "hero", 3, source="ms") is False
    assert advancement_access.grant_to_target(instance, "hero", 2, source="ms") is False
    assert _row(instance, "hero")["target_level"] == 3
    assert advancement_access.grant_to_target(instance, "hero", 5, source="ms2") is True
    assert _row(instance, "hero")["target_level"] == 5

    advancement_access.require_entitlement(instance, "hero", 2)
    advancement_access.require_entitlement(instance, "hero", 5)
    with pytest.raises(ValueError):
        advancement_access.require_entitlement(instance, "hero", 6)

    for bad in (0, 21, True, "3"):
        with pytest.raises(ValueError):
            advancement_access.grant_to_target(instance, "hero", bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        advancement_access.grant_to_target(instance, "nobody", 2)

    build = sheet["ruleset_character"]["build"]
    build["level"] = 20
    build["class_levels"][0]["level"] = 20
    instance.set_character_sheet("hero", sheet)
    assert advancement_access.grant_to_target(instance, "hero", 20) is False
    assert advancement_access.grant_to_target(instance, "hero", 3) is False
    with pytest.raises(ValueError):
        advancement_access.grant(instance, "hero", source="gm")


# ---- real runtime hook + live choices path -----------------------------------


@pytest.mark.asyncio
async def test_milestone_cap_flows_through_choices_and_unbound_milestones_are_ignored(
    tmp_path: Path, dnd_runtime: Dnd2024Runtime,
) -> None:
    rows = [
        {"milestone_id": "ms_act1", "target_level": 3},
        {"milestone_id": "ms_finale", "target_level": 4},
    ]
    resolver = _install(tmp_path, rows)
    dnd_runtime.set_adventure_resolver(resolver)
    deps = _deps(dnd_runtime, resolver)
    instance = _instance(resolver, dnd_runtime, ("p1", "p2"))

    init = adventure_runtime.initialize_adventure_run(deps, instance)
    assert init["ok"] is True
    assert advancement_access.view(instance)["authority"] == "gm"
    assert advancement_access.view(instance)["mode"] == "milestone"

    # AI free-grant tags are muted, human GM control still works.
    assert advancement_access.apply_ai_rewards(instance, {"milestone_grants": ["all"]}) == []
    assert _row(instance, "p1")["entitled"] is False
    gm_result = advancement_access.control(instance, {"action": "grant", "user_id": "p2"})
    assert gm_result["ok"] is True
    assert _row(instance, "p2")["target_level"] == 2
    advancement_access.consume(instance, "p2", 2)
    # consume of a single-step entitlement removes it cleanly.
    assert _row(instance, "p2")["entitled"] is False

    adventure_runtime.complete_adventure_node(deps, instance, "act1")
    assert _row(instance, "p1")["target_level"] == 3
    assert _row(instance, "p2")["target_level"] == 3
    source_p1 = _row(instance, "p1")["source"]
    assert source_p1 == "adventure_milestone:ms_act1"

    history_len = len(ruleset_runtime.state(instance)["advancement"]["history"])
    # Re-lighting the same milestone on another node does not re-grant or overwrite.
    adventure_runtime.complete_adventure_node(deps, instance, "interlude")
    assert len(ruleset_runtime.state(instance)["advancement"]["history"]) == history_len
    assert _row(instance, "p1")["target_level"] == 3

    # Unbound milestone ids are ignored by the D&D listener.
    listener = dnd_runtime.adventure_milestone_hook(instance)
    listener({"kind": "milestones_reached", "milestone_ids": ["ms_lore"]})
    assert _row(instance, "p1")["target_level"] == 3

    env = _LiveEnv(instance, dnd_runtime)
    first = await env.apply_one("p1", "p1-lv2")
    assert first["ok"] is True, first
    assert first["character"]["ruleset_character"]["build"]["level"] == 2
    assert _row(instance, "p1")["entitled"] is True
    assert _row(instance, "p1")["target_level"] == 3

    dup = await env.apply_one("p1", "p1-lv2")
    assert dup["ok"] is True and dup["duplicate"] is True
    assert _row(instance, "p1")["entitled"] is True

    second = await env.apply_one("p1", "p1-lv3")
    assert second["ok"] is True, second
    assert second["character"]["ruleset_character"]["build"]["level"] == 3
    assert _row(instance, "p1")["entitled"] is False

    preview_blocked = ruleset_advancement.preview_live(
        env.deps, env.game_key, "p1", {"choices": {"hp_method": "fixed"}},
    )
    assert preview_blocked["ok"] is False
    assert preview_blocked["error_code"] == "ADVANCEMENT_NOT_GRANTED"
    # apply_live evaluates choices readiness before live entitlement (level 4
    # owes ASI choices without them), so either guard must refuse the apply.
    blocked = await env.apply_one("p1", "p1-lv4")
    assert blocked["ok"] is False
    assert blocked["error_code"] in {"ADVANCEMENT_NOT_GRANTED", "ADVANCEMENT_NOT_READY"}

    # p2's milestone entitlement survived the GM single-step grant cycle and is capped at 3.
    assert _row(instance, "p2")["entitled"] is True and _row(instance, "p2")["target_level"] == 3
    while _row(instance, "p2")["entitled"]:
        applied = await env.apply_one("p2", f"p2-auto-{len(ruleset_runtime.state(instance)['advancement']['history'])}")
        assert applied["ok"] is True, applied
    assert int(instance.get_character_sheet("p2")["ruleset_character"]["build"]["level"]) == 3


@pytest.mark.asyncio
async def test_ending_milestone_blocks_finale_until_consumed(
    tmp_path: Path, dnd_runtime: Dnd2024Runtime,
) -> None:
    resolver = _install(tmp_path, [{"milestone_id": "ms_finale", "target_level": 2}])
    dnd_runtime.set_adventure_resolver(resolver)
    deps = _deps(dnd_runtime, resolver)
    instance = _instance(resolver, dnd_runtime)

    adventure_runtime.initialize_adventure_run(deps, instance)
    # Path nodes light an unbound milestone ms_act1, which grants nothing here.
    adventure_runtime.complete_adventure_node(deps, instance, "act1")
    adventure_runtime.complete_adventure_node(deps, instance, "interlude")
    assert _row(instance, "p1")["entitled"] is False
    # Ending node lights the milestone and emits it after ending_node_id is set.
    result = adventure_runtime.complete_adventure_node(deps, instance, "finale")
    assert result["ok"] is True
    assert adventure_runtime_state.progress(instance)["ending_node_id"] == "finale"
    assert _row(instance, "p1")["entitled"] is True
    assert _row(instance, "p1")["target_level"] == 2

    instance.state = GameState.ACTIVE_ACTION
    blockers = run_finale.blockers(instance, dnd_runtime)
    assert "advancement: complete pending level choices" in blockers
    with pytest.raises(ValueError, match="advancement: complete pending level choices"):
        run_finale.prepare(instance, runtime=dnd_runtime)

    env = _LiveEnv(instance, dnd_runtime)
    applied = await env.apply_one("p1", "finale-level-up")
    assert applied["ok"] is True, applied
    assert _row(instance, "p1")["entitled"] is False

    after_blockers = run_finale.blockers(instance, dnd_runtime)
    assert "advancement: complete pending level choices" not in after_blockers
    job = run_finale.prepare(instance, runtime=dnd_runtime)
    assert job["status"] == "preparing"
    receipt = dnd_runtime.settle_finale(instance, job["id"])
    assert receipt["status"] == "audited_existing_rewards"


@pytest.mark.asyncio
async def test_bundle_without_table_leaves_authority_and_ai_tags_unchanged(
    tmp_path: Path, dnd_runtime: Dnd2024Runtime,
) -> None:
    resolver = _install(tmp_path, None)
    dnd_runtime.set_adventure_resolver(resolver)
    deps = _deps(dnd_runtime, resolver)
    instance = _instance(resolver, dnd_runtime)

    adventure_runtime.initialize_adventure_run(deps, instance)
    assert advancement_access.view(instance)["authority"] == "ai_gm"
    assert advancement_access.apply_ai_rewards(instance, {"milestone_grants": ["p1"]}) != []
    assert _row(instance, "p1")["entitled"] is True


@pytest.mark.asyncio
async def test_hook_grant_rolls_back_when_node_transaction_or_save_fails(
    tmp_path: Path, dnd_runtime: Dnd2024Runtime,
) -> None:
    resolver = _install(tmp_path, [{"milestone_id": "ms_act1", "target_level": 3}])
    dnd_runtime.set_adventure_resolver(resolver)
    instance = _instance(resolver, dnd_runtime)
    adventure_runtime.initialize_adventure_run(_deps(dnd_runtime, resolver), instance)

    real_hook = dnd_runtime.adventure_milestone_hook

    def exploding_hook(inst: Any) -> Any:
        real_listener = real_hook(inst)

        def wrapped(event: dict[str, Any]) -> None:
            real_listener(event)
            raise RuntimeError("fail after granting entitlements")

        return wrapped

    failing_deps = _deps(dnd_runtime, resolver, milestone_hook=exploding_hook)
    before_state = deepcopy(ruleset_runtime.read_state(instance))
    before_progress = deepcopy(adventure_runtime_state.progress(instance))

    with pytest.raises(RuntimeError, match="fail after granting"):
        adventure_runtime.complete_adventure_node(failing_deps, instance, "act1")
    assert ruleset_runtime.read_state(instance) == before_state
    assert adventure_runtime_state.progress(instance) == before_progress

    # Auto-completion outer save failure path uses capture/restore helper.
    before_outer = adventure_runtime.capture_completion_before_image(instance)
    ok_result = adventure_runtime.complete_adventure_node(
        _deps(dnd_runtime, resolver), instance, "act1",
    )
    assert ok_result["ok"] is True and _row(instance, "p1")["entitled"] is True
    adventure_runtime.restore_completion_before_image(instance, before_outer)
    assert ruleset_runtime.read_state(instance) == before_state
    assert adventure_runtime_state.progress(instance) == before_progress


@pytest.mark.asyncio
async def test_apply_live_save_failure_restores_partial_cap_consumption(
    tmp_path: Path, dnd_runtime: Dnd2024Runtime,
) -> None:
    resolver = _install(tmp_path, [{"milestone_id": "ms_act1", "target_level": 3}])
    dnd_runtime.set_adventure_resolver(resolver)
    deps = _deps(dnd_runtime, resolver)
    instance = _instance(resolver, dnd_runtime)
    adventure_runtime.initialize_adventure_run(deps, instance)
    adventure_runtime.complete_adventure_node(deps, instance, "act1")

    env = _LiveEnv(instance, dnd_runtime)
    env.fail_save = True
    before_sheet = deepcopy(instance.get_character_sheet("p1"))
    before_state = deepcopy(ruleset_runtime.read_state(instance))
    with pytest.raises(RuntimeError, match="simulated save failure"):
        await env.apply_one("p1", "fail-save-level")
    assert instance.get_character_sheet("p1") == before_sheet
    assert ruleset_runtime.read_state(instance) == before_state
    assert _row(instance, "p1")["target_level"] == 3
