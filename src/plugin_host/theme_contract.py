"""Declarative v3 theme extensions: copy overrides and whitelisted layout regions.

Themes never run script in the app origin. Copy overrides must target existing
decorative i18n keys; layout changes are limited to the regions registered here,
so the host can apply them through generated CSS instead of arbitrary DOM edits.
Stylesheets may only reference passive theme assets declared by the same plugin.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

THEME_COPY_LOCALES = frozenset({"zh-CN", "en", "ja", "de", "ru"})
# Host-owned opt-in list. Decorations only: never consent, security, destructive,
# install/permission, account, payment or error copy. Keep this list in sync with
# frontend-v2/src/i18n/themeCopy.ts; tests/test_plugin_content_pack.py enforces it.
THEME_COPY_KEYS = frozenset({
    "overviewTitle",
    "overviewSubtitle",
    "archiveStats",
})
THEME_LAYOUT_REGION_CAPABILITIES: dict[str, dict[str, bool]] = {
    # Core entry points (new game, join, retry, save management) stay reachable.
    "overview.hero": {"hide": False, "order": True},
    "overview.guide": {"hide": True, "order": True},
    "overview.featured": {"hide": True, "order": True},
    "overview.stats": {"hide": True, "order": True},
    "overview.library": {"hide": False, "order": True},
}
THEME_LAYOUT_REGIONS = frozenset(THEME_LAYOUT_REGION_CAPABILITIES)
MAX_THEME_COPY_ENTRIES = 200
MAX_THEME_COPY_TEXT = 300
MAX_THEME_COPY_KEY = 120
MAX_THEME_LAYOUT_ENTRIES = 16
THEME_LAYOUT_ORDER_MIN = -100
THEME_LAYOUT_ORDER_MAX = 100
MAX_THEME_STYLES = 8
MAX_THEME_STYLE_BYTES = 1024 * 1024
MAX_THEME_ASSET_REFS = 32

_THEME_COPY_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)*$")
# Vue-i18n interpolation/linked/plural syntax, markup and control characters are
# not plain decorative copy. Escape characters are rejected so a value cannot
# smuggle braces past the check.
_THEME_COPY_FORBIDDEN_PATTERN = re.compile(r"[<>{}\[\]|@$\\\x00-\x1f\x7f]")

_CSS_COMMENT_PATTERN = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_IMPORT_PATTERN = re.compile(r"@import\b", re.IGNORECASE)
_CSS_URL_PATTERN = re.compile(
    r"url\(\s*(?:'([^']*)'|\"([^\"]*)\"|([^)\s\"']*))\s*\)",
    re.IGNORECASE,
)
_CSS_SCHEME_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_CSS_ACTIVE_PATTERN = re.compile(
    r"expression\(|javascript:|behavior:|</style|image-set\(",
    re.IGNORECASE,
)

_SVG_TAGS = frozenset({
    "svg", "g", "defs", "symbol", "use", "path", "rect", "circle", "ellipse", "line",
    "polyline", "polygon", "text", "tspan", "textpath", "image", "pattern", "mask",
    "clippath", "lineargradient", "radialgradient", "stop", "filter", "fegaussianblur",
    "feoffset", "feblend", "fecolormatrix", "femerge", "femergenode", "feflood",
    "fecomposite", "feboxblur", "fedropshadow", "fespecularlighting", "fepointlight",
    "fespotlight", "fedistantlight", "title", "desc", "style", "marker", "switch",
})
_SVG_REFERENCE_ATTRIBUTES = frozenset({"href", "xlink:href", "src"})


def sanitize_theme_copy(data: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Return only allowlisted decorative copy; invalid entries are dropped."""
    raw = data.get("copy")
    if not isinstance(raw, dict):
        return {}
    result: dict[str, dict[str, str]] = {}
    for raw_locale, entries in raw.items():
        locale = str(raw_locale).strip()
        if locale not in THEME_COPY_LOCALES or not isinstance(entries, dict):
            continue
        clean: dict[str, str] = {}
        for index, (raw_key, raw_value) in enumerate(entries.items()):
            if index >= MAX_THEME_COPY_ENTRIES:
                break
            key = str(raw_key).strip()
            if not isinstance(raw_value, str):
                continue
            value = raw_value.strip()
            if not _is_copy_key_valid(key) or not _is_copy_value_valid(value):
                continue
            clean[key] = value
        if clean:
            result[locale] = clean
    return result


