from pathlib import Path

import src.commands.prompt_composer as prompt_module
from src.commands.prompt_composer import PromptComposer
from src.engine.game_instance import GameInstance
from src.engine.language import (
    DEFAULT_LANGUAGE,
    content_locale_candidates,
    gm_language_instruction,
    localized_field,
    localized_text,
    normalize_language,
)


def test_language_normalization_accepts_english_aliases():
    assert DEFAULT_LANGUAGE == "pt-BR"
    assert normalize_language("en-US") == "en"
    assert normalize_language("english") == "en"
    assert normalize_language("zh_CN") == "zh-CN"
    assert normalize_language("unknown") == "pt-BR"
    assert normalize_language("pt_BR") == "pt-BR"
    assert normalize_language("pt") == "pt-BR"


def test_game_instance_persists_language_roundtrip():
    inst = GameInstance(game_key=("web", "english_room", "bot"), language="en")

    data = inst.to_dict()
    restored = GameInstance.from_dict(data)

    assert data["language"] == "en"
    assert restored.language == "en"
    assert restored.to_llm_view()["language"] == "en"


def test_gm_prompt_appends_english_language_instruction(tmp_path: Path, monkeypatch):
    prompts = tmp_path / "prompts"
    rules = tmp_path / "rules"
    prompts.mkdir()
    rules.mkdir()
    (prompts / "gm_system_zh.md").write_text("BASE GM PROMPT", encoding="utf-8")
    inst = GameInstance(game_key=("web", "english_room", "bot"), language="en")
    monkeypatch.setattr(prompt_module, "_GM_PROMPT_CACHE", None)

    prompt = PromptComposer(prompts, rules).compose_gm_prompt(inst)

    assert "BASE GM PROMPT" in prompt
    assert "QUICK_ACTIONS" in prompt


