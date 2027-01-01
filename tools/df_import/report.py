"""Zero-spoiler player report and spoiler-marked GM import record.

``report.json`` is what an importing agent may quote back to a player: it
contains titles, counts, doctor summary, artifact hashes and install/start
steps, but never node names/descriptions, monster names or stats, book text or
source excerpts.  :func:`scan_spoilers` enforces that with a token list built
from the plan itself before the report is written, matching ASCII tokens on
word/identifier boundaries and CJK tokens as substrings.

``private/import_record.json`` is the GM-only counterpart (marked ``SPOILER``)
that keeps the full plan and doctor issues for later maintenance.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from tools.df_import.build import CATALOG_DIR  # noqa: F401 - re-exported layout anchor
from tools.df_import.plan import normalize_plan

REPORT_SCHEMA_VERSION = 1
IMPORT_RECORD_SCHEMA_VERSION = 1
MIN_TOKEN_CHARS = 3
MIN_PHRASE_CHARS = 8

_IDENT_EDGE = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-")

_INSTALL_STEPS_ZH = [
    "在 DiceFrame 中打开插件/内容包管理，导入产物列表里的 .dfplugin 文件并启用。",
    "首次启用会校验并加载冒险包、世界模板与 GM 资料书；若提示已存在旧版本，先确认没有存档在使用旧包。",
]
_INSTALL_STEPS_EN = [
    "Open the DiceFrame plugin / content-pack manager and install the .dfplugin artifact listed above, then enable it.",
    "Enabling validates and loads the adventure pack, world template and GM lorebook.",
]
_START_STEPS_ZH = [
    "新建游戏：规则选择 D&D 2024 SRD，世界选择本内容包提供的世界模板（按世界名称选择；若界面已自动选中则保持默认）。",
    "冒险选择本内容包自带的冒险标题，人数与角色按界面默认或自行创建。",
    "进入游戏后按 GM 引导推进；本包只含文字剧情与战斗遭遇，不含地图或图片资源。",
]
_START_STEPS_EN = [
    "Create a new game: pick the D&D 2024 SRD ruleset and this content pack's world template as the world.",
    "Choose the adventure shipped with this content pack; keep the default party or make your own.",
    "Follow the GM prompts in play; the pack ships text adventures and combat encounters only, no maps or images.",
]
_LIMITATIONS_ZH = [
    "不含图片与地图资源；原文图片仅用于转写参考。",
    "部分原文特性/条件/随机表以文字说明保留在描述或 GM 资料书中，未建模为独立机制。",
    "怪物与 NPC 数值以原文为准；与 SRD 目录不一致时使用包内数据。",
]
_LIMITATIONS_EN = [
    "No images or maps are shipped; source page images are transcription references only.",
    "Some source traits/conditions/random tables are preserved as text in descriptions or the GM lorebook.",
    "Monster and NPC stats follow the source text; the pack uses its own records where they differ from the SRD.",
]


def spoiler_tokens(plan: dict[str, Any]) -> list[str]:
    """Every in-game secret string that must never appear in ``report.json``."""

    tokens: set[str] = set()

    def add(value: Any, minimum: int = MIN_TOKEN_CHARS) -> None:
        text = str(value or "").strip()
        if len(text) >= minimum:
            tokens.add(text)

    normalized = normalize_plan(plan)
    adventure = normalized.get("adventure") or {}
    for node in adventure.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        add(node.get("id"))
        add(node.get("name"))
        add(node.get("description"), MIN_PHRASE_CHARS)
    for field in ("objectives", "milestones"):
        for item in adventure.get(field) or []:
            if isinstance(item, dict):
                add(item.get("id"))
                add(item.get("name"))
    for field, id_field in (
        ("monsters", "profile_id"),
        ("npcs", "statblock_id"),
        ("encounters", "encounter_id"),
        ("items", "item_id"),
    ):
        for record in (normalized.get("catalogs") or {}).get(field) or []:
            if not isinstance(record, dict):
                continue
            add(record.get(id_field))
            add(record.get("name"))
            add(record.get("description"), MIN_PHRASE_CHARS)
    book = (normalized.get("world") or {}).get("book") or {}
    for entry in book.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        add(entry.get("id"))
        add(entry.get("name"))
        add(entry.get("content"), MIN_PHRASE_CHARS)
    template = (normalized.get("world") or {}).get("template") or {}
    for field in ("description", "world_setting", "starter_scene"):
        add(template.get(field), MIN_PHRASE_CHARS + 4)
    for asset in (normalized.get("media") or {}).get("assets") or []:
        if isinstance(asset, dict):
            add(asset.get("asset_id"))
    return sorted(tokens, key=len, reverse=True)


def allowed_report_titles(plan: dict[str, Any]) -> list[str]:
    """Titles the report is explicitly allowed to carry."""

    raw_module = plan.get("module")
    module: dict[str, Any] = raw_module if isinstance(raw_module, dict) else {}
    raw_world = plan.get("world")
    world: dict[str, Any] = raw_world if isinstance(raw_world, dict) else {}
    raw_template = world.get("template")
    template: dict[str, Any] = raw_template if isinstance(raw_template, dict) else {}
    titles = [
        str(module.get("name") or ""),
        str(template.get("world_name") or ""),
    ]
    return [title for title in titles if title]


def _token_matcher(token: str) -> re.Pattern[str]:
    """Match ``token`` without matching inside a longer ASCII identifier/word."""

    folded = token.casefold()
    prefix = "(?<![a-z0-9_-])" if folded[0] in _IDENT_EDGE else ""
    suffix = "(?![a-z0-9_-])" if folded[-1] in _IDENT_EDGE else ""
    return re.compile(prefix + re.escape(folded) + suffix)


def scan_spoilers(text: str, plan: dict[str, Any]) -> list[str]:
    """Return spoiler tokens found in ``text`` (empty list = clean).

    ASCII tokens (ids, names, phrases) respect word boundaries so a short
    token never fires on the middle of a longer word; CJK tokens still match
    as substrings because those scripts are not space-delimited.
    """

    haystack = text.casefold()
    for title in allowed_report_titles(plan):
        haystack = haystack.replace(title.casefold(), " ")
    found: list[str] = []
    for token in spoiler_tokens(plan):
        if _token_matcher(token).search(haystack):
            found.append(token)
    return found


def _string_values(payload: Any) -> list[str]:
    if isinstance(payload, str):
        return [payload]
    if isinstance(payload, dict):
        values: list[str] = []
        for value in payload.values():
            values.extend(_string_values(value))
        return values
    if isinstance(payload, list):
        values = []
        for item in payload:
            values.extend(_string_values(item))
        return values
    return []


def scan_report_payload(payload: Any, plan: dict[str, Any]) -> list[str]:
    """Scan only the *values* of a report payload (keys are schema words)."""

    joined = "\n".join(_string_values(payload))
    return scan_spoilers(joined, plan)


def _steps(plan: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    language = str((plan.get("module") or {}).get("language") or "zh-CN")
    if language.lower().startswith("zh"):
        return list(_INSTALL_STEPS_ZH), list(_START_STEPS_ZH), list(_LIMITATIONS_ZH)
    return list(_INSTALL_STEPS_EN), list(_START_STEPS_EN), list(_LIMITATIONS_EN)


def _counts(plan: dict[str, Any]) -> dict[str, int]:
    adventure = plan.get("adventure") or {}
    catalogs = plan.get("catalogs") or {}
    world = plan.get("world") or {}
    book_entries = ((world.get("book") or {}).get("entries") or []) if isinstance(world, dict) else []
    return {
        "nodes": len(adventure.get("nodes") or []),
        "chapters": len(adventure.get("chapters") or []),
        "objectives": len(adventure.get("objectives") or []),
        "milestones": len(adventure.get("milestones") or []),
        "monsters": len(catalogs.get("monsters") or []),
        "encounters": len(catalogs.get("encounters") or []),
        "npcs": len(catalogs.get("npcs") or []),
        "items": len(catalogs.get("items") or []),
        "book_entries": len(book_entries),
        "degradations": len(plan.get("degradations") or []),
        "decisions": len(plan.get("decisions") or []),
    }


def build_report(
    plan_raw: dict[str, Any],
    *,
    doctor_report: dict[str, Any],
    artifacts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble the zero-spoiler report for one imported module."""

    plan = normalize_plan(plan_raw)
    module = plan.get("module") or {}
    issues = [item for item in doctor_report.get("issues") or [] if isinstance(item, dict)]
    blockers = [item for item in issues if item.get("severity") == "blocker"]
    warnings = [item for item in issues if item.get("severity") == "warning"]
    smoke = doctor_report.get("smoke") or {}
    combat = [item for item in smoke.get("combat") or [] if isinstance(item, dict)]
    settled = sum(
        1 for record in combat
        if record.get("started") and not record.get("errors")
        and record.get("outcome") in ("ended", "victory", "defeat")
    )
    install_steps, start_steps, limitations = _steps(plan)
    counts = _counts(plan)
    counts["warnings"] = len(warnings)
    counts["blockers"] = len(blockers)
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "generated_by": "df-import report",
        "module": {
            "title": str(module.get("name") or ""),
            "language": str(module.get("language") or ""),
            "version": str(module.get("version") or ""),
        },
        "counts": counts,
        "doctor": {
            "ok": bool(doctor_report.get("ok")),
            "blockers": len(blockers),
            "warnings": len(warnings),
            "warning_codes": sorted({str(item.get("code") or "") for item in warnings}),
            "plan_digest": str(doctor_report.get("plan_digest") or ""),
            "package_digest": str(doctor_report.get("package_digest") or ""),
            "smoke": {
                "ok": bool(smoke.get("ok")),
                "combat_encounters": len(combat),
                "combat_settled": settled,
            },
        },
        "artifacts": list(artifacts or []),
        "install": install_steps,
        "start": start_steps,
        "known_limitations": limitations,
    }


