"""Paper-style multi-column character sheet PNG renderer for DiceFrame bridges.

Ruleset-neutral: renders declarative sheet view models built from authoritative
DiceFrame character payloads without hardcoding any specific TRPG ruleset.
Reuses :func:`card_renderer._load_font` so hosts without CJK fonts fail
explicitly and let callers degrade cleanly to plain text.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.bots.bridge_core.card_renderer import BRAND_NAME, _load_font, brand_footer_for
from src.bots.bridge_core.language import bridge_language, bridge_use_english_fallback
from src.localization.messages import t

_NS = "bots.bridge_core.sheet_renderer"
_MAX_PORTRAIT_PIXELS = 25_000_000
_MAX_DETAIL_ROWS = 120
_MAX_DETAIL_ROW_CHARS = 500

SHEET_PAPER = "#f6f2e8"
SHEET_PANE = "#fdfbf6"
SHEET_HEADER_FILL = "#e9e4da"
SHEET_HIGHLIGHT = "#eee6d5"
SHEET_CELL = "#f3eee4"
SHEET_RULE = "#cec5b4"
SHEET_INK = "#27231f"
SHEET_MUTED = "#6d6459"
SHEET_ACCENT = "#7a3b1e"
SHEET_GOLD = "#815014"

_RARITY_KEYS: tuple[tuple[str, str], ...] = (
    ("rarity_artifact", "#7c3f00"),
    ("rarity_legendary", "#995100"),
    ("rarity_very_rare", "#6b2f8a"),
    ("rarity_rare", "#1d4f91"),
    ("rarity_uncommon", "#216b3b"),
)


def _loc(key: str, *, language: object) -> str:
    return t(f"{_NS}.{key}", language)


def _rarity_token_matches(token: str, lower: str) -> bool:
    if not token:
        return False
    if token.isascii():
        return re.search(rf"\b{re.escape(token)}\b", lower) is not None
    return token in lower


def item_rarity_ink(label: str) -> str | None:
    """Return subtle ink color matching rarity keywords in an equipment label."""
    lower = str(label or "").casefold()
    for key, color in _RARITY_KEYS:
        tokens = (t(f"{_NS}.{key}", "zh-CN").casefold(), t(f"{_NS}.{key}", "en").casefold())
        if any(_rarity_token_matches(token, lower) for token in tokens):
            return color
    return None


def _fit_text(text: str, font, max_width: int) -> str:
    value = str(text or "").strip()
    max_width = max(12, int(max_width))
    if not value or font.getlength(value) <= max_width:
        return value
    ellipsis = "…"
    ell_w = font.getlength(ellipsis)
    if ell_w >= max_width:
        return ""
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.getlength(value[:mid]) + ell_w <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo].rstrip() + ellipsis


def _safe_open_portrait(image_path: Path | str | None, size: tuple[int, int], *, fit: bool = False):
    if not image_path:
        return None
    from PIL import Image, ImageOps

    try:
        with Image.open(image_path) as raw_im:
            if raw_im.width <= 0 or raw_im.height <= 0 or raw_im.width * raw_im.height > _MAX_PORTRAIT_PIXELS:
                return None
            im = ImageOps.exif_transpose(raw_im).convert("RGB")
            return ImageOps.fit(im, size) if fit else ImageOps.contain(im, size)
    except Exception:
        return None


def _wrap_tokens(value: str, font, max_width: int) -> list[str]:
    result: list[str] = []
    max_width = max(24, int(max_width))
    for para in str(value or "").splitlines() or [""]:
        line = ""
        for word in re.findall(r"[!-~]+|[^!-~]", para):
            units = list(word) if font.getlength(word) > max_width else [word]
            for unit in units:
                if line and font.getlength(line + unit) > max_width:
                    result.append(line.rstrip())
                    line = ""
                line += unit if line else unit.lstrip()
        result.append(line.rstrip())
    return result


def build_sheet_overview_model(
    player: Mapping[str, Any],
    *,
    rule_attrs: Sequence[Mapping[str, Any]] = (),
    rule_meta: Mapping[str, Any] | None = None,
    quests: Sequence[Mapping[str, Any]] = (),
    language: str = "zh-CN",
    status_badge: str = "",
) -> dict[str, Any]:
    """Build a ruleset-neutral paper sheet overview model from server character data."""
    lang = bridge_language(language)
    raw_sheet = player.get("character_sheet")
    sheet: Mapping[str, Any] = raw_sheet if isinstance(raw_sheet, Mapping) else {}
    raw_profile = sheet.get("profile")
    profile: Mapping[str, Any] = raw_profile if isinstance(raw_profile, Mapping) else {}
    raw_identity = sheet.get("identity")
    identity_meta: Mapping[str, Any] = raw_identity if isinstance(raw_identity, Mapping) else {}

    name = str(player.get("character_name") or sheet.get("character_name") or player.get("user_id") or "").strip() or _loc("character_default", language=lang)
    identity_bits = [
        str(bit).strip()
        for bit in (
            sheet.get("race") or sheet.get("species"),
            sheet.get("class") or sheet.get("occupation"),
            identity_meta.get("background") or sheet.get("background"),
            (f"Lv.{sheet.get('level')}" if sheet.get("level") not in (None, "", 0) else ""),
        )
        if str(bit or "").strip()
    ]
    rule_name = str((rule_meta or {}).get("name") or (rule_meta or {}).get("display_name") or "").strip()
    badge_parts = [part for part in (rule_name, status_badge or _loc("character_sheet_badge", language=lang)) if part]

    # Column 1: Attributes
    raw_attrs_val = sheet.get("attributes")
    raw_attrs: Mapping[str, Any] = raw_attrs_val if isinstance(raw_attrs_val, Mapping) else {}
    attributes: list[dict[str, str]] = []
    seen_attrs: set[str] = set()
    for attr in rule_attrs:
        if not isinstance(attr, Mapping):
            continue
        key = str(attr.get("key") or "").strip()
        if not key:
            continue
        seen_attrs.add(key)
        label = str(attr.get("display_name") or attr.get("name") or key).strip()
        val = raw_attrs.get(key, 0)
        attributes.append({"label": label, "value": str(val), "note": key.upper() if key != label else ""})
    for key, val in raw_attrs.items():
        if str(key) in seen_attrs:
            continue
        attributes.append({"label": str(key), "value": str(val), "note": ""})

    # Column 2: Skills
    raw_skills_val = sheet.get("skills")
    raw_skills: list[Any] = raw_skills_val if isinstance(raw_skills_val, list) else []
    skills: list[dict[str, Any]] = []
    for item in raw_skills[:18]:
        if isinstance(item, Mapping):
            skill_name = str(item.get("name") or item.get("label") or "").strip()
            if not skill_name:
                continue
            val = item.get("value", "")
            trained = bool(item.get("proficient") or item.get("trained") or item.get("expertise"))
            skills.append({"label": skill_name, "value": str(val), "trained": trained})
        elif isinstance(item, str) and item.strip():
            skills.append({"label": item.strip(), "value": "", "trained": False})

    # Column 3: Combat & Resources
    stats: list[tuple[str, str]] = []
    hp = sheet.get("hp", 0)
    max_hp = sheet.get("max_hp", 0)
    stats.append(("HP", f"{hp}/{max_hp}"))
    for field, label in (
        ("ac", "AC"),
        ("armor_class", "AC"),
        ("initiative", _loc("initiative", language=lang)),
        ("speed", _loc("speed", language=lang)),
    ):
        val = sheet.get(field)
        if val not in (None, "") and not any(existing[0] == label for existing in stats):
            stats.append((label, str(val)))
    raw_resources = sheet.get("resources")
    resources: Mapping[str, Any] = raw_resources if isinstance(raw_resources, Mapping) else {}
    for key, value in list(resources.items())[:6]:
        if isinstance(value, Mapping):
            r_label = str(value.get("label") or key).strip()
            stats.append((r_label, f"{value.get('current', 0)}/{value.get('max', 0)}"))
        elif value not in (None, ""):
            stats.append((str(key), str(value)))

    # Column 4: Persona notes
    persona: list[tuple[str, str]] = []
    for label, value in (
        (_loc("appearance", language=lang), profile.get("appearance") or sheet.get("appearance")),
        (_loc("personality", language=lang), profile.get("personality") or sheet.get("personality")),
        (_loc("background", language=lang), profile.get("backstory") or identity_meta.get("background")),
        (_loc("ideals", language=lang), profile.get("ideals") or profile.get("motivation")),
    ):
        cleaned = str(value or "").strip()
        if cleaned:
            persona.append((label, cleaned[:140]))

    # Currency / Wealth bar
    currency_unit = ""
    currency_system = (rule_meta or {}).get("currency_system") if isinstance(rule_meta, Mapping) else None
    if isinstance(currency_system, Mapping):
        display_unit = str(currency_system.get("display_unit") or "").strip()
        for unit in currency_system.get("units") or []:
            if isinstance(unit, Mapping) and str(unit.get("id") or unit.get("name") or "") == display_unit:
                currency_unit = str(unit.get("name") or display_unit)
                break
    if not currency_unit and isinstance(rule_meta, Mapping):
        currency_unit = str(rule_meta.get("currency") or "").strip()
    gold_val = sheet.get("gold")
    wealth: tuple[str, str] | None = None
    if gold_val is not None:
        unit_suffix = f" {currency_unit}" if currency_unit else ""
        wealth = (_loc("wealth", language=lang), f"{gold_val}{unit_suffix}")

    # Equipment & Key items & Quests
    groups: list[tuple[str, list[str], bool]] = []
    raw_inventory = sheet.get("inventory")
    inventory_list = raw_inventory if isinstance(raw_inventory, list) else []
    inventory = [
        (str(item.get("name") or "").strip() if isinstance(item, Mapping) else str(item).strip())
        for item in inventory_list
    ]
    inventory = [item for item in inventory if item]
    if inventory:
        groups.append((_loc("equipment", language=lang), inventory[:18], True))
    raw_key_items = sheet.get("key_items")
    key_items_list = raw_key_items if isinstance(raw_key_items, list) else []
    key_items = [
        (str(item.get("name") or "").strip() if isinstance(item, Mapping) else str(item).strip())
        for item in key_items_list
    ]
    key_items = [item for item in key_items if item]
    if key_items:
        groups.append((_loc("key_items", language=lang), key_items[:12], True))
    quest_lines: list[str] = []
    for quest in list(quests)[:8]:
        if not isinstance(quest, Mapping):
            continue
        q_title = str(quest.get("title") or "").strip()
        if not q_title:
            continue
        status = str(quest.get("status") or "").strip()
        progress = str(quest.get("progress") or "").strip()
        tag = _loc("quest_done_tag" if status == "completed" else "quest_active_tag", language=lang)
        suffix = f" ({progress})" if progress else ""
        quest_lines.append(f"{tag} {q_title}{suffix}")
    if quest_lines:
        groups.append((_loc("quests", language=lang), quest_lines, False))

    return {
        "language": lang,
        "en": bridge_use_english_fallback(lang),
        "name": name,
        "badge": "  ·  ".join(badge_parts),
        "identity": " · ".join(identity_bits) if identity_bits else _loc("adventurer_default", language=lang),
        "attributes": attributes[:10],
        "skills": skills,
        "stats": stats[:10],
        "persona": persona,
        "wealth": wealth,
        "groups": groups,
    }


def format_sheet_overview_text(model: Mapping[str, Any]) -> str:
    """Build a plain-text fallback summary from the same overview ViewModel."""
    lang = str(model.get("language") or ("en" if model.get("en") else "zh-CN"))
    lines = [str(model.get("name") or ""), str(model.get("identity") or "")]
    stats = model.get("stats") or []
    if stats:
        lines.append("  |  ".join(f"{label} {value}" for label, value in stats))
    wealth = model.get("wealth")
    if wealth:
        lines.append(f"{wealth[0]}: {wealth[1]}")
    attrs = model.get("attributes") or []
    if attrs:
        lines.append("  |  ".join(f"{row['label']} {row['value']}" for row in attrs))
    skills = model.get("skills") or []
    if skills:
        skill_str = " · ".join(
            f"{'●' if row.get('trained') else ''}{row['label']}" + (f" {row['value']}" if row.get("value") != "" else "")
            for row in skills[:12]
        )
        lines.append(_loc("skills_prefix", language=lang) + skill_str)
    for entry in model.get("groups") or []:
        heading, items = entry[0], entry[1]
        lines.append(f"{heading}: {', '.join(items)}")
    return "\n".join(line for line in lines if line).strip()


def render_sheet_overview_png(
    out_dir: Path,
    model: Mapping[str, Any],
    *,
    image_path: Path | str | None = None,
    footer: str = "",
    brand_footer: str | None = None,
) -> Path:
    """Render a 1000px-wide multi-column paper character sheet PNG with DiceFrame branding."""
    from PIL import Image, ImageDraw

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    lang = str(model.get("language") or ("en" if model.get("en") else "zh-CN"))
    resolved_brand_footer = (brand_footer_for(lang) if brand_footer is None else str(brand_footer)).strip()

    title_font = _load_font(46, language=lang)
    metric_font = _load_font(30, language=lang)
    body_font = _load_font(22, language=lang)
    small_font = _load_font(18, language=lang)
    brand_font = _load_font(16, language=lang)

    width, left, right = 1000, 40, 960
    portrait = _safe_open_portrait(image_path, (144, 168), fit=False)

    name = str(model.get("name") or BRAND_NAME)
    badge = str(model.get("badge") or "")
    identity = str(model.get("identity") or "")
    hx = left
    hw = (right - left - 184) if portrait is not None else right - left
    name_lines = _wrap_tokens(name, title_font, hw - 12)
    identity_lines = _wrap_tokens(identity, body_font, hw - 12)
    badge_lines = _wrap_tokens(badge, small_font, hw - 12) if badge else []

    header_top = 66
    start = max(
        header_top + 26 * len(badge_lines) + 56 * len(name_lines) + 32 * len(identity_lines),
        252 if portrait is not None else 0,
    ) + 18

    attributes = list(model.get("attributes") or [])
    skills = list(model.get("skills") or [])
    stats = list(model.get("stats") or [])
    persona = list(model.get("persona") or [])
    if not persona:
        persona = [(_loc("col_persona", language=lang), _loc("no_persona", language=lang))]

    ability_w, skill_w, fight_w = 180, 234, 214
    person_w = right - left - ability_w - skill_w - fight_w - 36

    combat_wrapped = [(label, _wrap_tokens(val, small_font, fight_w - 24)) for label, val in stats]
    persona_wrapped = [(label, _wrap_tokens(val, small_font, person_w - 24)) for label, val in persona]

    attr_h = 66 + max(1, len(attributes)) * 58
    skill_h = 74 + max(1, len(skills)) * 27 + (24 if any(s.get("trained") for s in skills) else 0)
    fight_h = 70 + sum(28 + len(lines) * 23 + 10 for _, lines in combat_wrapped)
    persona_h = 64 + sum(28 + len(lines) * 24 + 12 for _, lines in persona_wrapped)
    split_height = max(240, attr_h, skill_h, fight_h, persona_h)

    wide_start = start + split_height + 14
    inner = right - left - 44
    gutter = 12
    wealth = model.get("wealth")

    def _build_grid(items: list[str], cols: int) -> tuple[int, list[tuple[list[tuple[list[str], str | None]], int]]]:
        cell_w = (inner - gutter * (cols - 1)) // cols
        entries = [(_wrap_tokens(item, small_font, cell_w - 24), item_rarity_ink(item)) for item in items]
        grid_rows = [entries[i:i + cols] for i in range(0, len(entries), cols)]
        return cell_w, [(row, max(len(lines) for lines, _ in row) * 26 + 18) for row in grid_rows]

    sections: list[tuple[str, Any, int, int]] = []
    for entry in model.get("groups") or []:
        heading, items = entry[0], entry[1]
        is_grid = bool(entry[2]) if len(entry) > 2 else False
        if not items:
            continue
        if is_grid:
            three_w = (inner - 2 * gutter) // 3
            cols = 3 if max(small_font.getlength(item) for item in items) <= three_w - 24 else 2
            cell_w, grid_rows = _build_grid(list(items), cols)
            sections.append((heading, grid_rows, 56 + sum(h + 8 for _, h in grid_rows), cell_w))
        else:
            wrapped = [seg for item in items for seg in _wrap_tokens(item, body_font, inner)]
            sections.append((heading, wrapped, 56 + 32 * len(wrapped), 0))

    footer_lines = _wrap_tokens(footer, small_font, right - left - 28) if footer else []
    footer_h = (26 * len(footer_lines) + 20) if footer_lines else 0
    brand_h = 34 if resolved_brand_footer else 16
    height = max(
        420,
        min(
            6000,
            wide_start + (60 if wealth else 0) + sum(h + 12 for _, _, h, _ in sections) + footer_h + brand_h + 26,
        ),
    )

    canvas = Image.new("RGB", (width, height), SHEET_PAPER)
    draw = ImageDraw.Draw(canvas)

    def _box(x: int, y: int, w: int, h: int, color: str = SHEET_PANE) -> None:
        draw.rounded_rectangle((x, y, x + w, y + h), 4, fill=color, outline=SHEET_RULE, width=1)

    def _text_lines(lines: Sequence[str], x: int, y: int, font, color: str, step: int) -> int:
        for line in lines:
            draw.text((x, y), line, font=font, fill=color)
            y += step
        return y

    # Outer frame & DiceFrame brand header bar
    draw.rectangle((22, 22, width - 22, height - 22), outline=SHEET_RULE)
    draw.line((left, 32, right, 32), fill=SHEET_ACCENT, width=3)
    draw.text((left, 40), f"{BRAND_NAME.upper()}  /  {_loc('header_sheet', language=lang)}", font=brand_font, fill=SHEET_ACCENT)

    if portrait is not None:
        _box(right - 164, 52, 164, 188, "#e8e2d8")
        canvas.paste(
            portrait,
            (right - 164 + (164 - portrait.width) // 2, 52 + (188 - portrait.height) // 2),
        )

    y = _text_lines(badge_lines, hx, header_top, small_font, SHEET_ACCENT, 26)
    y = _text_lines(name_lines, hx, y, title_font, SHEET_INK, 56)
    _text_lines(identity_lines, hx, y, body_font, SHEET_MUTED, 32)

    lx = left + 22
    x_skill = left + ability_w + 12
    x_fight = x_skill + skill_w + 12
    x_person = x_fight + fight_w + 12

    def _column(x: int, w: int, col_title: str) -> int:
        _box(x, start, w, split_height)
        draw.rectangle((x + 1, start + 1, x + w - 1, start + 38), fill=SHEET_HEADER_FILL)
        draw.text((x + 10, start + 7), col_title, font=small_font, fill=SHEET_ACCENT)
        return start + 46

    # Column 1: Attributes
    y = _column(left, ability_w, _loc("col_attributes", language=lang))
    if not attributes:
        draw.text((left + 12, y), _loc("empty_value", language=lang), font=small_font, fill=SHEET_MUTED)
    for row in attributes:
        val_txt = _fit_text(str(row["value"]), metric_font, 76)
        lbl_txt = _fit_text(str(row["label"]), small_font, ability_w - 96)
        draw.text((left + 10, y + 4), lbl_txt, font=small_font, fill=SHEET_INK)
        draw.text((left + ability_w - 12, y), val_txt, font=metric_font, fill=SHEET_INK, anchor="rt")
        if row.get("note"):
            draw.text((left + 10, y + 28), _fit_text(str(row["note"]), brand_font, ability_w - 96), font=brand_font, fill=SHEET_MUTED)
        draw.line((left + 10, y + 50, left + ability_w - 10, y + 50), fill=SHEET_RULE)
        y += 58

    # Column 2: Skills
    y = _column(x_skill, skill_w, _loc("col_skills", language=lang))
    if not skills:
        draw.text((x_skill + 12, y), _loc("empty_value", language=lang), font=small_font, fill=SHEET_MUTED)
    for row in skills:
        trained = bool(row.get("trained"))
        color = SHEET_ACCENT if trained else SHEET_INK
        if trained:
            draw.ellipse((x_skill + 10, y + 7, x_skill + 16, y + 13), fill=SHEET_ACCENT)
        val = _fit_text(str(row.get("value") or ""), small_font, 78)
        label = str(row.get("label") or "")
        max_w = max(24, skill_w - 42 - int(small_font.getlength(val) if val else 0))
        draw.text((x_skill + 22, y), _fit_text(label, small_font, max_w), font=small_font, fill=color)
        if val:
            draw.text((x_skill + skill_w - 12, y), val, font=small_font, fill=color, anchor="rt")
        y += 27
    if any(s.get("trained") for s in skills):
        draw.text((x_skill + 11, y + 4), _loc("proficient_legend", language=lang), font=brand_font, fill=SHEET_ACCENT)

    # Column 3: Combat & Resources
    y = _column(x_fight, fight_w, _loc("col_vitals", language=lang))
    for label, lines in combat_wrapped:
        draw.text((x_fight + 12, y), _fit_text(label, small_font, fight_w - 24), font=small_font, fill=SHEET_MUTED)
        y = _text_lines(lines, x_fight + 12, y + 23, small_font, SHEET_INK, 23) + 10

    # Column 4: Persona
    y = _column(x_person, person_w, _loc("col_persona", language=lang))
    for label, lines in persona_wrapped:
        y = _text_lines([_fit_text(label, small_font, person_w - 24)], x_person + 12, y, small_font, SHEET_ACCENT, 26)
        y = _text_lines(lines, x_person + 12, y, small_font, SHEET_INK, 24) + 10

    # Wealth bar
    safe_bottom = height - (footer_h + brand_h + 24)
    y = wide_start
    if wealth and y + 46 <= safe_bottom:
        _box(left, y, right - left, 46, SHEET_HIGHLIGHT)
        draw.text((lx, y + 9), _fit_text(str(wealth[0]), body_font, 420), font=body_font, fill=SHEET_GOLD)
        draw.text((right - 22, y + 9), _fit_text(str(wealth[1]), body_font, 420), font=body_font, fill=SHEET_GOLD, anchor="rt")
        y += 60

    # Bottom sections (equipment grid / key items / quests)
    for heading, content, h, cell_w in sections:
        if y + h > safe_bottom:
            break
        _box(left, y, right - left, h)
        draw.text((lx, y + 10), _fit_text(heading, body_font, inner), font=body_font, fill=SHEET_ACCENT)
        if cell_w:
            gy = y + 44
            for grid_row, row_h in content:
                for col_idx, (lines, color) in enumerate(grid_row):
                    gx = lx + col_idx * (cell_w + gutter)
                    _box(gx, gy, cell_w, row_h, SHEET_CELL)
                    _text_lines(lines, gx + 12, gy + 8, small_font, color or SHEET_INK, 26)
                gy += row_h + 8
        else:
            _text_lines(content, lx, y + 44, body_font, SHEET_INK, 32)
        y += h + 12

    if footer_lines:
        box_h = 26 * len(footer_lines) + 16
        fy = min(y + 4, height - brand_h - box_h - 14)
        _box(left, fy, right - left, box_h, SHEET_HIGHLIGHT)
        _text_lines(footer_lines, left + 14, fy + 6, small_font, SHEET_ACCENT, 26)

    if resolved_brand_footer:
        draw.text((left, height - 42), resolved_brand_footer, font=brand_font, fill=SHEET_MUTED)

    digest = hashlib.sha1(repr((model, footer, resolved_brand_footer, secrets.token_hex(6))).encode("utf-8")).hexdigest()[:16]
    path = out_dir / f"card_{digest}.png"
    canvas.save(path, "PNG")
    return path


def render_sheet_detail_png(
    out_dir: Path,
    name: str,
    heading: str,
    rows: Sequence[str],
    *,
    image_path: Path | str | None = None,
    footer: str = "",
    brand_footer: str | None = None,
    language: str = "zh-CN",
) -> Path:
    """Render a 1000px-wide paper detail sheet supporting ``§`` headings, ``\\t`` tables, and auto folio columns."""
    from PIL import Image, ImageDraw

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    resolved_brand_footer = (brand_footer_for(language) if brand_footer is None else str(brand_footer)).strip()

    font = _load_font(23, language=language)
    title_font = _load_font(44, language=language)
    heading_font = _load_font(29, language=language)
    brand_font = _load_font(16, language=language)

    width = 1000
    left = 52
    portrait = _safe_open_portrait(image_path, (280, 376), fit=True)
    if portrait is not None:
        left = 368

    content = [str(row)[:_MAX_DETAIL_ROW_CHARS] for row in list(rows)[:_MAX_DETAIL_ROWS]]
    footer_lines = _wrap_tokens(footer, font, width - 136) if footer else []

    full_width = width - left - 52
    folio = not portrait and sum(bool(r) for r in content) >= 3 and all(r.count("\t") < 2 for r in content)
    usable = (full_width - 26) // 2 if folio else full_width

    blocks: list[tuple[str, list[list[str]], list[int], int]] = []
    previous_cols = 0
    for raw in content:
        if not raw.strip():
            blocks.append(("gap", [], [], 14))
            previous_cols = 0
            continue
        cells = raw.split("\t")
        if len(cells) > 8:
            cells = [*cells[:7], " / ".join(cells[7:])]
        count = len(cells)
        if count == 1:
            is_heading = raw.startswith("§ ")
            clean_text = cells[0].removeprefix("§ ") if is_heading else cells[0]
            lines = _wrap_tokens(clean_text, font, usable - 20)
            kind = "heading" if is_heading else "text"
            blocks.append((kind, [lines], [usable], len(lines) * 34 + 10))
        else:
            first_w = int(usable * 0.39) if count == 2 else usable // count
            widths = [first_w] + [(usable - first_w) // (count - 1)] * (count - 1)
            cols = [_wrap_tokens(cell, font, max(24, col_w - 20)) for cell, col_w in zip(cells, widths)]
            kind = "table-head" if count >= 3 and previous_cols != count else "table-row"
            blocks.append((kind, cols, widths, max(len(c) for c in cols) * 34 + 14))
        previous_cols = count

    headings = _wrap_tokens(heading, heading_font, full_width)
    extra = (len(headings) - 1) * 38
    columns_of_blocks = [blocks]
    if folio and len(blocks) > 1:
        heights = [b[3] for b in blocks]
        total_body = sum(heights)
        prefix = 0
        split = 1
        best_diff = total_body
        for i in range(1, len(blocks)):
            prefix += heights[i - 1]
            diff = abs(prefix - (total_body - prefix))
            if diff < best_diff:
                best_diff = diff
                split = i
        columns_of_blocks = [blocks[:split], blocks[split:]]

    body_len = max((sum(b[3] for b in part) for part in columns_of_blocks), default=0)
    sheet_h = max(260 + extra + body_len, 580 if portrait else 320)
    footer_h = (24 + len(footer_lines) * 32) if footer_lines else 0
    brand_h = 36 if resolved_brand_footer else 16
    total_h = min(6000, sheet_h + footer_h + brand_h)

    canvas = Image.new("RGB", (width, total_h), SHEET_PAPER)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((22, 22, width - 22, total_h - 22), outline=SHEET_RULE)
    draw.line((52, 32, 948, 32), fill=SHEET_ACCENT, width=3)
    draw.text((52, 42), f"{BRAND_NAME.upper()}  /  {_loc('header_record', language=language)}", font=brand_font, fill=SHEET_ACCENT)

    display_name = _fit_text(str(name or BRAND_NAME), title_font, 886)
    draw.text((52, 74), display_name, font=title_font, fill=SHEET_INK)
    draw.line((52, 136, 948, 136), fill=SHEET_RULE, width=2)

    if portrait:
        canvas.paste(portrait, (52, 158))
    for i, line in enumerate(headings):
        draw.text((left, 156 + i * 38), line, font=heading_font, fill=SHEET_ACCENT)

    safe_detail_bottom = total_h - footer_h - brand_h - 24
    for col_idx, part in enumerate(columns_of_blocks):
        origin = left + col_idx * (usable + 26)
        y = 206 + extra
        if col_idx:
            draw.line((origin - 13, y, origin - 13, min(y + body_len, safe_detail_bottom)), fill=SHEET_RULE)
        for idx, (kind, cols, widths, b_height) in enumerate(part):
            if y + b_height > safe_detail_bottom:
                break
            x = origin
            for c_idx, (lines, cell_w) in enumerate(zip(cols, widths)):
                is_table = kind.startswith("table-")
                if is_table or kind == "heading":
                    fill = SHEET_HEADER_FILL if kind in {"table-head", "heading"} else (SHEET_CELL if idx % 2 else SHEET_PANE)
                    draw.rectangle((x, y, x + cell_w - 1, y + b_height - 1), fill=fill, outline=SHEET_RULE)
                color = item_rarity_ink(lines[0]) if lines and c_idx == 0 else None
                for line_idx, line in enumerate(lines):
                    ink = color or (SHEET_ACCENT if kind in {"heading", "table-head"} or (is_table and c_idx == 0) else SHEET_INK)
                    draw.text((x + 10, y + 5 + line_idx * 34), line, font=font, fill=ink)
                x += cell_w
            y += b_height

    if footer_lines:
        top = min(sheet_h - 14, total_h - brand_h - footer_h - 14)
        draw.rounded_rectangle((52, top, 948, top + footer_h), radius=8, fill=SHEET_PANE, outline=SHEET_RULE)
        for i, line in enumerate(footer_lines):
            draw.text((68, top + 12 + i * 32), line, font=font, fill=SHEET_ACCENT)

    if resolved_brand_footer:
        draw.text((52, total_h - 42), resolved_brand_footer, font=brand_font, fill=SHEET_MUTED)

    digest = hashlib.sha1(repr((name, heading, content, footer, resolved_brand_footer, secrets.token_hex(6))).encode("utf-8")).hexdigest()[:16]
    path = out_dir / f"card_{digest}.png"
    canvas.save(path, "PNG")
    return path