def test_gm_prompt_cache_is_scoped_to_the_prompt_directory(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(prompt_module, "_GM_PROMPT_CACHE", {})
    first, second = tmp_path / "first", tmp_path / "second"
    for directory, text in ((first, "FIRST TABLE PROMPT"), (second, "SECOND TABLE PROMPT")):
        directory.mkdir()
        (directory / "gm_system_zh.md").write_text(text, encoding="utf-8")

    assert PromptComposer(first, tmp_path).load_gm_prompt() == "FIRST TABLE PROMPT"
    assert PromptComposer(second, tmp_path).load_gm_prompt() == "SECOND TABLE PROMPT"


def test_auto_storyboard_prompt_does_not_allow_none_instead_of_panel(tmp_path: Path, monkeypatch):
    prompts = tmp_path / "prompts"
    rules = tmp_path / "rules"
    prompts.mkdir()
    rules.mkdir()
    (prompts / "gm_system_zh.md").write_text("BASE GM PROMPT", encoding="utf-8")
    inst = GameInstance(game_key=("web", "storyboard", "bot"), language="zh-CN")
    monkeypatch.setattr(prompt_module, "_GM_PROMPT_CACHE", None)

    composer = PromptComposer(prompts, rules)
    composer.set_auto_storyboard(True)
    prompt = composer.compose_gm_prompt(inst)

    assert "SCENE_PANEL" in prompt
    assert "禁止只输出 NONE 代替分镜" in prompt


def test_language_instruction_keeps_protocol_tags_in_english_mode():
    instruction = gm_language_instruction("en")

    assert "HP" in instruction
    assert "GOLD" in instruction
    assert "LOOT" in instruction
    assert "SCENE" in instruction


def test_portuguese_instruction_keeps_protocol_tags_stable():
    instruction = gm_language_instruction("pt-BR")

    assert "português brasileiro" in instruction
    for tag in ("HP", "REWARD", "GOLD", "LOOT", "SCENE", "PRIVATE", "QUICK_ACTIONS", "NONE"):
        assert tag in instruction


def test_localized_text_falls_back_to_english_for_missing_locale_text():
    texts = {"zh-CN": "中文", "en": "English"}
    # ja 缺失时回退 en，而非 zh-CN。
    assert localized_text("ja", texts) == "English"
    # English is the official fallback; Chinese is not used as a fallback.
    assert localized_text("en", {"zh-CN": "中文"}, "Fallback") == "Fallback"
    # A missing Chinese entry also falls back to English.
    assert localized_text("zh-CN", {"en": "English"}, "兜底") == "English"
    # A locale without an entry falls back to English.
    assert localized_text("pt-BR", {"en": "English", "zh-CN": "中文"}) == "English"


def test_localized_field_falls_back_to_english_suffix_for_ja():
    template = {"name": "中文名", "name_en": "English Name"}
    # ja 缺失 _ja 字段 → 回退 _en 字段。
    assert localized_field(template, "name", "ja") == "English Name"
    # zh-CN 用原字段。
    assert localized_field(template, "name", "zh-CN") == "中文名"
    # en 用 _en 字段。
    assert localized_field(template, "name", "en") == "English Name"
    # 无 _en 时回退原字段。
    assert localized_field({"name": "中文名"}, "name", "ja") == "中文名"


def test_prompt_composer_passes_game_language_to_world_and_rule_loaders():
    root = Path(__file__).resolve().parents[1]
    instance = GameInstance(
        game_key=("web", "locale-runtime", "bot"),
        world_id="default_fantasy",
        rule_id="freeform_fantasy",
        language="en",
    )
    calls: list[tuple[str, str]] = []

    def load_world(world_id: str, language: str):
        calls.append((world_id, language))
        from src.content.worlds import load_world_template
        return load_world_template(root / "templates" / "worlds", world_id, language)

    context = PromptComposer(
        root / "prompts", root / "templates" / "rules",
    ).load_rule_context(instance, load_world)

    assert ("default_fantasy", "en") in calls
    assert context.world_data["active_locale"] == "en"
    assert context.rule.rule_name == "Classic Fantasy Freeform"


ROOT = Path(__file__).resolve().parents[1]


def test_content_locale_candidates_insert_english_before_the_chinese_core():
    assert content_locale_candidates("ru") == ["ru", "en"]
    assert content_locale_candidates("de") == ["de", "en"]
    assert content_locale_candidates("ru-RU") == ["ru-RU", "ru", "en"]
    assert content_locale_candidates("") == []


def test_content_locale_candidates_never_send_chinese_through_english():
    # The core template file already holds the Chinese text, so a Chinese
    # request must fall through to it rather than pick up an English overlay.
    assert "en" not in content_locale_candidates("zh-CN")
    assert "en" not in content_locale_candidates("zh")


def test_world_template_falls_back_to_english_for_a_locale_without_content(tmp_path: Path):
    import json

    from src.content.worlds import load_world_template

    # A world shipping only core (zh-CN) + en overlay must fall back to English
    # for any non-Chinese locale without its own overlay (rather than leaking Chinese).
    tmp_worlds = tmp_path / "worlds"
    (tmp_worlds / "locales" / "en").mkdir(parents=True)
    (tmp_worlds / "sample.json").write_text(
        json.dumps({
            "world_schema_version": 2,
            "world_id": "sample",
            "world_name": "灰雾港",
            "description": "中文简介",
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (tmp_worlds / "locales" / "en" / "sample.json").write_text(
        json.dumps({
            "locale_schema_version": 1,
            "locale": "en",
            "target": {"kind": "world", "id": "sample"},
            "fields": {"world_name": "Greymoor", "description": "English summary"},
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    chinese = load_world_template(tmp_worlds, "sample", "zh-CN") or {}
    english = load_world_template(tmp_worlds, "sample", "en") or {}
    russian_fallback = load_world_template(tmp_worlds, "sample", "ru") or {}

    assert english.get("active_locale") == "en"
    assert russian_fallback.get("active_locale") == "en"
    assert russian_fallback.get("world_name") == english.get("world_name")
    assert chinese.get("world_name") != english.get("world_name")
    assert english.get("world_name")

    # Built-in worlds now ship their own ru overlay and load Russian directly.
    builtin_worlds = ROOT / "templates" / "worlds"
    builtin_ru = load_world_template(builtin_worlds, "greymoor", "ru") or {}
    builtin_en = load_world_template(builtin_worlds, "greymoor", "en") or {}
    assert builtin_ru.get("active_locale") == "ru"
    assert builtin_ru.get("world_name") and builtin_ru.get("world_name") != builtin_en.get("world_name")


def test_rule_locale_falls_back_to_english_but_keeps_its_own_translation():
    from src.rules.rule_system import RuleSystem

    rules = ROOT / "templates" / "rules"
    assert RuleSystem.path_for(rules, "dnd5e", "en").parent.name == "en"
    # ja ships its own overlay and must keep it.
    assert RuleSystem.path_for(rules, "dnd5e", "ja").parent.name == "ja"
    # ru and de ship none, and English beats the Chinese core.
    for language in ("ru", "de"):
        assert RuleSystem.path_for(rules, "dnd5e", language).parent.name == "en"
    # Chinese still resolves to the core file, not to an overlay.
    assert RuleSystem.path_for(rules, "dnd5e", "zh-CN").name == "dnd5e.json"


def test_ruleset_bundle_selects_english_for_an_unsupported_locale():
    from src.rulesets.bundle import RulesetBundleLoader

    loader = RulesetBundleLoader(ROOT / "templates" / "rulesets")
    assert loader.load("dnd2024_srd", "zh-CN").locale == "zh-CN"
    assert loader.load("dnd2024_srd", "en").locale == "en"
    for language in ("ru", "de", "ja"):
        assert loader.load("dnd2024_srd", language).locale == "en"
    # No request at all still means the bundle default.
    assert loader.load("dnd2024_srd", "").locale == "zh-CN"


def test_default_character_sheet_carries_no_chinese_into_other_languages():
    import re

    from src.engine.character_utils import make_default_character

    templates = ROOT / "templates"
    han = re.compile(r"[\u4e00-\u9fff]")

    # A Chinese game keeps its Chinese sheet.
    chinese = make_default_character("T", "freeform_fantasy", templates, "zh-CN")
    assert han.search(str(chinese))

    # Every other language must not leak Chinese into the sheet, because the
    # sheet goes into the GM context and pulls narration back to Chinese.
    for language in ("en", "ru", "de"):
        sheet = make_default_character("T", "freeform_fantasy", templates, language)
        assert not han.search(str(sheet)), f"Chinese leaked into the {language} sheet"
        assert sheet["race"]
        assert sheet["inventory"][0]["name"]
        assert sheet["resources"]["hp"]["label"]

    # ja ships its own rule locale and must keep its own script.
    japanese = make_default_character("T", "freeform_fantasy", templates, "ja")
    assert japanese["race"] == "人間"
