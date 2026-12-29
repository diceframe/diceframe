"""Generate a progressive-disclosure Agent SKILL.md for external CLI/HTTP agents.

Coding agents with terminal access (Claude Code, Codex, OpenClaw, Cursor Agent)
prefer a lightweight ``SKILL.md`` plus a thin CLI over loading dozens of MCP
tool schemas upfront. This module renders a tailored ``SKILL.md`` reflecting the
active DiceFrame instance and the caller's scoped token permissions.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def render_skill_markdown(
    *,
    base_url: str,
    domains: Mapping[str, int],
    grant_summary: Mapping[str, Any],
) -> str:
    """Render a ready-to-save ``SKILL.md`` for external coding agents."""

    origin = str(base_url or "http://127.0.0.1:18000").rstrip("/")
    allowed_effects = ["read"]
    for flag, label in (
        ("allow_write", "write"),
        ("allow_disclosure", "disclosure"),
        ("allow_external", "external"),
        ("allow_destructive", "destructive"),
    ):
        if grant_summary.get(flag):
            allowed_effects.append(label)

    domain_lines = [
        f"- `{name}` ({count} actions)"
        for name, count in sorted(domains.items())
    ] or ["- *(no domains available for current scope)*"]
    domain_block = "\n".join(domain_lines)
    effects_text = ", ".join(f"`{e}`" for e in allowed_effects)

    return f"""---
name: diceframe-external-agent
description: Discover and invoke DiceFrame capabilities (Creator Studio packs, lorebooks, games, worlds, tactical scenes, rulesets) via the thin CLI or REST API using a scoped DiceFrame token.
---

# DiceFrame External Agent Skill

Use this skill whenever the user asks you to inspect, edit, validate, compile, or batch-process content in a running **DiceFrame** instance without bloating context with upfront tool manifests.

## Connection & Security Rules

- Target server: `{origin}`
- Auth header: `Authorization: Bearer $DICEFRAME_MCP_TOKEN` (scoped `dfmcp_` token; never print or commit the token).
- Active token effects: {effects_text}
- Permitted domains right now:
{domain_block}

## Standard Progressive Workflow (3 Steps)

1. **Discover** only the actions you need for the target domain:
   ```bash
   python -m src.mcp.cli search --domain creator
   python -m src.mcp.cli search --query lorebook
   ```
   Or via HTTP:
   ```bash
   curl -sS -H "Authorization: Bearer $DICEFRAME_MCP_TOKEN" \\
     "{origin}/api/mcp/capabilities?domain=creator"
   ```

2. **Inspect exact JSON Schema** before writing (never guess parameter names or revisions):
   ```bash
   python -m src.mcp.cli describe creator_project_patch_file
   ```
   Or via HTTP:
   ```bash
   curl -sS -H "Authorization: Bearer $DICEFRAME_MCP_TOKEN" \\
     "{origin}/api/mcp/capabilities/creator_project_patch_file"
   ```

3. **Invoke** using validated arguments (for Creator edits, always read the latest `revision` & `file_hash` first, patch, then run `creator_project_validate` and `creator_project_compile`):
   ```bash
   python -m src.mcp.cli invoke creator_project_list --args '{{}}'
   python -m src.mcp.cli invoke creator_project_compile --args '{{"project_id":"project-xxx"}}'
   ```
   Or via HTTP:
   ```bash
   curl -sS -X POST -H "Authorization: Bearer $DICEFRAME_MCP_TOKEN" \\
     -H "Content-Type: application/json" \\
     -d '{{"arguments":{{"project_id":"project-xxx"}}}}' \\
     "{origin}/api/mcp/capabilities/creator_project_compile/invoke"
   ```

## Environment Variables for CLI

```bash
export DICEFRAME_URL="{origin}"
export DICEFRAME_MCP_TOKEN="dfmcp_..."
```

## Notes

- Ruleset-specific domains (`ruleset-*`) are hidden unless you pass `--game-key <game_key>` for a game owned by the token's author.
- Responses automatically redact credentials and cap oversized payloads at 256 KiB.
- For clients without a shell (Claude Desktop, Cherry Studio, Cursor MCP), point them at the stateless MCP endpoint `{origin}/api/mcp` instead.
"""


__all__ = ["render_skill_markdown"]
