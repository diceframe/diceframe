"""M0 memory trial — Plane A: DiceFrame memory.

MemoryStore (sqlite triples) + recall_best (vector-optional, text-scored) +
the rolling-summary channel (platform's own _SUMMARY_PROMPT_ROLLING_EN over
oMLX). Ingest is derived from facts.json: introduced_ch -> add (first version)
or update (same (entity, relation) key replaces the value); reinforced_ch ->
re-apply the current value (source_round bumps — Plane A's reinforcement trace);
forgotten_ch -> forget (status='forgotten', drops out of recall).

Secrets (gm_only / npc_private) go in a separate delta with delta-level
visibility='gm' — Plane A's visibility is per-DELTA, not per-item, which is
itself a measured semantic (a superseding public version of a secret key
inherits the row's visibility on update).
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.memory.delta import MemoryStore                    # noqa: E402
from src.memory.recall import recall_best                   # noqa: E402
from src.memory.summarizer import _SUMMARY_PROMPT_ROLLING_EN  # noqa: E402

GAME_KEY = "m0-trial"
OMLX_PORTS = [8000, 8080, 1234]


def _omlx_key() -> str:
    try:
        s = json.loads((Path.home() / ".omlx/settings.json").read_text())
        return s.get("auth", {}).get("api_key", "") or ""
    except Exception:
        return ""


def omlx_chat(prompt: str) -> str | None:
    """First reachable oMLX port; None if unreachable (summary channel degrades)."""
    key = _omlx_key()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    for port in OMLX_PORTS:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/models", headers=headers)
            with urllib.request.urlopen(req, timeout=3) as r:
                models = json.loads(r.read()).get("data") or []
            if not models:
                continue
            model = models[0]["id"]
            body = json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
            }).encode()
            req2 = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                data=body, headers={**headers, "Content-Type": "application/json"})
            with urllib.request.urlopen(req2, timeout=180) as r2:
                return json.loads(r2.read())["choices"][0]["message"]["content"]
        except Exception:
            continue
    return None


class PlaneA:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        if self.db_path.exists():
            self.db_path.unlink()
        self.store = MemoryStore(self.db_path)
        self.store.open()
        self.current: dict[tuple[str, str], dict] = {}  # (entity, relation) -> latest fact
        self.last_summary = ""
        self.summaries: dict[int, str | None] = {}

    # ---- ingest -------------------------------------------------------
    async def ingest_chapter(self, ch: int, facts: list[dict]) -> None:
        adds: list[dict] = []
        updates: list[dict] = []
        forgets: list[dict] = []
        gm_items: list[dict] = []
        for f in facts:
            key = (f["entity"], f["relation"])
            is_secret = f["visibility"] in ("gm_only", "npc_private")
            if f["introduced_ch"] == ch:
                item = {"entity": f["entity"], "relation": f["relation"],
                        "value": f["value"], "confidence": 0.8}
                if not is_secret:  # secrets travel ONLY in the gm-visibility delta
                    (updates if key in self.current else adds).append(item)
                self.current[key] = f
            elif ch in (f.get("reinforced_ch") or []):
                cur = self.current.get(key)
                if cur and not is_secret:
                    updates.append({"entity": cur["entity"], "relation": cur["relation"],
                                    "value": cur["value"], "confidence": 0.8})
            elif f.get("forgotten_ch") == ch:
                forgets.append({"entity": f["entity"], "relation": f["relation"]})
            # secret facts travel in the gm-visibility delta
            if is_secret:
                if f["introduced_ch"] == ch or ch in (f.get("reinforced_ch") or []):
                    cur = self.current.get(key, f)
                    gm_items.append({"entity": cur["entity"], "relation": cur["relation"],
                                     "value": cur["value"], "confidence": 0.8})

        public_delta = {"add": adds, "update": updates, "forget": forgets}
        if adds or updates or forgets:
            await self.store.apply_delta(GAME_KEY, public_delta, ch)
        if gm_items:
            await self.store.apply_delta(
                GAME_KEY, {"add": gm_items, "update": [], "forget": [], "visibility": "gm"}, ch)

    # ---- retrieval ----------------------------------------------------
    async def query(self, text: str, view: str, limit: int = 8) -> list[dict]:
        rows = await recall_best(self.store, GAME_KEY, text, limit=limit,
                                 viewer_is_gm=(view == "gm"))
        return [{
            "text": f'{r.get("entity", "")} — {r.get("relation", "")}: {r.get("value", "")}',
            "value": r.get("value", ""),
            "status": r.get("status", ""),
        } for r in rows]

    # ---- summary channel ------------------------------------------------
    async def run_summaries(self, chapters: dict[int, dict],
                            boundaries: tuple[int, ...] = (10, 20, 30, 40, 50)) -> None:
        for b in boundaries:
            lo = max(1, b - 9)
            log = "\n".join(f"[ch {c}] {t}"
                            for c in range(lo, b + 1)
                            for t in chapters[c]["beats"])
            prompt = _SUMMARY_PROMPT_ROLLING_EN.format(
                output_language="English",
                previous_summary=self.last_summary or "(none — first summary)",
                log_text=log)
            out = omlx_chat(prompt)
            if out:
                self.last_summary = out
            self.summaries[b] = out
