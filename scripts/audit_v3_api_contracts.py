#!/usr/bin/env python3
"""Verify every frontend-v3 API call matches a real registered aiohttp route.

Boots ``src.webui.application.register_routes`` against a dummy WebAPI so the
check runs offline in <1s against the exact live router table (680+ routes).
Exits non-zero if any ``api()``, ``apiBlob()``, ``resolveAuthBlobUrl()``, or
``buildApiUrl()`` call points to an unregistered path or HTTP method.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import MagicMock

from aiohttp import web

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.webui.application import register_routes  # noqa: E402

V3_SRC = REPO_ROOT / "frontend-v3" / "src"

CALL_START_RE = re.compile(
    r"\b(?P<fn>api|apiBlob|resolveAuthBlobUrl|buildApiUrl)"
    r"(?:<[^()]*?>)?\s*\(",
    re.S,
)
METHOD_LITERAL_RE = re.compile(r"\bmethod\s*:\s*['\"]([A-Z]+)['\"]")
METHOD_TERNARY_RE = re.compile(
    r"\bmethod\s*:\s*[^,}\n]+?\?\s*['\"]([A-Z]+)['\"]\s*:\s*['\"]([A-Z]+)['\"]"
)
TERNARY_SEG_RE = re.compile(
    r"\$\{[^}]*?\?\s*['\"]([^'\"]+)['\"]\s*:\s*['\"]([^'\"]+)['\"]\s*\}"
)
INTERP_RE = re.compile(r"\$\{[^}]+\}")

DYNAMIC_ACTION_EXPANSIONS: dict[str, list[str]] = {
    "/api/creator/projects/SAMPLE/SAMPLE": [
        f"/api/creator/projects/SAMPLE/{act}"
        for act in ("compile", "validate", "preview", "build", "install", "playtest", "undo", "submission")
    ],
    "/api/content-review/SAMPLE": [
        f"/api/content-review/{act}" for act in ("preview", "review", "commit")
    ],
    "/api/system/security/transport/SAMPLE": [
        f"/api/system/security/transport/{act}" for act in ("prepare", "activate", "disable")
    ],
    "/api/games/SAMPLE/checks/SAMPLE/push/SAMPLE": [
        f"/api/games/SAMPLE/checks/SAMPLE/push/{act}"
        for act in ("request", "offer", "reject", "confirm", "decline")
    ],
    "/api/games/SAMPLE/run-story/generate/SAMPLE": [
        "/api/games/SAMPLE/run-story/generate/plan",
        "/api/games/SAMPLE/run-story/generate/finale",
    ],
    "/api/games/SAMPLE/run-story/SAMPLE": [
        f"/api/games/SAMPLE/run-story/{act}"
        for act in ("plan", "advance", "intermission", "prepare", "materials", "cancel", "commit", "carry")
    ],
    "/api/games/SAMPLE/recovery/SAMPLE": [
        f"/api/games/SAMPLE/recovery/{act}"
        for act in ("request", "approve", "reject", "claim", "reward", "luck")
    ],
    "/api/games/SAMPLE/check-modes/SAMPLE/SAMPLE": [
        f"/api/games/SAMPLE/check-modes/SAMPLE/{op}"
        for op in ("request", "grant", "clear")
    ],
    "/api/games/SAMPLE/ai-seats/SAMPLE/SAMPLE": [
        "/api/games/SAMPLE/ai-seats/SAMPLE/retry",
        "/api/games/SAMPLE/ai-seats/SAMPLE/override",
    ],
    "/api/games/SAMPLE/character/SAMPLE/SAMPLE": [
        "/api/games/SAMPLE/character/SAMPLE/portrait",
        "/api/games/SAMPLE/character/SAMPLE/standing-portrait",
    ],
    "/api/games/SAMPLE/npc/SAMPLE/SAMPLE": [
        "/api/games/SAMPLE/npc/SAMPLE/portrait",
        "/api/games/SAMPLE/npc/SAMPLE/standing-portrait",
        "/api/games/SAMPLE/npc/SAMPLE/voice",
    ],
}


def collect_registered_routes() -> list[tuple[str, re.Pattern[str], str]]:
    app = web.Application()
    register_routes(app, MagicMock())
    routes: list[tuple[str, re.Pattern[str], str]] = []
    for res in app.router.resources():
        info = res.get_info()
        canonical = info.get("path") or info.get("formatter") or ""
        if not canonical.startswith("/api/"):
            continue
        if "path" in info:
            rx = re.compile("^" + re.escape(info["path"]) + "$")
        else:
            pat = canonical
            out = []
            idx = 0
            while idx < len(pat):
                if pat[idx] == "{":
                    end = pat.find("}", idx)
                    body = pat[idx + 1 : end]
                    if ":" in body:
                        _, sub = body.split(":", 1)
                        out.append(f"(?:{sub})")
                    else:
                        out.append(r"[^/]+")
                    idx = end + 1
                else:
                    out.append(re.escape(pat[idx]))
                    idx += 1
            rx = re.compile("^" + "".join(out) + "$")
        for route in res:
            routes.append((route.method.upper(), rx, canonical))
    return routes


def _scan_js_string(text: str, start: int) -> tuple[str, int] | None:
    """Scan a single-quoted, double-quoted, or nested template literal starting at ``start``."""
    if start >= len(text) or text[start] not in ("'", '"', "`"):
        return None
    quote = text[start]
    i = start + 1
    out: list[str] = []
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            out.append(text[i : i + 2])
            i += 2
            continue
        if quote == "`" and ch == "$" and i + 1 < n and text[i + 1] == "{":
            # Scan balanced ${ ... } including nested strings/braces.
            depth = 1
            j = i + 2
            while j < n and depth > 0:
                c = text[j]
                if c in ("'", '"', "`"):
                    inner = _scan_js_string(text, j)
                    j = inner[1] if inner else j + 1
                    continue
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                j += 1
            out.append(text[i:j])
            i = j
            continue
        if ch == quote:
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    return None


def _scan_call_args(text: str, open_paren_after: int) -> str:
    """Return the substring inside ``(...)`` starting right after ``(``."""
    depth = 1
    i = open_paren_after
    n = len(text)
    while i < n and depth > 0:
        ch = text[i]
        if ch in ("'", '"', "`"):
            inner = _scan_js_string(text, i)
            i = inner[1] if inner else i + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[open_paren_after:i]
        i += 1
    return text[open_paren_after : min(n, open_paren_after + 400)]


def _strip_trailing_query_exprs(path: str) -> str:
    """Strip balanced trailing ``${...}`` expressions that emit query strings (e.g. ``${qs ? `?${qs}` : ''}``)."""
    s = path.rstrip()
    while s.endswith("}"):
        depth = 0
        start = -1
        for idx in range(len(s) - 1, -1, -1):
            if s[idx] == "}":
                depth += 1
            elif s[idx] == "{":
                depth -= 1
                if depth == 0:
                    if idx > 0 and s[idx - 1] == "$":
                        start = idx - 1
                    break
        if start < 0:
            break
        expr = s[start:]
        if (
            "?" in expr
            and (
                "`?" in expr
                or "'?" in expr
                or '"?' in expr
                or "shareQuery" in expr
                or "qs" in expr
                or "query" in expr
            )
        ) or re.search(r"\b(?:shareQuery|qs|query|q)\b", expr):
            s = s[:start].rstrip()
        else:
            break
    return s


def expand_candidate_paths(raw_path: str) -> list[str]:
    cleaned = _strip_trailing_query_exprs(raw_path.strip())
    # Strip literal query strings, being careful not to cut inside ${... ? ... : ...}
    out_chars: list[str] = []
    i = 0
    while i < len(cleaned):
        if cleaned[i] == "$" and i + 1 < len(cleaned) and cleaned[i + 1] == "{":
            depth = 1
            j = i + 2
            while j < len(cleaned) and depth > 0:
                if cleaned[j] == "{":
                    depth += 1
                elif cleaned[j] == "}":
                    depth -= 1
                j += 1
            out_chars.append(cleaned[i:j])
            i = j
            continue
        if cleaned[i] == "?":
            break
        out_chars.append(cleaned[i])
        i += 1
    cleaned = "".join(out_chars)

    if not cleaned.startswith("/"):
        return []
    if cleaned.startswith("/api/"):
        base = cleaned
    elif cleaned == "/api":
        return []
    else:
        base = "/api" + cleaned

    variants = [base]
    while True:
        expanded: list[str] = []
        changed = False
        for v in variants:
            m = TERNARY_SEG_RE.search(v)
            if m:
                changed = True
                for choice in (m.group(1), m.group(2)):
                    piece = (v[: m.start()] + choice + v[m.end() :]).split("?", 1)[0]
                    expanded.append(piece)
            else:
                expanded.append(v)
        variants = expanded
        if not changed:
            break

    normalized: list[str] = []
    for v in variants:
        v = INTERP_RE.sub("SAMPLE", v).rstrip("/")
        if not v or v == "/api" or v.startswith("/api/SAMPLE"):
            continue
        if v in DYNAMIC_ACTION_EXPANSIONS:
            normalized.extend(DYNAMIC_ACTION_EXPANSIONS[v])
        else:
            normalized.append(v)
    return normalized


def infer_methods(fn_name: str, args_rest: str) -> list[str]:
    if fn_name == "resolveAuthBlobUrl":
        return ["GET"]
    if fn_name == "buildApiUrl":
        return ["*"]
    m_tern = METHOD_TERNARY_RE.search(args_rest)
    if m_tern:
        return [m_tern.group(1).upper(), m_tern.group(2).upper()]
    m_lit = METHOD_LITERAL_RE.search(args_rest)
    if m_lit:
        return [m_lit.group(1).upper()]
    return ["GET"]


def route_matches(routes: list[tuple[str, re.Pattern[str], str]], method: str, path: str) -> bool:
    for r_method, rx, _ in routes:
        if (method == "*" or r_method in {method, "*"}) and rx.match(path):
            return True
    return False


def main() -> int:
    routes = collect_registered_routes()
    total_checked = 0
    mismatches: list[str] = []

    for ext in ("*.ts", "*.vue"):
        for file_path in sorted(V3_SRC.rglob(ext)):
            rel = file_path.relative_to(REPO_ROOT).as_posix()
            if "/__tests__/" in rel or rel.endswith(".spec.ts") or rel.endswith(".test.ts"):
                continue
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            for match in CALL_START_RE.finditer(text):
                fn = match.group("fn")
                args_str = _scan_call_args(text, match.end())
                stripped = args_str.lstrip()
                lit = _scan_js_string(stripped, 0)
                if not lit:
                    continue
                raw_path, end_idx = lit
                args_rest = stripped[end_idx:]
                if raw_path.startswith(("/v2-assets", "/assets", "/ws/", "http://", "https://")):
                    continue
                candidates = expand_candidate_paths(raw_path)
                if not candidates:
                    continue
                methods = infer_methods(fn, args_rest)
                line_no = text.count("\n", 0, match.start()) + 1
                for cand in candidates:
                    for method in methods:
                        total_checked += 1
                        if not route_matches(routes, method, cand):
                            mismatches.append(f"{rel}:{line_no}  {method} {cand}  (from {fn}('{raw_path}'))")

    print(
        f"[audit_v3_api_contracts] Checked {total_checked} frontend-v3 API call variants "
        f"against {len(routes)} registered aiohttp /api/ routes."
    )
    if mismatches:
        print(f"Found {len(mismatches)} unregistered frontend-v3 API call(s):", file=sys.stderr)
        for row in mismatches:
            print(f"  - {row}", file=sys.stderr)
        return 1
    print("[audit_v3_api_contracts] OK — 100% matched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
