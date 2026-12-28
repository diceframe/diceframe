"""LLM-assisted tactical scene layout proposals (GM preview, no writes).

The model sees the current scene, recent narration/actions, party summary and an
optional GM hint, and returns a compact layout proposal (title, background
prompt, grid, tokens, walls, lights).  The server validates and bounds every
field; nothing is persisted until the GM explicitly applies the proposal.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from src.engine import module_hooks
from src.engine.language import normalize_language
from src.engine.round_recovery import canonical_gm_response
from src.webui.errors import error_payload

_GRID_TYPES = frozenset({"square", "hex", "gridless"})
_SIDES = frozenset({"player", "companion", "enemy", "neutral"})
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class TacticalSceneProposalDependencies:
    get_instance: Callable[[str], Any | None]
    generate_text: Callable[..., Awaitable[dict[str, Any]]]


def _error(code: str, **kwargs: Any) -> dict[str, Any]:
    return error_payload(
        f"webui.services.tactical_scene_proposal.{code}", code=code, **kwargs,
    )


def _int(value: Any, default: int, low: int, high: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _text(value: Any, limit: int, fallback: str = "") -> str:
    text = str(value or "").strip()
    return (text or fallback)[:limit]


def _context(instance: Any, hint: str) -> dict[str, Any]:
    players = getattr(instance, "players", {}) or {}
    party: list[dict[str, Any]] = []
    for uid, info in list(players.items())[:12]:
        if not isinstance(info, Mapping):
            continue
        sheet = info.get("character_sheet") if isinstance(info.get("character_sheet"), Mapping) else {}
        party.append({
            "name": _text(info.get("character_name") or uid, 60),
            "class": _text(sheet.get("class"), 60),
            "race": _text(sheet.get("race"), 60),
            "level": sheet.get("level"),
        })
    narration: list[str] = []
    actions: list[str] = []
    for entry in (getattr(instance, "log", []) or [])[-2:]:
        if not isinstance(entry, Mapping):
            continue
        gm_text = canonical_gm_response(entry)
        if gm_text:
            narration.append(_text(gm_text, 600))
        for action in entry.get("actions") or entry.get("player_actions") or []:
            if isinstance(action, Mapping) and action.get("text"):
                actions.append(_text(action.get("text"), 240))
    try:
        scene = _text(module_hooks.narrative_view(instance).get("scene"), 500)
    except Exception:  # noqa: BLE001 - optional presentation slot
        scene = ""
    return {
        "scene": scene,
        "world_name": _text(getattr(instance, "world_name", ""), 120),
        "rule_id": _text(getattr(instance, "rule_id", ""), 80),
        "recent_narration": narration,
        "recent_actions": actions[-6:],
        "party": party,
        "hint": hint[:300],
    }


def _prompt(context: Mapping[str, Any]) -> str:
    body = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    return (
        "Create one tactical battlemap layout proposal for the current tabletop scene.\n"
        "Use the scene, recent narration, recent actions, party and optional GM hint below. "
        "Output names/title/description in the same language as the game context; "
        "background_prompt must be English.\n"
        "Context JSON:\n" + body + "\n\n"
        "Return ONLY a JSON object with this exact shape:\n"
        '{"title":"short scene title","description":"short GM-facing summary",'
        '"background_prompt":"English prompt for a strictly 90-degree top-down orthographic VTT battlemap, painterly, no grid lines, no text, no characters or tokens",'
        '"grid":{"columns":16,"rows":12,"cell_size":100,"distance":5,"units":"ft","type":"square"},'
        '"tokens":[{"name":"token name","side":"player|companion|enemy|neutral","col":0,"row":0,"size":1}],'
        '"walls":[{"x1":0,"y1":0,"x2":4,"y2":0,"door":false}],'
        '"lights":[{"col":3,"row":3,"bright":2,"dim":5,"color":"#ffd27f"}]}\n'
        "Rules: columns 8-24, rows 6-16; token col/row are cell indices, walls use cell-boundary coordinates "
        "(x 0..columns, y 0..rows), light radius is in cells. Include the party as player tokens when sensible, "
        "plus relevant NPCs/enemies from the fiction. At most 16 tokens, 24 walls and 6 lights. "
        "Do not invent character stats. Return JSON only, with no prose."
    )


def _parse_json(text: str) -> Mapping[str, Any]:
    raw = str(text or "").strip()
    fenced = _FENCE_RE.search(raw)
    if fenced:
        raw = fenced.group(1).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object")
    value = json.loads(raw[start:end + 1])
    if not isinstance(value, Mapping):
        raise ValueError("proposal must be a JSON object")
    return value


def normalize_proposal(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError("proposal must be an object")
    title = _text(raw.get("title"), 80, "Tactical Scene")
    description = _text(raw.get("description"), 300)
    background_prompt = _text(raw.get("background_prompt"), 1200)
    if not background_prompt:
        background_prompt = (
            "Strictly 90-degree top-down orthographic VTT tabletop RPG battlemap, painterly, "
            "high-detail lighting, atmospheric tactical terrain, NO grid lines, NO text, NO characters or tokens."
        )
    grid_raw = raw.get("grid") if isinstance(raw.get("grid"), Mapping) else {}
    columns = _int(grid_raw.get("columns"), 16, 8, 24)
    rows = _int(grid_raw.get("rows"), 12, 6, 16)
    cell_size = _int(grid_raw.get("cell_size"), 100, 64, 128)
    grid_type = str(grid_raw.get("type") or "square")
    if grid_type not in _GRID_TYPES:
        grid_type = "square"
    distance = _int(grid_raw.get("distance"), 5, 1, 50)
    units = _text(grid_raw.get("units"), 8, "ft")

    tokens: list[dict[str, Any]] = []
    raw_tokens = raw.get("tokens") if isinstance(raw.get("tokens"), list) else []
    for index, item in enumerate(raw_tokens[:16]):
        if not isinstance(item, Mapping):
            continue
        side = str(item.get("side") or "neutral")
        if side not in _SIDES:
            side = "neutral"
        tokens.append({
            "name": _text(item.get("name"), 40, f"Token {index + 1}"),
            "side": side,
            "col": _int(item.get("col"), 0, 0, columns - 1),
            "row": _int(item.get("row"), 0, 0, rows - 1),
            "size": _int(item.get("size"), 1, 1, 3),
        })

    walls: list[dict[str, Any]] = []
    raw_walls = raw.get("walls") if isinstance(raw.get("walls"), list) else []
    for item in raw_walls[:24]:
        if not isinstance(item, Mapping):
            continue
        x1 = _int(item.get("x1"), 0, 0, columns)
        y1 = _int(item.get("y1"), 0, 0, rows)
        x2 = _int(item.get("x2"), 0, 0, columns)
        y2 = _int(item.get("y2"), 0, 0, rows)
        if x1 == x2 and y1 == y2:
            continue
        walls.append({"x1": x1, "y1": y1, "x2": x2, "y2": y2, "door": bool(item.get("door"))})

    lights: list[dict[str, Any]] = []
    raw_lights = raw.get("lights") if isinstance(raw.get("lights"), list) else []
    for item in raw_lights[:6]:
        if not isinstance(item, Mapping):
            continue
        bright = _int(item.get("bright"), 2, 1, 12)
        dim = max(bright, _int(item.get("dim"), bright + 3, 1, 20))
        color = str(item.get("color") or "#ffd27f")
        if not _COLOR_RE.fullmatch(color):
            color = "#ffd27f"
        lights.append({
            "col": _int(item.get("col"), 0, 0, columns - 1),
            "row": _int(item.get("row"), 0, 0, rows - 1),
            "bright": bright,
            "dim": dim,
            "color": color,
        })

    return {
        "title": title,
        "description": description,
        "background_prompt": background_prompt,
        "grid": {
            "columns": columns,
            "rows": rows,
            "cell_size": cell_size,
            "distance": distance,
            "units": units,
            "type": grid_type,
        },
        "tokens": tokens,
        "walls": walls,
        "lights": lights,
    }


async def propose_tactical_scene(
    dependencies: TacticalSceneProposalDependencies,
    game_key: str,
    viewer: Any,
    *,
    hint: str = "",
) -> dict[str, Any]:
    if not getattr(viewer, "is_gm", False):
        return _error("tactical_scene_forbidden")
    instance = dependencies.get_instance(game_key)
    if instance is None:
        return _error("game_not_found")
    language = normalize_language(getattr(instance, "language", "") or "")
    context = _context(instance, str(hint or "").strip())
    prompt = _prompt(context)
    system_hint = (
        "You are a tactical battlemap layout planner for a virtual tabletop. "
        "Return ONLY one valid JSON object matching the requested schema; no markdown or prose."
    )
    try:
        result = await dependencies.generate_text(prompt, system_hint, language)
    except Exception:  # noqa: BLE001 - transport failures become a stable error
        return _error("proposal_llm_failed")
    if not isinstance(result, Mapping) or not result.get("ok"):
        error_code = str((result or {}).get("error_code") or "") if isinstance(result, Mapping) else ""
        if error_code in {"generation_llm_client_uninitialized", "llm_not_configured"}:
            return _error("llm_unavailable")
        return _error("proposal_llm_failed")
    try:
        proposal = normalize_proposal(_parse_json(str(result.get("text") or "")))
    except Exception:  # noqa: BLE001 - malformed model output is rejected safely
        return _error("proposal_invalid_output")
    return {"ok": True, "proposal": proposal}
