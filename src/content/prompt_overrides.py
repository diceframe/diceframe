"""User-level system prompt override storage (``<data_dir>/prompts_override/``).

Keeps built-in ``prompts/*.md`` read-only so application updates never clobber
user customizations and owners can inspect built-in text or reset to default at
any time.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Callable

PROMPT_FAMILIES: tuple[str, ...] = ("gm_system", "assistant_system", "check_planner")
PROMPT_LANGS: tuple[str, ...] = ("zh", "en", "ja", "de", "ru")
ALLOWED_PROMPT_FILES: frozenset[str] = frozenset(
    f"{family}_{lang}.md" for family in PROMPT_FAMILIES for lang in PROMPT_LANGS
)
MAX_PROMPT_OVERRIDE_CHARS = 32_000
_FILENAME_RE = re.compile(r"^[a-z0-9_]+\.md$")

_OVERRIDE_DIR: Path | None = None
_CACHE_CLEAR_HOOKS: list[Callable[[], None]] = []


def register_prompt_cache_clear(callback: Callable[[], None]) -> None:
    if callback not in _CACHE_CLEAR_HOOKS:
        _CACHE_CLEAR_HOOKS.append(callback)


def _notify_cache_clear() -> None:
    for hook in list(_CACHE_CLEAR_HOOKS):
        try:
            hook()
        except Exception:
            pass


def configure_prompt_override_dir(path: Path | None) -> None:
    global _OVERRIDE_DIR
    _OVERRIDE_DIR = Path(path) if path is not None else None
    _notify_cache_clear()


def override_dir_for(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir) / "prompts_override"
    if _OVERRIDE_DIR is not None:
        return _OVERRIDE_DIR
    return Path(os.getenv("TRPG_DATA_DIR", "data")) / "prompts_override"


def validate_prompt_filename(filename: str) -> str:
    name = str(filename or "").strip()
    if not _FILENAME_RE.match(name) or name not in ALLOWED_PROMPT_FILES:
        raise ValueError(f"unsupported prompt template: {name!r}")
    return name


def resolve_prompt_text(
    prompts_dir: Path,
    filename: str,
    *,
    data_dir: Path | None = None,
) -> str | None:
    """Return user override text if present and non-empty, else built-in text, else None."""
    if filename in ALLOWED_PROMPT_FILES:
        override_path = override_dir_for(data_dir) / filename
        if override_path.is_file():
            text = override_path.read_text(encoding="utf-8")
            if text.strip():
                return text
    builtin_path = Path(prompts_dir) / filename
    if builtin_path.is_file():
        return builtin_path.read_text(encoding="utf-8")
    return None


def list_prompt_templates(prompts_dir: Path, data_dir: Path) -> list[dict[str, Any]]:
    ov_dir = override_dir_for(data_dir)
    items: list[dict[str, Any]] = []
    for family in PROMPT_FAMILIES:
        for lang in PROMPT_LANGS:
            filename = f"{family}_{lang}.md"
            builtin_path = Path(prompts_dir) / filename
            if not builtin_path.is_file():
                continue
            builtin_text = builtin_path.read_text(encoding="utf-8")
            ov_path = ov_dir / filename
            override_text = ov_path.read_text(encoding="utf-8") if ov_path.is_file() else ""
            is_overridden = bool(override_text.strip())
            items.append({
                "filename": filename,
                "family": family,
                "lang": lang,
                "builtin_text": builtin_text,
                "override_text": override_text if is_overridden else "",
                "is_overridden": is_overridden,
                "effective_text": override_text if is_overridden else builtin_text,
            })
    return items


def save_prompt_override(data_dir: Path, filename: str, content: str) -> dict[str, Any]:
    valid_name = validate_prompt_filename(filename)
    text = str(content or "")
    if not text.strip():
        raise ValueError("prompt override content cannot be empty; use reset to restore default")
    if len(text) > MAX_PROMPT_OVERRIDE_CHARS:
        raise ValueError(f"prompt override exceeds {MAX_PROMPT_OVERRIDE_CHARS} character limit")
    ov_dir = override_dir_for(data_dir)
    ov_dir.mkdir(parents=True, exist_ok=True)
    target = ov_dir / valid_name
    tmp = ov_dir / f".{valid_name}.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(target)
    configure_prompt_override_dir(ov_dir)
    return {"ok": True, "filename": valid_name, "is_overridden": True, "length": len(text)}


def reset_prompt_override(data_dir: Path, filename: str) -> dict[str, Any]:
    valid_name = validate_prompt_filename(filename)
    ov_dir = override_dir_for(data_dir)
    target = ov_dir / valid_name
    if target.is_file():
        target.unlink()
    configure_prompt_override_dir(ov_dir)
    return {"ok": True, "filename": valid_name, "is_overridden": False}
