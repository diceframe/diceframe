"""Passive-asset boundary shared by v3 theme stylesheets and theme assets.

Stylesheets may only reference same-package assets declared as ``theme_asset``;
SVG assets must be passive graphics that cannot act as an active same-origin
document. Background: review items F08/F09.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from xml.etree import ElementTree

MAX_THEME_ASSET_REFS = 32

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


def theme_stylesheet_references(css: str, style_path: str) -> tuple[list[str], str]:
    """Resolve stylesheet asset references; returns (declared candidate paths, error).

    Only same-directory-relative references are accepted. Absolute paths, URLs,
    data: URIs, protocol-relative URLs, parent traversal and CSS escapes are
    rejected. The caller matches candidates against the plugin's declared
    ``theme_asset`` paths.
    """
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