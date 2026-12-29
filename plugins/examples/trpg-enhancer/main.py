"""跑团增强包（trpg-enhancer）—— DiceFrame Bot Bridge 扩展插件。

职责（全部通过官方 Bot Bridge 扩展协议实现，不修改 DiceFrame 核心文件，
因此随 DiceFrame 版本更新不会丢失）：

1. ``enhancer-help``（before_message）
   接管群聊/私聊的「帮助 / help / ? / 指令 / 菜单 …」触发词，直接输出本插件
   渲染的帮助卡片 PNG。文案来自 ``help.json``（默认随插件分发，首次运行复制到
   插件数据目录），改完保存即生效，无需重启 DiceFrame。
   行内 ``__指令__`` 会渲染为下划线，表示该指令会消耗模型额度。

2. ``enhancer-help-guard``（after_result）
   兜底：若核心/内置适配器自己发出了旧版帮助卡片（标题命中帮助标题特征），
   就把卡片内容替换成本插件模板的纯文本版，避免版本更新后帮助文案回退。

3. ``enhancer-status``（before_message）
   群内发送「增强包状态 / 补丁状态 / enhancer status」查看：插件版本、帮助模板
   是否生效、核心补丁是否已随版本更新重新打上、当前 DiceFrame 版本与待更新包。

4. ``enhancer-roster``（before_message）
   群内发送「角色列表 / 绑定情况 / roster」查看本团角色及绑定 QQ 号。

5. ``enhancer-avatar``（before_message）
   群内发送「生成头像 <角色名>」调用图像模型生成角色头像并写入角色卡，
   战术地图 Token 会自动使用角色头像。
"""

from __future__ import annotations

import hashlib
from http.client import HTTPException
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from src.plugin_sdk import BridgeExtensionRuntime

PLUGIN_VERSION = "1.5.0"
BRAND_FOOTER = "DiceFrame · 把一句话，掷成冒险"

runtime = BridgeExtensionRuntime()
data_dir = Path(os.environ.get("DICEFRAME_PLUGIN_DATA_DIR") or ".")
plugin_dir = Path(os.environ.get("DICEFRAME_PLUGIN_DIR") or Path(__file__).resolve().parent)
app_root = Path(os.environ.get("DICEFRAME_APP_ROOT") or ".")
status_enabled = (os.environ.get("ENHANCER_STATUS") or "true").lower() not in {"0", "false", "no", "off"}
avatar_enabled = (os.environ.get("ENHANCER_AVATAR") or "true").lower() not in {"0", "false", "no", "off"}
avatar_style = (
    os.environ.get("ENHANCER_AVATAR_STYLE")
    or "单人角色头像，胸像，居中构图，面部清晰，无文字，无边框，电影感柔光，细节丰富"
)

HELP_OUT_DIR = data_dir / "help"
CACHE_DIR = data_dir / "cache"

_MENTION_RE = re.compile(r"^(?:@\S+\s*)+")
_SLASH_RE = re.compile(r"^[/\uff0f]\s*")

PUBLIC_LINK_TRIGGERS = {"网页制卡", "获取链接", "public link"}
_PUBLIC_LINK_HELP = {
    "zh": "  @我 /网页制卡（或 /获取链接）：公网入口可用时只回复网址，不调用模型",
    "en": "  @me /public link: reply with the verified URL only; no model",
}
_TUNNEL_STATUS = Path(__file__).resolve().parents[4] / "tunnel" / "status.json"
_TUNNEL_DOMAINS = {
    "tunnelmole": "tunnelmole.net",
    "cloudflare": "trycloudflare.com",
    "serveo": "serveousercontent.com",
    "pinggy": "free.pinggy.net",
    "localhost.run": "app.lhr.life",
}

HELP_TRIGGERS = {
    "帮助", "help", "?", "？", "怎么玩", "新手", "开始", "指令", "指令表",
    "命令", "命令表", "菜单", "commands", "command", "menu",
}
EN_TRIGGERS = {"help", "commands", "command", "menu", "?"}
STATUS_TRIGGERS = {"增强包", "增强包状态", "增强状态", "补丁状态", "补丁", "enhancer", "enhancer status", "enhancer help"}
ROSTER_TRIGGERS = {
    "角色列表", "角色名单", "角色绑定", "绑定情况", "查看角色", "本团角色", "角色情况",
    "名单", "谁是谁", "谁绑了谁", "roster", "characters", "character list", "bindings", "who is who",
}
AVATAR_RE = re.compile(
    r"^(?:生成头像|生成角色头像|ai\s*头像|角色头像|头像|generate\s*avatar|avatar)(?:[\s:：]+(.+))?$",
    re.IGNORECASE,
)

# 适配器/核心旧版帮助卡片的标题特征（命中则替换为插件模板）
_GUARD_TITLE_HINTS = (
    "跑团助手", "私聊助手", "指令手册", "指令大全", "chat quick start",
    "private-message help", "TRPG Assistant",
)

_UNDERLINE_MARK_RE = re.compile(r"(__[^_\n]+__)")

_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyh.ttf",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]

_PALETTE = {
    "bg": (246, 244, 239),
    "panel": (255, 254, 251),
    "outline": (221, 215, 205),
    "title": (39, 35, 31),
    "body": (58, 53, 48),
    "muted": (126, 116, 104),
    "line": (232, 226, 216),
}

_font_cache: dict[int, Any] = {}


# --------------------------------------------------------------------------- #
# 模板加载（热更新）
# --------------------------------------------------------------------------- #
_help_cache: dict[str, Any] = {"mtime": None, "path": None, "data": None}


