#!/usr/bin/env python3
"""Check the wilderness tactical map set before it reaches a table.

Two jobs, in this order:

1. Run the ruleset's own validator over the shipped definitions.  This is the
   same check ``load_bundle`` performs, so a failure here would also have
   failed at runtime -- the point is to see it without starting a server.
2. Check what only the filesystem knows: does the picture exist, is it WebP,
   and is it exactly ``cells x 80`` pixels on a side.

Art is delivered separately from the definitions, so a missing picture is a
warning by default and a failure under ``--strict``.  The geometry checks never
soften: a wrong pixel size means every wall in the definition is in the wrong
place.

Usage:
    python scripts/validate_tactical_maps.py
    python scripts/validate_tactical_maps.py --terrain forest
    python scripts/validate_tactical_maps.py --strict   # non-zero when art is missing
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.bundle import RulesetBundleLoader  # noqa: E402
from src.rulesets.dnd2024.maps import (  # noqa: E402
    TacticalMapDeclarationError,
    tactical_map_rows,
    validate_tactical_maps,
)

#: URL prefix the frontend serves ``frontend-v2/public`` under.
ASSET_PREFIX = "/v2-assets/"
PUBLIC_ROOT = ROOT / "frontend-v2" / "public"


def _bundle(locale: str):
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", locale)


def _asset_path(background: str) -> Path | None:
    if not background.startswith(ASSET_PREFIX):
        return None
    return PUBLIC_ROOT / background[len(ASSET_PREFIX):]


def webp_size(path: Path) -> tuple[int, int] | None:
    """Read a WebP canvas size without an image library.

    Only the three container shapes a top-down map is likely to arrive in are
    handled.  Anything else returns ``None`` and is reported as unreadable
    rather than guessed at.
    """

    try:
        data = path.read_bytes()[:64]
    except OSError:
        return None
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    chunk = data[12:16]
    if chunk == b"VP8X":
        return (
            1 + int.from_bytes(data[24:27], "little"),
            1 + int.from_bytes(data[27:30], "little"),
        )
    if chunk == b"VP8 ":
        if data[23:26] != b"\x9d\x01\x2a":
            return None
        return (
            int.from_bytes(data[26:28], "little") & 0x3FFF,
            int.from_bytes(data[28:30], "little") & 0x3FFF,
        )
    if chunk == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--terrain", default="", help="only check one terrain")
    parser.add_argument(
        "--strict", action="store_true", help="fail when a picture is missing or mis-sized",
    )
    parser.add_argument("--locale", default="zh-CN", help="locale used for map names")
    args = parser.parse_args(argv)

    bundle = _bundle(args.locale)
    try:
        validate_tactical_maps(bundle)
    except TacticalMapDeclarationError as error:
        print(f"FAIL {error.code}: {error}")
        return 1

    rows = tactical_map_rows(bundle, terrain=args.terrain)
    if not rows:
        print("FAIL no tactical maps matched")
        return 1

    problems: list[str] = []
    missing: list[str] = []
    by_terrain: dict[str, int] = {}
    for row in rows:
        map_id = str(row.get("id") or "<unknown>")
        terrain = str(row.get("terrain") or "")
        cells = row.get("cells") or {}
        width = int(cells.get("width") or 0)
        height = int(cells.get("height") or 0)
        pixels = int(cells.get("pixels") or 0)
        by_terrain[terrain] = by_terrain.get(terrain, 0) + 1
        expected = (width * pixels, height * pixels)
        background = str(row.get("background") or "")
        path = _asset_path(background)
        if path is None:
            problems.append(f"{map_id}: background must start with {ASSET_PREFIX}, got {background!r}")
            continue
        if not path.is_file():
            missing.append(f"{map_id}: picture not found at {path.relative_to(ROOT)}")
            continue
        size = webp_size(path)
        if size is None:
            problems.append(f"{map_id}: not a readable WebP: {path.relative_to(ROOT)}")
            continue
        if size != expected:
            problems.append(
                f"{map_id}: picture is {size[0]}x{size[1]}, definition needs "
                f"{expected[0]}x{expected[1]} ({width}x{height} cells x {pixels} px)"
            )
        print(f"ok   {map_id} [{terrain}] {size[0]}x{size[1]} {row.get('name') or ''}")

    for line in missing:
        print(f"warn {line}")
    for line in problems:
        print(f"FAIL {line}")

    print(
        f"\n{len(rows)} map(s) across {len(by_terrain)} terrain(s): "
        + ", ".join(f"{name}={count}" for name, count in sorted(by_terrain.items()))
    )
    if problems:
        return 1
    if missing and args.strict:
        print("\n--strict: artwork is required for every definition")
        return 1
    if missing:
        print("\npictures are not delivered yet; rerun with --strict before release")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