def build_import_record(
    plan_raw: dict[str, Any],
    *,
    doctor_report: dict[str, Any],
    artifacts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble the GM-only import record (contains spoilers by design)."""

    plan = normalize_plan(plan_raw)
    module = plan.get("module") or {}
    world = plan.get("world") or {}
    return {
        "SPOILER": True,
        "note": "SPOILER — GM only. Do not share with players; contains full plan and doctor issues.",
        "record_schema_version": IMPORT_RECORD_SCHEMA_VERSION,
        "generated_by": "df-import report",
        "module": {
            "plugin_id": str(module.get("plugin_id") or ""),
            "adventure_id": str(module.get("adventure_id") or ""),
            "name": str(module.get("name") or ""),
            "version": str(module.get("version") or ""),
            "language": str(module.get("language") or ""),
            "world_id": str(world.get("world_id") or ""),
            "world_policy": str(module.get("world_policy") or ""),
        },
        "plan_digest": str(doctor_report.get("plan_digest") or ""),
        "package_digest": str(doctor_report.get("package_digest") or ""),
        "artifacts": list(artifacts or []),
        "doctor": {
            "ok": bool(doctor_report.get("ok")),
            "issues": list(doctor_report.get("issues") or []),
            "checks": doctor_report.get("checks") or {},
        },
        "smoke": doctor_report.get("smoke") or {},
        "plan": plan,
    }


def artifact_entry(kind: str, path: str | Path) -> dict[str, Any] | None:
    """Describe one artifact file with its size and sha256."""

    import hashlib

    file_path = Path(path)
    if not file_path.is_file():
        return None
    payload = file_path.read_bytes()
    return {
        "kind": kind,
        "name": file_path.name,
        "path": str(file_path),
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def write_json(path: str | Path, payload: Any) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return target


__all__ = [
    "artifact_entry",
    "build_import_record",
    "build_report",
    "scan_spoilers",
    "spoiler_tokens",
    "write_json",
]
