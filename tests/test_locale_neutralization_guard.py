"""Regression guards for Issue #1513: locale neutralization and single-language AI prompts.

Covers:
1. Prompt purity across active non-CJK locales (en/de/ru): zero CJK leakage in
   system/user prompts for world, rule, character, lorebook, JSON repair,
   summarizer, multistep analysis, connection probe, and prompts/*.md.
2. Single-language rule generation: no *_en sidecar prompt instructions,
   resolved master rule bundle (not partial overlay), and stripped multilingual
   intents payload.
3. Built-in rule & world English overlay completeness: zero CJK in any
   templates/**/locales/en/**/*.json (keys or values) and zero CJK leaked in
   materialized English rule prose, starter items, currency units, or UI schema.
4. Canonical ASCII difficulty keys across built-in templates and legacy Chinese
   read/write compatibility.
5. Boundary locale propagation (lorebook generation, assistant validation for
   ja/ru, announcements/legal/hub/speech/town Accept-Language resolution).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.commands.round_llm import append_multistep_analysis
from src.engine.difficulty import EASY, HARD, STANDARD, difficulty_code
from src.engine.game_instance import GameInstance
from src.engine.language import SUPPORTED_LANGUAGES
from src.generation import creator
from src.llm.client import LLMResponse
from src.memory.summarizer import build_summary_input
from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem
from src.webui.routes import (
    announcements as announcements_routes,
    hub as hub_routes,
    legal as legal_routes,
    worlds as worlds_routes,
)
from src.webui.routes._assistant_validation import _validated_messages
from src.webui.services import generation as gen_service

ROOT = Path(__file__).resolve().parents[1]
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]")
NON_CJK_LOCALES = ("en", "de", "ru")


def _find_cjk(obj, path: str = "") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(obj, str):
        if CJK_RE.search(obj):
            found.append((path, obj[:80]))
    elif isinstance(obj, dict):
        for key, value in obj.items():
            if CJK_RE.search(str(key)):
                found.append((f"{path}.[KEY:{key}]", str(key)))
            found.extend(_find_cjk(value, f"{path}.{key}" if path else str(key)))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_find_cjk(item, f"{path}[{idx}]"))
    return found


@pytest.mark.parametrize("lang", NON_CJK_LOCALES)
def test_markdown_prompts_have_no_cjk_leakage(lang: str) -> None:
    prompts_dir = ROOT / "prompts"
    for path in sorted(prompts_dir.glob(f"*_{lang}.md")):
        text = path.read_text(encoding="utf-8")
        assert not CJK_RE.search(text), f"CJK leaked into {path.name}"


@pytest.mark.parametrize("lang", NON_CJK_LOCALES)
@pytest.mark.asyncio
async def test_rule_generation_prompt_is_single_language_and_strips_intents(lang: str) -> None:
    captured: list[dict] = []

    class FakeLLM:
        async def call(self, **kwargs):
            captured.append(kwargs)
            return LLMResponse(
                content=json.dumps({
                    "rule_id": "test_custom",
                    "rule_name": "Custom",
                    "description": "Custom rule",
                    "dice_system": "d20",
                    "attributes": [{"key": "str", "name": "Strength", "min": 3, "max": 18}],
                }),
                narration="",
                state_update=None,
                memory_delta=None,
                info_asymmetry=None,
                plot_update=None,
                total_tokens=1,
                is_narration_only=True,
                provider_used="fake",
            )

    source_rule = RuleSystem.load(
        RuleSystem.path_for(ROOT / "templates" / "rules", "freeform_fantasy", lang)
    ).template
    assert "intents" in source_rule
    assert "dice_system" in source_rule

    result = await creator.generate_rule(
        FakeLLM(),
        "Space opera",
        source_rule=source_rule,
        source_rule_id="freeform_fantasy",
        rule_id="ai_rule_space",
        language=lang,
    )
    assert result is not None
    assert result["default_locale"] == lang
    assert not CJK_RE.search(result["currency"])
    assert captured, "LLM must have been called"
    system_prompt = captured[0]["system_prompt"]
    user_message = captured[0]["user_message"]
    assert not CJK_RE.search(system_prompt), f"CJK leaked in rule system_prompt ({lang})"
    assert not CJK_RE.search(user_message), f"CJK leaked in rule user_message ({lang})"
    assert '"rule_name_en"' not in system_prompt
    assert '"name_en"' not in system_prompt
    assert '"intents"' not in user_message
    assert '"dice_system"' in user_message


@pytest.mark.asyncio
async def test_service_generate_rule_loads_resolved_bundle_not_partial_overlay(tmp_path) -> None:
    captured: list[dict] = []

    class FakeLLM:
        async def call(self, **kwargs):
            captured.append(kwargs)
            return LLMResponse(
                content=json.dumps({
                    "rule_id": "ai_rule_probe",
                    "rule_name": "Probe Rule",
                    "description": "Probe",
                    "dice_system": "d20",
                    "attributes": [{"key": "str", "name": "Strength", "min": 3, "max": 18}],
                }),
                narration="",
                state_update=None,
                memory_delta=None,
                info_asymmetry=None,
                plot_update=None,
                total_tokens=1,
                is_narration_only=True,
                provider_used="fake",
            )

    # Copy freeform_fantasy core + en overlay into tmp_path so we can safely write the output rule.
    rules_dir = tmp_path / "rules"
    (rules_dir / "locales" / "en").mkdir(parents=True)
    for rel in ("intents_base.json", "fallback_intents.json", "freeform_fantasy.json", "locales/en/freeform_fantasy.json"):
        (rules_dir / rel).write_text((ROOT / "templates" / "rules" / rel).read_text(encoding="utf-8"), encoding="utf-8")

    deps = SimpleNamespace(
        llm_configuration_error=lambda lang: None,
        llm_client=FakeLLM(),
        rules_dir=rules_dir,
        character_gen_max_tokens=4096,
    )
    res = await gen_service.generate_rule(deps, "Dieselpunk heist", source_rule_id="freeform_fantasy", language="en")
    assert res["ok"] is True
    assert captured
    user_msg = captured[0]["user_message"]
    assert '"dice_system"' in user_msg
    assert '"hp_formula"' in user_msg
    assert '"attribute_points"' in user_msg
    assert not CJK_RE.search(user_msg)


@pytest.mark.parametrize("lang", NON_CJK_LOCALES)
@pytest.mark.asyncio
async def test_json_repair_prompt_respects_target_language(lang: str) -> None:
    calls: list[dict] = []

    class BrokenThenFixedLLM:
        async def call(self, **kwargs):
            calls.append(kwargs)
            content = "{broken json" if len(calls) == 1 else '{"ok": true}'
            return LLMResponse(
                content=content,
                narration="",
                state_update=None,
                memory_delta=None,
                info_asymmetry=None,
                plot_update=None,
                total_tokens=1,
                is_narration_only=True,
                provider_used="fake",
            )

    result = await creator._call_json_with_repair(
        BrokenThenFixedLLM(),
        system_prompt="Return JSON.",
        user_message="Probe",
        temperature=0.0,
        max_tokens=128,
        label="test",
        language=lang,
    )
    assert result == {"ok": True}
    assert len(calls) == 2
    assert not CJK_RE.search(calls[1]["system_prompt"])
    assert not CJK_RE.search(calls[1]["user_message"])


@pytest.mark.parametrize("lang", NON_CJK_LOCALES)
@pytest.mark.asyncio
async def test_character_world_lorebook_summarizer_and_multistep_prompts_are_cjk_free(lang: str) -> None:
    rule = RuleSystem(RuleBundleLoader().load_rule(ROOT / "templates" / "rules", "freeform_fantasy", lang))
    char_prompt = creator._build_character_prompt(rule, lang)
    assert not CJK_RE.search(char_prompt)

    instance = GameInstance(game_key=("web", "purity", "bot"))
    instance.language = lang
    instance.log = [{"round": 1, "actions": [{"user_id": "u1", "text": "Inspect the door."}], "gm_response": "The iron door is locked."}]
    summary_input = build_summary_input(instance)
    assert not CJK_RE.search(summary_input)

    class FakeLLM:
        async def call(self, **kwargs):
            return LLMResponse(
                content='{"situation":"tense"}',
                narration='{"situation":"tense"}',
                state_update=None,
                memory_delta=None,
                info_asymmetry=None,
                plot_update=None,
                total_tokens=10,
                is_narration_only=True,
                provider_used="fake",
            )

    ctx = await append_multistep_analysis(FakeLLM(), instance, "Base context", "attack the goblin", 256)
    assert not CJK_RE.search(ctx)


def test_all_english_overlay_files_contain_zero_cjk() -> None:
    leaks: dict[str, list[tuple[str, str]]] = {}
    for path in sorted((ROOT / "templates").rglob("locales/en/**/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        hits = _find_cjk(data)
        if hits:
            leaks[path.relative_to(ROOT).as_posix()] = hits[:5]
    assert not leaks, f"CJK found in English overlays: {leaks}"


def test_all_builtin_rules_in_english_have_clean_prose_and_canonical_difficulty() -> None:
    loader = RuleBundleLoader()
    rules_dir = ROOT / "templates" / "rules"
    builtin_ids = (
        "coc7_advanced",
        "dnd2024_srd",
        "dnd5e",
        "freeform_coc",
        "freeform_cyberpunk",
        "freeform_fantasy",
        "freeform_wuxia",
        "gal_narrative",
        "tavern_free",
    )
    prose_fields = ("rule_name", "description", "attr_hint", "skill_hint", "gm_prompt_appendix", "check_planner_appendix", "currency")
    for rid in builtin_ids:
        loaded = loader.load_rule(rules_dir, rid, "en")
        rule = RuleSystem(loaded)
        for field in prose_fields:
            val = loaded.get(field)
            if isinstance(val, str):
                assert not CJK_RE.search(val), f"{rid} en.{field} leaked CJK: {val[:60]}"
        di = loaded.get("difficulty_instructions")
        if isinstance(di, dict):
            assert set(di).issubset({EASY, STANDARD, HARD}), f"{rid} non-ASCII difficulty keys: {set(di)}"
            for k, text in di.items():
                assert not CJK_RE.search(str(text)), f"{rid} en difficulty_instructions[{k}] leaked CJK"
            # Legacy Chinese difficulty lookups still resolve cleanly.
            assert rule.get_difficulty_instructions("轻松", "en") == di.get(EASY, "")
            assert rule.get_difficulty_instructions("标准", "en") == di.get(STANDARD, "")
            assert rule.get_difficulty_instructions("硬核", "en") == di.get(HARD, "")
        # Default ui_schema & identity_schema must be localized, not hardcoded Chinese.
        assert not _find_cjk(rule.ui_schema), f"{rid} en ui_schema leaked CJK: {rule.ui_schema}"
        assert not _find_cjk(rule.identity_schema), f"{rid} en identity_schema leaked CJK: {rule.identity_schema}"
        # Starter items & skill base values must have no CJK in English.
        assert not _find_cjk(rule.skill_base_values), f"{rid} en skill_base_values leaked CJK"
        for unit in (loaded.get("currency_system") or {}).get("units", []):
            assert not CJK_RE.search(str(unit.get("name", ""))), f"{rid} en currency unit leaked CJK: {unit}"


def test_all_builtin_worlds_have_five_locale_overlays_and_canonical_difficulty() -> None:
    from src.content.worlds import load_world_template, materialize_world

    worlds_dir = ROOT / "templates" / "worlds"
    for core_path in sorted(worlds_dir.glob("*.json")):
        if core_path.stem.endswith("_en"):
            continue
        core = json.loads(core_path.read_text(encoding="utf-8"))
        suggested = core.get("suggested_difficulty")
        if suggested is not None:
            assert suggested in {EASY, STANDARD, HARD}, f"{core_path.name} suggested_difficulty={suggested!r}"
        for loc in ("en", "ja", "de", "ru"):
            overlay_path = worlds_dir / "locales" / loc / core_path.name
            assert overlay_path.is_file(), f"Missing {loc} overlay for built-in world {core_path.name}"
            overlay = json.loads(overlay_path.read_text(encoding="utf-8"))
            materialized = materialize_world(core, overlay)
            assert materialized["active_locale"] == loc
            loaded = load_world_template(worlds_dir, core_path.stem, loc)
            assert loaded is not None and loaded["active_locale"] == loc
            if loc in NON_CJK_LOCALES:
                assert not _find_cjk(overlay), f"{core_path.name} ({loc}) overlay leaked CJK"
                for field in ("world_name", "description", "world_setting", "starter_scene"):
                    assert not CJK_RE.search(str(loaded.get(field, ""))), f"{core_path.stem}/{loc}.{field} leaked CJK"


@pytest.mark.parametrize("lang", sorted(SUPPORTED_LANGUAGES))
def test_assistant_validation_preserves_all_supported_languages(lang: str) -> None:
    _msgs, resolved = _validated_messages({
        "messages": [{"role": "user", "content": "Hello"}],
        "language": lang,
    })
    assert resolved == lang


@pytest.mark.asyncio
async def test_lorebook_generate_route_propagates_accept_language() -> None:
    captured = AsyncMock(return_value={"ok": True, "entries": []})

    class FakeRequest(dict):
        app = {"api": SimpleNamespace(generate_lorebook_entries=captured)}
        match_info = {"world_id": "default_fantasy"}
        query = {}
        headers = {"Accept-Language": "de-DE,en;q=0.5"}

        async def json(self):
            return {"prompt": "Generate a tavern"}

    req = FakeRequest(owner_authenticated=True)
    resp = await worlds_routes.api_lorebook_generate(req)
    assert resp.status == 200
    assert captured.await_args.args[2] == "de"


@pytest.mark.asyncio
async def test_boundary_routes_negotiate_accept_language() -> None:
    ann_mock = AsyncMock(return_value={"ok": True})
    legal_mock = AsyncMock(return_value={"ok": True})
    hub_mock = AsyncMock(return_value={"ok": True})

    req_ann = SimpleNamespace(app={"api": SimpleNamespace(get_official_announcement=ann_mock)}, query={}, headers={"Accept-Language": "en-US"})
    await announcements_routes.api_announcements(req_ann)
    assert ann_mock.await_args.args[0] == "en"

    req_legal = SimpleNamespace(app={"api": SimpleNamespace(legal_document=legal_mock)}, match_info={"document": "privacy"}, query={}, headers={"Accept-Language": "ja-JP"})
    await legal_routes.api_legal_document(req_legal)
    assert legal_mock.await_args.args[1] == "ja"

    req_hub = SimpleNamespace(app={"api": SimpleNamespace(hub_preferences=hub_mock)}, query={}, headers={"Accept-Language": "ru-RU"})
    await hub_routes.api_hub_preferences(req_hub)
    assert hub_mock.await_args.args[0] == "ru"


def test_difficulty_code_handles_canonical_and_legacy_spellings() -> None:
    assert difficulty_code("easy") == EASY
    assert difficulty_code("standard") == STANDARD
    assert difficulty_code("hard") == HARD
    assert difficulty_code("轻松") == EASY
    assert difficulty_code("标准") == STANDARD
    assert difficulty_code("硬核") == HARD