def _help_path() -> Path:
    configured = (os.getenv("ENHANCER_HELP_FILE") or "").strip()
    if configured:
        return Path(configured)
    local = data_dir / "help.json"
    if local.is_file():
        return local
    bundled = plugin_dir / "help.json"
    if bundled.is_file():
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            local.write_bytes(bundled.read_bytes())
            return local
        except OSError:
            return bundled
    return local


def _load_help_templates() -> dict[str, Any] | None:
    path = _help_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if _help_cache["path"] == str(path) and _help_cache["mtime"] == mtime and _help_cache["data"]:
        return _help_cache["data"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _help_cache["data"]
    if isinstance(data, dict):
        _help_cache.update({"mtime": mtime, "path": str(path), "data": data})
        return data
    return None


_sessions_cache: dict[str, Any] = {"path": None, "mtime": None, "data": None}
_game_name_cache: dict[str, tuple[float, str]] = {}


def _sessions_path() -> Path | None:
    if len(data_dir.parents) < 2:
        return None
    return data_dir.parents[1] / "qq-napcat" / "runtime" / "sessions.json"


def _sessions_data() -> dict[str, Any]:
    path = _sessions_path()
    if path is None:
        return {}
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _sessions_cache["path"] == str(path) and _sessions_cache["mtime"] == mtime and _sessions_cache["data"] is not None:
        return _sessions_cache["data"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _sessions_cache["data"] or {}
    if not isinstance(payload, dict):
        payload = {}
    _sessions_cache.update({"path": str(path), "mtime": mtime, "data": payload})
    return payload


def _group_context(stream_id: str) -> dict[str, Any]:
    """读取当前群的绑定、角色名单与 QQ 映射（只读 qq-napcat 会话存储）。"""
    payload = _sessions_data()
    group = (payload.get("groups") or {}).get(str(stream_id)) if isinstance(payload, dict) else None
    if not isinstance(group, dict):
        return {}
    prefix = str(stream_id) + ":"
    uid_to_qq: dict[str, str] = {}
    for key, value in (payload.get("players") or {}).items():
        if isinstance(value, dict) and str(key).startswith(prefix):
            uid = str(value.get("user_id") or "").strip()
            if uid:
                uid_to_qq[uid] = str(key)[len(prefix):]
    roster: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in group.get("roster") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("character_name") or item.get("name") or "").strip()
        uid = str(item.get("user_id") or "").strip()
        if not name:
            continue
        key = (name, uid)
        if key in seen:
            continue
        seen.add(key)
        roster.append({"name": name, "user_id": uid, "qq": uid_to_qq.get(uid, "")})
    return {
        "game_key": str(group.get("game_key") or ""),
        "gm_uid": str(group.get("gm_uid") or ""),
        "gm_platform_id": str(group.get("gm_platform_id") or ""),
        "language": str(group.get("language") or "zh-CN"),
        "roster": roster,
        "uid_to_qq": uid_to_qq,
    }


def _api_request(method: str, path: str, body: dict[str, Any] | None = None, *, actor: str = "", timeout: float = 30.0) -> dict[str, Any]:
    base = (os.environ.get("TRPG_API_BASE") or "http://127.0.0.1:18000").rstrip("/")
    token = os.environ.get("TRPG_BOT_TOKEN") or ""
    headers = {"X-Bot-Token": token, "Accept": "application/json"}
    if actor:
        headers["X-Bot-Actor"] = actor
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        payload.setdefault("ok", False)
        payload.setdefault("error", f"HTTP {exc.code}")
        return payload
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _game_name(ctx: dict[str, Any]) -> str:
    game_key = str(ctx.get("game_key") or "")
    if not game_key:
        return ""
    cached = _game_name_cache.get(game_key)
    if cached and time.time() - cached[0] < 120:
        return cached[1]
    detail = _api_request(
        "GET",
        f"/api/games/{urllib.parse.quote(game_key, safe='')}",
        actor=str(ctx.get("gm_uid") or ""),
        timeout=8,
    )
    name = str(detail.get("world_name") or detail.get("name") or "") if detail.get("ok") or detail.get("game_key") else ""
    if name:
        _game_name_cache[game_key] = (time.time(), name)
    return name


def _roster_items(ctx: dict[str, Any]) -> list[dict[str, str]]:
    items = list(ctx.get("roster") or [])
    if items:
        return items
    # 会话缓存尚未刷新时，回退到服务端角色列表（仍需 QQ 映射）
    game_key = str(ctx.get("game_key") or "")
    if not game_key:
        return []
    listing = _api_request(
        "GET",
        f"/api/games/{urllib.parse.quote(game_key, safe='')}/characters",
        actor=str(ctx.get("gm_uid") or ""),
        timeout=8,
    )
    uid_to_qq = ctx.get("uid_to_qq") or {}
    for item in listing.get("players") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("character_name") or "").strip()
        uid = str(item.get("user_id") or "").strip()
        if name:
            items.append({"name": name, "user_id": uid, "qq": str(uid_to_qq.get(uid, ""))})
    return items


def _roster_names(stream_id: str) -> str:
    ctx = _group_context(stream_id)
    names = [item["name"] for item in _roster_items(ctx)]
    return "、".join(dict.fromkeys(names))


def _roster_with_binding(stream_id: str, lang: str = "zh") -> str:
    ctx = _group_context(stream_id)
    items = _roster_items(ctx)
    if not items:
        return "暂无角色（请先在网页创建角色）" if lang != "en" else "No characters yet (create one on the web page first)"
    parts: list[str] = []
    for item in items:
        if item.get("qq"):
            parts.append(f"{item['name']}（QQ {item['qq']}）" if lang != "en" else f"{item['name']} (QQ {item['qq']})")
        else:
            parts.append(f"{item['name']}（未绑定）" if lang != "en" else f"{item['name']} (unbound)")
    return "、".join(parts)


