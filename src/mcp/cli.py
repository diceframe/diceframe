"""Zero-dependency CLI for external coding agents & scripts targeting DiceFrame.

Works on Windows, Linux, macOS, Docker, and Android/Termux using only the Python
standard library. Talks to the same scoped-token capability surface as ``/api/mcp``.

Examples:
    export DICEFRAME_URL=http://127.0.0.1:18000
    export DICEFRAME_MCP_TOKEN=dfmcp_...
    python -m src.mcp.cli search --domain creator
    python -m src.mcp.cli describe creator_project_patch_file
    python -m src.mcp.cli invoke creator_project_list --args '{}'
    python -m src.mcp.cli skill --out SKILL.md
"""

from __future__ import annotations

import argparse
from io import TextIOWrapper
import json
import os
from pathlib import Path
import sys
from typing import Any
from urllib import error as url_error
from urllib import parse as url_parse
from urllib import request as url_request

DEFAULT_BASE_URL = "http://127.0.0.1:18000"


class _NoRedirectHandler(url_request.HTTPRedirectHandler):
    """Refuse HTTP 3xx redirects so Bearer tokens are never leaked cross-origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if fp is not None:
            try:
                fp.close()
            except OSError:
                pass
        raise url_error.HTTPError(
            req.full_url,
            code,
            f"Refusing HTTP redirect ({code}) to prevent credential leakage",
            headers,
            None,
        )


_HTTP_OPENER = url_request.build_opener(_NoRedirectHandler())


def _configure_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def _request_http(
    url: str,
    *,
    token: str,
    method: str = "GET",
    json_body: dict[str, Any] | None = None,
    timeout: float = 60.0,
) -> tuple[int, str, str]:
    parsed = url_parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return 0, "application/json", json.dumps({"ok": False, "error": "Unsupported URL scheme; expected http:// or https://"})
    headers = {"Accept": "application/json, text/markdown;q=0.9"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data: bytes | None = None
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = url_request.Request(url, data=data, headers=headers, method=method)
    try:
        with _HTTP_OPENER.open(req, timeout=timeout) as resp:
            ctype = str(resp.headers.get("Content-Type") or "")
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, ctype, body
    except url_error.HTTPError as exc:
        ctype = str(exc.headers.get("Content-Type") or "") if exc.headers else ""
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        body = raw or json.dumps({"ok": False, "error": f"HTTP {exc.code}: {exc.reason}"})
        return exc.code, ctype, body
    except (url_error.URLError, TimeoutError, OSError) as exc:
        reason = exc.reason if isinstance(exc, url_error.URLError) else exc
        return 0, "application/json", json.dumps({"ok": False, "error": f"Connection failed: {reason}"})


def _load_json_args(args_str: str | None, args_file: str | None) -> dict[str, Any]:
    if args_file:
        raw = Path(args_file).read_text(encoding="utf-8")
    elif args_str is not None:
        raw = args_str
    else:
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("--args / --args-file must decode to a JSON object")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.mcp.cli",
        description="Lightweight zero-dependency CLI for DiceFrame external AI agents.",
    )
    parser.add_argument(
        "--url",
        default=os.environ.get("DICEFRAME_URL", DEFAULT_BASE_URL),
        help=f"DiceFrame base URL (default: $DICEFRAME_URL or {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("DICEFRAME_MCP_TOKEN", ""),
        help="Scoped dfmcp_ Bearer token (default: $DICEFRAME_MCP_TOKEN)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="HTTP timeout in seconds (default: 60)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search permitted capabilities")
    p_search.add_argument("--query", default="", help="Keyword query")
    p_search.add_argument("--domain", default="", help="Filter by domain")
    p_search.add_argument("--effect", default="", help="Filter by effect (read/write/disclosure/external/destructive)")
    p_search.add_argument("--game-key", default="", help="Optional game_key to unlock its ruleset domain")
    p_search.add_argument("--offset", type=int, default=0)
    p_search.add_argument("--limit", type=int, default=30)

    p_desc = sub.add_parser("describe", help="Inspect exact JSON Schema of one capability")
    p_desc.add_argument("name", help="Canonical capability name")
    p_desc.add_argument("--game-key", default="", help="Optional game_key for ruleset capabilities")

    p_inv = sub.add_parser("invoke", help="Invoke one permitted capability")
    p_inv.add_argument("name", help="Canonical capability name")
    p_inv.add_argument("--args", dest="args_json", default=None, help="JSON object of arguments")
    p_inv.add_argument("--args-file", default=None, help="Path to JSON file containing arguments")
    p_inv.add_argument("--game-key", default="", help="Optional game_key for ruleset capabilities")

    p_skill = sub.add_parser("skill", help="Fetch a tailored SKILL.md for coding agents")
    p_skill.add_argument("--out", default="", help="Optional path to write SKILL.md instead of stdout")

    return parser


def _normalize_base_url(raw_url: str) -> str:
    raw = str(raw_url or "").strip()
    parsed = url_parse.urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("url must be a valid http:// or https:// base URL")
    base = raw.rstrip("/")
    if base.endswith("/api/mcp"):
        base = base[: -len("/api/mcp")].rstrip("/")
    return base


def run_cli(argv: list[str] | None = None) -> int:
    _configure_utf8_streams()
    parser = build_parser()
    ns = parser.parse_args(argv)
    try:
        base = _normalize_base_url(ns.url)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    token = str(ns.token or "").strip()

    if ns.command == "search":
        params = {
            k: str(v)
            for k, v in (
                ("query", ns.query),
                ("domain", ns.domain),
                ("effect", ns.effect),
                ("game_key", ns.game_key),
                ("offset", ns.offset),
                ("limit", ns.limit),
            )
            if v not in ("", None)
        }
        qs = url_parse.urlencode(params)
        url = f"{base}/api/mcp/capabilities" + (f"?{qs}" if qs else "")
        status, _, body = _request_http(url, token=token, method="GET", timeout=ns.timeout)
        print(body)
        return 0 if 200 <= status < 300 else 1

    if ns.command == "describe":
        qs = url_parse.urlencode({"game_key": ns.game_key}) if ns.game_key else ""
        encoded_name = url_parse.quote(str(ns.name), safe="")
        url = f"{base}/api/mcp/capabilities/{encoded_name}" + (f"?{qs}" if qs else "")
        status, _, body = _request_http(url, token=token, method="GET", timeout=ns.timeout)
        print(body)
        return 0 if 200 <= status < 300 else 1

    if ns.command == "invoke":
        try:
            arguments = _load_json_args(ns.args_json, ns.args_file)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        encoded_name = url_parse.quote(str(ns.name), safe="")
        url = f"{base}/api/mcp/capabilities/{encoded_name}/invoke"
        payload: dict[str, Any] = {"arguments": arguments}
        if ns.game_key:
            payload["game_key"] = ns.game_key
        status, _, body = _request_http(url, token=token, method="POST", json_body=payload, timeout=ns.timeout)
        print(body)
        if not (200 <= status < 300):
            return 1
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict) and parsed.get("ok") is False:
                return 1
        except json.JSONDecodeError:
            pass
        return 0

    if ns.command == "skill":
        url = f"{base}/api/mcp/skill"
        status, _, body = _request_http(url, token=token, method="GET", timeout=ns.timeout)
        if not (200 <= status < 300):
            print(body, file=sys.stderr)
            return 1
        if ns.out:
            out_path = Path(ns.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(body, encoding="utf-8")
        else:
            print(body)
        return 0

    return 2


def main() -> None:
    raise SystemExit(run_cli())


if __name__ == "__main__":
    main()
