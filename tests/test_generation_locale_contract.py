"""Offline cross-locale regression cases. Run from repo root with python -m pytest."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import pytest
from src.engine.language import SUPPORTED_LANGUAGES, normalize_language
from src.generation import creator
from src.localization.policy import LOCALES
from src.webui.routes import generation as routes
from src.webui.services import generation, assistant
from src.webui.request_language import preferred_language

LANGS = sorted(tag for tag in SUPPORTED_LANGUAGES if LOCALES[tag]["status"] == "active")


def deps():
    return NS(
        llm_configuration_error=lambda lang: None,
        llm_client=NS(),
        text_gen_max_tokens=500,
        character_gen_max_tokens=500,
        registry=None,
        list_plugins=lambda: {},
        parse_game_key=lambda key: key,
    )


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize(
    "kind", ["character", "rule_card", "world", "rule", "lorebook", "text"]
)
@pytest.mark.asyncio
async def test_output_instructions(kind, lang):
    # An exact duplicate of a different language's full prompt pair is a red flag.
    # A shared prompt plus a language-specific output instruction passes.
    class Captured(BaseException):
        pass

    d = deps()

    async def probe(tag):
        messages = []

        async def record(**kw):
            messages.append((kw["system_prompt"], kw["user_message"]))
            raise Captured()

        d.llm_client.call = record
        rule = NS(
            attributes=[],
            classes=[],
            attribute_points=0,
            skill_pools={},
            special_stats=[],
            rule_name="R",
            rule_name_en="R",
            attribute_keys=[],
            template={},
            max_skills=3,
        )
        with pytest.raises(Captured):
            if kind == "text":
                await generation.generate_text(d, "Probe", language=tag)
            elif kind == "rule":
                await creator.generate_rule(
                    d.llm_client,
                    "Probe",
                    language=tag,
                    source_rule={},
                    source_rule_id="a",
                    rule_id="b",
                )
            elif kind == "world":
                await creator.generate_world(d.llm_client, "Probe", language=tag)
            elif kind == "lorebook":
                await creator.generate_lorebook_entries(
                    d.llm_client, "Probe", language=tag
                )
            else:
                await creator.generate_character(
                    d.llm_client,
                    "Probe",
                    language=tag,
                    rule=rule if kind == "rule_card" else None,
                )
        return messages[0]

    actual = await probe(lang)
    system, user = actual
    assert "Probe" in user
    assert "{output_language}" not in system and "{base_language}" not in system
    if lang == "ru":
        assert "Russian" in system or "русск" in system.lower()
        assert "natural English" not in system
    if kind in {"character", "rule_card"}:
        assert '"character_name"' in system
    if kind in {"world", "lorebook"}:
        assert "visibility" in system and "secret" in system
    for other in ("zh-CN", "en"):
        if lang != other:
            assert actual != await probe(other), (
                f"{kind} {lang} has the exact {other} prompt pair"
            )


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("kind", ["character", "world", "rule", "text"])
@pytest.mark.asyncio
async def test_header_fallback(kind, lang):
    method = AsyncMock(return_value={"ok": True})
    req = NS(
        headers={"Accept-Language": lang, "X-TRPG-Confirm": "true"},
        app={"api": NS(**{"generate_" + kind: method})},
        json=AsyncMock(return_value={"prompt": "Probe"}),
    )
    await getattr(routes, "api_generate_" + kind)(req)
    assert method.await_args.kwargs["language"] == lang


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.asyncio
async def test_rule_and_generation_share_game_language(lang, monkeypatch):
    d = deps()
    seen = []
    d.get_instance = lambda key: NS(language=lang)
    d.load_rule_by_id = lambda key, locale: seen.append(locale) or object()
    generate = AsyncMock(return_value={"name": "Probe"})
    monkeypatch.setattr(creator, "generate_character", generate)
    await generation.generate_character(
        d, "Probe", game_key="web|x|1", rule_id="r", language=""
    )
    assert generate.await_args.kwargs["language"] == lang
    assert seen == [lang]


@pytest.mark.parametrize("tag", ["ja-JP", "en-CA", "de-DE", "ru-RU", "zh-CN"])
def test_regional_api_tags(tag):
    assert normalize_language(tag) == preferred_language(tag)


@pytest.mark.parametrize("kind", ["offline", "prompt"])
@pytest.mark.parametrize("lang", LANGS)
def test_assistant_fallback(kind, lang):
    def render(locale):
        if kind == "prompt":
            return assistant._system_prompt(deps(), locale)
        return assistant._offline_configuration_answer("API", locale)

    if lang != "zh-CN":
        assert render(lang) != render("zh-CN")
        assert "当前实例已安装插件" not in render(lang)
        assert "webui.services.assistant." not in render(lang)
    else:
        assert render(lang)


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("kind", ["export_readme", "bot_ack"])
def test_other_defaults(kind, lang):
    from src.webui.services.content_pack_export import _default_readme
    from src.bots.bridge_core.presenters import format_action_result

    def render(tag):
        if kind == "bot_ack":
            return format_action_result({}, tag)
        return _default_readme("Probe", "", True, False, False, language=tag)

    assert render(lang)
    if lang != "zh-CN":
        assert render(lang) != render("zh-CN")


@pytest.mark.parametrize("lang", ["ja", "de", "ru"])
@pytest.mark.asyncio
async def test_generated_rule_can_be_read_in_its_own_language(lang, monkeypatch):
    from src.engine.language import localized_field

    draft = {
        "rule_name": "Local", "rule_name_en": "English",
        "attributes": [{"key": "str", "name": "Local stat", "name_en": "English stat"}],
        "classes": [{"name": "Base", f"name_{lang}": "Preferred"}],
        "skill_pools": {"Base": ["Local skill"]},
    }
    monkeypatch.setattr(creator, "_call_json_with_repair", AsyncMock(return_value=draft))
    data = await creator.generate_rule(
        None, "Probe", source_rule={}, source_rule_id="source", rule_id="probe", language=lang
    )
    assert localized_field(data, "rule_name", lang) == "Local"
    assert localized_field(data["attributes"][0], "name", lang) == "Local stat"
    assert localized_field(data["classes"][0], "name", lang) == "Preferred"
    assert data["attributes"][0]["key"] == "str"
    assert data["rule_name_en"] == "English"
    assert data[f"skill_pools_{lang}"] is not data["skill_pools"]


@pytest.mark.parametrize(("body", "expected"), [
    ({"language": "ja-JP"}, "ja"),
    ({"language": "  "}, "de"),
    ({"game_key": "web|x|1"}, ""),
    ({"game_key": "web|x|1", "language": "ru"}, "ru"),
])
@pytest.mark.asyncio
async def test_ui_language_does_not_override_content_or_game(body, expected):
    handler = AsyncMock(return_value={"ok": True})
    req = NS(headers={"Accept-Language": "de-DE,en;q=0.5"}, app={"api": NS(generate_character=handler)}, json=AsyncMock(return_value=body))
    await routes.api_generate_character(req)
    assert handler.await_args.kwargs["language"] == expected


@pytest.mark.parametrize("lang", ["ja", "de", "ru"])
def test_missing_translation_falls_back_per_key_without_changing_locale(lang, monkeypatch):
    from src.localization import messages

    prefix = "webui.services.assistant."
    messages.catalog_keys(lang)
    monkeypatch.setitem(messages._translations.container, lang, {prefix + "guide": "Local"})
    token = messages.set_request_language(lang)
    try:
        assert messages.t(prefix + "guide") == "Local"
        assert assistant._offline_configuration_answer("API", lang) == assistant._offline_configuration_answer("API", "en")
        assert messages.request_language() == lang
        assert messages.t(prefix + "guide") == "Local"
    finally:
        messages.reset_request_language(token)


@pytest.mark.parametrize("lang", ["ja", "de", "ru"])
@pytest.mark.asyncio
async def test_missing_prompt_translation_preserves_output_language(lang, monkeypatch):
    from src.engine.language import language_name
    from src.localization import messages

    messages.catalog_keys(lang)
    monkeypatch.setitem(messages._translations.container, lang, {})
    d = deps()
    d.llm_client.call = AsyncMock(return_value="OK")
    await generation.generate_text(d, "Probe", language=lang)
    system = d.llm_client.call.await_args.kwargs["system_prompt"]
    assert language_name(lang) in system
    assert "natural English" not in system


def test_v3_audit_allows_partial_community_catalogs(tmp_path, monkeypatch):
    from scripts import audit_v3_locales as audit

    monkeypatch.setattr(audit, "V3_SRC", tmp_path)
    monkeypatch.setattr(audit, "LOCALES_DIR", tmp_path)
    for lang in audit.REQUIRED_LOCALES:
        data = '{"example":"OK"}' if lang in ("zh-CN", "en") else '{}'
        (tmp_path / f"{lang}.json").write_text(data, encoding="utf-8")
    assert audit.audit()[0] == []
    assert audit.audit(strict=True)[0] == []


def test_v3_audit_decouples_pr_mode_from_strict_release_parity(tmp_path, monkeypatch):
    from scripts import audit_v3_locales as audit

    monkeypatch.setattr(audit, "V3_SRC", tmp_path)
    monkeypatch.setattr(audit, "LOCALES_DIR", tmp_path)
    (tmp_path / "en.json").write_text('{"onlyEn":"Hello"}', encoding="utf-8")
    (tmp_path / "zh-CN.json").write_text('{"onlyZh":"你好"}', encoding="utf-8")
    for lang in ("ja", "de", "ru"):
        (tmp_path / f"{lang}.json").write_text("{}", encoding="utf-8")
    (tmp_path / "App.vue").write_text(
        "<template>{{ t('onlyEn') }} {{ t('onlyZh') }}</template>", encoding="utf-8"
    )

    # PR mode (default): either core locale satisfies static key references without blocking.
    assert audit.audit(strict=False)[0] == []
    # Strict release mode: flags both parity gaps and incomplete static key references.
    strict_errors = audit.audit(strict=True)[0]
    assert any("locale-parity" in err for err in strict_errors)
    assert any("missing-key" in err for err in strict_errors)

    # Unknown key missing from BOTH core locales is still blocked in PR mode.
    (tmp_path / "App.vue").write_text("<template>{{ t('missingEverywhere') }}</template>", encoding="utf-8")
    pr_errors = audit.audit(strict=False)[0]
    assert any("missingEverywhere" in err for err in pr_errors)

    # Empty string, non-string, placeholder mismatch, and structural conflicts fail even in PR mode.
    (tmp_path / "App.vue").write_text("<template>{{ t('onlyEn') }}</template>", encoding="utf-8")
    (tmp_path / "en.json").write_text(
        '{"onlyEn":"Hello {name}","badEmpty":"","badType":null,"conflict":{"nested":"x"}}',
        encoding="utf-8",
    )
    (tmp_path / "zh-CN.json").write_text(
        '{"onlyEn":"你好 {wrong}","conflict":"scalar"}',
        encoding="utf-8",
    )
    guard_errors = audit.audit(strict=False)[0]
    assert any("[empty-value]" in err and "badEmpty" in err for err in guard_errors)
    assert any("[invalid-value]" in err and "badType" in err for err in guard_errors)
    assert any("[placeholder-mismatch]" in err and "onlyEn" in err for err in guard_errors)
    assert any("[structure-conflict]" in err and "conflict" in err for err in guard_errors)

    # Unknown CLI flags fail closed rather than silently downgrading to PR mode.
    with pytest.raises(SystemExit) as exc_info:
        audit.main(["--strict-parity"])
    assert exc_info.value.code != 0