def _dynamic_help_lines(stream_id: str, lang: str) -> list[str]:
    ctx = _group_context(stream_id)
    if not ctx.get("game_key"):
        return []
    game_name = _game_name(ctx) or ctx.get("game_key") or ""
    roster_line = _roster_with_binding(stream_id, lang)
    if lang == "en":
        return [
            f"Current game: {game_name}",
            f"Characters: {roster_line}",
            "",
        ]
    return [
        f"当前对局：{game_name}",
        f"本团角色：{roster_line}",
        "",
    ]


def _fill_placeholders(text: str, roster: str) -> str:
    return str(text).replace("{roster}", roster or "（见群内角色列表）")


def _strip_marks(text: str) -> str:
    return _UNDERLINE_MARK_RE.sub(lambda m: m.group(1)[2:-2], str(text))


def _pick_template(lang: str, scope: str) -> dict[str, Any] | None:
    templates = _load_help_templates()
    if not templates:
        return None
    lang_block = templates.get(lang) or templates.get("zh") or {}
    tpl = lang_block.get(scope) or lang_block.get("group")
    if isinstance(tpl, dict) and isinstance(tpl.get("lines"), list):
        if scope == "group" and tpl is lang_block.get("group"):
            lines = tpl["lines"]
            if not any(any(f"/{cmd}" in str(line).casefold() for cmd in PUBLIC_LINK_TRIGGERS) for line in lines):
                return {**tpl, "lines": lines[:1] + [_PUBLIC_LINK_HELP.get(lang, _PUBLIC_LINK_HELP["zh"])] + lines[1:]}
        if scope == "private" and tpl is lang_block.get("private"):
            lines = list(tpl["lines"])
            if not any("重试交付" in str(line) or "retry delivery" in str(line) for line in lines):
                delivery = ("  /finalize: send to the running room or export JSON | /retry delivery" if lang == "en"
                            else "  /定稿：推送已启动的对应房间，否则私发 JSON｜/重试交付")
                old = next((i for i, line in enumerate(lines) if "does not join the room" in str(line)
                            or ("定稿" in str(line) and any(word in str(line) for word in ("不入团", "不加入房间", "只确认")))), None)
                if old is None:
                    lines.append(delivery)
                else:
                    lines[old] = delivery
                return {**tpl, "lines": lines}
        return tpl
    return None


def _plain_text(tpl: dict[str, Any], roster: str) -> str:
    title = str(tpl.get("title") or "DiceFrame 指令手册")
    subtitle = str(tpl.get("subtitle") or "")
    lines = [_strip_marks(_fill_placeholders(line, roster)) if isinstance(line, str) else "" for line in tpl.get("lines") or []]
    parts = [title]
    if subtitle:
        parts.append(subtitle)
    parts.append("")
    parts.extend(lines)
    return "\n".join(parts).strip()


# --------------------------------------------------------------------------- #
# 卡片渲染（自带 Pillow 渲染，支持 __下划线__，不依赖核心渲染器）
# --------------------------------------------------------------------------- #
def _font(size: int):
    if size in _font_cache:
        return _font_cache[size]
    from PIL import ImageFont

    for path in _FONT_CANDIDATES:
        if not Path(path).exists():
            continue
        try:
            font = ImageFont.truetype(path, size=size)
        except Exception:
            continue
        try:
            cjk = font.getmask("中文测试")
            if cjk.getbbox() is not None and bytes(cjk) != bytes(font.getmask("\ue003\ue003\ue003\ue003")):
                _font_cache[size] = font
                return font
        except Exception:
            continue
    raise RuntimeError("未找到可用的中文字体")


def _styled_chars(text: str) -> list[tuple[str, bool]]:
    chars: list[tuple[str, bool]] = []
    for part in _UNDERLINE_MARK_RE.split(str(text or "")):
        if not part:
            continue
        if len(part) > 4 and part.startswith("__") and part.endswith("__"):
            chars.extend((ch, True) for ch in part[2:-2])
        else:
            chars.extend((ch, False) for ch in part)
    while chars and chars[0][0].isspace():
        chars.pop(0)
    while chars and chars[-1][0].isspace():
        chars.pop()
    return chars


def _wrap_chars(draw, chars: list[tuple[str, bool]], font, max_width: int, first_max: int | None = None) -> list[tuple[str, list[bool]]]:
    first_max = max_width if first_max is None else max(1, int(first_max))
    lines: list[tuple[str, list[bool]]] = []
    current: list[tuple[str, bool]] = []
    current_text = ""
    for char, flag in chars:
        trial = current_text + char
        bbox = draw.textbbox((0, 0), trial, font=font)
        limit = first_max if not lines else max_width
        if bbox[2] - bbox[0] <= limit or not current:
            current.append((char, flag))
            current_text = trial
            continue
        lines.append((current_text, [f for _, f in current]))
        current = [(char, flag)]
        current_text = char
    if current:
        lines.append((current_text, [f for _, f in current]))
    return lines


def _fit(draw, text: str, font, max_width: int) -> str:
    text = str(text or "").strip()
    if not text:
        return ""
    if draw.textbbox((0, 0), text, font=font)[2] <= max_width:
        return text
    out = ""
    for ch in text:
        if draw.textbbox((0, 0), out + ch + "…", font=font)[2] > max_width:
            break
        out += ch
    return (out.rstrip() + "…") if out else "…"


