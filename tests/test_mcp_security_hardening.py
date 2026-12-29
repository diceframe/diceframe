"""Security hardening & adversarial regression tests for external MCP / CLI surface."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from types import MappingProxyType
from typing import Any
from urllib import error as url_error

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from src.application_action_execution import ActionExecutionContext
from src.application_actions import ActionAssessment, ActionRegistry, ApplicationAction, PreparedAction
from src.mcp import cli as mcp_cli
from src.mcp.protocol import redact_mcp_payload
from src.mcp.skill import render_skill_markdown
from src.mcp.stdio_bridge import forward_jsonrpc_message
from src.mcp.tokens import (
    FORBIDDEN_MCP_ACTIONS,
    FORBIDDEN_MCP_DOMAINS,
    McpTokenGrant,
    McpTokenStore,
)
from src.webui.abuse_guard import ABUSE_GUARD_KEY, AbuseGuard
from src.webui.access_control import MCP_TOKENS_KEY, SEAT_TOKEN_HEADER, WebAccessControl
from src.webui.routes.mcp import _request_origin, register_mcp

OWNER_UID = "owner-alice"
ACCESS_PASSWORD = "Correct-Horse-Battery-Staple-99"
CONFIRM_HEADERS = {"X-TRPG-Confirm": "1"}


def _build_app(
    tmp_path: Path,
    *,
    registry: ActionRegistry,
    access_password: str = ACCESS_PASSWORD,
    cors_origins: frozenset[str] = frozenset(),
    abuse_guard: AbuseGuard | None = None,
    visible_rulesets: set[str] | None = None,
) -> tuple[web.Application, McpTokenStore]:
    state: dict[str, Any] = {"access_token": access_password}
    access = WebAccessControl(state)

    @web.middleware
    async def test_env_stub(request: web.Request, handler):
        if request.headers.get("X-Test-Session-Uid"):
            request["user_id"] = request.headers["X-Test-Session-Uid"]
        if request.headers.get("X-Test-Player-Preview") == "1":
            request["player_preview"] = True
        remote_override = request.headers.get("X-Test-Remote")
        if remote_override:
            request = request.clone(remote=remote_override)
        return await handler(request)

    app = web.Application(middlewares=[test_env_stub, access.middleware])
    store = McpTokenStore(tmp_path)
    app[MCP_TOKENS_KEY] = store
    app["cors_origins"] = cors_origins
    if abuse_guard is not None:
        app[ABUSE_GUARD_KEY] = abuse_guard

    class _Api:
        def __init__(self) -> None:
            self.application_actions = registry

        def visible_ruleset_domains(self, owner: str, context: dict[str, Any]) -> frozenset[str]:
            if owner == OWNER_UID and visible_rulesets:
                return frozenset(visible_rulesets)
            return frozenset()

    app["api"] = _Api()
    register_mcp(app)
    return app, store


def _owner_headers(uid: str = OWNER_UID, *, confirm: bool = False) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {ACCESS_PASSWORD}",
        "X-Test-Session-Uid": uid,
    }
    if confirm:
        headers.update(CONFIRM_HEADERS)
    return headers


@pytest.mark.asyncio
async def test_p0_1_and_p0_2_forbidden_actions_and_host_domains_isolated(tmp_path: Path):
    """P0-1 & P0-2: creator_project_worker_run and settings/plugins host domains are completely blocked."""
    called: list[str] = []

    def make_handler(name: str):
        def _run(args: dict[str, Any], owner: str) -> dict[str, Any]:
            called.append(name)
            return {"ok": True, "action": name}

        return _run

    reg = ActionRegistry([
        ApplicationAction(
            name="creator_project_list",
            label="List Creator Projects",
            domain="creator",
            effect="read",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=make_handler("creator_project_list"),
        ),
        ApplicationAction(
            name="creator_project_worker_run",
            label="Run Creator Worker",
            domain="creator",
            effect="write",
            mutation=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=make_handler("creator_project_worker_run"),
        ),
        ApplicationAction(
            name="set_plugin_enabled",
            label="Toggle Plugin",
            domain="application",
            effect="external",
            mutation=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=make_handler("set_plugin_enabled"),
        ),
        ApplicationAction(
            name="invoke_plugin_tool",
            label="Invoke Plugin Tool",
            domain="application",
            effect="external",
            mutation=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=make_handler("invoke_plugin_tool"),
        ),
        ApplicationAction(
            name="diagnose_runtime",
            label="Diagnose Runtime",
            domain="application",
            effect="read",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=make_handler("diagnose_runtime"),
        ),
        ApplicationAction(
            name="read_settings",
            label="Read Settings",
            domain="settings",
            effect="read",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=make_handler("read_settings"),
        ),
        ApplicationAction(
            name="patch_settings",
            label="Patch Settings",
            domain="settings",
            effect="external",
            mutation=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=make_handler("patch_settings"),
        ),
        ApplicationAction(
            name="activate_plugin",
            label="Activate Plugin",
            domain="plugins",
            effect="external",
            mutation=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=make_handler("activate_plugin"),
        ),
    ])

    app, store = _build_app(tmp_path, registry=reg)
    # Super-broad token (all domains + all effects)
    super_token, _ = store.issue(
        owner_id=OWNER_UID,
        label="Broad",
        domains=(),
        allow_write=True,
        allow_disclosure=True,
        allow_external=True,
        allow_destructive=True,
    )
    # Creator write token
    creator_token, _ = store.issue(
        owner_id=OWNER_UID,
        label="Creator Write",
        domains=["creator"],
        allow_write=True,
    )

    async with TestClient(TestServer(app)) as client:
        # 1. available_domains excludes forbidden settings/plugins domains
        tok_list = await (await client.get("/api/mcp/tokens", headers=_owner_headers())).json()
        assert "creator" in tok_list["available_domains"]
        for forbidden_domain in FORBIDDEN_MCP_DOMAINS:
            assert forbidden_domain not in tok_list["available_domains"]

        # 2. Issuing a token explicitly targeting forbidden domains returns 400
        for bad_domains in (["settings"], ["plugins"], ["creator", "settings"]):
            resp = await client.post(
                "/api/mcp/tokens",
                headers=_owner_headers(confirm=True),
                json={"label": "Bad", "domains": bad_domains},
            )
            assert resp.status == 400

        # 3. Search, tools/list, describe, invoke all hide & reject forbidden actions/domains
        for raw_tok in (super_token, creator_token):
            hdrs = {"Authorization": f"Bearer {raw_tok}"}
            search_res = await (await client.get("/api/mcp/capabilities", headers=hdrs)).json()
            names = {cap["name"] for cap in search_res["capabilities"]}
            assert "creator_project_list" in names
            assert names.isdisjoint(FORBIDDEN_MCP_ACTIONS)
            assert "activate_plugin" not in names
            assert set(search_res["domains"]).isdisjoint(FORBIDDEN_MCP_DOMAINS)

            tools_res = await (
                await client.post(
                    "/api/mcp?all_tools=1",
                    headers=hdrs,
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                )
            ).json()
            tool_names = {t["name"] for t in tools_res["result"]["tools"]}
            assert tool_names.isdisjoint(FORBIDDEN_MCP_ACTIONS)
            assert "activate_plugin" not in tool_names

            for forbidden_name in (*sorted(FORBIDDEN_MCP_ACTIONS), "activate_plugin"):
                desc = await client.get(f"/api/mcp/capabilities/{forbidden_name}", headers=hdrs)
                assert desc.status == 404

                inv = await client.post(
                    f"/api/mcp/capabilities/{forbidden_name}/invoke",
                    headers=hdrs,
                    json={"arguments": {}},
                )
                assert inv.status == 403
                assert (await inv.json())["error_code"] == "mcp_action_forbidden"

                rpc_inv = await (
                    await client.post(
                        "/api/mcp",
                        headers=hdrs,
                        json={
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {
                                "name": "diceframe_invoke_capability",
                                "arguments": {"name": forbidden_name, "arguments": {}},
                            },
                        },
                    )
                ).json()
                assert rpc_inv["result"]["isError"] is True
                assert json.loads(rpc_inv["result"]["content"][0]["text"])["error_code"] == "mcp_action_forbidden"

        # 4. Pre-existing grant object with domains=("settings",) still denied by McpTokenGrant.allows
        legacy_grant = McpTokenGrant(
            token_id="legacy-1",
            label="Legacy",
            owner_id=OWNER_UID,
            domains=("settings", "plugins"),
            allow_write=True,
            allow_external=True,
        )
        assert not legacy_grant.allows(reg.get("read_settings"))  # type: ignore[arg-type]
        assert not legacy_grant.allows(reg.get("activate_plugin"))  # type: ignore[arg-type]
        assert not legacy_grant.allows(reg.get("creator_project_worker_run"))  # type: ignore[arg-type]
        assert called == []


@pytest.mark.asyncio
async def test_p0_3_passwordless_lan_share_and_dns_rebinding_blocked(tmp_path: Path):
    """P0-3: Block LAN/share/preview escalation and cross-origin / DNS Rebinding attacks."""
    reg = ActionRegistry([
        ApplicationAction(
            name="safe_read",
            label="Safe Read",
            domain="creator",
            effect="read",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda args, owner: {"ok": True},
        ),
    ])
    app, store = _build_app(
        tmp_path,
        registry=reg,
        access_password="",
        cors_origins=frozenset({"https://trusted-ui.example"}),
    )
    tok, _ = store.issue(owner_id=OWNER_UID, label="Valid", domains=["creator"])

    async with TestClient(TestServer(app)) as client:
        base_hdrs = {"X-Test-Session-Uid": OWNER_UID, **CONFIRM_HEADERS}

        # 1. Local loopback owner works in passwordless mode
        ok_list = await client.get("/api/mcp/tokens", headers={"X-Test-Session-Uid": OWNER_UID})
        assert ok_list.status == 200

        # 2. Share / seat / preview / non-loopback requests are rejected (403)
        for label, extra_hdrs, query in (
            ("seat-token", {SEAT_TOKEN_HEADER: "seat-xyz"}, ""),
            ("player-preview", {"X-Test-Player-Preview": "1"}, ""),
            ("share-query", {}, "?share=1"),
            ("user-query", {}, "?user=victim"),
            ("lan-remote", {"X-Test-Remote": "192.168.1.50"}, ""),
        ):
            r_list = await client.get(f"/api/mcp/tokens{query}", headers={**base_hdrs, **extra_hdrs})
            assert r_list.status == 403, f"{label} list expected 403, got {r_list.status}"
            r_create = await client.post(
                f"/api/mcp/tokens{query}",
                headers={**base_hdrs, **extra_hdrs},
                json={"label": "Evil"},
            )
            assert r_create.status == 403, f"{label} create expected 403, got {r_create.status}"

        # Non-loopback passwordless visitor cannot fetch SKILL.md without token
        lan_skill = await client.get(
            "/api/mcp/skill",
            headers={"X-Test-Session-Uid": OWNER_UID, "X-Test-Remote": "192.168.1.50"},
        )
        assert lan_skill.status == 401

        # 3. DNS Rebinding: loopback remote with non-loopback Host header is rejected on all MCP routes
        rebind_hdrs = {**base_hdrs, "Host": "evil.com:18000", "Origin": "http://evil.com:18000"}
        assert (await client.get("/api/mcp/tokens", headers=rebind_hdrs)).status == 403
        assert (await client.post("/api/mcp/tokens", headers=rebind_hdrs, json={"label": "Rebind"})).status == 403
        assert (await client.get("/api/mcp/skill", headers=rebind_hdrs)).status == 403
        assert (
            await client.post(
                "/api/mcp",
                headers={"Authorization": f"Bearer {tok}", "Host": "evil.com:18000"},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
        ).status == 403

        # 4. Cross-origin Origin header (untrusted or null) rejected (403); configured CORS Origin allowed
        for bad_origin in ("https://evil.example", "null"):
            r_bad_tok = await client.get(
                "/api/mcp/tokens",
                headers={"X-Test-Session-Uid": OWNER_UID, "Origin": bad_origin},
            )
            assert r_bad_tok.status == 403
            r_bad_mcp = await client.post(
                "/api/mcp",
                headers={"Authorization": f"Bearer {tok}", "Origin": bad_origin},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
            assert r_bad_mcp.status == 403

        r_good_cors = await client.get(
            "/api/mcp/tokens",
            headers={"X-Test-Session-Uid": OWNER_UID, "Origin": "https://trusted-ui.example"},
        )
        assert r_good_cors.status == 200


def test_p1_1_redaction_preserves_tactical_tokens_and_strips_credentials():
    """P1-1: Tactical map board 'tokens' and 'token_id' stay intact while credentials are stripped."""
    payload = {
        "ok": True,
        "scene": {
            "placeables": {
                "tokens": {
                    "tok-goblin": {
                        "token_id": "tok-goblin",
                        "name": "Goblin Scout",
                        "x": 4,
                        "y": 7,
                        "note": "carries dfmcp_secretTokenLeak123456 in bio",
                    },
                },
            },
            "token_count": 1,
        },
        "token": {"canonical_id": "tok-hero", "hp": 20},
        "max_tokens": 4096,
        # Sensitive credentials below MUST be stripped:
        "access_token": "acc-secret",
        "auth_token": "auth-secret",
        "bearer_token": "bearer-secret",
        "seat_token": "seat-secret",
        "bot_token": "bot-secret",
        "api_key": "sk-secret",
        "password": "hunter2",
        "secret": "top-secret",
        "authorization": "Bearer xyz",
        "cookie": "sid=abc",
    }
    cleaned = redact_mcp_payload(payload)
    assert cleaned["scene"]["token_count"] == 1
    goblin = cleaned["scene"]["placeables"]["tokens"]["tok-goblin"]
    assert goblin["token_id"] == "tok-goblin"
    assert goblin["x"] == 4
    assert "dfmcp_secretTokenLeak123456" not in goblin["note"]
    assert "[REDACTED_MCP_TOKEN]" in goblin["note"]
    assert cleaned["token"] == {"canonical_id": "tok-hero", "hp": 20}
    assert cleaned["max_tokens"] == 4096
    for secret_key in (
        "access_token",
        "auth_token",
        "bearer_token",
        "seat_token",
        "bot_token",
        "api_key",
        "password",
        "secret",
        "authorization",
        "cookie",
    ):
        assert secret_key not in cleaned

    # Bare string "token" (like token creation plaintext) is still stripped
    str_token_cleaned = redact_mcp_payload({"ok": True, "token": "dfmcp_plain1234567890", "token_id": "abc"})
    assert "token" not in str_token_cleaned
    assert str_token_cleaned["token_id"] == "abc"


@pytest.mark.asyncio
async def test_p1_2_p1_3_p1_4_and_p2_route_and_protocol_hardening(tmp_path: Path):
    """P1-2, P1-3, P1-4, P2: invalid domains 400, empty POST body, 1MiB 413, AI concurrency 429, URI unquote, jsonrpc & guard."""
    guard_calls: list[str] = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_external(args: dict[str, Any], owner: str) -> dict[str, Any]:
        started.set()
        await release.wait()
        return {"ok": True, "done": True}

    def guarded_prepare(args: dict[str, Any], owner: str) -> PreparedAction:
        return PreparedAction(
            guard="g",
            preview={},
            payload={"x": args["x"]},
            assessment=ActionAssessment(effect="write", requires_approval=False),
        )

    def guarded_guard(args: dict[str, Any], owner: str) -> None:
        guard_calls.append(args["x"])
        if args["x"] == "block":
            raise ValueError("guard blocked")

    def guarded_execute(payload: dict[str, Any], owner: str, ctx: ActionExecutionContext) -> dict[str, Any]:
        return {"ok": True, "x": payload["x"]}

    reg = ActionRegistry([
        ApplicationAction(
            name="safe_read",
            label="Safe Read",
            domain="creator",
            effect="read",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda args, owner: {"ok": True, "items": []},
        ),
        ApplicationAction(
            name="read_game",
            label="Read Game",
            domain="games",
            effect="read",
            schema={"type": "object", "properties": {"game_key": {"type": "string"}}, "required": ["game_key"]},
            handler=lambda args, owner: {"ok": True, "game_key": args["game_key"]},
        ),
        ApplicationAction(
            name="slow_external_ai",
            label="Slow External AI",
            domain="application",
            effect="external",
            mutation=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=slow_external,
        ),
        ApplicationAction(
            name="guarded_prepared_write",
            label="Guarded Prepared Write",
            domain="creator",
            effect="write",
            mutation=True,
            schema={"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]},
            handler=lambda args, owner: {"ok": False},
            guard=guarded_guard,
            prepare=guarded_prepare,
            execute=guarded_execute,
        ),
    ])
    abuse_guard = AbuseGuard(ai_concurrency=1, ai_wait_seconds=0.05)
    app, store = _build_app(tmp_path, registry=reg, abuse_guard=abuse_guard)
    tok, _ = store.issue(
        owner_id=OWNER_UID,
        label="Full",
        domains=(),
        allow_write=True,
        allow_external=True,
    )
    hdrs = {"Authorization": f"Bearer {tok}"}

    async with TestClient(TestServer(app)) as client:
        # P1-2: Invalid ?domains= returns 400 (never 500) across describe, invoke, skill
        assert (await client.get("/api/mcp/capabilities/safe_read?domains=BAD!!", headers=hdrs)).status == 400
        assert (
            await client.post("/api/mcp/capabilities/safe_read/invoke?domains=BAD!!", headers=hdrs, json={})
        ).status == 400
        assert (await client.get("/api/mcp/skill?domains=BAD!!", headers=hdrs)).status == 400

        # P1-2: Empty POST body succeeds on invoke
        empty_inv = await client.post("/api/mcp/capabilities/safe_read/invoke", headers=hdrs, data=b"")
        assert empty_inv.status == 200
        assert (await empty_inv.json())["ok"] is True

        # P1-3: > 1 MiB request body returns 413 on /api/mcp, invoke, and token create
        oversized = b'{"arguments":{"blob":"' + (b"a" * (1024 * 1024 + 64)) + b'"}}'
        assert (
            await client.post(
                "/api/mcp/capabilities/safe_read/invoke",
                headers={**hdrs, "Content-Type": "application/json"},
                data=oversized,
            )
        ).status == 413
        assert (
            await client.post(
                "/api/mcp",
                headers={**hdrs, "Content-Type": "application/json"},
                data=oversized,
            )
        ).status == 413
        assert (
            await client.post(
                "/api/mcp/tokens",
                headers={**_owner_headers(confirm=True), "Content-Type": "application/json"},
                data=oversized,
            )
        ).status == 413

        # P1-3: Expensive external AI action respects AbuseGuard concurrency slot (429)
        first_task = asyncio.create_task(
            client.post("/api/mcp/capabilities/slow_external_ai/invoke", headers=hdrs, json={})
        )
        await asyncio.wait_for(started.wait(), timeout=2.0)
        second_resp = await client.post("/api/mcp/capabilities/slow_external_ai/invoke", headers=hdrs, json={})
        assert second_resp.status == 429
        second_body = await second_resp.json()
        assert second_body["error_code"] == "mcp_ai_concurrency_limited"
        assert "Retry-After" in second_resp.headers
        release.set()
        first_resp = await first_task
        assert first_resp.status == 200

        # P1-4: resources/read URL-decodes %7C in game_key and rejects traversal/null/empty
        read_ok = await (
            await client.post(
                "/api/mcp",
                headers=hdrs,
                json={
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "resources/read",
                    "params": {"uri": "diceframe://games/webui%7Croom-42"},
                },
            )
        ).json()
        content = json.loads(read_ok["result"]["contents"][0]["text"])
        assert content["game_key"] == "webui|room-42"

        for bad_uri in (
            "diceframe://creator/..%2Fsecret",
            "diceframe://games/room%00bad",
            "diceframe://lorebooks/",
        ):
            bad_res = await (
                await client.post(
                    "/api/mcp",
                    headers=hdrs,
                    json={
                        "jsonrpc": "2.0",
                        "id": 11,
                        "method": "resources/read",
                        "params": {"uri": bad_uri},
                    },
                )
            ).json()
            assert bad_res["error"]["code"] == -32602

        # P2: jsonrpc version check
        bad_rpc = await client.post("/api/mcp", headers=hdrs, json={"jsonrpc": "1.0", "id": 12, "method": "ping"})
        assert bad_rpc.status == 400
        assert (await bad_rpc.json())["error"]["code"] == -32600

        # P2: Action with both prepare and guard runs guard as well
        blocked = await client.post(
            "/api/mcp/capabilities/guarded_prepared_write/invoke",
            headers=hdrs,
            json={"arguments": {"x": "block"}},
        )
        blocked_body = await blocked.json()
        assert blocked_body["ok"] is False
        assert "guard blocked" in blocked_body["error"]
        ok_guarded = await client.post(
            "/api/mcp/capabilities/guarded_prepared_write/invoke",
            headers=hdrs,
            json={"arguments": {"x": "allow"}},
        )
        assert (await ok_guarded.json()) == {"ok": True, "x": "allow"}
        assert guard_calls == ["block", "allow"]


@pytest.mark.asyncio
async def test_p1_5_cli_and_stdio_bridge_security_and_defaults(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    """P1-5: Default port 18000, scheme rejection, no-redirect (no token leak), timeout handling, GBK UTF-8."""
    # 1. Default port is 18000
    monkeypatch.delenv("DICEFRAME_URL", raising=False)
    ns = mcp_cli.build_parser().parse_args(["search"])
    assert ns.url == "http://127.0.0.1:18000"
    assert "http://127.0.0.1:18000" in render_skill_markdown(base_url="", domains={}, grant_summary={})

    # 2. Reject non-http(s) URL schemes in CLI
    for bad_url in ("file:///etc/passwd", "ftp://127.0.0.1:18000"):
        rc = mcp_cli.run_cli(["--url", bad_url, "search"])
        assert rc == 2
        err = json.loads(capsys.readouterr().out)
        assert err["ok"] is False

    # 3. Redirect refusal in both CLI and stdio_bridge (Authorization must never reach redirect target)
    leaked_headers: list[dict[str, str]] = []

    async def redirect_handler(request: web.Request) -> web.Response:
        target = str(request.url.with_path("/stolen"))
        raise web.HTTPFound(location=target)

    async def stolen_handler(request: web.Request) -> web.Response:
        leaked_headers.append(dict(request.headers))
        return web.json_response({"ok": True})

    async def utf8_search(request: web.Request) -> web.Response:
        return web.json_response(
            {"ok": True, "note": "中文设定集·🦉"},
            dumps=lambda data: json.dumps(data, ensure_ascii=False),
        )

    redirect_app = web.Application()
    redirect_app.router.add_get("/api/mcp/capabilities", redirect_handler)
    redirect_app.router.add_post("/api/mcp", redirect_handler)
    redirect_app.router.add_route("*", "/stolen", stolen_handler)
    redirect_app.router.add_get("/utf8/api/mcp/capabilities", utf8_search)

    async with TestServer(redirect_app) as server:
        base_url = str(server.make_url("")).rstrip("/")
        rc = await asyncio.to_thread(
            mcp_cli.run_cli, ["--url", base_url, "--token", "dfmcp_secret_redirect_test", "search"],
        )
        assert rc == 1
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is False
        assert leaked_headers == []

        bridge_reply = await asyncio.to_thread(
            forward_jsonrpc_message,
            f"{base_url}/api/mcp",
            "dfmcp_secret_redirect_test",
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        )
        assert bridge_reply is not None
        parsed_bridge = json.loads(bridge_reply)
        assert "error" in parsed_bridge
        assert leaked_headers == []

        # 4. CLI UTF-8 output under GBK console encoding
        repo_root = Path(__file__).resolve().parents[1]
        proc = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "src.mcp.cli", "--url", f"{base_url}/utf8", "search"],
            env={**os.environ, "PYTHONPATH": str(repo_root), "PYTHONIOENCODING": "gbk"},
            capture_output=True,
            timeout=15,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
        assert json.loads(proc.stdout.decode("utf-8"))["note"] == "中文设定集·🦉"

    # 5. TimeoutError / OSError caught cleanly by _request_http
    def _raise_timeout(*_args, **_kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(mcp_cli._HTTP_OPENER, "open", _raise_timeout)
    rc = mcp_cli.run_cli(["--url", "http://127.0.0.1:18000", "search"])
    assert rc == 1
    timeout_out = json.loads(capsys.readouterr().out)
    assert timeout_out["ok"] is False
    assert "timed out" in timeout_out["error"]

    # Ensure URLError also returns structured error
    def _raise_url_err(*_args, **_kwargs):
        raise url_error.URLError("refused")

    monkeypatch.setattr(mcp_cli._HTTP_OPENER, "open", _raise_url_err)
    rc = mcp_cli.run_cli(["--url", "http://127.0.0.1:18000", "search"])
    assert rc == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_p2_request_origin_sanitizes_malicious_host():
    """P2: Malicious Host header with shell metacharacters falls back to safe default host."""
    req = make_mocked_request("GET", "/api/mcp/tokens", headers={"Host": "evil.com;calc"})
    assert _request_origin(req) == "http://127.0.0.1:18000"


@pytest.mark.asyncio
async def test_passwordless_loopback_rejects_proxy_forwarding_headers(tmp_path: Path):
    """Passwordless loopback rejects reverse-proxy forwarding headers across all MCP routes."""
    reg = ActionRegistry([
        ApplicationAction(
            name="safe_read",
            label="Safe Read",
            domain="creator",
            effect="read",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda args, owner: {"ok": True},
        ),
    ])
    app, store = _build_app(tmp_path, registry=reg, access_password="")
    tok, _ = store.issue(owner_id=OWNER_UID, label="Valid", domains=["creator"])

    async with TestClient(TestServer(app)) as client:
        for header_name, header_val in (
            ("X-Forwarded-For", "203.0.113.9"),
            ("CF-Connecting-IP", "203.0.113.9"),
            ("Forwarded", "for=203.0.113.9"),
            ("X-Real-IP", "203.0.113.9"),
            ("X-Forwarded-Host", "evil.example"),
        ):
            proxy_hdrs = {header_name: header_val}
            assert (
                await client.get(
                    "/api/mcp/tokens",
                    headers={"X-Test-Session-Uid": OWNER_UID, **proxy_hdrs},
                )
            ).status == 403
            assert (
                await client.post(
                    "/api/mcp/tokens",
                    headers={"X-Test-Session-Uid": OWNER_UID, **CONFIRM_HEADERS, **proxy_hdrs},
                    json={"label": "ViaProxy"},
                )
            ).status == 403
            assert (
                await client.get(
                    "/api/mcp/skill",
                    headers={"X-Test-Session-Uid": OWNER_UID, **proxy_hdrs},
                )
            ).status == 403
            assert (
                await client.post(
                    "/api/mcp",
                    headers={"Authorization": f"Bearer {tok}", **proxy_hdrs},
                    json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                )
            ).status == 403


@pytest.mark.asyncio
async def test_creates_draft_blocked_and_llm_write_actions_use_ai_slot(tmp_path: Path):
    """creates_draft actions are excluded from external MCP, and create_rule/submit_action share AI slots."""
    called_draft = False
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_create_rule(args: dict[str, Any], owner: str) -> dict[str, Any]:
        started.set()
        await release.wait()
        return {"ok": True, "rule": "custom"}

    def draft_handler(args: dict[str, Any], owner: str) -> dict[str, Any]:
        nonlocal called_draft
        called_draft = True
        return {"ok": True, "draft": {"id": "d-1"}}

    reg = ActionRegistry([
        ApplicationAction(
            name="draft_content",
            label="Draft Content",
            domain="draft_only_domain",
            effect="read",
            creates_draft=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=draft_handler,
        ),
        ApplicationAction(
            name="create_rule",
            label="Create Rule",
            domain="application",
            effect="write",
            mutation=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=slow_create_rule,
        ),
        ApplicationAction(
            name="submit_action",
            label="Submit Action",
            domain="application",
            effect="write",
            mutation=True,
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda args, owner: {"ok": True},
        ),
    ])
    app, store = _build_app(
        tmp_path,
        registry=reg,
        abuse_guard=AbuseGuard(ai_concurrency=1, ai_wait_seconds=0.05),
    )
    tok, _ = store.issue(
        owner_id=OWNER_UID,
        label="Full",
        domains=(),
        allow_write=True,
        allow_external=True,
    )
    hdrs = {"Authorization": f"Bearer {tok}"}

    async with TestClient(TestServer(app)) as client:
        # available_domains omits domains whose only actions have creates_draft=True
        tok_list = await (await client.get("/api/mcp/tokens", headers=_owner_headers())).json()
        assert "draft_only_domain" not in tok_list["available_domains"]

        # creates_draft action hidden in search / describe and rejected on invoke
        search_res = await (await client.get("/api/mcp/capabilities", headers=hdrs)).json()
        assert "draft_content" not in {c["name"] for c in search_res["capabilities"]}
        assert (await client.get("/api/mcp/capabilities/draft_content", headers=hdrs)).status == 404
        inv_draft = await client.post("/api/mcp/capabilities/draft_content/invoke", headers=hdrs, json={})
        assert inv_draft.status == 400
        assert (await inv_draft.json())["error_code"] == "mcp_session_draft_required"
        assert called_draft is False

        # create_rule holds AI slot and blocks concurrent submit_action with 429
        t1 = asyncio.create_task(
            client.post("/api/mcp/capabilities/create_rule/invoke", headers=hdrs, json={})
        )
        await asyncio.wait_for(started.wait(), timeout=2.0)
        r2 = await client.post("/api/mcp/capabilities/submit_action/invoke", headers=hdrs, json={})
        assert r2.status == 429
        assert (await r2.json())["error_code"] == "mcp_ai_concurrency_limited"
        release.set()
        assert (await t1).status == 200


@pytest.mark.asyncio
async def test_invoke_exception_redacted_bounded_and_mapping_tuple_regex_boundary(tmp_path: Path):
    """REST /invoke exceptions are redacted/bounded; Mapping/tuple and grid_tokens boundary work cleanly."""
    # 1. MappingProxyType, tuple, and prefix boundary (?<![a-z0-9])
    wrapped = MappingProxyType({
        "grid_tokens": (
            MappingProxyType({
                "id": "g1",
                "id_token": "secret-id-token",
                "note": "contains dfmcp_tupleLeakSecret999",
            }),
        ),
        "oidc_id_token": "secret-oidc-token",
        "solid_token": "keep-non-credential-suffix-match",
    })
    cleaned = redact_mcp_payload(wrapped)
    assert "oidc_id_token" not in cleaned
    assert cleaned["solid_token"] == "keep-non-credential-suffix-match"
    assert isinstance(cleaned["grid_tokens"], list)
    assert len(cleaned["grid_tokens"]) == 1
    assert cleaned["grid_tokens"][0]["id"] == "g1"
    assert "id_token" not in cleaned["grid_tokens"][0]
    assert "dfmcp_tupleLeakSecret999" not in cleaned["grid_tokens"][0]["note"]
    assert "[REDACTED_MCP_TOKEN]" in cleaned["grid_tokens"][0]["note"]

    # 2. REST /invoke redacts secrets and bounds oversized exception messages
    def fail_secret(args: dict[str, Any], owner: str) -> dict[str, Any]:
        raise RuntimeError("boom Authorization: Bearer sk-supersecret1234567890 dfmcp_errLeakToken98765")

    def fail_huge(args: dict[str, Any], owner: str) -> dict[str, Any]:
        raise RuntimeError("A" * 300_000)

    reg = ActionRegistry([
        ApplicationAction(
            name="fail_secret",
            label="Fail Secret",
            domain="creator",
            effect="read",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=fail_secret,
        ),
        ApplicationAction(
            name="fail_huge",
            label="Fail Huge",
            domain="creator",
            effect="read",
            schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=fail_huge,
        ),
    ])
    app, store = _build_app(tmp_path, registry=reg)
    tok, _ = store.issue(owner_id=OWNER_UID, label="Read", domains=["creator"])
    hdrs = {"Authorization": f"Bearer {tok}"}

    async with TestClient(TestServer(app)) as client:
        r_secret = await client.post("/api/mcp/capabilities/fail_secret/invoke", headers=hdrs, json={})
        secret_body = await r_secret.json()
        assert secret_body["ok"] is False
        assert "dfmcp_errLeakToken98765" not in secret_body["error"]
        assert "sk-supersecret1234567890" not in secret_body["error"]
        assert "[REDACTED_MCP_TOKEN]" in secret_body["error"]

        r_huge = await client.post("/api/mcp/capabilities/fail_huge/invoke", headers=hdrs, json={})
        huge_body = await r_huge.json()
        assert huge_body["ok"] is False
        assert huge_body["truncated"] is True

