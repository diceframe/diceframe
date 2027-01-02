"""Generic initial_cast, world_seed NPC materialization, and gameplay metadata."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from webapi_harness import web_api  # noqa: F401
from src.engine.modules import affection, game_config
from src.engine.story import speaker_catalog
from src.gameplays.builtin import DEFAULT_GAMEPLAYS
from src.gameplays.contracts import GameplayCreateRequest, GameplayMode, GameplayRegistry
from src.webui.services.game_queries import GameQueryDependencies, game_detail
from src.rulesets.registry import RulesetRuntimeRegistry


def _install_standing_portrait(api) -> str:
    asset_id = "a" * 64
    path = api._standing_portraits._portraits_dir / f"{asset_id}.webp"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
    return asset_id


def _install_gal_rule(api) -> None:
    rule = {
        "rule_id": "gal_narrative",
        "rule_name": "GAL",
        "dice_system": "none",
        "mechanics": "narrative_only",
        "affection": {"max_delta_per_round": 5},
    }
    (api._rules_dir / "gal_narrative.json").write_text(json.dumps(rule, ensure_ascii=False), encoding="utf-8")


def _install_horizon_world_template(api) -> None:
    template = json.loads(
        (Path(__file__).resolve().parents[1] / "templates" / "worlds" / "horizon_strait.json").read_text(encoding="utf-8")
    )
    (api._worlds_dir / "horizon_strait.json").write_text(
        json.dumps(template, ensure_ascii=False), encoding="utf-8",
    )


def _install_lighthouse_adventure(api) -> None:
    from dataclasses import replace
    from src.adventures import AdventureResolver

    root = Path(__file__).resolve().parents[1] / "templates" / "adventures"
    resolver = AdventureResolver.single_directory(root, source_kind="builtin")
    api._adventure_resolver = resolver
    api._adventure_loader = resolver
    api._adventure_source_registry = resolver.registry
    api._adventure_dependencies = replace(
        api._adventure_dependencies,
        adventure_loader=resolver,
        adventure_registry=resolver.registry,
        adventure_resolver=resolver,
    )
    api._ruleset_registry.set_adventure_resolver(resolver)


def test_gameplay_metadata_exposed_in_list_gameplays(web_api) -> None:
    api, *_ = web_api
    result = api.list_gameplays()
    assert result["ok"] is True
    by_id = {row["mode_id"]: row for row in result["gameplays"]}
    assert by_id["gal"]["default_story_mode"] == "dialogue"
    assert by_id["gal"]["default_stage_view"] is True
    assert by_id["gal"]["ui_view"] == "gal"
    assert by_id["free"]["default_story_mode"] == "prose"
    assert by_id["free"]["default_stage_view"] is False
    assert by_id["free"]["ui_view"] == "tabletop"
    assert by_id["adventure"]["default_story_mode"] == "prose"
    assert by_id["adventure"]["default_stage_view"] is False
    assert by_id["adventure"]["ui_view"] == "tabletop"


def test_gameplay_registry_validates_presentation_fields() -> None:
    with pytest.raises(ValueError):
        GameplayRegistry([GameplayMode(
            "bad_story", "none", lambda _r: None, "narrative_round",
            default_story_mode="script",
        )])
    with pytest.raises(ValueError):
        GameplayRegistry([GameplayMode(
            "bad_view", "none", lambda _r: None, "narrative_round",
            ui_view="Bad View",
        )])
    with pytest.raises(ValueError):
        GameplayRegistry([GameplayMode(
            "bad_stage", "none", lambda _r: None, "narrative_round",
            default_stage_view="yes",  # type: ignore[arg-type]
        )])
    assert DEFAULT_GAMEPLAYS.get("gal").validate_create(
        GameplayCreateRequest(solo=True, rule_id="gal_narrative", adventure_id=""),
    ) is None


@pytest.mark.asyncio
async def test_create_game_registers_initial_cast_and_defaults_story_mode(web_api) -> None:
    api, _lorebook, registry, _fake_llm, _worlds = web_api
    _install_gal_rule(api)
    asset_id = _install_standing_portrait(api)
    happy_id = "b" * 64
    (api._standing_portraits._portraits_dir / f"{happy_id}.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBP")

    created = await api.create_game(
        "template_world",
        "Cast Test",
        rule_id="gal_narrative",
        play_mode="gal",
        solo=True,
        players=[{"character_name": "主人公", "attributes": {}}],
        initial_cast=[{
            "name": "苏棠",
            "persona": "天文社副社长，喜欢在天台记录流星。",
            "card_id": "card_sutang",
            "portrait": {"kind": "upload", "asset_id": asset_id},
            "standing_portrait": {"kind": "upload", "asset_id": asset_id},
            "standing_portrait_expressions": {"happy": {"kind": "upload", "asset_id": happy_id}},
            "voice_profile": "personal:" + "c" * 32,
            "initial_affection": 12,
        }],
    )
    assert created.get("ok"), created
    assert created["story_mode"] == "dialogue"

    inst = registry.get(api._parse_key(created["game_key"]))
    assert inst is not None
    assert "苏棠" in inst.npcs
    npc = inst.npcs["苏棠"]
    assert npc["name"] == "苏棠"
    assert npc["character_name"] == "苏棠"
    assert npc["persona"] == "天文社副社长，喜欢在天台记录流星。"
    assert npc["card_id"] == "card_sutang"
    assert npc["standing_portrait"] == {"kind": "upload", "asset_id": asset_id}
    assert npc["standing_portrait_expressions"] == {"happy": {"kind": "upload", "asset_id": happy_id}}
    assert npc["voice_profile"] == "personal:" + "c" * 32
    assert affection.score(inst, "苏棠") == 12
    assert any(row["name"] == "苏棠" for row in speaker_catalog(inst).values())

    # Solo viewer sees ui_view, default_stage_view, phone_unread, and bond score.
    detail = game_detail(
        GameQueryDependencies(
            list_instances=registry.list_all,
            get_instance=registry.get,
            parse_game_key=api._parse_key,
            load_world_template=None,
            load_rule_for_game=lambda _inst: None,
            ruleset_registry=RulesetRuntimeRegistry(),
        ),
        created["game_key"],
        viewer_uid="some_solo_player",
        viewer_is_gm=False,
    )
    assert detail is not None
    assert detail["ui_view"] == "gal"
    assert detail["default_stage_view"] is True
    assert detail["phone_unread"] == 0
    assert detail["bonds"] == [{
        "subject": "苏棠",
        "tier": "neutral",
        "source": "affection",
        "score": 12,
    }]


@pytest.mark.asyncio
async def test_create_game_rejects_bad_standing_portrait_ref_in_initial_cast(web_api) -> None:
    api, *_ = web_api
    _install_gal_rule(api)
    created = await api.create_game(
        "template_world",
        "Bad Portrait",
        rule_id="gal_narrative",
        play_mode="gal",
        solo=True,
        players=[{"character_name": "主人公", "attributes": {}}],
        initial_cast=[{
            "name": "不存在立绘",
            "standing_portrait": {"kind": "upload", "asset_id": "f" * 64},
        }],
    )
    assert created["ok"] is False
    assert created["error_code"] == "invalid_initial_cast"


@pytest.mark.asyncio
async def test_create_game_materializes_world_seed_npcs_and_merges_initial_cast(web_api) -> None:
    api, _lorebook, registry, _fake_llm, _worlds = web_api
    _install_gal_rule(api)
    _install_horizon_world_template(api)
    _install_lighthouse_adventure(api)
    asset_id = _install_standing_portrait(api)

    created = await api.create_game(
        "horizon_strait",
        "灯塔之夏",
        rule_id="gal_narrative",
        play_mode="gal",
        solo=True,
        adventure_id="core:lighthouse_summer",
        adventure_source_kind="builtin",
        language="zh-CN",
        players=[{"character_name": "旅人", "attributes": {}}],
        initial_cast=[{
            "npc_key": "lin_wanqing",
            "name": "林晚晴",
            "standing_portrait": {"kind": "upload", "asset_id": asset_id},
        }],
    )
    assert created.get("ok"), created
    inst = registry.get(api._parse_key(created["game_key"]))
    assert inst is not None
    # Materialized once under her display name (matching adventure gate & affection).
    assert list(inst.npcs.keys()) == ["林晚晴"]
    npc = inst.npcs["林晚晴"]
    assert npc["world_entity_id"] == "lin_wanqing"
    assert npc["standing_portrait"] == {"kind": "upload", "asset_id": asset_id}
    assert "守灯人的孙女" in npc["description"]
    assert any(row["name"] == "林晚晴" for row in speaker_catalog(inst).values())


def test_bonds_project_score_and_last_delta_for_solo_and_gm() -> None:
    from src.engine.game_instance import GameInstance, GameRegistry
    from src.webui.services.game_queries import _project_bonds

    inst = GameInstance(game_key=("web", "bond-delta", "bot"), world_id="w")
    game_config.replace_solo_mode(inst, True)
    affection.adjust(inst, "林晚晴", 18)
    inst.log.append({"round": 1, "pre_affection": {"scores": {"林晚晴": 15}}})

    solo_bonds = _project_bonds(inst, viewer_is_gm=False)
    assert solo_bonds == [{
        "subject": "林晚晴",
        "tier": "friendly",
        "source": "affection",
        "score": 18,
        "last_delta": 3,
    }]

    game_config.replace_solo_mode(inst, False)
    player_bonds = _project_bonds(inst, viewer_is_gm=False)
    assert player_bonds == [{
        "subject": "林晚晴",
        "tier": "friendly",
        "source": "affection",
    }]
    gm_bonds = _project_bonds(inst, viewer_is_gm=True)
    assert gm_bonds[0]["score"] == 18
    assert gm_bonds[0]["last_delta"] == 3
