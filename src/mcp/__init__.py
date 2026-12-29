"""Zero-dependency external AI capability surface (MCP + REST/CLI + SKILL.md)."""

from __future__ import annotations

from src.mcp.protocol import (
    McpExecutionContext,
    PROTOCOL_VERSION,
    SERVER_INFO,
    describe_capability,
    handle_mcp_request,
    invoke_capability,
    redact_mcp_payload,
    search_capabilities,
)
from src.mcp.skill import render_skill_markdown
from src.mcp.tokens import (
    MCP_TOKEN_PREFIX,
    McpTokenGrant,
    McpTokenStore,
    normalize_domains,
    readonly_session_grant,
)

__all__ = [
    "MCP_TOKEN_PREFIX",
    "McpExecutionContext",
    "McpTokenGrant",
    "McpTokenStore",
    "PROTOCOL_VERSION",
    "SERVER_INFO",
    "describe_capability",
    "handle_mcp_request",
    "invoke_capability",
    "normalize_domains",
    "readonly_session_grant",
    "redact_mcp_payload",
    "render_skill_markdown",
    "search_capabilities",
]
