"""Tests for user-level system prompt override storage & instant cache clear."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.commands.prompt_composer import PromptComposer
from src.content.prompt_overrides import (
    configure_prompt_override_dir,
    list_prompt_templates,
    reset_prompt_override,
    resolve_prompt_text,
    save_prompt_override,
)


def test_prompt_override_save_resolve_and_reset(tmp_path: Path) -> None:
    prompts_dir = tmp_path / "prompts"
    data_dir = tmp_path / "data"
    prompts_dir.mkdir()
    (prompts_dir / "gm_system_zh.md").write_text("BUILTIN GM PROMPT", encoding="utf-8")

    try:
        configure_prompt_override_dir(data_dir / "prompts_override")
        composer = PromptComposer(prompts_dir, tmp_path / "rules")
        assert composer.load_gm_prompt(language="zh-CN") == "BUILTIN GM PROMPT"

        saved = save_prompt_override(data_dir, "gm_system_zh.md", "CUSTOM GM PROMPT")
        assert saved["ok"] is True
        assert saved["is_overridden"] is True
        assert resolve_prompt_text(prompts_dir, "gm_system_zh.md", data_dir=data_dir) == "CUSTOM GM PROMPT"
        # Cache invalidation makes PromptComposer pick up the override immediately
        assert composer.load_gm_prompt(language="zh-CN") == "CUSTOM GM PROMPT"

        templates = list_prompt_templates(prompts_dir, data_dir)
        assert len(templates) == 1
        assert templates[0]["is_overridden"] is True
        assert templates[0]["builtin_text"] == "BUILTIN GM PROMPT"

        reset = reset_prompt_override(data_dir, "gm_system_zh.md")
        assert reset["is_overridden"] is False
        assert composer.load_gm_prompt(language="zh-CN") == "BUILTIN GM PROMPT"
    finally:
        configure_prompt_override_dir(None)


def test_prompt_override_rejects_traversal_and_unknown_names(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        save_prompt_override(tmp_path, "../evil.md", "hack")
    with pytest.raises(ValueError):
        save_prompt_override(tmp_path, "unknown_prompt.md", "hack")
    with pytest.raises(ValueError):
        save_prompt_override(tmp_path, "gm_system_zh.md", "   ")
