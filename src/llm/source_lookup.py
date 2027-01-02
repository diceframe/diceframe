"""Localized prompt, tool schema and excerpt rendering for source lookup (R3b-2).

Pure formatting only: no I/O, no state writes, no ruleset imports. The bounded
read-only lookup loop lives in ``src/commands/source_lookup.py`` and reuses the
R3b-1 ``AdventureSourceReader`` for every read.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from src.localization.messages import t as _message_t

READ_SOURCE_TOOL_NAME = "read_adventure_source"


def _t(key: str, language: str, **params: Any) -> str:
    return _message_t(f"llm.source_lookup.{key}", language, **params)


def source_lookup_system_prompt(language: str, read_scope: Sequence[str]) -> str:
    refs = "\n".join(f"- {ref}" for ref in read_scope)
    return _t("system_prompt", language, refs=refs)


def read_source_tool(language: str) -> dict[str, Any]:
    """Single read-only function tool; it has no write/advance/reveal action."""
    return {
        "type": "function",
        "function": {
            "name": READ_SOURCE_TOOL_NAME,
            "description": _t("tool_description", language),
            "parameters": {
                "type": "object",
                "properties": {
                    "refs": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": _t("refs_description", language),
                    },
                },
                "required": ["refs"],
                "additionalProperties": False,
            },
        },
    }


def format_source_block(language: str, ref: str, block: dict[str, Any]) -> str:
    """Render one logical block with its full untruncated text."""
    title = str(block.get("name") or "").strip()
    lines = [f"### [{ref}] {title}".rstrip()]
    path = [str(part) for part in block.get("section_path") or [] if str(part)]
    if path:
        separator = _t("path_separator", language)
        lines.append(_t("path_label", language, path=separator.join(path)))
    lines.append(str(block.get("text") or ""))
    return "\n".join(lines)


def format_source_section_page(language: str, payload: dict[str, Any]) -> str:
    """Render one whole-block section page; incompleteness names the next cursor."""
    ref = str(payload.get("ref") or "")
    raw_section = payload.get("section")
    section: dict[str, Any] = raw_section if isinstance(raw_section, dict) else {}
    title = str(section.get("title") or "").strip()
    lines = [f"### [{ref}] {title}".rstrip()]
    path = [str(part) for part in section.get("path") or [] if str(part)]
    if path:
        separator = _t("path_separator", language)
        lines.append(_t("section_path_label", language, path=separator.join(path)))
    for block in payload.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        block_ref = str(block.get("ref") or "")
        block_name = str(block.get("name") or "").strip()
        lines.append("")
        lines.append(f"#### [{block_ref}] {block_name}".rstrip())
        lines.append(str(block.get("text") or ""))
    if not payload.get("complete"):
        lines.append("")
        lines.append(_t(
            "section_more_blocks",
            language,
            returned=int(payload.get("returned_blocks") or 0),
            total=int(payload.get("total_blocks") or 0),
            cursor=str(payload.get("next_cursor") or ""),
        ))
    return "\n".join(lines)


def format_lookup_injection(language: str, excerpts: Sequence[str]) -> str:
    """Temporary per-turn block appended to the user context (never persisted)."""
    parts = [item for item in excerpts if item]
    if not parts:
        return ""
    return "\n\n".join([_t("excerpts_heading", language), *parts])


__all__ = [
    "READ_SOURCE_TOOL_NAME",
    "format_lookup_injection",
    "format_source_block",
    "format_source_section_page",
    "read_source_tool",
    "source_lookup_system_prompt",
]