def _draw_line(draw, x: int, y: int, text: str, flags: list[bool], font, fill) -> None:
    draw.text((x, y), text, font=font, fill=fill)
    if not flags or not any(flags):
        return
    try:
        ascent = int(font.getmetrics()[0])
    except Exception:
        ascent = 0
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


def _render_card(title: str, subtitle: str, lines: list[str], footer: str = BRAND_FOOTER) -> Path:
    from PIL import Image, ImageDraw

    HELP_OUT_DIR.mkdir(parents=True, exist_ok=True)
    title = str(title or "DiceFrame")
    subtitle = str(subtitle or "")
    width, pad = 660, 30
    title_font, sub_font, body_font, small_font, foot_font = _font(29), _font(19), _font(21), _font(17), _font(16)
    line_gap, paragraph_gap = 10, 18

    measure = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    content_width = width - pad * 2
    indent_px = measure.textbbox((0, 0), "　　", font=body_font)[2]
    wrapped: list[tuple[str, list[bool]]] = []
    for raw in lines:
        text = str(raw) if raw is not None else ""
        if text == "" or not text.strip():
            wrapped.append(("", []))
            continue
        chars = _styled_chars(text)
        if not chars:
            continue
        for plain, flags in _wrap_chars(measure, chars, body_font, content_width, first_max=content_width - indent_px):
            wrapped.append((plain, flags))

    title_height = 40
    subtitle_height = 28 if subtitle else 0
    body_height = sum(paragraph_gap if ln == "" else 23 + line_gap for ln, _ in wrapped) or (23 + line_gap)
    footer_height = 40 if footer else 14
    height = max(240, min(6000, pad * 2 + title_height + subtitle_height + 22 + body_height + footer_height))

    image = Image.new("RGB", (width, height), _PALETTE["bg"])
    draw = ImageDraw.Draw(image)
    card_box = (12, 12, width - 12, height - 12)
    draw.rounded_rectangle(card_box, radius=18, fill=_PALETTE["panel"], outline=_PALETTE["outline"], width=1)
    draw.line((pad, pad + 42, width - pad, pad + 42), fill=_PALETTE["line"], width=1)
    draw.text((pad, pad - 4), _fit(measure, title, title_font, content_width), font=title_font, fill=_PALETTE["title"])
    y = pad + title_height
    if subtitle:
        draw.text((pad, y), _fit(measure, subtitle, sub_font, content_width), font=sub_font, fill=_PALETTE["muted"])
        y += subtitle_height
    y += 16
    paragraph_start = True
    for line, flags in wrapped[:140]:
        if line == "":
            y += paragraph_gap
            paragraph_start = True
            continue
        _draw_line(draw, pad + (indent_px if paragraph_start else 0), y, line, flags, body_font, _PALETTE["body"])
        paragraph_start = False
        y += 23 + line_gap
    if footer:
        draw.text((pad, height - 36), _fit(measure, footer, foot_font, content_width), font=foot_font, fill=_PALETTE["muted"])

    digest = hashlib.sha1((title + subtitle + "\n".join(lines) + footer).encode("utf-8")).hexdigest()[:12]
    path = HELP_OUT_DIR / f"help_{digest}.png"
    image.save(path, "PNG")
    _cleanup_help_cache()
    return path


