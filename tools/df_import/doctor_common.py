"""Small shared helpers for the df-import doctor checks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tools.df_import.plan_schema import issue


def _add(
    issues: list[dict[str, str]],
    code: str,
    severity: str,
    path: str,
    message: str,
    *,
    expected: str = "",
    actual: str = "",
    fix: str = "",
) -> None:
    issues.append(issue(code, severity, path, message, expected=expected, actual=actual, fix=fix))


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _node_map(graph: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(node.get("id") or ""): node
        for node in graph.get("nodes") or []
        if isinstance(node, dict)
    }


def _node_index(graph: dict[str, Any], node_id: str) -> int:
    for index, node in enumerate(graph.get("nodes") or []):
        if isinstance(node, dict) and str(node.get("id") or "") == node_id:
            return index
    return -1


def _is_gm_reference(node: dict[str, Any]) -> bool:
    return node.get("type") == "reference" and node.get("visibility", "public") == "gm"


def _is_terminal(node: dict[str, Any]) -> bool:
    return not (node.get("transitions") or []) and node.get("type") != "reference"
