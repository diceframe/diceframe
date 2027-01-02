"""T09 PR-3: Plan v2 golden sample, normal player path and cross-runtime dispatch."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from scripts.package_plugin import make_zip
from scripts.validate_content_module import validate_package_archive

from df_import_v2_fixture import golden_plan_v2, write_golden_media
from tools.df_import.plan_v2 import graph_v2_from_plan
from src.content_modules.import_profiles import (
    DEFAULT_REGISTRY,
    ImportProfileError,
    PlanIdentity,
    ProfileDescriptor,
    ProfileSection,
    ImportProfileRegistry,
    list_import_descriptors,
    resolve_plan_adapter,
)
from src.engine.economy import pending_proposals
from src.engine.modules import adventure_runtime_state, tactical_scene
from src.engine.world.read import world_facts
from src.rulesets.dnd2024 import advancement_access
from src.rulesets.dnd2024.import_adapter import Dnd2024ImportAdapter
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.lorebook.resolver import resolve_active_books
from tools.df_import.dispatch import resolve_import_adapter, validated_plan
from tools.df_import.plan_check_v2 import check_plan_v2
from tools.df_import.plan_schema import (
    ADVENTURE_COMPILE_ONLY_KEYS,
    ADVENTURE_KEYS_V2,
    TOP_KEYS_V2,
    PlanError,
)
from tools.df_import.plan_v2 import normalize_plan_v2
from tools.df_import.smoke import _build_party, _make_api

ROOT = Path(__file__).resolve().parents[1]
TACTICAL_EXAMPLE = (
    ROOT / "tools" / "df_import" / "skill" / "references" / "example-plan-tactical.json"
)


# ---- Golden Plan v2 static surface and template/constraint/policy -------------


def test_golden_example_matches_fixture_and_passes_plan_check_with_zero_issues() -> None:
    on_disk = json.loads(TACTICAL_EXAMPLE.read_text(encoding="utf-8"))
    assert on_disk == golden_plan_v2()
    assert check_plan_v2(on_disk) == []

    identity, adapter = resolve_import_adapter(on_disk)
    assert identity == PlanIdentity(runtime="core:dnd2024", profile="tactical", version=2)
    assert isinstance(adapter, Dnd2024ImportAdapter)
    assert adapter.validate_plan(on_disk) == []
    normalized = validated_plan(on_disk, adapter)
    assert normalized == normalize_plan_v2(on_disk)

    graph = graph_v2_from_plan(normalized)
    for key in ADVENTURE_COMPILE_ONLY_KEYS:
        assert key not in graph


def test_tactical_template_constraints_and_policy_align_with_schema() -> None:
    adapter = Dnd2024ImportAdapter()
    template = adapter.plan_template("tactical", 2)
    assert set(template) <= set(TOP_KEYS_V2)
    assert set(template["adventure"]) <= set(ADVENTURE_KEYS_V2)
    assert (template["runtime"], template["profile"], template["plan_version"]) == (
        "core:dnd2024", "tactical", 2,
    )

    constraints = adapter.field_constraints("tactical", 2)
    assert constraints["compile_only_adventure_keys"] == list(ADVENTURE_COMPILE_ONLY_KEYS)
    assert set(constraints["outcome_types"]) == {
        "world_op", "item_reward", "currency_reward", "progress_event", "reveal",
    }
    assert set(template["adventure"]) & set(ADVENTURE_COMPILE_ONLY_KEYS) == set(
        constraints["compile_only_adventure_keys"]
    )

    policy = adapter.default_policy("tactical", 2)
    assert policy["reference_policy"] == "adventure-local"
    assert policy["unsupported_references"] == ()
    assert set(policy["catalog_kinds"]) == {"monsters", "encounters", "npcs", "items"}
    for section in next(d for d in adapter.descriptors() if d.profile == "tactical").sections:
        assert section.section_id in {
            "overview", "world", "adventure", "catalogs", "source_library", "assets", "release",
        }


def test_golden_mutations_fail_closed_before_any_build_output(tmp_path: Path) -> None:
    adapter = Dnd2024ImportAdapter()

    bad_milestone = golden_plan_v2()
    bad_milestone["adventure"]["milestone_advancement"][0]["target_level"] = 0
    bad_scene = golden_plan_v2()
    bad_scene["adventure"]["nodes"][0]["scene_ref"] = "scene:missing_map"
    bad_item = golden_plan_v2()
    bad_item["adventure"]["nodes"][1]["on_complete"].append(
        {"type": "item_reward", "ref": "item:unknown_relic"}
    )
    unknown_key = golden_plan_v2()
    unknown_key["adventure"]["bonus_xp"] = 100

    for index, bad in enumerate((bad_milestone, bad_scene, bad_item, unknown_key)):
        issues = adapter.validate_plan(bad)
        assert any(row["severity"] == "blocker" for row in issues), f"case {index} must fail"
        with pytest.raises(PlanError):
            validated_plan(bad, adapter)
        target = tmp_path / f"case{index}" / "plugin"
        with pytest.raises(PlanError):
            adapter.build(bad, target, source_root=tmp_path)
        assert not target.exists()


# ---- Non-D&D mock runtime/profile on an isolated registry ---------------------


class _CasefileAdapter:
    """Minimal non-D&D runtime adapter: 2 non-D&D sections and own schema rules."""

    runtime = "acme:casefile"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def descriptors(self) -> tuple[ProfileDescriptor, ...]:
        return (
            ProfileDescriptor(
                runtime=self.runtime,
                profile="casebook",
                plan_versions=(3,),
                label="Casebook dossier",
                description="Investigation dossier with premise, hooks and leads.",
                status="current",
                sections=(
                    ProfileSection("premise", "Case premise", ("premise", "hooks")),
                    ProfileSection("leads", "Investigation leads", ("leads", "suspects")),
                ),
            ),
        )

    def plan_template(self, profile: str, version: int) -> dict[str, Any]:
        self.calls.append(f"plan_template:{profile}:{version}")
        return {
            "plan_version": version, "runtime": self.runtime, "profile": profile,
            "premise": "", "hooks": [], "leads": [], "suspects": [],
        }

    def field_constraints(self, profile: str, version: int) -> dict[str, Any]:
        self.calls.append(f"field_constraints:{profile}:{version}")
        return {
            "runtime": self.runtime, "profile": profile, "plan_version": version,
            "required": ["premise"], "max_suspects": 5, "strict_keys": True,
        }

    def default_policy(self, profile: str, version: int) -> dict[str, Any]:
        self.calls.append(f"default_policy:{profile}:{version}")
        return {"invent_suspects": False, "spoiler_scope": "gm_only", "max_leads": 20}

    def validate_plan(self, raw: Mapping[str, Any]) -> list[dict[str, Any]]:
        self.calls.append("validate_plan")
        premise = raw.get("premise")
        if not isinstance(premise, str) or not premise.strip():
            return [{
                "code": "casefile_premise_missing", "severity": "blocker",
                "path": "premise", "message": "premise is required",
                "expected": "non-empty string", "actual": repr(premise), "fix": "write premise",
            }]
        return []

    def normalize_plan(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        self.calls.append("normalize_plan")
        out = dict(raw)
        out["premise"] = str(raw.get("premise") or "").strip()
        out["suspects"] = list(dict.fromkeys(str(s).strip() for s in (raw.get("suspects") or [])))
        out["normalized_by"] = "casebook"
        return out

    def build(self, plan: Mapping[str, Any], out_dir: Path, *, source_root: Any = None) -> dict[str, Any]:
        raise NotImplementedError

    def doctor(self, plan: Mapping[str, Any], build_dir: Path, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

    def smoke(self, plan: Mapping[str, Any], build_dir: Path, run_dir: Path) -> dict[str, Any]:
        raise NotImplementedError


def _casefile_raw(**extra: Any) -> dict[str, Any]:
    return {
        "plan_version": 3, "runtime": "acme:casefile", "profile": "casebook",
        "premise": "  The lighthouse keeper vanished.  ",
        "hooks": ["storm"], "leads": ["pier"], "suspects": ["smith", "smith", " jones "],
        **extra,
    }


def test_non_dnd_mock_runtime_dispatches_all_descriptor_and_plan_methods() -> None:
    registry = ImportProfileRegistry()
    adapter = _CasefileAdapter()
    registry.register(adapter)

    descriptors = registry.descriptors("acme:casefile")
    assert len(descriptors) == 1
    desc = descriptors[0]
    assert [s.section_id for s in desc.sections] == ["premise", "leads"]
    assert [s.fields for s in desc.sections] == [("premise", "hooks"), ("leads", "suspects")]
    dnd_fields = {
        field
        for section in Dnd2024ImportAdapter().descriptors()[1].sections
        for field in section.fields
    }
    mock_fields = {field for section in desc.sections for field in section.fields}
    assert mock_fields.isdisjoint(dnd_fields)

    raw = _casefile_raw()
    resolved_identity, resolved = resolve_plan_adapter(raw, registry=registry)
    assert resolved_identity == PlanIdentity(runtime="acme:casefile", profile="casebook", version=3)
    assert resolved is adapter

    template = resolved.plan_template("casebook", 3)
    assert set(template) == {
        "plan_version", "runtime", "profile", "premise", "hooks", "leads", "suspects",
    }
    assert "adventure" not in template and "catalogs" not in template
    constraints = resolved.field_constraints("casebook", 3)
    assert constraints["required"] == ["premise"] and constraints["max_suspects"] == 5
    policy = resolved.default_policy("casebook", 3)
    assert policy == {"invent_suspects": False, "spoiler_scope": "gm_only", "max_leads": 20}

    assert resolved.validate_plan(raw) == []
    bad_issues = resolved.validate_plan(_casefile_raw(premise="   "))
    assert bad_issues and bad_issues[0]["code"] == "casefile_premise_missing"
    with pytest.raises(PlanError):
        validated_plan(_casefile_raw(premise=""), resolved)

    normalized = validated_plan(raw, resolved)
    assert normalized["premise"] == "The lighthouse keeper vanished."
    assert normalized["suspects"] == ["smith", "jones"]
    assert normalized["normalized_by"] == "casebook"
    assert "adventure" not in normalized and "catalogs" not in normalized
    assert adapter.calls == [
        "plan_template:casebook:3",
        "field_constraints:casebook:3",
        "default_policy:casebook:3",
        "validate_plan", "validate_plan", "validate_plan", "validate_plan",
        "normalize_plan",
    ]


def test_non_dnd_mock_fail_closed_and_isolated_from_default_registry() -> None:
    registry = ImportProfileRegistry()
    registry.register(_CasefileAdapter())
    raw = _casefile_raw()

    with pytest.raises(ImportProfileError) as unknown_runtime:
        resolve_plan_adapter(_casefile_raw(runtime="acme:unknown"), registry=registry)
    assert unknown_runtime.value.code == "runtime_not_registered"

    with pytest.raises(ImportProfileError) as unknown_profile:
        resolve_plan_adapter(_casefile_raw(profile="other"), registry=registry)
    assert unknown_profile.value.code == "profile_not_registered"

    with pytest.raises(ImportProfileError) as bad_version:
        resolve_plan_adapter(_casefile_raw(plan_version=2), registry=registry)
    assert bad_version.value.code == "profile_version_unsupported"

    with pytest.raises(ImportProfileError) as missing_profile:
        resolve_plan_adapter(_casefile_raw(profile=None), registry=registry)
    assert missing_profile.value.code == "plan_identity_invalid"

    # Isolated registration never leaks into the process-wide default registry.
    assert "acme:casefile" not in DEFAULT_REGISTRY.runtimes()
    assert list_import_descriptors("acme:casefile") == ()
    with pytest.raises(ImportProfileError) as default_err:
        resolve_import_adapter(raw)
    assert default_err.value.code == "runtime_not_registered"
    # Meanwhile D&D on the default registry is unaffected.
    _, dnd_adapter = resolve_import_adapter(golden_plan_v2())
    assert isinstance(dnd_adapter, Dnd2024ImportAdapter)

    # Generic legacy default profile fill works for a non-D&D runtime too.
    legacy_registry = ImportProfileRegistry()

    class _LegacyCaseAdapter(_CasefileAdapter):
        def descriptors(self) -> tuple[ProfileDescriptor, ...]:
            return (
                ProfileDescriptor(
                    runtime=self.runtime, profile="classic", plan_versions=(1,),
                    label="Classic case", description="Legacy default casebook profile.",
                    status="legacy",
                    sections=(ProfileSection("premise", "Premise", ("premise",)),),
                ),
            )

    legacy_registry.register(_LegacyCaseAdapter())
    legacy_plan = {"plan_version": 1, "module": {"runtime": "acme:casefile"}, "premise": "old case"}
    identity, _ = resolve_plan_adapter(legacy_plan, registry=legacy_registry)
    assert identity == PlanIdentity(runtime="acme:casefile", profile="classic", version=1)


# ---- Full adapter pipeline and real normal-game player path -------------------


@pytest.mark.integration
def test_golden_adapter_build_doctor_and_smoke_methods_end_to_end(tmp_path: Path) -> None:
    source_root = tmp_path / "src"
    write_golden_media(source_root)
    raw = golden_plan_v2()

    _identity, adapter = resolve_import_adapter(raw)
    plan = validated_plan(raw, adapter)
    plugin_id = str(plan["module"]["plugin_id"])
    build_dir = tmp_path / "build" / plugin_id

    built = adapter.build(plan, build_dir, source_root=source_root)
    assert built["ok"] is True and built["plan_digest"]
    archive_path = make_zip(build_dir, tmp_path / "dist" / f"{plugin_id}.dfplugin", overwrite=True)
    archive = validate_package_archive(archive_path)
    assert archive["ok"] is True, archive.get("errors")

    report = adapter.doctor(
        plan, build_dir,
        work_root=tmp_path / "doctor_work", run_dir=tmp_path / "doctor_run",
        run_smoke_checks=True,
    )
    assert report["ok"] is True, report["issues"]
    assert report["issues"] == []
    for key in ("assembly", "combat", "v2_scenes", "story_combat"):
        assert report["checks"][key] is True, key
    assert all(
        item.get("background_served")
        for item in report["smoke"]["v2"]["scene_details"]
    )

    direct_smoke = adapter.smoke(plan, build_dir, tmp_path / "direct_smoke")
    assert direct_smoke["ok"] is True, direct_smoke["errors"]
    assert direct_smoke["v2"]["ok"] is True


def _level_up_choices(preview: dict[str, Any]) -> dict[str, Any]:
    choices: dict[str, Any] = {"hp_method": "fixed"}
    for req in (preview.get("advancement") or {}).get("requirements") or []:
        if req.get("required") and req.get("options") and req.get("kind") == "single":
            choices[str(req["id"])] = req["options"][0]["value"]
    return choices


@pytest.mark.asyncio
@pytest.mark.integration
async def test_golden_normal_create_game_gm_intents_rewards_and_milestone_level_up(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "src"
    write_golden_media(source_root)
    raw = golden_plan_v2()
    _identity, adapter = resolve_import_adapter(raw)
    plan = validated_plan(raw, adapter)
    plugin_id = str(plan["module"]["plugin_id"])
    build_dir = tmp_path / "build" / plugin_id
    adapter.build(plan, build_dir, source_root=source_root)
    zip_path = make_zip(build_dir, tmp_path / f"{plugin_id}.dfplugin", overwrite=True)

    api, _host, store = _make_api(tmp_path / "webdata")
    try:
        installed = await api.import_module(zip_path.read_bytes())
        assert installed.get("ok") is True, installed
        enabled = await api.update_plugin_config(plugin_id, {"enabled": True})
        assert enabled.get("ok") is True, enabled

        runtime = Dnd2024Runtime()
        players = _build_party(runtime, "en")
        # Replace seats 2 and 3 with Fighter presets (no spell picks at level 2).
        presets = runtime.builder_choices(None, {"locale": "en"})["quick_presets"]
        guardian = next(item["draft"] for item in presets if item["id"] == "stalwart_guardian")
        for idx in (1, 2):
            sheet = runtime.finalize_character(
                None, {**guardian, "locale": "en", "name": f"Fighter{idx}"},
            )
            players[idx] = {**sheet, "character_name": f"Fighter{idx}"}
        world_id = str(plan["world"]["world_id"])
        created = await api.create_game(
            world_id,
            game_name="Golden Tactical Run",
            rule_id="dnd2024_srd",
            players=players,
            language="en",
            adventure_id=plan["module"]["adventure_id"],
            adventure_source_kind="plugin",
            adventure_source_id=plugin_id,
        )
        assert created.get("ok") is True, created
        game_key = str(created["game_key"])
        instance = api.get_game_instance(game_key)
        assert instance is not None

        # 1. Part 7 opening contract: default module Book bound without private book_bindings.
        expected_book_id = f"module_book_{plugin_id}_gm-notes"
        book_refs = instance.modules["content_binding"]["book_refs"]
        assert any(
            ref.get("kind") == "lorebook" and ref.get("id") == expected_book_id
            for ref in book_refs
        )
        game_bindings = [
            row for row in store.list_bindings(scope_kind="game")
            if row["book_id"] == expected_book_id and row["scope_id"] == game_key
        ]
        assert len(game_bindings) == 1 and game_bindings[0]["enabled"] is True
        assert {b.book_id for b in resolve_active_books(instance, "party", store=store)} == {
            expected_book_id,
        }

        # 2. Portable scene materialized once with background served by real route.
        scenes = list(tactical_scene.scenes(instance).values())
        assert len(scenes) == 1
        background = scenes[0].get("background")
        assert isinstance(background, dict) and background.get("asset_id")
        served = api.map_background_asset(game_key, str(background["asset_id"]))
        assert served is not None and Path(served).is_file()

        # 3. Milestone advancement authority from the module table is not overwritten
        # by creation-request defaults (regression for lifecycle ordering).
        adv_view = advancement_access.view(instance)
        assert adv_view["mode"] == "milestone" and adv_view["authority"] == "gm"
        assert all(row["level"] == 1 and not row["entitled"] for row in adv_view["players"])
        assert advancement_access.apply_ai_rewards(instance, {"milestone_grants": ["all"]}) == []

        player_uids = sorted(instance.players)
        gm_uid = str(instance.gm_uid)
        target_uid = next(uid for uid in player_uids if uid != gm_uid)
        non_gm_uid = target_uid

        blocked_preview = api.preview_live_character_advancement(
            game_key, target_uid, {"choices": {"hp_method": "fixed"}},
        )
        assert blocked_preview["ok"] is False and blocked_preview.get("error_code")

        # 4. Non-GM seat cannot confirm node completion; state unchanged.
        denied = await api.ruleset_submit_intent(
            game_key, non_gm_uid, False,
            {"type": "adventure.node.complete", "node_id": "arrival"},
        )
        assert denied["ok"] is False and denied.get("error_code")
        assert "arrival" in adventure_runtime_state.progress(instance)["active_nodes"]

        # 5. GM completes arrival through the normal authenticated intent entry.
        done_arrival = await api.ruleset_submit_intent(
            game_key, gm_uid, True,
            {"type": "adventure.node.complete", "node_id": "arrival"},
        )
        assert done_arrival.get("ok") is True, done_arrival
        progress = adventure_runtime_state.progress(instance)
        reveals = progress["reveals"]
        assert "handout:note_1" in reveals and reveals["handout:note_1"]["party"] is True
        assert "handout:sketch_2" not in reveals
        facts = world_facts(instance.world_state)
        assert facts["demo.courtesy_done"]["value"] is True
        assert facts["demo.harbor_rumor"]["visibility"] == "public"
        assert "cellar_rats" in progress["active_nodes"]
        assert pending_proposals(instance) == []

        # Replaying arrival cannot double-apply outcomes.
        replay = await api.ruleset_submit_intent(
            game_key, gm_uid, True,
            {"type": "adventure.node.complete", "node_id": "arrival"},
        )
        assert replay.get("ok") is False
        assert set(adventure_runtime_state.progress(instance)["reveals"]) == set(reveals)

        # 6. GM completes the encounter node: milestone table grants level-2
        # entitlements and rewards queue GM proposals instead of direct grants.
        done_rats = await api.ruleset_submit_intent(
            game_key, gm_uid, True,
            {"type": "adventure.node.complete", "node_id": "cellar_rats"},
        )
        assert done_rats.get("ok") is True, done_rats
        progress = adventure_runtime_state.progress(instance)
        assert "m_clear_cellar" in progress["completed_milestones"]
        assert "o_clear_cellar" in progress["completed_objectives"]
        assert "handout:sketch_2" in progress["reveals"]
        assert world_facts(instance.world_state)["demo.rats_defeated"]["value"] is True

        proposals = pending_proposals(instance)
        assert len(proposals) == 1
        proposal = proposals[0]
        assert proposal["kind"] == "reward" and proposal["approval_policy"] == "gm"
        assert proposal["status"] == "pending" and proposal["amount"] == 25
        assert proposal["recipient_uid"] == gm_uid
        assert len(proposal["rewards"]) == 1
        assert proposal["rewards"][0]["name"] == "Healing Salve"
        assert proposal["rewards"][0]["qty"] == 2
        for uid in player_uids:
            sheet_json = json.dumps(instance.get_character_sheet(uid), ensure_ascii=False)
            assert "Healing Salve" not in sheet_json

        adv_after = advancement_access.view(instance)
        assert adv_after["authority"] == "gm"
        for row in adv_after["players"]:
            assert row["entitled"] is True and row["target_level"] == 2
            assert row["source"] == "adventure_milestone:m_clear_cellar"

        # 7. Entitlement is consumed through the real live choices authority.
        preview = api.preview_live_character_advancement(
            game_key, target_uid, {"choices": {"hp_method": "fixed"}},
        )
        assert preview["ok"] is True, preview
        char = instance.get_character_sheet(target_uid)
        applied = await api.apply_live_character_advancement(
            game_key, target_uid,
            {
                "choices": _level_up_choices(preview),
                "expected_revision": int(char.get("ruleset_revision", 0) or 0),
                "operation_id": "golden-level-2",
            },
        )
        assert applied["ok"] is True, applied
        assert applied["character"]["ruleset_character"]["build"]["level"] == 2
        target_rows = [
            row for row in advancement_access.view(instance)["players"]
            if row["user_id"] == target_uid
        ]
        assert target_rows and target_rows[0]["entitled"] is False

        # 8. Persisted snapshot round-trips with progress, reveals and advancement.
        saved = instance.to_dict()
        reloaded = type(instance).from_dict(saved)
        assert "m_clear_cellar" in adventure_runtime_state.progress(reloaded)["completed_milestones"]
        assert "handout:sketch_2" in adventure_runtime_state.progress(reloaded)["reveals"]
        assert len(pending_proposals(reloaded)) == 1
        reloaded_adv = advancement_access.view(reloaded)["players"]
        assert next(r for r in reloaded_adv if r["user_id"] == target_uid)["level"] == 2
    finally:
        store.close()
