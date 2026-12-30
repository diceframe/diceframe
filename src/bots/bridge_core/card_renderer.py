"""Shared PNG card rendering for bot bridge channels.

Renders a title/subtitle/lines card to a PNG, using Pillow when available and
falling back to system fonts. Callers should treat send failure as a
degradation path and continue with plain text.

卡面文本是中文为主的展示文本，因此字体解析必须拿到**真正含 CJK 字形**的
字体：找不到就明确失败（由调用方降级为纯文本），绝不静默使用只含拉丁字形
的默认字体生成满屏 ``□□□□`` 的图片。
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from src.localization.messages import t


logger = logging.getLogger("trpg.bridge")

BRAND_NAME = "DiceFrame"
BRAND_SLOGAN = "把一句话，掷成冒险"
BRAND_FOOTER = f"{BRAND_NAME} · {BRAND_SLOGAN}"


def brand_footer_for(language: object = "zh-CN") -> str:
    """Return the localized DiceFrame brand footer (falls back to English for non-zh locales)."""
    return t("bots.bridge_core.card_renderer.brand_footer", language)

_INLINE_UNDERLINE_RE = re.compile(r"(__[^\n]+?__)")
_MD_BLOCK_RE = re.compile(r"^\s{0,3}(?:#{1,6}\s+|>\s?|[-+*]\s+|\d{1,9}[.)]\s+|`{3,}|~{3,})")
_MD_RULE_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
_MD_INLINE_RE = re.compile(
    r"!?\[([^\]\n]{1,200})\]\(([^\s)]{1,500})\)"
    r"|(`{1,4})([^`\n]{1,300}?)\3"
    r"|\*\*\*([^\s*](?:[^*\n]{0,198}?[^\s*])?)\*\*\*"
    r"|\*\*([^\s*](?:[^*\n]{0,198}?[^\s*])?)\*\*"
    r"|(?<!\*)\*(?!\*)([^\s*](?:[^*\n]{0,198}?[^\s*])?)\*(?!\*)"
    r"|(?<![A-Za-z0-9_])___([^\s_](?:[^_\n]{0,198}?[^\s_])?)___(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])__([^\s_](?:[^_\n]{0,198}?[^\s_])?)__(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])_([^\s_](?:[^_\n]{0,198}?[^\s_])?)_(?![A-Za-z0-9_])"
    r"|~~([^\s~](?:[^~\n]{0,198}?[^\s~])?)~~"
)
_MD_SETEXT_RE = re.compile(r"^\s{0,3}(?:={2,}|-{2,})\s*$")
_MAX_MARKDOWN_INPUT_CHARS = 24_000
_MAX_MARKDOWN_LINES = 400
_MAX_MARKDOWN_LINE_CHARS = 1_200


def strip_inline_marks(text: str) -> str:
    """Strip inline ``__underline__`` markers for plain-text fallbacks."""
    return _INLINE_UNDERLINE_RE.sub(lambda m: m.group(1)[2:-2], str(text or ""))


def markdown_to_card_lines(text: str) -> tuple[bool, list[str]]:
    """Flatten common Markdown locally into clean card lines; never fetch remote links."""
    rows: list[str] = []
    detected = False
    fence = ""
    raw_lines = str(text or "")[:_MAX_MARKDOWN_INPUT_CHARS].splitlines()[:_MAX_MARKDOWN_LINES]
    for raw in raw_lines:
        line = raw[:_MAX_MARKDOWN_LINE_CHARS].rstrip()
        boundary = re.match(r"^\s{0,3}(`{3,}|~{3,})(.*)$", line)
        if boundary and (not fence or (boundary.group(1).startswith(fence) and not boundary.group(2).strip())):
            fence = "" if fence else boundary.group(1)
            detected = True
            continue
        if fence:
            rows.append(line)
            continue
        if _MD_SETEXT_RE.match(line) and rows and rows[-1].strip() and not rows[-1].startswith(("【", "•", "│")):
            rows[-1] = f"【{rows[-1]}】"
            detected = True
            continue
        if _MD_TABLE_SEP_RE.match(line) or _MD_RULE_RE.match(line):
            detected = True
            continue
        block = _MD_BLOCK_RE.match(line)
        if block:
            detected = True
            prefix = block.group(0).strip()
            body = line[block.end():]
            if prefix.startswith("#"):
                line = "【" + re.sub(r"\s+#+$", "", body) + "】"
            elif prefix.startswith(">"):
                line = "│ " + body
            else:
                line = (prefix if prefix[0].isdigit() else "•") + " " + body

        def _replace_inline(match: re.Match[str]) -> str:
            if match.group(1):
                return f"{match.group(1)}（{match.group(2)}）"
            if match.group(3):
                return match.group(4)
            for idx in range(5, 12):
                value = match.group(idx)
                if value is not None:
                    return value
            return match.group(0)

        for _ in range(3):
            line, count = _MD_INLINE_RE.subn(_replace_inline, line)
            detected = detected or bool(count)
            if not count:
                break
        if line.startswith("|") and line.endswith("|"):
            detected = True
            line = " ｜ ".join(part.strip() for part in line[1:-1].split("|"))
        rows.append(line)
    return detected, rows


def split_card_pages(
    rows: Sequence[str],
    *,
    max_chars: int = 1700,
    max_lines: int = 42,
    max_pages: int = 8,
) -> list[list[str]]:
    """Split long cleaned text rows into bounded card pages."""
    pages: list[list[str]] = []
    for row in rows:
        text = str(row or "")
        chunks = [text[n:n + 600] for n in range(0, len(text), 600)] or [""]
        for chunk in chunks:
            if (
                not pages
                or sum(len(entry) + 1 for entry in pages[-1]) + len(chunk) > max_chars
                or len(pages[-1]) >= max_lines
            ):
                pages.append([])
            pages[-1].append(chunk)
            if len(pages) > max_pages:
                return pages[:max_pages]
    return pages

# 无 CJK 字体时每次渲染都会失败，warning 只记一次，避免刷日志。
_CJK_FONT_WARNING_EMITTED = False


def _font_paths() -> list[str]:
    """Candidate CJK font paths (Windows / Linux / macOS), most preferred first."""

    return [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyh.ttf",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJKsc-Regular.otf",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/arphic/uming.ttc",
        "/usr/share/fonts/truetype/arphic/ukai.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
    ]


# 发行版把 CJK 字体装到别的目录时，显式路径表会全部落空；这里再按文件名
# 扫一遍标准字体根目录兜底（只认名字带 CJK 特征的字体，保持可预测且廉价）。
_FONT_ROOTS = (
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    "/System/Library/Fonts",
    "/Library/Fonts",
)
_CJK_NAME_HINTS = ("cjk", "noto", "wqy", "hei", "song", "ming", "kai", "yahei", "pingfang", "sourcehan", "hanazono")


def _scan_font_files() -> list[str]:
    """Name-filtered scan of standard font roots (deterministic order)."""

    found: list[str] = []
    for root in _FONT_ROOTS:
        base = Path(root)
        if not base.is_dir():
            continue
        for pattern in ("**/*.ttc", "**/*.otf", "**/*.ttf"):
            try:
                candidates = sorted(base.glob(pattern))
            except OSError:
                continue
            for candidate in candidates:
                name = candidate.name.casefold()
                if any(hint in name for hint in _CJK_NAME_HINTS):
                    found.append(str(candidate))
    return found


def _cjk_font_candidates() -> list[str]:
    """Font candidates tried by :func:`_load_font` (explicit paths first, then scan).

    Single seam for tests/hosts that need deterministic font resolution.
    """

    ordered: list[str] = []
    for path in [*_font_paths(), *_scan_font_files()]:
        if path not in ordered:
            ordered.append(path)
    return ordered


def _font_supports_cjk(font) -> bool:
    """Whether ``font`` really draws CJK glyphs instead of ``.notdef`` boxes.

    只检查 ``getmask().getbbox()`` 不够：只含拉丁字形的字体（包括 Pillow 的
    默认字体）会为中文画出 .notdef 方框，bbox 依然非空。这里再比较同长度
    中文与私用区码点的位图——只含拉丁字形时两者完全相同（都是方框），
    真正含 CJK 字形的字体则不同。
    """

    try:
        cjk_mask = font.getmask("中文测试")
        if cjk_mask.getbbox() is None:
            return False
        return bytes(cjk_mask) != bytes(font.getmask("\ue003\ue003\ue003\ue003"))
    except Exception:
        return False


def _font_supports_script(font, language: object = "zh-CN") -> bool:
    """Verify font glyphs for the requested locale (always checking CJK + extra script probes)."""
    if not _font_supports_cjk(font):
        return False
    lang = str(language or "").strip().lower()
    probe = ""
    if lang.startswith("ru"):
        probe = "Привет"
    elif lang.startswith("ja"):
        probe = "あいう"
    if not probe:
        return True
    try:
        mask = font.getmask(probe)
        if mask.getbbox() is None:
            return False
        return bytes(mask) != bytes(font.getmask("\ue003" * len(probe)))
    except Exception:
        return False


def _load_font(size: int, *, language: object = "zh-CN"):
    """Load a font capable of rendering ``language`` (with CJK guarantee).

    Raises :class:`RuntimeError` when no usable CJK font exists on this host;
    callers already treat card rendering as a degradation path (plain text).
    """

    from PIL import ImageFont

    lang = str(language or "").strip().lower()
    requires_strict_script = lang.startswith(("ru", "ja"))
    fallback_cjk = None
    for path in _cjk_font_candidates():
        if not Path(path).exists():
            continue
        try:
            font = ImageFont.truetype(path, size=size)
        except Exception:
            continue
        if _font_supports_script(font, language):
            logger.debug("Bot card font loaded: %s", path)
            return font
        if not requires_strict_script and fallback_cjk is None and _font_supports_cjk(font):
            fallback_cjk = font
    if fallback_cjk is not None:
        return fallback_cjk

    global _CJK_FONT_WARNING_EMITTED
    if not _CJK_FONT_WARNING_EMITTED:
        _CJK_FONT_WARNING_EMITTED = True
        logger.warning(
            "No usable CJK font found for bot card rendering; "
            "install a CJK font (e.g. fonts-noto-cjk on Linux)",
        )
    # 绝不回退到 Pillow 默认字体：它不含 CJK 字形，会渲染出满屏 □□□□。
    raise RuntimeError("No usable CJK font found for bot card rendering")


def render_card_png(
    out_dir: Path,
    *,
    title: str,
    subtitle: str = "",
    lines: Iterable[str] = (),
    footer: str = "",
    hint: list[tuple[str, str]] | None = None,
    language: str = "zh-CN",
) -> Path:
    """渲染一张适合 QQ 发送的 PNG 卡片，返回文件路径。"""
    from PIL import Image, ImageDraw

    out_dir.mkdir(parents=True, exist_ok=True)
    title = str(title or BRAND_NAME)
    subtitle = str(subtitle or "")
    # 保留空串作为段落分隔标记（渲染时段间留空行）；丢弃只含空白的行
    # 元素可为 str（正文）或 (text, True)（小字号辅助行，如建议项）
    raw_lines: list[tuple[str, bool]] = []
    for line in lines:
        if isinstance(line, tuple):
            text, small = line
        else:
            text, small = line, False
        text = str(text)
        if text == "" or text.strip():
            raw_lines.append((text, bool(small)))
    footer = str(footer or "")
    # 可选行动两列：每对 (左, 右)，渲染在正文最下方、footer 前
    hint_pairs: list[tuple[str, str]] = []
    for pair in hint or []:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            left = str(pair[0] or "").strip()
            right = str(pair[1] or "").strip()
            if left or right:
                hint_pairs.append((left, right))

    width = 660
    pad = 30
    title_font = _load_font(29, language=language)
    sub_font = _load_font(19, language=language)
    body_font = _load_font(21, language=language)
    small_font = _load_font(17, language=language)
    foot_font = _load_font(16, language=language)
    line_gap = 10
    paragraph_gap = 18

    measure = Image.new("RGB", (10, 10))
    measure_draw = ImageDraw.Draw(measure)
    content_width = width - pad * 2
    indent_px = measure_draw.textbbox((0, 0), "　　", font=body_font)[2]
    wrapped: list[tuple[str, list[bool], bool]] = []
    for text, small in raw_lines:
        if text == "":
            wrapped.append(("", [], False))  # 段落分隔
        else:
            font = small_font if small else body_font
            styled = _parse_styled_chars(text)
            if not styled:
                continue
            wrapped.extend(
                (plain, flags, small)
                for plain, flags in _wrap_styled_by_pixel(
                    measure_draw,
                    styled,
                    font,
                    content_width,
                    first_line_max_width=content_width - indent_px,
                )
            )

    drawn_wrapped = wrapped[:120]
    title_height = 40
    subtitle_height = 28 if subtitle else 0
    body_height = sum(
        paragraph_gap if ln == "" else ((19 if sm else 23) + line_gap)
        for ln, _flags, sm in drawn_wrapped
    ) or (23 + line_gap)
    hint_line_height = 19 + line_gap
    hint_block_height = 0
    if hint_pairs:
        hint_block_height = paragraph_gap + hint_line_height + len(hint_pairs) * hint_line_height
    footer_height = 40 if footer else 14
    height = pad * 2 + title_height + subtitle_height + 22 + body_height + hint_block_height + footer_height
    height = max(240, min(6000, height))

    accent = _accent_for(title + subtitle)
    image = Image.new("RGB", (width, height), accent["bg"])
    draw = ImageDraw.Draw(image)

    _paint_background(draw, width, height, accent)

    card_margin = 12
    card_box = (card_margin, card_margin, width - card_margin, height - card_margin)
    draw.rounded_rectangle(card_box, radius=18, fill=accent["panel"], outline=accent["outline"], width=1)
    draw.line((pad, pad + 42, width - pad, pad + 42), fill=accent["line"], width=1)
    draw.text((pad, pad - 4), _fit_by_pixel(measure_draw, title, title_font, content_width), font=title_font, fill=accent["title"])
    y = pad + title_height
    if subtitle:
        draw.text((pad, y), _fit_by_pixel(measure_draw, subtitle, sub_font, content_width), font=sub_font, fill=accent["muted"])
        y += subtitle_height
    y += 16

    paragraph_start = True
    for index, (line, flags, is_small) in enumerate(drawn_wrapped):
        if line == "":
            y += paragraph_gap  # 段落分隔：段间留空行
            paragraph_start = True
            continue
        font = small_font if is_small else body_font
        if index and line.lstrip().startswith(("1.", "2.", "3.", "4.", "5.", "6.", "7.", "- ", "· ")):
            y += 2
        _draw_styled_line(
            draw,
            pad + (indent_px if paragraph_start else 0),
            y,
            line,
            flags,
            font,
            accent["body"],
        )
        paragraph_start = False
        y += (19 if is_small else 23) + line_gap
    # 可选行动两列（最下面，footer 前）：一行两个选项
    if hint_pairs:
        y += paragraph_gap
        draw.text(
            (pad, y),
            t("bots.bridge_core.card_renderer.hint_header", language),
            font=small_font,
            fill=accent["muted"],
        )
        y += hint_line_height
        col_gap = 24
        col_w = (width - pad * 2 - col_gap) // 2
        right_x = pad + col_w + col_gap
        for left, right in hint_pairs:
            if left:
                draw.text((pad, y), _fit_by_pixel(measure_draw, left, small_font, col_w), font=small_font, fill=accent["body"])
            if right:
                draw.text((right_x, y), _fit_by_pixel(measure_draw, right, small_font, col_w), font=small_font, fill=accent["body"])
            y += hint_line_height
    if footer:
        draw.text((pad, height - 36), _fit_by_pixel(measure_draw, footer, foot_font, content_width), font=foot_font, fill=accent["muted"])

    digest = hashlib.sha1(
        (title + subtitle + "\n".join(t for t, _ in raw_lines) + footer + secrets.token_hex(6)).encode("utf-8")
    ).hexdigest()[:16]
    path = out_dir / f"card_{digest}.png"
    image.save(path, "PNG")
    return path


_LIST_CARD_THEMES: dict[str, dict[str, str]] = {
    "ledger": {
        "bg": "#10241f",
        "outline": "#a88d52",
        "row_fill": "#203a31",
        "title": "#f9ebc7",
        "subtitle": "#e3c58b",
        "item_title": "#fcf1d4",
        "item_sub": "#c5d6c4",
        "value": "#ffe19b",
        "meta": "#c5d6c4",
        "badge_bg": "#2c4d41",
        "badge_fg": "#f6d88b",
        "brand": "#bfa66e",
    },
    "paper": {
        "bg": "#f6f4ef",
        "outline": "#c9bfa9",
        "row_fill": "#fffefb",
        "title": "#27231f",
        "subtitle": "#7e7468",
        "item_title": "#27231f",
        "item_sub": "#6a6157",
        "value": "#815014",
        "meta": "#7e7468",
        "badge_bg": "#eee6d5",
        "badge_fg": "#7a4d19",
        "brand": "#8c7f70",
    },
}


def render_list_card_png(
    out_dir: Path,
    *,
    title: str,
    subtitle: str = "",
    items: Sequence[Mapping[str, Any]] = (),
    footer: str = "",
    theme: str = "ledger",
    brand_footer: str | None = None,
    language: str = "zh-CN",
) -> Path:
    """渲染结构化条目/货架卡片 PNG（统一带 DiceFrame 品牌角标）。"""
    from PIL import Image, ImageDraw

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    palette = _LIST_CARD_THEMES.get(str(theme or "").strip().lower(), _LIST_CARD_THEMES["ledger"])

    title_text = str(title or BRAND_NAME).strip()
    subtitle_text = str(subtitle or "").strip()
    footer_text = str(footer or "").strip()
    brand_text = (brand_footer_for(language) if brand_footer is None else str(brand_footer)).strip()
    rows = [dict(item) for item in list(items)[:16] if isinstance(item, Mapping)]

    width = 820
    top = 144 if subtitle_text else 110
    step = 106
    footer_block = (30 if footer_text else 0) + (28 if brand_text else 0) + 28
    height = max(240, top + step * max(1, len(rows)) + footer_block)

    image = Image.new("RGB", (width, height), palette["bg"])
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((14, 14, width - 14, height - 14), 20, outline=palette["outline"], width=2)

    header_font = _load_font(34, language=language)
    regular_font = _load_font(23, language=language)
    small_font = _load_font(17, language=language)
    brand_font = _load_font(15, language=language)

    draw.text((42, 32), _fit_by_pixel(draw, title_text, header_font, 620), fill=palette["title"], font=header_font)
    draw.text((width - 42, 42), BRAND_NAME.upper(), fill=palette["brand"], font=brand_font, anchor="ra")
    if subtitle_text:
        draw.text((44, 88), _fit_by_pixel(draw, subtitle_text, small_font, 720), fill=palette["subtitle"], font=small_font)

    if not rows:
        draw.rounded_rectangle((34, top, width - 34, top + 84), 12, fill=palette["row_fill"])
        draw.text((54, top + 28), "—", fill=palette["item_sub"], font=regular_font)
    else:
        for index, item in enumerate(rows):
            y = top + index * step
            draw.rounded_rectangle((34, y, width - 34, y + 92), 12, fill=palette["row_fill"])
            badge = str(item.get("badge") or "").strip()
            item_title = str(item.get("title") or item.get("name") or "").strip()
            display_title = f"[{badge}] {item_title}" if badge else item_title
            item_sub = str(item.get("subtitle") or item.get("note") or "").strip()
            value_text = str(item.get("value") or "").strip()
            meta_text = str(item.get("meta") or "").strip()

            draw.text((52, y + 11), _fit_by_pixel(draw, display_title, regular_font, 496), fill=palette["item_title"], font=regular_font)
            if item_sub:
                draw.text((52, y + 51), _fit_by_pixel(draw, item_sub, small_font, 486), fill=palette["item_sub"], font=small_font)
            if value_text:
                draw.text((width - 52, y + 11), _fit_by_pixel(draw, value_text, regular_font, 190), fill=palette["value"], font=regular_font, anchor="ra")
            if meta_text:
                draw.text((width - 52, y + 53), _fit_by_pixel(draw, meta_text, small_font, 200), fill=palette["meta"], font=small_font, anchor="ra")

    footer_y = height - footer_block + 10
    if footer_text:
        draw.text((42, footer_y), _fit_by_pixel(draw, footer_text, small_font, 736), fill=palette["subtitle"], font=small_font)
        footer_y += 30
    if brand_text:
        draw.text((42, footer_y), _fit_by_pixel(draw, brand_text, brand_font, 736), fill=palette["brand"], font=brand_font)

    digest_source = repr((title_text, subtitle_text, rows, footer_text, theme, brand_text, secrets.token_hex(6)))
    digest = hashlib.sha1(digest_source.encode("utf-8")).hexdigest()[:16]
    path = out_dir / f"card_{digest}.png"
    image.save(path, "PNG")
    return path


def cleanup_card_cache(
    out_dir: Path,
    *,
    max_age_hours: float = 24,
    max_files: int = 200,
    delete_all: bool = False,
) -> dict[str, int]:
    """清理 QQ 卡片 PNG 缓存。

    只处理当前卡片目录下的 ``card_*.png``，不递归，不碰用户上传或其他资源。
    ``max_age_hours <= 0`` 表示不按时间清理；``max_files <= 0`` 表示不按数量清理。
    """
    out_dir = Path(out_dir)
    if not out_dir.exists():
        return {"scanned": 0, "deleted": 0, "kept": 0, "bytes_deleted": 0}

    files = [
        path
        for path in out_dir.iterdir()
        if path.is_file()
        and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
        and path.name.startswith(("card_", "portrait-", "plugin-", "scene-"))
    ]
    scanned = len(files)
    deleted = 0
    bytes_deleted = 0
    now = time.time()
    cutoff = now - max_age_hours * 3600 if max_age_hours > 0 else None
    by_mtime_desc = sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)
    keep_by_count = set(by_mtime_desc[:max_files]) if max_files > 0 else set(files)

    for path in files:
        should_delete = delete_all
        if not should_delete and cutoff is not None:
            try:
                should_delete = path.stat().st_mtime < cutoff
            except FileNotFoundError:
                continue
        if not should_delete and max_files > 0:
            should_delete = path not in keep_by_count
        if not should_delete:
            continue
        try:
            size = path.stat().st_size
            path.unlink()
            deleted += 1
            bytes_deleted += size
        except FileNotFoundError:
            continue

    return {
        "scanned": scanned,
        "deleted": deleted,
        "kept": max(0, scanned - deleted),
        "bytes_deleted": bytes_deleted,
    }


def _parse_styled_chars(text: str) -> list[tuple[str, bool]]:
    chars: list[tuple[str, bool]] = []
    for part in _INLINE_UNDERLINE_RE.split(str(text or "")):
        if not part:
            continue
        if len(part) > 4 and part.startswith("__") and part.endswith("__"):
            chars.extend((ch, True) for ch in part[2:-2])
        else:
            chars.extend((ch, False) for ch in part)
    while chars and chars[-1][0].isspace():
        chars.pop()
    return chars


def _wrap_styled_by_pixel(
    draw,
    chars: list[tuple[str, bool]],
    font,
    max_width: int,
    first_line_max_width: int | None = None,
) -> list[tuple[str, list[bool]]]:
    if not chars:
        return []
    max_width = max(1, int(max_width))
    first_line_max_width = max_width if first_line_max_width is None else max(1, int(first_line_max_width))
    char_widths: dict[str, float] = {}
    result: list[tuple[str, list[bool]]] = []
    current_chars: list[tuple[str, bool]] = []
    current_width = 0.0
    for ch, flag in chars:
        w = char_widths.get(ch)
        if w is None:
            w = float(draw.textlength(ch, font=font))
            char_widths[ch] = w
        limit = first_line_max_width if not result else max_width
        if current_width + w <= limit or not current_chars:
            current_chars.append((ch, flag))
            current_width += w
            continue
        result.append(("".join(c for c, _ in current_chars), [f for _, f in current_chars]))
        current_chars = [(ch, flag)]
        current_width = w
    if current_chars:
        result.append(("".join(c for c, _ in current_chars), [f for _, f in current_chars]))
    return result


def _draw_styled_line(draw, x: int, y: int, text: str, flags: list[bool], font, fill) -> None:
    draw.text((x, y), text, font=font, fill=fill)
    if not flags or not any(flags):
        return
    try:
        ascent = int(font.getmetrics()[0])
    except Exception:
        ascent = 18
    underline_y = y + ascent + 2
    index = 0
    length = min(len(text), len(flags))
    while index < length:
        if not flags[index]:
            index += 1
            continue
        start = index
        while index < length and flags[index]:
            index += 1
        try:
            x0 = x + draw.textlength(text[:start], font=font)
            x1 = x + draw.textlength(text[:index], font=font)
        except Exception:
            continue
        if x1 > x0:
            draw.line((x0, underline_y, x1, underline_y), fill=fill, width=1)


def _wrap_by_pixel(draw, text: str, font, max_width: int, first_line_max_width: int | None = None) -> list[str]:
    """按像素宽度换行，比固定字数更适合中英文混排。"""
    text = str(text or "").strip()
    if not text:
        return []
    max_width = max(1, int(max_width))
    first_line_max_width = max_width if first_line_max_width is None else max(1, int(first_line_max_width))
    result: list[str] = []
    current = ""
    for char in text:
        trial = current + char
        bbox = draw.textbbox((0, 0), trial, font=font)
        line_max_width = first_line_max_width if not result else max_width
        if bbox[2] - bbox[0] <= line_max_width or not current:
            current = trial
            continue
        result.append(current)
        current = char
    if current:
        result.append(current)
    return result


def _fit_by_pixel(draw, text: str, font, max_width: int) -> str:
    """把单行文本压进指定像素宽度，超出时加省略号。"""
    text = str(text or "").strip()
    max_width = max(1, int(max_width))
    if not text:
        return ""
    if _text_width(draw, text, font) <= max_width:
        return text
    ellipsis = "…"
    ellipsis_width = _text_width(draw, ellipsis, font)
    current = ""
    for char in text:
        trial = current + char
        if _text_width(draw, trial, font) + ellipsis_width > max_width:
            break
        current = trial
    return (current.rstrip() + ellipsis) if current else ellipsis


def _text_width(draw, text: str, font) -> int:
    bbox = draw.textbbox((0, 0), str(text or ""), font=font)
    return bbox[2] - bbox[0]


def _accent_for(seed: str) -> dict[str, tuple[int, int, int]]:
    # 保持克制：背景和文字固定，只让细边框有一点点轻微色差。
    palettes = [
        {
            "bg": (246, 244, 239),
            "panel": (255, 254, 251),
            "outline": (221, 215, 205),
            "title": (39, 35, 31),
            "body": (58, 53, 48),
            "muted": (126, 116, 104),
            "line": (232, 226, 216),
        },
        {
            "bg": (244, 247, 250),
            "panel": (255, 255, 255),
            "outline": (210, 219, 229),
            "title": (34, 39, 46),
            "body": (53, 59, 67),
            "muted": (112, 124, 138),
            "line": (225, 231, 238),
        },
        {
            "bg": (244, 248, 244),
            "panel": (255, 255, 253),
            "outline": (211, 224, 211),
            "title": (34, 43, 35),
            "body": (53, 64, 54),
            "muted": (111, 130, 111),
            "line": (225, 235, 225),
        },
        {
            "bg": (249, 246, 241),
            "panel": (255, 254, 252),
            "outline": (226, 215, 199),
            "title": (45, 38, 31),
            "body": (65, 56, 48),
            "muted": (136, 119, 100),
            "line": (235, 227, 216),
        },
    ]
    value = int(hashlib.sha1(seed.encode("utf-8")).hexdigest()[:2], 16)
    return palettes[value % len(palettes)]


def _paint_background(draw, width: int, height: int, accent: dict[str, tuple[int, int, int]]) -> None:
    bg = accent["bg"]
    draw.rectangle((0, 0, width, height), fill=bg)
