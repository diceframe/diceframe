"""Bounded GM-only knowledge query tool for assistant gameplay sessions.

The tool reads three rule-neutral authoritative sources on demand instead of
dumping them into standing context:
- ``world_facts``: per-save authoritative world facts (including GM-only ones);
- ``lorebook``: entries of lorebooks bound to *this game scope* only (shared
  global books are never mutated and other games' scopes are never read);
- ``adventure_entities``: bundle entities and graph nodes (including ``gm_notes``)
  of the adventure bound to this game.

Permission boundary: ``gm_instance`` runs before any source is read.  Only the
established game GM may call it; seats, visitors and non-members raise
``PermissionError`` and receive no content (not even a redacted preview).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from itertools import islice
from typing import Any, Callable

from src.adventures.source_reading import (
    AdventureSourceReadingDependencies,
    AdventureSourceService,
)
from src.knowledge.visibility import classify_audience
from src.webui.services._common import is_game_gm
from src.webui.services.assistant_agent_contracts import AgentTool, obj, string

SOURCE_TOOL_ACTIONS = ("toc", "read_block", "read_section", "relations", "search")
MAX_SOURCE_QUERY_CHARS = 200
MAX_SOURCE_LIMIT = 50

QUERY_SOURCES = ("world_facts", "lorebook", "adventure_entities")

MAX_QUERY_CHARS = 200
MAX_REFS = 20
MAX_REF_CHARS = 240
MAX_LIMIT = 20
DEFAULT_LIMIT = 8
MAX_ITEM_TITLE_CHARS = 120
MAX_ITEM_TEXT_CHARS = 600
MAX_TOTAL_TEXT_CHARS = 8000

# Bound candidate construction independently for each source.
_MAX_CANDIDATES = 2000

_TEXT_FIELDS = ("name", "summary", "description", "gm_notes", "body", "text")


@dataclass(frozen=True)
class AdventureQueryToolDependencies:
    get_game: Callable[[str], Any]
    lorebook: Any = None
    resolve_adventure: Callable[[Any], Any] | None = None
    source_service: AdventureSourceService | None = None


def _cut(value: str, limit: int) -> tuple[str, bool]:
    if len(value) <= limit:
        return value, False
    return value[:limit], True


def _clip(title: str, text: str) -> tuple[str, str, bool]:
    clipped_title, title_cut = _cut(title, MAX_ITEM_TITLE_CHARS)
    clipped_text, text_cut = _cut(text, MAX_ITEM_TEXT_CHARS)
    return clipped_title, clipped_text, (title_cut or text_cut)


def _entity_text(entity: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in _TEXT_FIELDS:
        value = entity.get(key)
        if isinstance(value, str) and value.strip() and value not in parts:
            parts.append(value.strip())
    if parts:
        return "\n".join(parts)
    compact = {
        key: value for key, value in entity.items()
        if key not in ("tactical_scene", "spec", "placeables") and not key.endswith("_refs")
    }
    return json.dumps(compact, ensure_ascii=False, sort_keys=True, default=str)


def _lorebook_haystack(entry: Mapping[str, Any]) -> str:
    keywords = entry.get("keywords")
    keys_text = " ".join(str(k) for k in keywords) if isinstance(keywords, list) else str(keywords or "")
    return f"{entry.get('name') or ''}\n{entry.get('content') or ''}\n{keys_text}"


def adventure_query_tools(deps: AdventureQueryToolDependencies) -> tuple[AgentTool, ...]:
    def gm_instance(args: dict, owner: str) -> Any:
        game = deps.get_game(str(args.get("game_key") or ""))
        if game is None:
            raise ValueError("Game does not exist")
        # Strict per-game GM identity (owner == game.gm_uid).  Never rely on a
        # viewer resolved with owner_authenticated=True, which treats every
        # non-empty uid as GM; seats must be rejected inside the tool itself.
        if not is_game_gm(game, str(owner or ""), owner_authenticated=False):
            raise PermissionError("GM access required")
        return game

    def query_module_knowledge(args: dict, owner: str) -> dict[str, Any]:
        # Permission and run identity are verified before reading any source.
        game = gm_instance(args, owner)
        run_id = str(args.get("run_id") or "")
        if not run_id or run_id != str(getattr(game, "run_id", "") or ""):
            raise ValueError("Run changed; refresh first")

        raw_sources = args.get("sources")
        if raw_sources is None:
            selected_sources = list(QUERY_SOURCES)
        else:
            if not isinstance(raw_sources, list) or len(raw_sources) > len(QUERY_SOURCES):
                raise ValueError("sources must be a subset of the supported sources")
            bad = [s for s in raw_sources if s not in QUERY_SOURCES]
            if bad:
                raise ValueError(f"Unsupported query source: {bad[0]!r}")
            selected_sources = [s for s in QUERY_SOURCES if s in set(raw_sources)]

        query = args.get("query", "")
        if query is None:
            query = ""
        if not isinstance(query, str) or len(query) > MAX_QUERY_CHARS:
            raise ValueError(f"query must be a string of at most {MAX_QUERY_CHARS} characters")

        raw_refs = args.get("refs")
        if raw_refs is None:
            raw_refs = []
        if not isinstance(raw_refs, list) or len(raw_refs) > MAX_REFS:
            raise ValueError(f"refs must contain at most {MAX_REFS} items")
        refs_set: set[str] = set()
        for ref in raw_refs:
            if not isinstance(ref, str) or not ref or len(ref) > MAX_REF_CHARS:
                raise ValueError("refs entries must be non-empty strings within budget")
            refs_set.add(ref)

        limit = args.get("limit", DEFAULT_LIMIT)
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= MAX_LIMIT):
            raise ValueError(f"limit must be an integer between 1 and {MAX_LIMIT}")

        candidates: list[dict[str, Any]] = []
        scan_capped = False

        def matches_refs(*keys: str) -> bool:
            return not refs_set or not refs_set.isdisjoint(keys)

        def _world_fact_batch() -> Iterator[dict[str, Any]]:
            from src.engine.world.read import world_facts

            facts = world_facts(getattr(game, "world_state", None))
            for key in sorted(facts):
                source_ref = f"world_fact:{key}"
                if not matches_refs(key, source_ref):
                    continue
                fact = facts[key]
                value = fact.get("value")
                text = value if isinstance(value, str) else json.dumps(
                    value, ensure_ascii=False, sort_keys=True, default=str,
                )
                yield {
                    "source": "world_facts",
                    "source_ref": source_ref,
                    "kind": "world_fact",
                    "title": key,
                    "text": text,
                    "visibility": "public" if fact.get("visibility") == "public" else "gm",
                }

        def _lorebook_batch() -> Iterator[dict[str, Any]]:
            lorebook = deps.lorebook
            if lorebook is None or not hasattr(lorebook, "list_bindings"):
                return
            raw_key = getattr(game, "game_key", "")
            canonical = (
                "|".join(str(part) for part in raw_key)
                if isinstance(raw_key, (tuple, list)) else str(raw_key or "")
            )
            scopes = {
                scope for scope in (
                    canonical, str(args.get("game_key") or ""),
                    str(getattr(game, "game_id", "") or ""),
                ) if scope
            }
            bindings = lorebook.list_bindings(scope_kind="game") or []
            book_ids = sorted({
                str(row.get("book_id") or "")
                for row in bindings
                if isinstance(row, Mapping)
                and str(row.get("scope_id") or "") in scopes
                and str(row.get("book_id") or "")
            })
            for book_id in book_ids:
                entries = lorebook.list_book_entries(book_id) or []
                for entry in entries:
                    if not isinstance(entry, Mapping):
                        continue
                    entry_id = str(entry.get("id") or "")
                    if not entry_id:
                        continue
                    source_ref = f"lorebook:{book_id}:{entry_id}"
                    if not matches_refs(entry_id, source_ref):
                        continue
                    title = str(entry.get("name") or entry_id)
                    text = str(entry.get("content") or "")
                    haystack = _lorebook_haystack(entry)
                    yield {
                        "source": "lorebook",
                        "source_ref": source_ref,
                        "kind": "lore_entry",
                        "title": title,
                        "text": text,
                        "visibility": classify_audience(entry),
                        "_search": haystack,
                    }

        def _entity_candidate(
            entity: Mapping[str, Any], *, entity_id: str, kind: str,
            source_ref: str,
        ) -> dict[str, Any]:
            title = str(entity.get("name") or entity_id)
            text = _entity_text(entity)
            return {
                "source": "adventure_entities",
                "source_ref": source_ref,
                "kind": kind,
                "title": title,
                "text": text,
                # Bundle definitions are GM reference data; nothing is player-visible
                # through this tool and handouts stay GM-only until revealed.
                "visibility": "gm",
            }

        def _adventure_entity_batch() -> Iterator[dict[str, Any]]:
            if deps.resolve_adventure is None:
                return
            resolution = deps.resolve_adventure(game)
            if resolution is None:
                return
            bundle = getattr(resolution, "bundle", resolution)
            entities_map = getattr(bundle, "entities", None)
            if not isinstance(entities_map, Mapping):
                return
            adventure_id = str(
                getattr(getattr(bundle, "manifest", None), "adventure_id", "") or "adventure"
            )
            for kind in sorted(entities_map, key=str):
                bucket = entities_map.get(kind)
                if kind in ("source_block", "source_section"):
                    # Source text is read whole through the shared GM source
                    # reading service (read_adventure_source), never as a
                    # 600-character generic entity preview.
                    continue
                if kind == "adventure":
                    # Unpack graph nodes so gm_notes are queryable without dumping
                    # the entire graph record as one blob.
                    if not isinstance(bucket, Mapping):
                        continue
                    for node_id in sorted(bucket, key=str):
                        graph = bucket[node_id]
                        if not isinstance(graph, Mapping):
                            continue
                        for node in graph.get("nodes") or []:
                            if not isinstance(node, Mapping) or not node.get("id"):
                                continue
                            nid = str(node["id"])
                            source_ref = f"adventure:{adventure_id}:node:{nid}"
                            if not matches_refs(nid, source_ref):
                                continue
                            yield _entity_candidate(
                                node, entity_id=nid, kind="graph_node",
                                source_ref=source_ref,
                            )
                    continue
                if not isinstance(bucket, Mapping):
                    continue
                for entity_id in sorted(bucket, key=str):
                    entity = bucket[entity_id]
                    if not isinstance(entity, Mapping):
                        continue
                    ref = f"{kind}:{entity_id}"
                    source_ref = f"adventure:{adventure_id}:{kind}:{entity_id}"
                    if not matches_refs(str(entity_id), ref, source_ref):
                        continue
                    yield _entity_candidate(
                        entity, entity_id=str(entity_id), kind=str(kind),
                        source_ref=source_ref,
                    )

        producers = {
            "world_facts": _world_fact_batch,
            "lorebook": _lorebook_batch,
            "adventure_entities": _adventure_entity_batch,
        }
        q = query.strip().casefold()
        for source in selected_sources:
            batch = list(islice(producers[source](), _MAX_CANDIDATES + 1))
            if len(batch) > _MAX_CANDIDATES:
                batch = batch[:_MAX_CANDIDATES]
                scan_capped = True
            matched: list[dict[str, Any]] = []
            for item in batch:
                search_blob = item.get("_search") or f"{item['title']}\n{item['text']}"
                if q and q not in str(search_blob).casefold() and q not in item["source_ref"].casefold():
                    continue
                matched.append(item)
            candidates.extend(sorted(matched, key=lambda row: row["source_ref"]))

        items: list[dict[str, Any]] = []
        used_text_chars = 0
        budget_exhausted = False
        for candidate in candidates:
            if len(items) >= limit:
                break
            title, text, item_cut = _clip(candidate["title"], candidate["text"])
            if used_text_chars + len(text) > MAX_TOTAL_TEXT_CHARS:
                budget_exhausted = True
                break
            used_text_chars += len(text)
            items.append({
                "source": candidate["source"],
                "source_ref": candidate["source_ref"],
                "kind": candidate["kind"],
                "title": title,
                "text": text,
                "visibility": candidate["visibility"],
                "truncated": item_cut,
            })

        omitted_count = len(candidates) - len(items)
        response_truncated = omitted_count > 0 or budget_exhausted or scan_capped
        return {
            "ok": True,
            "items": items,
            "truncated": response_truncated,
            "omitted_count": max(0, omitted_count),
        }

    source_service = deps.source_service
    if source_service is None and deps.resolve_adventure is not None:
        source_service = AdventureSourceService(AdventureSourceReadingDependencies(
            get_game=deps.get_game,
            resolve_adventure=deps.resolve_adventure,
            is_gm=lambda game, owner: is_game_gm(game, owner, owner_authenticated=False),
        ))

    def read_adventure_source(args: dict, owner: str) -> dict[str, Any]:
        if source_service is None:
            raise ValueError("Adventure source reading is unavailable")
        action = str(args.get("action") or "")
        if action not in SOURCE_TOOL_ACTIONS:
            raise ValueError(f"Unsupported source action: {action!r}")
        game_key = str(args.get("game_key") or "")
        run_id = str(args.get("run_id") or "")
        raw_ref = args.get("ref")
        ref = raw_ref if isinstance(raw_ref, str) else ""
        if action in {"read_block", "read_section", "relations"} and not ref:
            raise ValueError(f"ref is required for action {action!r}")
        if action == "toc":
            return source_service.toc(game_key, run_id, owner)
        if action == "read_block":
            return source_service.read_block(game_key, run_id, owner, ref)
        if action == "relations":
            return source_service.relations(game_key, run_id, owner, ref)
        if action == "read_section":
            cursor = args.get("cursor") or ""
            if not isinstance(cursor, str):
                raise ValueError("cursor must be a string")
            return source_service.read_section(
                game_key, run_id, owner, ref, cursor=cursor, limit=args.get("limit"),
            )
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query is required for search")
        section_ref = args.get("section_ref") or ""
        if not isinstance(section_ref, str):
            raise ValueError("section_ref must be a string")
        return source_service.search(
            game_key, run_id, owner, query, section_ref=section_ref, limit=args.get("limit"),
        )

    schema = obj({
        "game_key": string(240, minimum=1),
        "run_id": string(240, minimum=1),
        "sources": {
            "type": "array",
            "items": string(32, choices=QUERY_SOURCES),
            "maxItems": len(QUERY_SOURCES),
        },
        "query": string(MAX_QUERY_CHARS),
        "refs": {
            "type": "array",
            "items": string(MAX_REF_CHARS, minimum=1),
            "maxItems": MAX_REFS,
        },
        "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT},
    }, ("game_key", "run_id"))
    tool = AgentTool(
        "query_module_knowledge",
        "GM-only bounded query of this game's world facts (incl. GM-only), game-bound lorebook "
        "entries (incl. GM-only) and bound adventure entities/nodes. Every item carries source "
        "attribution and visibility; capped by item count and text budgets.",
        schema,
        query_module_knowledge,
        domain="games",
        effect="read",
    )
    source_schema = obj({
        "action": string(24, choices=SOURCE_TOOL_ACTIONS),
        "game_key": string(240, minimum=1),
        "run_id": string(240, minimum=1),
        "ref": string(MAX_REF_CHARS, minimum=1),
        "cursor": string(MAX_REF_CHARS),
        "limit": {"type": "integer", "minimum": 1, "maximum": MAX_SOURCE_LIMIT},
        "query": string(MAX_SOURCE_QUERY_CHARS),
        "section_ref": string(MAX_REF_CHARS),
    }, ("action", "game_key", "run_id"))
    source_tool = AgentTool(
        "read_adventure_source",
        "GM-only read-only access to the bound adventure's source library: toc (titles/paths only), "
        "read_block (whole block text, never truncated), read_section (whole blocks with cursor "
        "continuation), relations (explicit links) and search (logical block candidates only). "
        "Every read carries run/adventure/ref provenance.",
        source_schema,
        read_adventure_source,
        domain="games",
        effect="read",
    )
    return (tool, source_tool)


__all__ = [
    "AdventureQueryToolDependencies",
    "DEFAULT_LIMIT",
    "MAX_ITEM_TEXT_CHARS",
    "MAX_ITEM_TITLE_CHARS",
    "MAX_LIMIT",
    "MAX_QUERY_CHARS",
    "MAX_REFS",
    "MAX_SOURCE_LIMIT",
    "MAX_SOURCE_QUERY_CHARS",
    "MAX_TOTAL_TEXT_CHARS",
    "QUERY_SOURCES",
    "SOURCE_TOOL_ACTIONS",
    "adventure_query_tools",
]