def _cleanup_help_cache(keep: int = 12) -> None:
    try:
        files = sorted(HELP_OUT_DIR.glob("help_*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[keep:]:
            old.unlink()
    except OSError:
        pass


def _help_output(scope: str, lang: str, roster: str, stream_id: str = "") -> dict[str, Any]:
    tpl = _pick_template(lang, scope)
    if tpl is None:
        return {"handled": False}
    title = str(tpl.get("title") or "DiceFrame 指令手册")
    subtitle = str(tpl.get("subtitle") or "")
    lines = [str(line) for line in tpl.get("lines") or []]
    dynamic = _dynamic_help_lines(stream_id, lang) if scope == "group" and stream_id else []
    if dynamic:
        lines = [lines[0], ""] + dynamic + lines[1:] if lines else dynamic
        subtitle = (subtitle + " ｜ 动态名单" if lang != "en" else subtitle + " ｜ live roster")
    fallback = _plain_text({"title": title, "subtitle": subtitle, "lines": lines}, roster)
    try:
        filled = [_fill_placeholders(line, roster) for line in lines]
        path = _render_card(title, subtitle, filled)
        rel = path.relative_to(data_dir).as_posix()
        return {
            "handled": True,
            "outputs": [{
                "type": "image",
                "path": rel,
                "alt": title,
                "caption": "",
                "fallback_text": fallback,
            }],
        }
    except Exception:
        return {"handled": True, "outputs": [{"type": "text", "text": fallback}]}


# --------------------------------------------------------------------------- #
# 消息归一化与语言判定
# --------------------------------------------------------------------------- #
def _normalize(text: str) -> str:
    raw = _MENTION_RE.sub("", str(text or "").strip())
    raw = _SLASH_RE.sub("", raw).strip()
    return re.sub(r"\s+", " ", raw).strip()


def _pick_language(payload: dict[str, Any], normalized: str) -> str:
    language = str(payload.get("language") or "").strip().lower()
    if language.startswith("en"):
        return "en"
    if language.startswith("zh"):
        return "zh"
    if normalized.lower() in EN_TRIGGERS and normalized not in {"？", "?"}:
        return "en"
    return "zh"


# --------------------------------------------------------------------------- #
# 扩展 1：接管帮助
# --------------------------------------------------------------------------- #
@runtime.extension(
    name="enhancer-help",
    title="增强包帮助卡片",
    description="接管 帮助/help/?/指令/菜单 等触发词，输出插件模板渲染的帮助卡片（支持 __下划线__）。",
    stages=["before_message"],
    priority=95,
    kinds=["command"],
)
def enhancer_help(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    normalized = _normalize(payload.get("text") or "")
    scope = str(payload.get("scope") or "group")
    is_private = scope == "private"
    if not normalized:
        if not is_private:
            return {"handled": False}
        # 私聊发空内容/表情：沿用“私聊帮助”行为
        lang = _pick_language(payload, "")
        return _help_output("private", lang, "")
    if normalized.lower() not in HELP_TRIGGERS:
        return {"handled": False}
    lang = _pick_language(payload, normalized)
    stream_id = str(payload.get("stream_id") or "")
    roster = _roster_names(stream_id) if not is_private else ""
    return _help_output("private" if is_private else "group", lang, roster, stream_id)


# --------------------------------------------------------------------------- #
# 群内公网网页入口
# --------------------------------------------------------------------------- #
class _NoTunnelRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _current_public_url() -> str:
    try:
        status = json.loads(_TUNNEL_STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(status, dict) or status.get("state") != "online":
        return ""
    provider = status.get("provider")
    domain = _TUNNEL_DOMAINS.get(provider) if isinstance(provider, str) else None
    url = status.get("url")
    # Accept only the project daemon's HTTPS origins, not arbitrary URLs or credentials.
    if domain and isinstance(url, str) and re.fullmatch(rf"https://(?:[a-z0-9]+(?:-[a-z0-9]+)*\.)+{re.escape(domain)}/?", url):
        return url.rstrip("/")
    return ""


def _probe_public_url(url: str) -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoTunnelRedirect())
        request = urllib.request.Request(url + "/api/system/update/health", headers={
            "Accept": "application/json", "User-Agent": "DiceFrame-QQ-LinkCheck/1.0",
        })
        with opener.open(request, timeout=4) as response:
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                return False
            health = json.loads(response.read(4096))
        return isinstance(health, dict) and health.get("ok") is True and bool(health.get("version"))
    except (OSError, ValueError, HTTPException):
        return False


@runtime.extension(
    name="enhancer-public-link", title="获取公网网页链接",
    description="在已绑定的 QQ 群主动验证公网网页入口，只发通过检查的地址。",
    stages=["before_message"], platforms=["qq"], kinds=["command"], priority=94, timeout_sec=9,
)
def enhancer_public_link(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    command = _normalize(payload.get("text") or "").casefold()
    if (payload.get("scope") != "group" or payload.get("mentioned_bot") is not True
            or command not in PUBLIC_LINK_TRIGGERS):
        return {"handled": False}
    english = command == "public link" or _pick_language(payload, command) == "en"
    if not payload.get("game_key"):
        text = "This group is not linked to a game." if english else "本群尚未绑定对局，不能获取公网链接。"
    else:
        text = ("The public web address could not be verified. Try again later or contact the GM."
                if english else "暂未确认公网网页入口可用，请稍后重试或联系 GM。")
        url = _current_public_url()
        for _ in range(2):
            if not url:
                break
            healthy = _probe_public_url(url)
            latest = _current_public_url()
            if latest == url:
                if healthy:
                    text = url
                break
            url = latest
    return {"handled": True, "outputs": [{"type": "text", "text": text}]}


# --------------------------------------------------------------------------- #
# 扩展 2：兜底改写旧帮助卡片
# --------------------------------------------------------------------------- #
@runtime.extension(
    name="enhancer-help-guard",
    title="旧帮助卡片兜底改写",
    description="适配器自行发出的旧版帮助卡片会被改写为插件模板的纯文本版。",
    stages=["after_result"],
    priority=40,
    kinds=["card"],
)
def enhancer_help_guard(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "")
    if not any(hint.lower() in title.lower() for hint in _GUARD_TITLE_HINTS):
        return {"handled": False}
    scope = "private" if str(payload.get("scope") or "") == "private" else "group"
    lang = "en" if any(tag in title for tag in ("DiceFrame chat", "DiceFrame private", "DiceFrame TRPG")) else "zh"
    tpl = _pick_template(lang, scope)
    if tpl is None:
        return {"handled": False}
    stream_id = str(payload.get("stream_id") or "")
    roster = _roster_names(stream_id) if scope == "group" else ""
    lines = [str(line) for line in tpl.get("lines") or []]
    dynamic = _dynamic_help_lines(stream_id, lang) if scope == "group" and stream_id else []
    if dynamic and lines:
        lines = [lines[0], ""] + dynamic + lines[1:]
    plain_lines = [
        _strip_marks(_fill_placeholders(line, roster)) if isinstance(line, str) else ""
        for line in lines
    ]
    changed = dict(payload)
    changed["title"] = str(tpl.get("title") or title)
    changed["subtitle"] = str(tpl.get("subtitle") or "")
    changed["lines"] = plain_lines
    changed["fallback_text"] = _plain_text({"title": str(tpl.get("title") or title), "subtitle": str(tpl.get("subtitle") or ""), "lines": lines}, roster)
    return {"handled": False, "payload": changed}


# --------------------------------------------------------------------------- #
# 扩展 4：角色列表与绑定查询
# --------------------------------------------------------------------------- #
@runtime.extension(
    name="enhancer-roster",
    title="角色列表与绑定查询",
    description="发送“角色列表/绑定情况/roster”查看本团角色与绑定的 QQ 号（角色名（QQ号））。",
    stages=["before_message"],
    priority=93,
    kinds=["command"],
)
def enhancer_roster(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    normalized = _normalize(payload.get("text") or "")
    if normalized.lower() not in ROSTER_TRIGGERS:
        return {"handled": False}
    if str(payload.get("scope") or "group") != "group":
        return {"handled": False}
    lang = _pick_language(payload, normalized)
    stream_id = str(payload.get("stream_id") or "")
    ctx = _group_context(stream_id)
    if not ctx.get("game_key"):
        text = (
            "当前群尚未绑定对局。请由 GM 在网页获取绑定码后发送：@我 绑定 <对局ID> <绑定码>。"
            if lang != "en"
            else "This chat is not bound to a game yet. The GM can get a bind token from the web page and send: @me bind <game_key> <bind_token>."
        )
        return {"handled": True, "outputs": [{"type": "text", "text": text}]}
    game_name = _game_name(ctx) or ctx.get("game_key") or ""
    items = _roster_items(ctx)
    if lang == "en":
        lines = [f"Characters and bindings — {game_name}"]
        if not items:
            lines.append("No characters yet.")
        for index, item in enumerate(items, 1):
            suffix = f"(QQ {item['qq']})" if item.get("qq") else "(unbound)"
            lines.append(f"{index}. {item['name']} {suffix}")
        lines.append("Unbound characters can claim with: @me join Character Name")
    else:
        lines = [f"本团角色与绑定情况｜{game_name}"]
        if not items:
            lines.append("暂无角色。")
        for index, item in enumerate(items, 1):
            suffix = f"（QQ {item['qq']}）" if item.get("qq") else "（未绑定）"
            lines.append(f"{index}. {item['name']}{suffix}")
        lines.append("未绑定角色可发送：@我 加入 角色名")
    return {"handled": True, "outputs": [{"type": "text", "text": "\n".join(lines)}]}


# --------------------------------------------------------------------------- #
# 扩展 5：AI 生成角色头像
# --------------------------------------------------------------------------- #
def _avatar_prompt(sheet: dict[str, Any], name: str) -> str:
    profile = sheet.get("profile") if isinstance(sheet.get("profile"), dict) else {}
    identity = sheet.get("identity") if isinstance(sheet.get("identity"), dict) else {}
    parts = [avatar_style, f"角色：{name}"]
    for label, value in (
        ("种族", sheet.get("race")),
        ("职业/定位", sheet.get("class")),
        ("性别与年龄", profile.get("pronouns")),
        ("外貌", profile.get("appearance")),
        ("气质", profile.get("personality")),
        ("背景", identity.get("background")),
    ):
        text = str(value or "").strip()
        if text:
            parts.append(f"{label}：{text[:220]}")
    return "；".join(parts)


@runtime.extension(
    name="enhancer-avatar",
    title="AI 生成角色头像",
    description="发送“生成头像 <角色名>”调用图像模型生成角色头像并写入角色卡，地图 Token 自动使用。",
    stages=["before_message"],
    priority=93,
    timeout_sec=150,
    kinds=["command"],
)
def enhancer_avatar(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not avatar_enabled:
        return {"handled": False}
    normalized = _normalize(payload.get("text") or "")
    match = AVATAR_RE.match(normalized)
    if not match:
        return {"handled": False}
    if str(payload.get("scope") or "group") != "group":
        return {"handled": True, "outputs": [{"type": "text", "text": "请在群聊中使用“生成头像 <角色名>”。"}]}
    stream_id = str(payload.get("stream_id") or "")
    ctx = _group_context(stream_id)
    if not ctx.get("game_key"):
        return {"handled": True, "outputs": [{"type": "text", "text": "当前群尚未绑定对局，无法生成头像。"}]}
    game_key = ctx["game_key"]
    gm_uid = str(ctx.get("gm_uid") or "")
    platform_user_id = str(payload.get("user_id") or "")
    is_gm = bool(platform_user_id and platform_user_id == str(ctx.get("gm_platform_id") or ""))
    own_uid = ""
    for item in _roster_items(ctx):
        if item.get("qq") and item["qq"] == platform_user_id:
            own_uid = item.get("user_id") or ""
            break
    target_name = (match.group(1) or "").strip()
    items = _roster_items(ctx)
    target: dict[str, str] | None = None
    if target_name:
        wanted = re.sub(r"\s+", "", target_name).lower()
        for item in items:
            if re.sub(r"\s+", "", item["name"]).lower() == wanted:
                target = item
                break
        if target is None:
            for item in items:
                if wanted and wanted in re.sub(r"\s+", "", item["name"]).lower():
                    target = item
                    break
        if target is None:
            return {"handled": True, "outputs": [{"type": "text", "text": f"未找到角色「{target_name}」。发送“@我 角色列表”查看本团角色。"}]}
        if not is_gm and own_uid and target.get("user_id") != own_uid:
            return {"handled": True, "outputs": [{"type": "text", "text": "玩家只能为自己的角色生成头像；GM 可为任意角色生成。"}]}
    else:
        for item in items:
            if own_uid and item.get("user_id") == own_uid:
                target = item
                break
        if target is None:
            return {"handled": True, "outputs": [{"type": "text", "text": "未找到你认领的角色。请使用：@我 生成头像 <角色名>。"}]}
    target_uid = str(target.get("user_id") or "")
    actor = gm_uid if (is_gm and gm_uid) else target_uid
    encoded_key = urllib.parse.quote(game_key, safe="")
    listing = _api_request("GET", f"/api/games/{encoded_key}/characters", actor=actor, timeout=15)
    sheet: dict[str, Any] = {}
    for player in listing.get("players") or []:
        if isinstance(player, dict) and str(player.get("user_id") or "") == target_uid:
            sheet = player.get("character_sheet") if isinstance(player.get("character_sheet"), dict) else {}
            break
    if not sheet:
        return {"handled": True, "outputs": [{"type": "text", "text": f"读取角色卡「{target['name']}」失败，请稍后重试。"}]}
    prompt = _avatar_prompt(sheet, target["name"])
    generated = _api_request(
        "POST",
        f"/api/games/{encoded_key}/generated-images",
        {"purpose": "avatar", "prompt": prompt, "aspect_ratio": "1:1"},
        actor=actor,
        timeout=125,
    )
    if not generated.get("ok"):
        reason = str(generated.get("error") or "图像生成失败")
        return {"handled": True, "outputs": [{"type": "text", "text": f"生成头像失败：{reason}"}]}
    asset_id = str(generated.get("asset_id") or (generated.get("reference") or {}).get("asset_id") or "")
    if not asset_id:
        return {"handled": True, "outputs": [{"type": "text", "text": "生成头像失败：服务端未返回图片编号。"}]}
    updated = _api_request(
        "PUT",
        f"/api/games/{encoded_key}/character/{urllib.parse.quote(target_uid, safe='')}",
        {"portrait": {"kind": "generated", "asset_id": asset_id}},
        actor=actor,
        timeout=30,
    )
    if not updated.get("ok"):
        reason = str(updated.get("error") or "写入角色卡失败")
        return {"handled": True, "outputs": [{"type": "text", "text": f"头像已生成（{asset_id}），但写入角色卡失败：{reason}"}]}
    return {
        "handled": True,
        "outputs": [{
            "type": "text",
            "text": (
                f"已为「{target['name']}」生成 AI 头像并写入角色卡（图片编号：{asset_id}）。\n"
                "重新发送“@我 战术地图”或触发战场截图时，该角色的 Token 会自动使用新头像。"
            ),
        }],
    }


# --------------------------------------------------------------------------- #
# 扩展 3：增强包/补丁状态
# --------------------------------------------------------------------------- #
_PATCH_CHECKS: list[tuple[str, str, str]] = [
    ("战术地图渲染", "src/bots/bridge_core/tactical_map_render.py", ""),
    ("战术地图指令", "plugins/qq-napcat/src/bots/qq/tactical_commands.py", ""),
    ("卡片下划线", "src/bots/bridge_core/card_renderer.py", "_UNDERLINE_MARK_RE"),
    ("帮助触发词/撤回指令", "src/bots/bridge_core/commands.py", "is_withdraw_action"),
    ("帮助纯文本兜底", "src/bots/bridge_core/presenters.py", "指令手册"),
    ("适配器帮助卡片", "plugins/qq-napcat/src/bots/qq/adapter.py", "指令手册"),
    ("行动同轮替换", "src/webui/services/turns.py", "replaced_existing"),
    ("撤回行动接口", "src/webui/services/turns.py", "async def withdraw_action"),
    ("延后行动去重", "src/engine/turn_state.py", "pending_index"),
    ("撤回路由", "src/webui/routes/games.py", "action/withdraw"),
    ("布阵接口", "src/webui/api.py", "recommend_tactical_formation"),
    ("布阵服务", "src/webui/services/tactical_scene_proposal.py", "recommend_tactical_formation"),
    ("物品字符串兼容", "src/commands/state_recap.py", "isinstance(item, str)"),
    ("群内解绑指令", "plugins/qq-napcat/src/bots/qq/adapter.py", "解除绑定"),
    ("解绑接口", "src/webui/routes/bot.py", "unbind-game"),
    ("解绑服务", "src/webui/services/bot_access.py", "unbind_bot_game"),
    ("地图 Token 头像", "src/bots/bridge_core/tactical_map_render.py", "token_images"),
    ("地图头像解析", "plugins/qq-napcat/src/bots/qq/tactical_commands.py", "_tactical_token_images"),
]


def _app_version() -> str:
    version_file = app_root / "src" / "version.py"
    try:
        text = version_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "?"
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)', text)
    return match.group(1) if match else "?"


def _patch_report() -> tuple[int, int, list[str]]:
    applied = 0
    missing: list[str] = []
    for label, rel, marker in _PATCH_CHECKS:
        path = app_root / rel
        ok = path.is_file()
        if ok and marker:
            try:
                ok = marker in path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                ok = False
        if ok:
            applied += 1
        else:
            missing.append(label)
    return applied, len(_PATCH_CHECKS), missing


def _staged_update() -> str:
    if len(data_dir.parents) < 3:
        return ""
    state_file = data_dir.parents[2] / "_updater" / "state.json"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(state, dict) or state.get("state") != "staged":
        return ""
    return str(state.get("version") or "")


@runtime.extension(
    name="enhancer-status",
    title="增强包状态",
    description="发送“增强包状态/补丁状态”查看插件与核心补丁是否已随版本更新生效。",
    stages=["before_message"],
    priority=94,
    kinds=["command"],
)
def enhancer_status(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not status_enabled:
        return {"handled": False}
    normalized = _normalize(payload.get("text") or "").lower()
    if normalized not in STATUS_TRIGGERS:
        return {"handled": False}
    applied, total, missing = _patch_report()
    version = _app_version()
    staged = _staged_update()
    templates = _load_help_templates()
    lang_ready = bool(templates and templates.get("zh") and templates.get("en"))
    lines = [
        f"增强包版本：v{PLUGIN_VERSION}",
        f"帮助模板：{'已加载（zh/en）' if lang_ready else '缺失，请检查 help.json'}",
        f"核心补丁：{applied}/{total} 已生效" + ("" if applied == total else f"；未生效：{'、'.join(missing)}"),
        f"DiceFrame 版本：{version}",
    ]
    if staged:
        lines.append(f"待更新包：v{staged}（更新后请运行“应用增强补丁.bat”重新打补丁）")
    if applied < total:
        lines.append("提示：核心补丁未全部生效，请运行 DiceFrame/data/patchsets 下的“应用增强补丁.bat”并重启。")
    text = "\n".join(lines)
    return {"handled": True, "outputs": [{"type": "text", "text": text}]}


_MD_BLOCK = re.compile(r'^\s{0,3}(?:#{1,6}\s+|>\s?|[-+*]\s+|\d{1,9}[.)]\s+|`{3,}|~{3,})')
_MD_RULE = re.compile(r'^\s*(?:-{3,}|\*{3,}|_{3,})\s*$')
_MD_TABLE = re.compile(r'^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$')
_MD_INLINE = re.compile(r'!?\[([^\]\n]+)\]\(([^\s)]+)\)|(`+)([^`\n]+)\3|((?<!\*)\*{1,3}|(?<![A-Za-z0-9_])_{1,3}|~~)(?![*_\s])(.+?)(?<=\S)\5(?![*_])')
_MD_SETEXT = re.compile(r'^\s{0,3}(?:={2,}|-{2,})\s*$')


def markdown_rows(text: str) -> tuple[bool, list[str]]:
    """Flatten common chat Markdown locally; never retrieve a linked resource."""
    rows = []
    detected = False
    fence = ''
    for raw in text.splitlines():
        line = raw.rstrip()
        boundary = re.match(r'^\s{0,3}(`{3,}|~{3,})(.*)$', line)
        if boundary and (not fence or (boundary[1].startswith(fence) and not boundary[2].strip())):
            fence = '' if fence else boundary[1]
            detected = True
            continue
        if fence:
            rows.append(line)
            continue
        if _MD_SETEXT.match(line) and rows and rows[-1].strip() and not rows[-1].startswith(('【', '•', '│')):
            rows[-1] = f'【{rows[-1]}】'
            detected = True
            continue
        if _MD_TABLE.match(line) or _MD_RULE.match(line):
            detected = True
            continue
        block = _MD_BLOCK.match(line)
        if block:
            detected = True
            prefix = block[0].strip()
            body = line[block.end():]
            if prefix.startswith('#'):
                line = '【' + re.sub(r'\s+#+$', '', body) + '】'
            elif prefix.startswith('>'):
                line = '│ ' + body
            else:
                line = (prefix if prefix[0].isdigit() else '•') + ' ' + body
        def inline(match):
            if match[1]:
                # Link text remains readable; preserve the destination as copyable fallback.
                return f'{match[1]}（{match[2]}）'
            return match[4] if match[3] else match[6]
        for _ in range(3):
            line, count = _MD_INLINE.subn(inline, line)
            detected |= bool(count)
            if not count:
                break
        if line.startswith('|') and line.endswith('|'):
            detected = True
            line = ' ｜ '.join(part.strip() for part in line[1:-1].split('|'))
        rows.append(line)
    return detected, rows


@runtime.extension(
    name="enhancer-qq-markdown",
    title="QQ Markdown 图片排版",
    description="本地检测 QQ 文本的 Markdown，改发 PNG；不调用模型。",
    stages=["render"],
    priority=200,
    kinds=["text", "card"],
    platforms=["qq"],
)
def enhancer_qq_markdown(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get('platform') != 'qq':
        return {'handled': False}
    if payload.get('kind') == 'card':
        # Already imaged by the adapter: clean only Markdown in the card fields,
        # preserving its layout, mentions, and adapter-supplied hint.
        changed = dict(payload)
        for key in ('title', 'subtitle', 'fallback_text'):
            original = payload.get(key)
            if isinstance(original, str):
                detected, rows = markdown_rows(original)
                if detected:
                    changed[key] = '\n'.join(rows)
        if isinstance(payload.get('lines'), list):
            source = payload['lines']
            if all(isinstance(line, str) for line in source):
                detected, rows = markdown_rows('\n'.join(source))
                if detected:
                    changed['lines'] = rows
        return {'handled': False, 'payload': changed}
    if payload.get('kind') != 'text':
        return {'handled': False}
    detected, rows = markdown_rows(str(payload.get('text') or ''))
    if not detected:
        return {'handled': False}
    normalized = '\n'.join(rows).strip() or '（无正文）'
    # QQ passive replies have a small burst limit; avoid one image per paragraph.
    parts = []
    for row in rows:
        chunks = [row[n:n + 600] for n in range(0, len(row), 600)] or ['']
        for chunk in chunks:
            if not parts or sum(len(entry) + 1 for entry in parts[-1]) + len(chunk) > 1700 or len(parts[-1]) >= 42:
                parts.append([])
            parts[-1].append(chunk)
    if len(parts) > 8:
        return {'handled': True, 'outputs': [{'type': 'text', 'text': '内容过长，请分段查看。'}]}
    outputs = []
    for index, part in enumerate(parts or [['（无正文）']], 1):
        fallback = '\n'.join(part).strip() or normalized
        try:
            subtitle = f'{index} / {len(parts)}' if len(parts) > 1 else ''
            path = _render_card('跑团助手', subtitle, part)
            outputs.append({'type': 'image', 'path': path.relative_to(data_dir).as_posix(),
                            'alt': '跑团助手', 'fallback_text': fallback})
        except Exception:
            outputs.append({'type': 'text', 'text': fallback})
    return {'handled': True, 'outputs': outputs}


if __name__ == '__main__':
    runtime.run()
