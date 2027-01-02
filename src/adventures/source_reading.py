"""Read-only access to a validated adventure bundle's source library (R3b-1).

Pure, rules-neutral, deterministic reader shared by every GM consumer
(Assistant now, main narrative tools and the human GM workbench later). It
never mutates world state, never advances adventure progress and never reveals
anything to players; permission, run identity and binding checks belong to the
GM query service wrapper.

Blocks are returned whole: a block up to the validated 16000-character limit is
never cut to a 600-character preview. Long sections continue only at full-block
boundaries through an explicit cursor; arbitrary text chunks are never exposed.
"""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable

from src.adventures.actor_view import actor_view_for
from src.adventures.resolver import binding_matches

SOURCE_SECTION_KIND = "source_section"
SOURCE_BLOCK_KIND = "source_block"
SOURCE_SECTION_PREFIX = "source_section:"
SOURCE_BLOCK_PREFIX = "source_block:"

DEFAULT_SECTION_PAGE_BLOCKS = 4
MAX_SECTION_PAGE_BLOCKS = 16
DEFAULT_SEARCH_LIMIT = 10
MAX_SEARCH_LIMIT = 50
MAX_QUERY_CHARS = 200

_IDENTITY_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")


class SourceReadingError(ValueError):
    """A source read failed closed with a machine-readable code."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _section_ref(ref: Any) -> tuple[str, str]:
    raw = str(ref or "")
    if not raw.startswith(SOURCE_SECTION_PREFIX):
        raise SourceReadingError("source_ref_invalid", f"not a source section ref: {raw!r}")
    identity = raw[len(SOURCE_SECTION_PREFIX):]
    if not _IDENTITY_RE.fullmatch(identity):
        raise SourceReadingError("source_ref_invalid", f"invalid source section ref: {raw!r}")
    return raw, identity


def _block_ref(ref: Any) -> tuple[str, str]:
    raw = str(ref or "")
    if not raw.startswith(SOURCE_BLOCK_PREFIX):
        raise SourceReadingError("source_ref_invalid", f"not a source block ref: {raw!r}")
    identity = raw[len(SOURCE_BLOCK_PREFIX):]
    if not _IDENTITY_RE.fullmatch(identity):
        raise SourceReadingError("source_ref_invalid", f"invalid source block ref: {raw!r}")
    return raw, identity


def _positive_int(value: Any, code: str, *, default: int, maximum: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > maximum:
        raise SourceReadingError(code, f"must be an integer between 1 and {maximum}")
    return value


class AdventureSourceReader:
    """Deterministic reader over one loaded adventure bundle's source entities."""

    def __init__(self, bundle: Any) -> None:
        entities = getattr(bundle, "entities", None)
        if not isinstance(entities, dict):
            entities = {}
        sections = entities.get(SOURCE_SECTION_KIND)
        blocks = entities.get(SOURCE_BLOCK_KIND)
        self._sections: dict[str, dict[str, Any]] = (
            {str(key): dict(value) for key, value in sections.items() if isinstance(value, dict)}
            if isinstance(sections, dict) else {}
        )
        self._blocks: dict[str, dict[str, Any]] = (
            {str(key): dict(value) for key, value in blocks.items() if isinstance(value, dict)}
            if isinstance(blocks, dict) else {}
        )
        npcs = entities.get("npc")
        self._npcs: dict[str, dict[str, Any]] = (
            {str(key): dict(value) for key, value in npcs.items() if isinstance(value, dict)}
            if isinstance(npcs, dict) else {}
        )
        self._children: dict[str, list[str]] = {section_id: [] for section_id in self._sections}
        self._roots: list[str] = []
        for section_id, section in self._sections.items():
            parent = str(section.get("parent_ref") or "")
            if parent.startswith(SOURCE_SECTION_PREFIX):
                parent_id = parent[len(SOURCE_SECTION_PREFIX):]
                if parent_id in self._children:
                    self._children[parent_id].append(section_id)
                    continue
            self._roots.append(section_id)
        for bucket in self._children.values():
            bucket.sort(key=lambda sid: self._section_sort_key(sid))
        self._roots.sort(key=lambda sid: self._section_sort_key(sid))
        self._ordered_sections: list[str] = []
        self._append_subtree(self._roots, set())
        # Include any section that was only reachable through a malformed parent
        # cycle, deterministically and without inventing relations.
        for section_id in sorted(self._sections, key=lambda sid: self._section_sort_key(sid)):
            if section_id not in self._ordered_sections:
                self._ordered_sections.append(section_id)
        self._section_blocks: dict[str, list[str]] = {section_id: [] for section_id in self._sections}
        for block_id in sorted(self._blocks, key=lambda bid: self._block_sort_key(bid)):
            section_ref = str(self._blocks[block_id].get("section_ref") or "")
            if section_ref.startswith(SOURCE_SECTION_PREFIX):
                section_id = section_ref[len(SOURCE_SECTION_PREFIX):]
                if section_id in self._section_blocks:
                    self._section_blocks[section_id].append(block_id)

    def _append_subtree(self, section_ids: list[str], seen: set[str]) -> None:
        for section_id in section_ids:
            if section_id in seen or section_id not in self._sections:
                continue
            seen.add(section_id)
            self._ordered_sections.append(section_id)
            self._append_subtree(self._children.get(section_id, []), seen)

    def _section_sort_key(self, section_id: str) -> tuple[int, str]:
        section = self._sections.get(section_id) or {}
        order = section.get("order")
        return (order if isinstance(order, int) and not isinstance(order, bool) else 0, section_id)

    def _block_sort_key(self, block_id: str) -> tuple[int, str]:
        block = self._blocks.get(block_id) or {}
        order = block.get("order")
        return (order if isinstance(order, int) and not isinstance(order, bool) else 0, block_id)

    def _section_path(self, section_id: str) -> list[str]:
        titles: list[str] = []
        seen: set[str] = set()
        current_id = section_id
        while current_id and current_id not in seen:
            seen.add(current_id)
            section = self._sections.get(current_id)
            if section is None:
                break
            titles.append(str(section.get("title") or ""))
            parent = str(section.get("parent_ref") or "")
            current_id = parent[len(SOURCE_SECTION_PREFIX):] if parent.startswith(SOURCE_SECTION_PREFIX) else ""
        titles.reverse()
        return [title for title in titles if title]

    def _block_section_id(self, block: dict[str, Any]) -> str:
        section_ref = str(block.get("section_ref") or "")
        return section_ref[len(SOURCE_SECTION_PREFIX):] if section_ref.startswith(SOURCE_SECTION_PREFIX) else ""

    def _block_meta(self, block_id: str) -> dict[str, Any]:
        block = self._blocks[block_id]
        section_id = self._block_section_id(block)
        return {
            "ref": f"{SOURCE_BLOCK_PREFIX}{block_id}",
            "id": block_id,
            "name": str(block.get("name") or block_id),
            "section_ref": str(block.get("section_ref") or ""),
            "section_path": self._section_path(section_id) if section_id else [],
            "order": block.get("order") if isinstance(block.get("order"), int) else 0,
            "chars": len(str(block.get("text") or "")),
        }

    def _block_payload(self, block_id: str) -> dict[str, Any]:
        block = self._blocks[block_id]
        payload = self._block_meta(block_id)
        payload["text"] = str(block.get("text") or "")
        payload["chars"] = len(payload["text"])
        if "provenance" in block:
            payload["provenance"] = deepcopy(block.get("provenance"))
        evidence = block.get("evidence")
        if isinstance(evidence, list) and evidence:
            payload["evidence"] = deepcopy(evidence)
        see_also = block.get("see_also_refs")
        payload["see_also_refs"] = [str(item) for item in see_also] if isinstance(see_also, list) else []
        return payload

    def _require_section(self, section_id: str) -> dict[str, Any]:
        section = self._sections.get(section_id)
        if section is None:
            raise SourceReadingError("source_ref_unknown", f"unknown source section: {section_id!r}")
        return section

    def _require_block(self, block_id: str) -> dict[str, Any]:
        block = self._blocks.get(block_id)
        if block is None:
            raise SourceReadingError("source_ref_unknown", f"unknown source block: {block_id!r}")
        return block

    def _subtree(self, section_id: str) -> set[str]:
        out: set[str] = set()
        stack = [section_id]
        while stack:
            current = stack.pop()
            if current in out or current not in self._sections:
                continue
            out.add(current)
            stack.extend(self._children.get(current, []))
        return out

    def toc(self) -> dict[str, Any]:
        sections: list[dict[str, Any]] = []
        for section_id in self._ordered_sections:
            section = self._sections[section_id]
            parent = str(section.get("parent_ref") or "")
            sections.append({
                "ref": f"{SOURCE_SECTION_PREFIX}{section_id}",
                "id": section_id,
                "title": str(section.get("title") or ""),
                "path": self._section_path(section_id),
                "parent_ref": parent if parent.startswith(SOURCE_SECTION_PREFIX) else None,
                "order": section.get("order") if isinstance(section.get("order"), int) else 0,
                "block_count": len(self._section_blocks.get(section_id, [])),
            })
        blocks: list[dict[str, Any]] = []
        for section_id in self._ordered_sections:
            for block_id in self._section_blocks.get(section_id, []):
                blocks.append(self._block_meta(block_id))
        return {"sections": sections, "blocks": blocks}

    def read_block(self, ref: str) -> dict[str, Any]:
        raw, block_id = _block_ref(ref)
        self._require_block(block_id)
        return {"ref": raw, "block": self._block_payload(block_id)}

    def read_section(
        self,
        ref: str,
        *,
        cursor: str = "",
        limit: int | None = None,
    ) -> dict[str, Any]:
        raw, section_id = _section_ref(ref)
        section = self._require_section(section_id)
        page_size = _positive_int(
            limit, "invalid_limit", default=DEFAULT_SECTION_PAGE_BLOCKS, maximum=MAX_SECTION_PAGE_BLOCKS,
        )
        block_ids = list(self._section_blocks.get(section_id, []))
        start = 0
        if cursor:
            _, cursor_id = _block_ref(cursor)
            if cursor_id not in block_ids:
                raise SourceReadingError(
                    "invalid_cursor", f"cursor does not belong to section {section_id!r}",
                )
            start = block_ids.index(cursor_id) + 1
        page = block_ids[start:start + page_size]
        next_cursor = ""
        if start + len(page) < len(block_ids) and page:
            next_cursor = f"{SOURCE_BLOCK_PREFIX}{page[-1]}"
        return {
            "ref": raw,
            "section": {
                "ref": raw,
                "id": section_id,
                "title": str(section.get("title") or ""),
                "path": self._section_path(section_id),
            },
            "blocks": [self._block_payload(block_id) for block_id in page],
            "next_cursor": next_cursor,
            "complete": not next_cursor,
            "total_blocks": len(block_ids),
            "returned_blocks": len(page),
        }

    def relations(self, ref: str) -> dict[str, Any]:
        raw = str(ref or "")
        if raw.startswith(SOURCE_SECTION_PREFIX):
            _, section_id = _section_ref(raw)
            section = self._require_section(section_id)
            parent = str(section.get("parent_ref") or "")
            return {
                "ref": raw,
                "kind": SOURCE_SECTION_KIND,
                "id": section_id,
                "title": str(section.get("title") or ""),
                "path": self._section_path(section_id),
                "parent_ref": parent if parent.startswith(SOURCE_SECTION_PREFIX) else None,
                "child_sections": [
                    {
                        "ref": f"{SOURCE_SECTION_PREFIX}{child_id}",
                        "id": child_id,
                        "title": str(self._sections[child_id].get("title") or ""),
                    }
                    for child_id in self._children.get(section_id, [])
                ],
                "blocks": [
                    {
                        "ref": f"{SOURCE_BLOCK_PREFIX}{block_id}",
                        "id": block_id,
                        "name": str(self._blocks[block_id].get("name") or block_id),
                    }
                    for block_id in self._section_blocks.get(section_id, [])
                ],
            }
        if raw.startswith("npc:"):
            npc_id = raw[len("npc:"):]
            npc = self._npcs.get(npc_id)
            if npc is None:
                raise SourceReadingError("source_ref_unknown", f"npc not found: {raw!r}")
            return {
                "ref": raw,
                "kind": "npc",
                "id": npc_id,
                "name": str(npc.get("name") or npc_id),
                "description": str(npc.get("description") or ""),
                "source_refs": [dict(item) for item in npc.get("source_refs") or [] if isinstance(item, dict)],
                "actor_view": actor_view_for({"npc": self._npcs}, raw),
            }
        _, block_id = _block_ref(raw)
        block = self._require_block(block_id)
        section_id = self._block_section_id(block)
        see_also_targets: list[dict[str, Any]] = []
        for target_ref in block.get("see_also_refs") or []:
            target_ref = str(target_ref)
            if target_ref.startswith(SOURCE_BLOCK_PREFIX):
                target_id = target_ref[len(SOURCE_BLOCK_PREFIX):]
                target = self._blocks.get(target_id)
                if target is not None:
                    see_also_targets.append({
                        "ref": target_ref,
                        "kind": SOURCE_BLOCK_KIND,
                        "id": target_id,
                        "title": str(target.get("name") or target_id),
                        "section_path": self._section_path(self._block_section_id(target)),
                    })
            elif target_ref.startswith(SOURCE_SECTION_PREFIX):
                target_id = target_ref[len(SOURCE_SECTION_PREFIX):]
                target = self._sections.get(target_id)
                if target is not None:
                    see_also_targets.append({
                        "ref": target_ref,
                        "kind": SOURCE_SECTION_KIND,
                        "id": target_id,
                        "title": str(target.get("title") or target_id),
                        "section_path": self._section_path(target_id),
                    })
        referenced_by: list[dict[str, Any]] = []
        for other_id in sorted(self._blocks, key=lambda bid: self._block_sort_key(bid)):
            refs = self._blocks[other_id].get("see_also_refs")
            if isinstance(refs, list) and raw in {str(item) for item in refs}:
                referenced_by.append(self._block_meta(other_id))
        return {
            "ref": raw,
            "kind": SOURCE_BLOCK_KIND,
            "id": block_id,
            "name": str(block.get("name") or block_id),
            "section_ref": str(block.get("section_ref") or ""),
            "section_path": self._section_path(section_id) if section_id else [],
            "see_also": see_also_targets,
            "referenced_by": referenced_by,
        }

    def search(
        self,
        query: str,
        *,
        section_ref: str = "",
        limit: int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(query, str):
            raise SourceReadingError("invalid_query", "query must be a string")
        needle = query.strip().casefold()
        if not needle or len(query) > MAX_QUERY_CHARS:
            raise SourceReadingError(
                "invalid_query", f"query must be non-empty and at most {MAX_QUERY_CHARS} characters",
            )
        page_limit = _positive_int(
            limit, "invalid_limit", default=DEFAULT_SEARCH_LIMIT, maximum=MAX_SEARCH_LIMIT,
        )
        allowed_sections: set[str] | None = None
        scope = ""
        if section_ref:
            _, scope_id = _section_ref(section_ref)
            self._require_section(scope_id)
            scope = f"{SOURCE_SECTION_PREFIX}{scope_id}"
            allowed_sections = self._subtree(scope_id)
        ordered_ids: list[str] = []
        for section_id in self._ordered_sections:
            if allowed_sections is not None and section_id not in allowed_sections:
                continue
            ordered_ids.extend(self._section_blocks.get(section_id, []))
        matched: list[dict[str, Any]] = []
        for block_id in ordered_ids:
            block = self._blocks[block_id]
            name = str(block.get("name") or block_id)
            text = str(block.get("text") or "")
            if needle in name.casefold() or needle in text.casefold():
                meta = self._block_meta(block_id)
                matched.append({
                    "ref": meta["ref"],
                    "id": block_id,
                    "name": meta["name"],
                    "section_ref": meta["section_ref"],
                    "section_path": meta["section_path"],
                    "order": meta["order"],
                })
        candidates = matched[:page_limit]
        return {
            "query": query.strip(),
            "section_ref": scope,
            "candidates": candidates,
            "total_matched": len(matched),
            "truncated": len(matched) > len(candidates),
        }


@dataclass(frozen=True)
class AdventureSourceReadingDependencies:
    get_game: Callable[[str], Any]
    resolve_adventure: Callable[[Any], Any] | None = None
    is_gm: Callable[[Any, str], bool] | None = None


class AdventureSourceService:
    """Permission- and provenance-enforcing wrapper around ``AdventureSourceReader``.

    Permission is an injected pure predicate so this rules-neutral service can
    live in ``src.adventures`` without importing the WebUI layer; callers pass
    the strict per-game GM check.
    """

    def __init__(self, deps: AdventureSourceReadingDependencies) -> None:
        self._deps = deps

    def _context(self, game_key: str, run_id: str, owner: str) -> tuple[Any, AdventureSourceReader, dict[str, Any]]:
        game = self._deps.get_game(str(game_key or ""))
        if game is None:
            raise SourceReadingError("game_not_found", "game does not exist")
        is_gm = self._deps.is_gm
        if is_gm is None or not is_gm(game, str(owner or "")):
            raise PermissionError("GM access required")
        expected_run = str(getattr(game, "run_id", "") or "")
        if not run_id or str(run_id) != expected_run:
            raise SourceReadingError("run_mismatch", "run changed; refresh first")
        binding = dict(getattr(game, "adventure_binding", {}) or {})
        if not binding.get("adventure_id"):
            raise SourceReadingError("adventure_not_bound", "game has no bound adventure")
        if self._deps.resolve_adventure is None:
            raise SourceReadingError("adventure_unavailable", "adventure resolver is unavailable")
        try:
            resolution = self._deps.resolve_adventure(game)
        except Exception as exc:  # noqa: BLE001 - fail closed without leaking package data
            raise SourceReadingError("adventure_unavailable", "adventure package is unavailable") from exc
        if resolution is None:
            raise SourceReadingError("adventure_unavailable", "adventure package is unavailable")
        bundle = getattr(resolution, "bundle", resolution)
        try:
            expected = resolution.binding(str(getattr(game, "world_id", "") or ""))
        except Exception as exc:  # noqa: BLE001 - fail closed on unresolvable binding
            raise SourceReadingError("adventure_unavailable", "adventure package is unavailable") from exc
        if not isinstance(expected, dict) or not binding_matches(binding, expected):
            raise SourceReadingError("adventure_binding_changed", "bound adventure identity changed")
        manifest = getattr(bundle, "manifest", None)
        if manifest is None:
            raise SourceReadingError("adventure_unavailable", "adventure package is unavailable")
        provenance = {
            "adventure_id": str(getattr(manifest, "adventure_id", "") or ""),
            "version": str(getattr(manifest, "version", "") or ""),
            "content_digest": str(getattr(bundle, "content_digest", "") or ""),
        }
        return game, AdventureSourceReader(bundle), provenance

    def _call(
        self,
        game_key: str,
        run_id: str,
        owner: str,
        operation: Callable[[AdventureSourceReader], dict[str, Any]],
    ) -> dict[str, Any]:
        _game, reader, adventure = self._context(game_key, run_id, owner)
        data = operation(reader)
        payload: dict[str, Any] = {
            "ok": True,
            "run_id": str(run_id),
            "adventure": adventure,
        }
        payload.update(data)
        return payload

    def toc(self, game_key: str, run_id: str, owner: str) -> dict[str, Any]:
        return self._call(game_key, run_id, owner, lambda reader: reader.toc())

    def read_block(self, game_key: str, run_id: str, owner: str, ref: str) -> dict[str, Any]:
        return self._call(game_key, run_id, owner, lambda reader: reader.read_block(ref))

    def read_section(
        self,
        game_key: str,
        run_id: str,
        owner: str,
        ref: str,
        *,
        cursor: str = "",
        limit: int | None = None,
    ) -> dict[str, Any]:
        return self._call(
            game_key, run_id, owner,
            lambda reader: reader.read_section(ref, cursor=cursor, limit=limit),
        )

    def relations(self, game_key: str, run_id: str, owner: str, ref: str) -> dict[str, Any]:
        return self._call(game_key, run_id, owner, lambda reader: reader.relations(ref))

    def search(
        self,
        game_key: str,
        run_id: str,
        owner: str,
        query: str,
        *,
        section_ref: str = "",
        limit: int | None = None,
    ) -> dict[str, Any]:
        return self._call(
            game_key, run_id, owner,
            lambda reader: reader.search(query, section_ref=section_ref, limit=limit),
        )


__all__ = [
    "AdventureSourceReader",
    "AdventureSourceReadingDependencies",
    "AdventureSourceService",
    "DEFAULT_SEARCH_LIMIT",
    "DEFAULT_SECTION_PAGE_BLOCKS",
    "MAX_QUERY_CHARS",
    "MAX_SEARCH_LIMIT",
    "MAX_SECTION_PAGE_BLOCKS",
    "SOURCE_BLOCK_KIND",
    "SOURCE_SECTION_KIND",
    "SourceReadingError",
]
