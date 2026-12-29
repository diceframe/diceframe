"""Full external AI surface tests: scoped tokens, stateless MCP, REST/CLI, SKILL.md, and security boundaries."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.application_action_execution import ActionExecutionContext
from src.application_actions import ActionAssessment, ActionRegistry, ApplicationAction, PreparedAction
from src.engine.game_registry import GameRegistry
from src.lorebook.store import LorebookStore
from src.mcp.cli import build_parser, run_cli
from src.mcp.stdio_bridge import forward_jsonrpc_message
from src.mcp.tokens import MCP_TOKEN_PREFIX, McpTokenStore
from src.webui.access_control import MCP_TOKENS_KEY, WebAccessControl
from src.webui.api import WebAPI
from src.webui.routes.mcp import register_mcp

OWNER_UID = "owner-alice"
ACCESS_PASSWORD = "Correct-Horse-Battery-Staple-99"
CONFIRM_HEADERS = {"X-TRPG-Confirm": "1"}


def _build_full_app(
    tmp_path: Path,
    *,
    access_password: str = ACCESS_PASSWORD,
    custom_registry: ActionRegistry | None = None,
    visible_rulesets: set[str] | None = None,
) -> tuple[web.Application, McpTokenStore]:
    """Build an aiohttp app with real WebAccessControl, McpTokenStore, and WebAPI (or custom registry)."""
    state: dict[str, Any] = {"access_token": access_password}
    access = WebAccessControl(state)

    @web.middleware
    async def session_stub(request: web.Request, handler):
        # Browser owner session simulator via header (never overrides Bearer dfmcp_ user_id).
        if request.headers.get("X-Test-Session-Uid"):
            request["user_id"] = request.headers["X-Test-Session-Uid"]
        return await handler(request)

    app = web.Application(middlewares=[session_stub, access.middleware])
    store = McpTokenStore(tmp_path)
    app[MCP_TOKENS_KEY] = store

    if custom_registry is None:
        reg = GameRegistry(tmp_path / "saves")
        lore = LorebookStore(tmp_path / "lorebooks")
        rules_dir = Path("data/rules")
        api: Any = WebAPI(
            registry=reg,
            lorebook=lore,
            memory=None,
            rules_dir=rules_dir,
            handler=None,
        )
    else:
        class _MinimalApi:
            def __init__(self) -> None:
                self.application_actions = custom_registry

            def visible_ruleset_domains(self, owner: str, context: dict[str, Any]) -> frozenset[str]:
                if context.get("game_key") == "game-dnd-1" and owner == OWNER_UID:
                    return frozenset(visible_rulesets or ())
                return frozenset()

        api = _MinimalApi()

    app["api"] = api
    register_mcp(app)

    async def protected_admin(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "secret": "admin-only"})

    app.router.add_get("/api/protected-admin", protected_admin)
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
async def test_scoped_token_lifecycle_and_security_isolation(tmp_path: Path):
    app, _store = _build_full_app(tmp_path)
    async with TestClient(TestServer(app)) as client:
        # 1. Owner lists tokens + client config snippets
        resp = await client.get("/api/mcp/tokens", headers=_owner_headers())
        assert resp.status == 200
        data = await resp.json()
        assert data["ok"] is True
        assert data["tokens"] == []
        assert "creator" in data["available_domains"]
        assert set(data["client_configs"]) == {"http_mcp", "stdio_bridge", "cli_and_skill"}

        # 2. Owner issues a read-only creator token
        created = await client.post(
            "/api/mcp/tokens",
            headers=_owner_headers(confirm=True),
            json={"label": "Claude Code", "domains": ["creator"], "allow_write": False},
        )
        assert created.status == 201
        created_body = await created.json()
        raw_token = created_body["token"]
        token_id = created_body["entry"]["id"]
        assert raw_token.startswith(MCP_TOKEN_PREFIX)

        # Listing omits plaintext and digest
        listed = await (await client.get("/api/mcp/tokens", headers=_owner_headers())).json()
        assert len(listed["tokens"]) == 1
        assert "digest" not in listed["tokens"][0]
        assert "token" not in listed["tokens"][0]

        # 3. Scoped token works on /api/mcp and /api/mcp/capabilities
        mcp_headers = {"Authorization": f"Bearer {raw_token}"}
        ping = await client.post(
            "/api/mcp",
            headers=mcp_headers,
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        assert ping.status == 200

        # 4. Security boundary: dfmcp_ token CANNOT manage tokens or access other admin APIs
        for method, path in (
            ("GET", "/api/mcp/tokens"),
            ("POST", "/api/mcp/tokens"),
            ("DELETE", f"/api/mcp/tokens/{token_id}"),
        ):
            r = await client.request(method, path, headers={**mcp_headers, **CONFIRM_HEADERS}, json={})
            assert r.status == 403, f"expected 403 on {method} {path}, got {r.status}"

        admin_res = await client.get("/api/protected-admin", headers=mcp_headers)
        assert admin_res.status == 403

        # 5. Another owner cannot revoke owner-alice's token
        other_del = await client.delete(
            f"/api/mcp/tokens/{token_id}",
            headers=_owner_headers(uid="other-bob", confirm=True),
        )
        assert other_del.status == 404

        # 6. Owner revokes token -> immediately 401 on /api/mcp and /api/mcp/capabilities
        del_resp = await client.delete(
            f"/api/mcp/tokens/{token_id}",
            headers=_owner_headers(confirm=True),
        )
        assert del_resp.status == 200
        revoked_mcp = await client.post(
            "/api/mcp",
            headers=mcp_headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "ping"},
        )
        assert revoked_mcp.status == 401
        revoked_cap = await client.get("/api/mcp/capabilities", headers=mcp_headers)
        assert revoked_cap.status == 401


@pytest.mark.asyncio
async def test_revoked_dfmcp_token_rejected_even_without_access_password(tmp_path: Path):
    """A forged or revoked dfmcp_ token must fail closed (401) even on passwordless hosts."""
    app, store = _build_full_app(tmp_path, access_password="")
    raw, meta = store.issue(owner_id=OWNER_UID, label="temp", domains=["creator"])
    store.revoke(meta["id"], owner_id=OWNER_UID)

    async with TestClient(TestServer(app)) as client:
        resp = await client.post(
            "/api/mcp",
            headers={"Authorization": f"Bearer {raw}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        assert resp.status == 401


@pytest.mark.asyncio
async def test_stateless_mcp_progressive_disclosure_and_creator_write_flow(tmp_path: Path):
    app, store = _build_full_app(tmp_path)
    raw_token, _ = store.issue(
        owner_id=OWNER_UID,
        label="Creator Agent",
        domains=["creator"],
        allow_write=True,
        allow_destructive=False,
    )
    headers = {"Authorization": f"Bearer {raw_token}"}

    async with TestClient(TestServer(app)) as client:
        # 1. Default tools/list returns ONLY the 3 progressive meta-tools (anti-token-bloat)
        init_res = await (
            await client.post("/api/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        ).json()
        assert init_res["result"]["serverInfo"]["name"] == "diceframe"
        assert {"tools", "resources", "prompts"} <= set(init_res["result"]["capabilities"])

        listed = await (
            await client.post("/api/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        ).json()
        tool_names = [t["name"] for t in listed["result"]["tools"]]
        assert tool_names == [
            "diceframe_search_capabilities",
            "diceframe_describe_capability",
            "diceframe_invoke_capability",
        ]

        # Explicit ?domains=creator expands allowed creator actions directly
        expanded = await (
            await client.post(
                "/api/mcp?domains=creator",
                headers=headers,
                json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            )
        ).json()
        expanded_names = {t["name"] for t in expanded["result"]["tools"]}
        assert "creator_project_create" in expanded_names
        assert "creator_project_delete" not in expanded_names  # destructive denied by token

        # 2. End-to-end external AI authoring: create -> inspect -> write manuscript -> validate -> compile
        create_res = await (
            await client.post(
                "/api/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "diceframe_invoke_capability",
                        "arguments": {
                            "name": "creator_project_create",
                            "arguments": {"name": "Harbor Mist"},
                        },
                    },
                },
            )
        ).json()
        assert create_res["result"]["isError"] is False
        created_project = json.loads(create_res["result"]["content"][0]["text"])
        project_id = created_project["project"]["id"]
        revision = created_project["project"]["revision"]

        write_res = await (
            await client.post(
                "/api/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "creator_manuscript_create",
                        "arguments": {
                            "project_id": project_id,
                            "path": "manuscript/01-intro.md",
                            "expected_revision": revision,
                            "content": "# Harbor Mist\n\nFog rolls across the quay.\n",
                        },
                    },
                },
            )
        ).json()
        assert write_res["result"]["isError"] is False

        compile_res = await (
            await client.post(
                "/api/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "creator_project_compile",
                        "arguments": {"project_id": project_id},
                    },
                },
            )
        ).json()
        assert compile_res["result"]["isError"] is False

        # 3. Resource read & prompt get
        res_read = await (
            await client.post(
                "/api/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "resources/read",
                    "params": {"uri": f"diceframe://creator/{project_id}"},
                },
            )
        ).json()
        assert "Harbor Mist" in res_read["result"]["contents"][0]["text"]

        prompt_res = await (
            await client.post(
                "/api/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "prompts/get",
                    "params": {"name": "creator_pack_authoring", "arguments": {"project_id": project_id}},
                },
            )
        ).json()
        assert project_id in prompt_res["result"]["messages"][0]["content"]["text"]

        # 4. Scope denials: destructive creator delete & cross-domain lorebook read
        del_attempt = await (
            await client.post(
                "/api/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {
                        "name": "creator_project_delete",
                        "arguments": {"project_id": project_id},
                    },
                },
            )
        ).json()
        assert del_attempt["result"]["isError"] is True
        assert json.loads(del_attempt["result"]["content"][0]["text"])["error_code"] == "mcp_scope_denied"

        cross_domain = await (
            await client.post(
                "/api/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "list_lorebooks",
                        "arguments": {},
                    },
                },
            )
        ).json()
        assert cross_domain["result"]["isError"] is True
        assert json.loads(cross_domain["result"]["content"][0]["text"])["error_code"] == "mcp_scope_denied"

        # 5. Browser owner session without dfmcp_ token is strictly read-only on /api/mcp
        owner_write = await (
            await client.post(
                "/api/mcp",
                headers=_owner_headers(),
                json={
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "creator_project_create",
                        "arguments": {"name": "Should Fail"},
                    },
                },
            )
        ).json()
        assert owner_write["result"]["isError"] is True
        assert json.loads(owner_write["result"]["content"][0]["text"])["error_code"] == "mcp_scope_denied"


@pytest.mark.asyncio
async def test_prepared_action_escalation_redaction_and_ruleset_isolation(tmp_path: Path):
    executed: list[tuple[dict[str, Any], str, str]] = []

    def prep_safe(args: dict[str, Any], owner: str) -> PreparedAction:
        effect = "disclosure" if args.get("escalate") else "write"
        return PreparedAction(
            guard="g-1",
            preview={"ok": True},
            payload={"normalized": args["value"], "owner": owner},
            assessment=ActionAssessment(effect=effect, requires_approval=False),
        )

    def exec_safe(payload: dict[str, Any], owner: str, ctx: ActionExecutionContext) -> dict[str, Any]:
        assert isinstance(ctx, ActionExecutionContext)
        ctx.check()
        executed.append((payload, owner, ctx.plan_id))
        return {
            "ok": True,
            "normalized": payload["normalized"],
            "api_key": "sk-super-secret-value",
            "max_tokens": 4096,
        }

    reg = ActionRegistry([
        ApplicationAction(
            name="safe_prepared_write",
            label="Safe Prepared Write",
            domain="application",
            effect="write",
            mutation=True,
            schema={
                "type": "object",
                "properties": {
                    "value": {"type": "string"},
                    "escalate": {"type": "boolean"},
                },
                "required": ["value"],
                "additionalProperties": False,
            },
            handler=lambda args, owner: {"ok": False},
            prepare=prep_safe,
            execute=exec_safe,
        ),
        ApplicationAction(
            name="draft_only_action",
            label="Draft Only Action",
            domain="application",
            effect="write",
            mutation=True,
            uses_draft=True,
            schema={"type": "object", "properties": {"draft_id": {"type": "string"}}, "required": ["draft_id"]},
            handler=lambda args, owner: {"ok": True},
        ),
        ApplicationAction(
            name="dnd_cast_spell",
            label="Cast Spell",
            domain="ruleset-core-dnd2024",
            effect="read",
            schema={"type": "object", "properties": {"game_key": {"type": "string"}}, "required": ["game_key"]},
            handler=lambda args, owner: {"ok": True, "spell": "fireball"},
        ),
    ])

    app, store = _build_full_app(
        tmp_path,
        custom_registry=reg,
        visible_rulesets={"ruleset-core-dnd2024"},
    )
    raw_token, _ = store.issue(
        owner_id=OWNER_UID,
        label="Write No Disclosure",
        domains=(),
        allow_write=True,
        allow_disclosure=False,
    )
    headers = {"Authorization": f"Bearer {raw_token}"}

    async with TestClient(TestServer(app)) as client:
        # Prepared normal write succeeds, receives ActionExecutionContext, redacts api_key, keeps max_tokens
        ok_resp = await client.post(
            "/api/mcp/capabilities/safe_prepared_write/invoke",
            headers=headers,
            json={"arguments": {"value": "hello", "escalate": False}},
        )
        assert ok_resp.status == 200
        ok_body = await ok_resp.json()
        assert ok_body["ok"] is True
        assert ok_body["normalized"] == "hello"
        assert "api_key" not in ok_body
        assert ok_body["max_tokens"] == 4096
        assert len(executed) == 1

        # Prepared escalation to disclosure is blocked before execute runs
        esc_resp = await client.post(
            "/api/mcp/capabilities/safe_prepared_write/invoke",
            headers=headers,
            json={"arguments": {"value": "secret", "escalate": True}},
        )
        esc_body = await esc_resp.json()
        assert esc_body["ok"] is False
        assert "escalated" in esc_body["error"]
        assert len(executed) == 1

        # uses_draft action is explicitly rejected
        draft_resp = await client.post(
            "/api/mcp/capabilities/draft_only_action/invoke",
            headers=headers,
            json={"arguments": {"draft_id": "d-1"}},
        )
        assert draft_resp.status == 400
        assert (await draft_resp.json())["error_code"] == "mcp_session_draft_required"

        # Ruleset domain hidden without valid game_key, visible with authorized game_key
        denied_rule = await client.post(
            "/api/mcp/capabilities/dnd_cast_spell/invoke",
            headers=headers,
            json={"arguments": {"game_key": "other-game"}},
        )
        assert denied_rule.status == 403
        assert (await denied_rule.json())["error_code"] == "mcp_ruleset_scope_denied"

        allowed_rule = await client.post(
            "/api/mcp/capabilities/dnd_cast_spell/invoke",
            headers=headers,
            json={"arguments": {"game_key": "game-dnd-1"}},
        )
        assert allowed_rule.status == 200
        assert (await allowed_rule.json())["spell"] == "fireball"


@pytest.mark.asyncio
async def test_cli_skill_md_and_stdio_bridge_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    app, store = _build_full_app(tmp_path)
    raw_token, _ = store.issue(
        owner_id=OWNER_UID,
        label="CLI & Bridge Agent",
        domains=["creator"],
        allow_write=False,
    )

    async with TestServer(app) as server:
        base_url = str(server.make_url("")).rstrip("/")
        mcp_url = f"{base_url}/api/mcp"

        # 1. CLI search
        rc = await asyncio.to_thread(
            run_cli, ["--url", base_url, "--token", raw_token, "search", "--domain", "creator"],
        )
        assert rc == 0
        search_out = json.loads(capsys.readouterr().out)
        assert search_out["ok"] is True
        assert "creator" in search_out["domains"]

        # 2. CLI describe
        rc = await asyncio.to_thread(
            run_cli, ["--url", base_url, "--token", raw_token, "describe", "creator_project_list"],
        )
        assert rc == 0
        desc_out = json.loads(capsys.readouterr().out)
        assert desc_out["capability"]["name"] == "creator_project_list"

        # 3. CLI invoke
        rc = await asyncio.to_thread(
            run_cli, ["--url", base_url, "--token", raw_token, "invoke", "creator_project_list", "--args", "{}"],
        )
        assert rc == 0
        inv_out = json.loads(capsys.readouterr().out)
        assert inv_out["ok"] is True

        # 4. CLI skill export to SKILL.md
        skill_file = tmp_path / "exported" / "SKILL.md"
        rc = await asyncio.to_thread(
            run_cli, ["--url", base_url, "--token", raw_token, "skill", "--out", str(skill_file)],
        )
        assert rc == 0
        skill_text = skill_file.read_text(encoding="utf-8")
        assert "name: diceframe-external-agent" in skill_text
        assert "`creator`" in skill_text
        assert f"{base_url}/api/mcp" in skill_text

        # 5. stdio_bridge HTTP forwarder (initialize + 202 notification)
        init_raw = await asyncio.to_thread(
            forward_jsonrpc_message,
            mcp_url,
            raw_token,
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
        )
        assert init_raw is not None
        assert json.loads(init_raw)["result"]["serverInfo"]["name"] == "diceframe"

        notif_reply = await asyncio.to_thread(
            forward_jsonrpc_message,
            mcp_url,
            raw_token,
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        )
        assert notif_reply is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("snippet_name", "subcommand", "option", "value"),
    [
        ("fetch_skill_command", "skill", "out", "SKILL.md"),
        ("search_command", "search", "domain", "creator"),
    ],
)
async def test_settings_cli_commands_work_as_copied(
    tmp_path: Path, snippet_name: str, subcommand: str, option: str, value: str,
):
    app, store = _build_full_app(tmp_path)
    token, _ = store.issue(owner_id=OWNER_UID, label="CLI", domains=["creator"])

    async with TestClient(TestServer(app)) as client:
        response = await client.get("/api/mcp/tokens", headers=_owner_headers())
        assert response.status == 200
        cli_config = (await response.json())["client_configs"]["cli_and_skill"]
        command = shlex.split(cli_config[snippet_name])
        assert command[:3] == ["python", "-m", "src.mcp.cli"]
        parsed = build_parser().parse_args(command[3:])
        assert parsed.url == str(client.make_url("")).rstrip("/")
        assert parsed.command == subcommand
        assert getattr(parsed, option) == value

        repo_root = Path(__file__).resolve().parents[1]
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, *command[1:]],
            cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": str(repo_root), "DICEFRAME_MCP_TOKEN": token},
            capture_output=True,
            timeout=15,
        )
        assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
        if subcommand == "skill":
            skill_text = (tmp_path / value).read_text(encoding="utf-8")
            assert "name: diceframe-external-agent" in skill_text
            assert f"{parsed.url}/api/mcp" in skill_text
        else:
            search_result = json.loads(result.stdout)
            assert search_result["ok"] is True
            assert "creator" in search_result["domains"]


@pytest.mark.asyncio
@pytest.mark.parametrize("system_encoding", ["gbk", "utf-8"])
async def test_stdio_bridge_pipes_use_utf8(system_encoding: str):
    async def echo(request: web.Request) -> web.Response:
        message = await request.json()
        reply = {"jsonrpc": "2.0", "id": message["id"], "result": message["params"]}
        return web.json_response(reply, dumps=lambda data: json.dumps(data, ensure_ascii=False))

    app = web.Application()
    app.router.add_post("/api/mcp", echo)
    requests = [
        {"jsonrpc": "2.0", "id": "请求-甲", "method": "echo", "params": {"text": "设定集·🦉"}},
        {"jsonrpc": "2.0", "id": 2, "method": "echo", "params": {"text": "引号\"、反斜线\\和换行\n"}},
    ]
    payload = "".join(json.dumps(message, ensure_ascii=False) + "\n" for message in requests).encode("utf-8")

    async with TestServer(app) as server:
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "src.mcp.stdio_bridge", "--url", str(server.make_url("/api/mcp"))],
            env={**os.environ, "PYTHONIOENCODING": system_encoding},
            input=payload,
            capture_output=True,
            timeout=15,
        )

    assert result.returncode == 0, result.stderr.decode(system_encoding, errors="replace")
    replies = [json.loads(line) for line in result.stdout.decode("utf-8").splitlines()]
    assert replies == [
        {"jsonrpc": "2.0", "id": message["id"], "result": message["params"]} for message in requests
    ]


@pytest.mark.asyncio
async def test_adversarial_token_validation_confused_deputy_and_passwordless_boundaries(tmp_path: Path):
    """Regression tests for adversarial review findings."""
    from src.mcp.protocol import redact_mcp_payload

    reg = ActionRegistry([
        ApplicationAction(
            name="dnd_cast_spell",
            label="Cast Spell",
            domain="ruleset-core-dnd2024",
            effect="read",
            schema={"type": "object", "properties": {"game_key": {"type": "string"}}, "required": ["game_key"]},
            handler=lambda args, owner: {"ok": True, "game_key": args["game_key"]},
        ),
    ])
    app, store = _build_full_app(
        tmp_path,
        access_password="",
        custom_registry=reg,
        visible_rulesets={"ruleset-core-dnd2024"},
    )
    app["config_state"] = {"public_base_url": "https://dice.example.com/"}

    async with TestClient(TestServer(app)) as client:
        owner_hdrs = {"X-Test-Session-Uid": OWNER_UID, **CONFIRM_HEADERS}

        # 1. Valid integer expires_in_hours succeeds
        ok_create = await client.post(
            "/api/mcp/tokens",
            headers=owner_hdrs,
            json={"label": "Expiring", "domains": ["creator"], "allow_write": True, "expires_in_hours": 24},
        )
        assert ok_create.status == 201
        ok_data = await ok_create.json()
        assert ok_data["entry"]["expires_at"]
        assert ok_data["client_configs"]["http_mcp"]["mcpServers"]["diceframe"]["url"] == "https://dice.example.com/api/mcp"
        raw_token = ok_data["token"]

        # 2. Strict type checks: reject non-string label, bare string domains, string booleans, float/bool expires_in_hours
        for bad_payload in (
            {"label": ["bad"]},
            {"domains": "creator"},
            {"allow_write": "false"},
            {"allow_destructive": "no"},
            {"expires_in_hours": 1.5},
            {"expires_in_hours": True},
            {"expires_in_hours": 0},
        ):
            bad_resp = await client.post("/api/mcp/tokens", headers=owner_hdrs, json=bad_payload)
            assert bad_resp.status == 400, f"expected 400 for {bad_payload!r}, got {bad_resp.status}"

        # 2b. CLI & stdio_bridge URL normalization (trailing / and trailing /api/mcp)
        from src.mcp.cli import _normalize_base_url
        from src.mcp.stdio_bridge import build_endpoint_url

        assert _normalize_base_url("http://127.0.0.1:8080/api/mcp/") == "http://127.0.0.1:8080"
        assert build_endpoint_url("http://127.0.0.1:8080/") == "http://127.0.0.1:8080/api/mcp"

        # 3. dfmcp_ token is explicitly rejected (403) on non-MCP /api/* even on passwordless host
        other_api = await client.get(
            "/api/protected-admin",
            headers={"Authorization": f"Bearer {raw_token}"},
        )
        assert other_api.status == 403

        # 4. Passwordless local browser owner can fetch SKILL.md (and sees public_base_url)
        skill_resp = await client.get("/api/mcp/skill", headers={"X-Test-Session-Uid": OWNER_UID})
        assert skill_resp.status == 200
        skill_md = await skill_resp.text()
        assert "https://dice.example.com/api/mcp" in skill_md

        # 5. Confused-deputy game_key mismatch is rejected
        all_domain_token, _ = store.issue(owner_id=OWNER_UID, label="All", domains=())
        mismatch = await client.post(
            "/api/mcp/capabilities/dnd_cast_spell/invoke",
            headers={"Authorization": f"Bearer {all_domain_token}"},
            json={"game_key": "game-dnd-1", "arguments": {"game_key": "victim-game-2"}},
        )
        assert mismatch.status == 400
        assert (await mismatch.json())["error_code"] == "mcp_invalid_arguments"

    # 6. Redaction strips dfmcp_ tokens in strings and sensitive dict keys
    cleaned = redact_mcp_payload({
        "note": f"leaked {raw_token} inside text",
        "private_key": "PEM...",
        "client_secret": "s3cr3t",
        "cookie": "sid=abc",
        "max_tokens": 2048,
    })
    assert raw_token not in cleaned["note"]
    assert "[REDACTED_MCP_TOKEN]" in cleaned["note"]
    assert "private_key" not in cleaned
    assert "client_secret" not in cleaned
    assert "cookie" not in cleaned
    assert cleaned["max_tokens"] == 2048