def sanitize_theme_layout(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return only whitelisted layout directives; invalid entries are dropped."""
    raw = data.get("layout")
    if not isinstance(raw, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw[:MAX_THEME_LAYOUT_ENTRIES]:
        if not isinstance(entry, dict):
            continue
        region = str(entry.get("region") or "").strip()
        capabilities = THEME_LAYOUT_REGION_CAPABILITIES.get(region)
        if capabilities is None or region in seen:
            continue
        directive: dict[str, Any] = {"region": region}
        hide = entry.get("hide")
        if capabilities["hide"] and isinstance(hide, bool):
            directive["hide"] = hide
        order = entry.get("order")
        if (
            capabilities["order"]
            and isinstance(order, int)
            and not isinstance(order, bool)
            and THEME_LAYOUT_ORDER_MIN <= order <= THEME_LAYOUT_ORDER_MAX
        ):
            directive["order"] = order
        if len(directive) == 1:
            continue
        seen.add(region)
        result.append(directive)
    return result


def validate_theme_extensions(data: dict[str, Any]) -> str:
    """Validate strict author input at install time; returns an error detail or ''."""
    raw_copy = data.get("copy")
    if raw_copy is not None:
        if not isinstance(raw_copy, dict):
            return "copy must be an object keyed by locale"
        for raw_locale, entries in raw_copy.items():
            locale = str(raw_locale).strip()
            if locale not in THEME_COPY_LOCALES:
                return f"unsupported copy locale: {locale or '<empty>'}"
            if not isinstance(entries, dict):
                return f"copy locale {locale} must be an object"
            if len(entries) > MAX_THEME_COPY_ENTRIES:
                return f"copy locale {locale} exceeds {MAX_THEME_COPY_ENTRIES} entries"
            for raw_key, raw_value in entries.items():
                key = str(raw_key).strip()
                if not _is_copy_key_valid(key):
                    return f"unknown or reserved copy key: {key or '<empty>'}"
                if not isinstance(raw_value, str):
                    return f"copy text for {key} must be a string"
                if not _is_copy_value_valid(raw_value.strip()):
                    return f"invalid copy text for {key}"
    raw_layout = data.get("layout")
    if raw_layout is not None:
        if not isinstance(raw_layout, list):
            return "layout must be an array"
        if len(raw_layout) > MAX_THEME_LAYOUT_ENTRIES:
            return f"layout exceeds {MAX_THEME_LAYOUT_ENTRIES} entries"
        seen: set[str] = set()
        for entry in raw_layout:
            if not isinstance(entry, dict):
                return "layout entry must be an object"
            region = str(entry.get("region") or "").strip()
            capabilities = THEME_LAYOUT_REGION_CAPABILITIES.get(region)
            if capabilities is None:
                return f"unsupported layout region: {region or '<empty>'}"
            if region in seen:
                return f"duplicate layout region: {region}"
            seen.add(region)
            hide = entry.get("hide")
            if hide is not None and not isinstance(hide, bool):
                return f"layout hide must be boolean: {region}"
            if hide is not None and not capabilities["hide"]:
                return f"layout region cannot be hidden: {region}"
            order = entry.get("order")
            if order is not None and (
                not isinstance(order, int)
                or isinstance(order, bool)
                or not THEME_LAYOUT_ORDER_MIN <= order <= THEME_LAYOUT_ORDER_MAX
            ):
                return f"layout order out of range: {region}"
            if order is not None and not capabilities["order"]:
                return f"layout region cannot be reordered: {region}"
            if hide is None and order is None:
                return f"layout entry has no effect: {region}"
    return ""


def theme_stylesheet_references(css: str, style_path: str) -> tuple[list[str], str]:
    """Resolve stylesheet asset references; returns (declared candidate paths, error).

    Only same-directory-relative references are accepted. Absolute paths, URLs,
    data: URIs, protocol-relative URLs, parent traversal and CSS escapes are
    rejected. The caller matches candidates against the plugin's declared
    ``theme_asset`` paths.
    """
    lowered = css.lower()
    if "\\" in css:
        return [], "css escape sequences are not allowed"
    if _CSS_ACTIVE_PATTERN.search(css):
        return [], "active css content is not allowed"
    stripped = _CSS_COMMENT_PATTERN.sub("", css)
    if _CSS_IMPORT_PATTERN.search(stripped):
        return [], "@import is not allowed"
    references: list[str] = []
    base = posixpath.dirname(style_path)
    for match in _CSS_URL_PATTERN.finditer(stripped):
        reference = next((group for group in match.groups() if group is not None), "").strip()
        if not reference:
            continue
        if reference.startswith("#"):
            continue
        if _CSS_SCHEME_PATTERN.match(reference) or reference.startswith("//"):
            return [], f"external resource is not allowed: {reference}"
        reference_path = reference.split("?", 1)[0].split("#", 1)[0]
        candidate = posixpath.normpath(posixpath.join(base, reference_path))
        if (
            not reference_path
            or candidate in {"", "."}
            or candidate.startswith("../")
            or candidate.startswith("/")
        ):
            return [], f"unsafe resource path: {reference}"
        if candidate not in references:
            references.append(candidate)
    if len(references) > MAX_THEME_ASSET_REFS:
        return [], f"stylesheet references more than {MAX_THEME_ASSET_REFS} assets"
    return references, ""


def validate_theme_svg(path: Path) -> str:
    """Reject SVG documents that could act as active same-origin documents.

    Returns an error detail or ''. Passive shapes, gradients, filters, patterns,
    masks and internal ``#fragment`` references remain allowed.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return f"unreadable svg: {exc}"
    lowered = raw.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        return "svg doctype/entities are not allowed"
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        return f"invalid svg: {exc}"
    if _svg_local_name(root.tag) != "svg":
        return "svg root element expected"
    for element in root.iter():
        namespace, local = _split_svg_tag(element.tag)
        if namespace not in {"", "svg"}:
            return f"foreign svg namespace: {namespace}"
        if local not in _SVG_TAGS:
            return f"active svg element is not allowed: {local or '<unknown>'}"
        for raw_name, raw_value in element.attrib.items():
            name = _svg_local_name(raw_name).lower()
            value = str(raw_value or "").strip()
            if name.startswith("on"):
                return f"svg event attribute is not allowed: {local}"
            if name in _SVG_REFERENCE_ATTRIBUTES and not value.startswith("#"):
                return f"svg external reference is not allowed: {local}"
            if "javascript:" in value.lower():
                return f"svg script url is not allowed: {local}"
            if name == "style" and _css_has_active_content(value):
                return f"svg active style is not allowed: {local}"
        if local == "style" and _css_has_active_content(element.text or ""):
            return f"svg active stylesheet is not allowed: {local}"
    return ""


def _is_copy_key_valid(key: str) -> bool:
    if not key or len(key) > MAX_THEME_COPY_KEY or not _THEME_COPY_KEY_PATTERN.fullmatch(key):
        return False
    return key in THEME_COPY_KEYS


def _is_copy_value_valid(value: str) -> bool:
    return bool(value) and len(value) <= MAX_THEME_COPY_TEXT and not _THEME_COPY_FORBIDDEN_PATTERN.search(value)


def _css_has_active_content(css: str) -> bool:
    lowered = css.lower()
    return (
        "url(" in lowered
        or "@import" in lowered
        or _CSS_ACTIVE_PATTERN.search(lowered) is not None
    )


def _split_svg_tag(tag: str) -> tuple[str, str]:
    if tag.startswith("{") and "}" in tag:
        namespace, local = tag[1:].split("}", 1)
        if namespace == "http://www.w3.org/2000/svg":
            return "svg", local.lower()
        return namespace, local.lower()
    return "", tag.lower()


def _svg_local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1]