"""Per-town isolated SQLite WAL storage (zero coupling with TRPG GameInstance)."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from .themes import get_theme

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,80}$")
_RETIRED_PACK_MARKERS = ("/worlds/bianjing/", "/worlds/pixel_hamlet/", "/world_map.png")


def _hydrate_hd21_assets(state: dict[str, Any]) -> dict[str, Any]:
    """Upgrade older town saves transparently so maps & NPC sprites always point to valid hd21 assets."""
    raw_tid = str(state.get("themeId") or "qingyun").strip()
    mapped_tid = {"bianjing": "qingyun", "pixel_hamlet": "mistbrook"}.get(raw_tid, raw_tid)
    theme = get_theme(mapped_tid)
    theme_npcs: list[dict[str, Any]] = list(theme.get("npcs") or [])

    cur_map = str(state.get("mapUrl") or "").strip()
    needs_world_upgrade = (
        not cur_map
        or not str(state.get("tmjUrl") or "").strip()
        or any(m in cur_map for m in _RETIRED_PACK_MARKERS)
    )
    if needs_world_upgrade:
        state["themeId"] = theme["id"]
        state["engineMode"] = str(theme.get("engineMode") or "hd21")
        state["worldPackId"] = str(theme.get("worldPackId") or theme["id"])
        state["worldWidth"] = int(theme.get("worldWidth", 2752))
        state["worldHeight"] = int(theme.get("worldHeight", 1536))
        state["mapUrl"] = str(theme.get("mapUrl") or "")
        state["tmjUrl"] = str(theme.get("tmjUrl") or "")
        state["thumbnailUrl"] = str(theme.get("thumbnailUrl") or "")
        if not state.get("locations"):
            state["locations"] = list(theme.get("locations") or [])
        if not state.get("interactiveObjects"):
            state["interactiveObjects"] = list(theme.get("interactiveObjects") or [])

    if theme_npcs:
        by_id = {str(t.get("id") or ""): t for t in theme_npcs}
        by_role = {str(t.get("roleKey") or ""): t for t in theme_npcs}
        used_sheets: set[str] = set()
        # First pass: collect all valid, non-stale sheets so second-pass dedupe never clones!
        for npc in state.get("npcs") or []:
            if not isinstance(npc, dict):
                continue
            sheet = str(npc.get("spriteSheetUrl") or "").strip()
            if sheet and not any(m in sheet for m in _RETIRED_PACK_MARKERS):
                used_sheets.add(sheet)

        for idx, npc in enumerate(state.get("npcs") or []):
            if not isinstance(npc, dict):
                continue
            sheet = str(npc.get("spriteSheetUrl") or "").strip()
            cur_ava = str(npc.get("avatarUrl") or "").strip()
            # Preserve intentionally avatar-only custom/OC NPCs (do not clobber with theme defaults)
            if not sheet and (str(npc.get("roleKey") or "") == "custom" or (cur_ava and cur_ava.startswith("/api/town/"))):
                continue
            stale = (not sheet) or any(m in sheet for m in _RETIRED_PACK_MARKERS)
            if not stale:
                continue
            nid = str(npc.get("id") or "")
            short_id = nid[4:] if nid.startswith("npc-") else nid
            matched = by_id.get(nid) or by_id.get(short_id) or by_role.get(str(npc.get("roleKey") or ""))
            if matched is None or str(matched.get("spriteSheetUrl") or "") in used_sheets:
                matched = next(
                    (t for t in theme_npcs if str(t.get("spriteSheetUrl") or "") not in used_sheets),
                    theme_npcs[idx % len(theme_npcs)],
                )
            new_sheet = str(matched.get("spriteSheetUrl") or "")
            new_avatar = str(matched.get("avatarUrl") or "")
            if new_sheet:
                npc["spriteSheetUrl"] = new_sheet
                used_sheets.add(new_sheet)
            if new_avatar and (not cur_ava or any(m in cur_ava for m in _RETIRED_PACK_MARKERS)):
                npc["avatarUrl"] = new_avatar
    return state

_SCHEMA = """
CREATE TABLE IF NOT EXISTS town_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS town_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""


