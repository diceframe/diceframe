"""Read-only lookup of SRD catalog reference values (``df-import catalog-lookup``).

This command never writes a plan or a package and never calls a model: it only
prints the matching raw entries from the shipped DnD 2024 SRD monster catalog
so an author agent can compare the source book's numbers against SRD reference
values (A5 residual-risk mitigation).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_MONSTER_CATALOG = (
    Path(__file__).resolve().parents[2]
    / "templates"
    / "rulesets"
    / "dnd2024_srd"
    / "content"
    / "monster_catalogs"
    / "srd_monsters.json"
)
SUPPORTED_KINDS = ("monster",)
MAX_LOOKUP_LIMIT = 50


def lookup(
    kind: str,
    name: str,
    *,
    catalog_path: str | Path | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Return raw SRD catalog entries matching ``name`` (exact matches first)."""

    normalized_kind = str(kind or "").strip().casefold()
    if normalized_kind not in SUPPORTED_KINDS:
        return {
            "ok": False,
            "error": "lookup_kind_unsupported",
            "kind": normalized_kind,
            "supported": list(SUPPORTED_KINDS),
            "message": "only the SRD monster catalog is shipped for read-only lookup",
        }
    query = str(name or "").strip()
    if not query:
        return {
            "ok": False,
            "error": "lookup_name_required",
            "message": "pass --name <monster name or id>",
        }
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_LOOKUP_LIMIT:
        return {
            "ok": False,
            "error": "lookup_limit_invalid",
            "limit": repr(limit),
            "expected": f"1..{MAX_LOOKUP_LIMIT}",
        }
    path = Path(catalog_path) if catalog_path is not None else DEFAULT_MONSTER_CATALOG
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "error": "lookup_catalog_unavailable",
            "catalog": str(path),
            "message": str(exc),
        }
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        return {
            "ok": False,
            "error": "lookup_catalog_invalid",
            "catalog": str(path),
            "message": "catalog must be an object with an entries array",
        }

    needle = query.casefold()
    exact: list[dict[str, Any]] = []
    partial: list[dict[str, Any]] = []
    for entry in payload["entries"]:
        if not isinstance(entry, dict):
            continue
        haystacks = [
            str(entry.get("id") or "").casefold(),
            str(entry.get("name") or "").casefold(),
            str(entry.get("source_ref") or "").casefold(),
        ]
        if needle in haystacks[:2]:
            exact.append(entry)
        elif any(needle in value for value in haystacks if value):
            partial.append(entry)
    matches = exact + partial
    if not matches:
        return {
            "ok": False,
            "error": "lookup_not_found",
            "kind": "monster",
            "name": query,
            "catalog": str(path),
            "message": "no SRD monster catalog entry matches the query",
        }
    return {
        "ok": True,
        "read_only": True,
        "kind": "monster",
        "name": query,
        "catalog": str(path),
        "catalog_id": str(payload.get("id") or ""),
        "catalog_source_ref": str(payload.get("source_ref") or ""),
        "count": len(matches),
        "truncated": len(matches) > limit,
        "matches": matches[:limit],
        "note": (
            "raw SRD catalog reference entries; values are read-only and are not "
            "rewritten into Plan catalog records"
        ),
    }


__all__ = ["DEFAULT_MONSTER_CATALOG", "MAX_LOOKUP_LIMIT", "SUPPORTED_KINDS", "lookup"]
