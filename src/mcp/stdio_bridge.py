"""Zero-dependency stdio-to-HTTP MCP bridge CLI for desktop coding agents.

Allows stdio-only MCP clients (Claude Desktop, Cursor, Codex, etc.) to talk
to a running DiceFrame instance over ``/api/mcp`` using only the Python
standard library — works identically on Windows, macOS, Linux, and Docker.

Usage:
    python -m src.mcp.stdio_bridge --url http://127.0.0.1:18000/api/mcp --token dfmcp_...
"""

from __future__ import annotations

import argparse
from io import TextIOWrapper
import json
import os
import sys
from typing import Any, TextIO
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

DEFAULT_TIMEOUT_SECONDS = 60.0


class _NoRedirectHandler(urllib_request.HTTPRedirectHandler):
    """Refuse HTTP 3xx redirects so Bearer tokens are never forwarded elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if fp is not None:
            try:
                fp.close()
            except OSError:
                pass
        raise urllib_error.HTTPError(
            req.full_url,
            code,
            f"Refusing HTTP redirect ({code}) to prevent credential leakage",
            headers,
            None,
        )


_HTTP_OPENER = urllib_request.build_opener(_NoRedirectHandler())


def build_endpoint_url(base_url: str, *, domains: str = "", game_key: str = "", all_tools: bool = False) -> str:
    parsed = urllib_parse.urlsplit(str(base_url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("url must be a valid http:// or https:// endpoint")
    query = dict(urllib_parse.parse_qsl(parsed.query, keep_blank_values=False))
    if domains.strip():
        query["domains"] = domains.strip()
    if game_key.strip():
        query["game_key"] = game_key.strip()
    if all_tools:
        query["all_tools"] = "1"
    path = parsed.path.rstrip("/") or "/api/mcp"
    return urllib_parse.urlunsplit((
        parsed.scheme,
        parsed.netloc,
        path,
        urllib_parse.urlencode(query),
        "",
    ))


def forward_jsonrpc_message(
    endpoint_url: str,
    token: str,
    raw_line: str,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> str | None:
    """Forward one newline-delimited JSON-RPC message to DiceFrame's HTTP MCP endpoint."""

    text = raw_line.strip()
    if not text:
        return None
    try:
        parsed: Any = json.loads(text)
    except json.JSONDecodeError:
        return json.dumps({
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "Parse error"},
        }, ensure_ascii=False)

    request_id = parsed.get("id") if isinstance(parsed, dict) else None
    parsed_url = urllib_parse.urlsplit(str(endpoint_url or "").strip())
    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        return json.dumps({
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32001, "message": "Bridge transport error: unsupported URL scheme"},
        }, ensure_ascii=False)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"

    req = urllib_request.Request(
        endpoint_url,
        data=text.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with _HTTP_OPENER.open(req, timeout=timeout) as resp:
            if resp.status == 202:
                return None
            body = resp.read().decode("utf-8").strip()
            return body or None
    except urllib_error.HTTPError as exc:
        raw_err = exc.read().decode("utf-8", errors="replace").strip() if exc.fp else ""
        try:
            err_json = json.loads(raw_err)
            if isinstance(err_json, dict) and err_json.get("jsonrpc") == "2.0":
                return json.dumps(err_json, ensure_ascii=False)
            msg = str(err_json.get("error") or err_json.get("message") or f"HTTP {exc.code}")
        except ValueError:
            msg = raw_err or f"HTTP {exc.code}"
        return json.dumps({
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32000, "message": msg},
        }, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 - bridge must reply with JSON-RPC error
        return json.dumps({
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32001, "message": f"Bridge transport error: {exc}"},
        }, ensure_ascii=False)


def serve_stdio(
    endpoint_url: str,
    token: str,
    *,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> int:
    for line in stdin:
        reply = forward_jsonrpc_message(endpoint_url, token, line, timeout=timeout)
        if reply is not None:
            stdout.write(reply + "\n")
            stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DiceFrame stdio-to-HTTP MCP bridge")
    parser.add_argument(
        "--url",
        default=os.environ.get("DICEFRAME_MCP_URL", "http://127.0.0.1:18000/api/mcp"),
        help="DiceFrame /api/mcp HTTP endpoint URL",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("DICEFRAME_MCP_TOKEN", ""),
        help="Scoped MCP bearer token (dfmcp_...) or owner access token",
    )
    parser.add_argument("--domains", default="", help="Comma-separated domain filter (e.g. creator,lorebook)")
    parser.add_argument("--game-key", default="", help="Optional default game_key for ruleset-scoped actions")
    parser.add_argument("--all-tools", action="store_true", help="Expand all permitted tools in tools/list")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    args = parser.parse_args(argv)
    endpoint = build_endpoint_url(
        args.url,
        domains=args.domains,
        game_key=args.game_key,
        all_tools=bool(args.all_tools),
    )
    # MCP stdio messages are UTF-8 regardless of the user's console encoding.
    for stream in (sys.stdin, sys.stdout):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8", newline="\n")
    return serve_stdio(endpoint, args.token, stdin=sys.stdin, stdout=sys.stdout, timeout=float(args.timeout))


if __name__ == "__main__":
    raise SystemExit(main())