def validate_town_id(town_id: str) -> str:
    clean = str(town_id or "").strip()
    if not _SAFE_ID_RE.match(clean):
        raise ValueError("invalid_town_id")
    return clean


class TownStorage:
    """Persist each town in its own WAL SQLite file under ``data/towns/<id>/town.db``."""

    def __init__(self, data_dir: Path) -> None:
        self.root = Path(data_dir) / "towns"
        self.root.mkdir(parents=True, exist_ok=True)

    def _db_path(self, town_id: str) -> Path:
        clean = validate_town_id(town_id)
        target = (self.root / clean / "town.db").resolve()
        if self.root.resolve() not in target.parents:
            raise ValueError("invalid_town_path")
        return target

    def _connect(self, db_path: Path) -> sqlite3.Connection:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.executescript(_SCHEMA)
        return conn

    def save_town(
        self,
        state: dict[str, Any],
        *,
        event_type: str = "",
        event_payload: dict[str, Any] | None = None,
    ) -> None:
        town_id = validate_town_id(str(state.get("id") or ""))
        now_ms = int(time.time() * 1000)
        state["updatedAt"] = now_ms
        db_path = self._db_path(town_id)
        encoded = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
        conn = self._connect(db_path)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO town_state (id, schema_version, updated_at, payload_json)
                    VALUES (1, 1, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        updated_at = excluded.updated_at,
                        payload_json = excluded.payload_json
                    """,
                    (now_ms, encoded),
                )
                if event_type:
                    conn.execute(
                        "INSERT INTO town_events (created_at, event_type, payload_json) VALUES (?, ?, ?)",
                        (now_ms, event_type, json.dumps(event_payload or {}, ensure_ascii=False)),
                    )
        finally:
            conn.close()

    def load_town(self, town_id: str) -> dict[str, Any] | None:
        try:
            db_path = self._db_path(town_id)
        except ValueError:
            return None
        if not db_path.is_file():
            return None
        conn = self._connect(db_path)
        try:
            row = conn.execute("SELECT payload_json FROM town_state WHERE id = 1").fetchone()
            if not row:
                return None
            loaded = json.loads(row[0])
            if isinstance(loaded, dict):
                from .gameplay import ensure_gameplay_state
                from .living import hydrate_living_state
                from .scenarios import ensure_scenario_engines

                hydrated = hydrate_living_state(ensure_gameplay_state(_hydrate_hd21_assets(loaded)))
                ensure_scenario_engines(hydrated)
                return hydrated
            return loaded
        finally:
            conn.close()

    def list_summaries(self) -> list[dict[str, Any]]:
        summaries: list[dict[str, Any]] = []
        if not self.root.is_dir():
            return summaries
        for entry in self.root.iterdir():
            if not entry.is_dir():
                continue
            db_path = entry / "town.db"
            if not db_path.is_file():
                continue
            data = self.load_town(entry.name)
            if not isinstance(data, dict):
                continue
            summaries.append(
                {
                    "id": data.get("id", entry.name),
                    "name": data.get("name", entry.name),
                    "themeId": data.get("themeId", "mistbrook"),
                    "seed": data.get("seed", ""),
                    "biome": data.get("biome", "valley"),
                    "day": int(data.get("day", 1)),
                    "season": data.get("season", "spring"),
                    "gold": int(data.get("gold", 0)),
                    "npcCount": len(data.get("npcs") or []),
                    "updatedAt": int(data.get("updatedAt", 0)),
                }
            )
        summaries.sort(key=lambda item: item["updatedAt"], reverse=True)
        return summaries

    def delete_town(self, town_id: str) -> bool:
        import shutil

        db_path = self._db_path(town_id)
        town_dir = db_path.parent
        if not town_dir.is_dir():
            return False
        shutil.rmtree(town_dir, ignore_errors=True)
        return not town_dir.exists()
