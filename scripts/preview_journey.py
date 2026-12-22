"""Walk one journey from a module without touching a save.

```bash
python scripts/preview_journey.py my-module --to beacon
python scripts/preview_journey.py my-module --to beacon --at 22:00 --seed 7 --json
```

What this answers, and what it does not:

* it proves the road costs something, the map's table is the one selected, the
  declared landscape is the one sampled, and the same seed gives the same
  report;
* it proves nothing about whether the prose is good, whether the encounters are
  fair, or whether the module is fun.

Nothing is written: no save, no clock, no world state, no content file.  The
instance lives in memory and is discarded.  The party is a stand-in built from
``--levels`` -- there is no character sheet to read in a content directory --
so the pulse is honest about being declared, not observed.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.engine.game_instance import GameInstance  # noqa: E402
from src.engine.modules import ruleset_runtime  # noqa: E402
from src.engine.world_state import apply_world_ops  # noqa: E402
from src.webui.map_domain import travel_map  # noqa: E402


def _load_manifest(module_dir: Path) -> dict[str, Any]:
    return json.loads((module_dir / "plugin.json").read_text(encoding="utf-8"))


def _catalog(module_dir: Path, manifest: dict[str, Any]) -> Any:
    from src.rulesets.dnd2024.content.catalog import (
        DndContentCatalog,
        core_catalog_sources,
        load_catalog_dir,
    )

    declared = manifest.get("ruleset_catalogs")
    sources = []
    for value in declared if isinstance(declared, list) else []:
        directory = (module_dir / str(value)).resolve()
        if module_dir.resolve() not in directory.parents:
            continue
        sources.append(load_catalog_dir(directory, source_label=f"module:{manifest.get('id')}"))
    return (
        DndContentCatalog([*sources, *core_catalog_sources()]) if sources else None
    )


def _map_definition(module_dir: Path, manifest: dict[str, Any], map_id: str) -> dict[str, Any]:
    patterns = (manifest.get("contributes") or {}).get("map_definitions") or []
    candidates: list[dict[str, Any]] = []
    for pattern in patterns if isinstance(patterns, list) else []:
        for path in sorted(module_dir.glob(str(pattern))):
            definition = json.loads(path.read_text(encoding="utf-8"))
            if not map_id or str(definition.get("id") or "") == map_id:
                candidates.append(definition)
    if not candidates:
        raise SystemExit(f"no map definition found (wanted {map_id or 'any'})")
    if len(candidates) > 1 and not map_id:
        marked = [item for item in candidates if item.get("default")]
        if len(marked) != 1:
            raise SystemExit("several maps here; pass --map <id>")
        return marked[0]
    return candidates[0]


def _instance(levels: list[int], origin: str) -> GameInstance:
    instance = GameInstance(
        game_key=("preview", "journey", "bot"),
        world_id="preview",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    for index, level in enumerate(levels, start=1):
        instance.players[f"p{index}"] = {
            "character_name": f"p{index}",
            "character_sheet": {
                "ruleset_character": {
                    "build": {"level": int(level)},
                    "resources": {"hp": 10, "max_hp": 10},
                },
            },
        }
    ruleset_runtime.replace_binding(instance, {"id": "core:dnd2024"})
    from src.engine.world_legality import actor_location_fact_key

    apply_world_ops(instance, [
        {"op": "set_fact", "key": actor_location_fact_key(uid), "value": origin}
        for uid in instance.players
    ])
    return instance


def _minutes(text: str) -> int:
    hours, _, minutes = str(text).partition(":")
    try:
        return int(hours) * 60 + int(minutes or 0)
    except ValueError as exc:
        raise SystemExit(f"--at wants HH:MM, got {text!r}") from exc


def build_report(args: argparse.Namespace) -> dict[str, Any]:
    from src.rulesets.dnd2024.content.catalog import CatalogLoadError
    from src.rulesets.dnd2024.exploration.event_tables import JourneyContent
    from src.rulesets.dnd2024.exploration.journey_preview import preview_journey
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime

    module_dir = args.module.resolve()
    manifest = _load_manifest(module_dir)
    definition = _map_definition(module_dir, manifest, args.map)
    module_id = str(manifest.get("id") or "")
    try:
        catalogue = _catalog(module_dir, manifest)
    except CatalogLoadError as exc:
        # A table that does not load means the module does not load.  That is a
        # refusal like any other ("this walk cannot happen"), not a crash: the
        # author is owed the catalog's own message, not a traceback.
        return {
            "ok": False,
            "code": "catalog_invalid",
            "error": str(exc),
            "module": module_id,
            "map": str(definition.get("id") or ""),
        }
    parts = travel_map.travel_parts(definition)
    parts["origin"] = args.origin
    parts["start_minutes"] = _minutes(args.at)
    levels = [int(item) for item in str(args.levels).split(",") if item.strip()]
    instance = _instance(levels, args.origin)
    runtime = Dnd2024Runtime()
    report = preview_journey(
        instance,
        travel=parts,
        intent={
            "actor_id": f"player:{next(iter(instance.players))}",
            "destination": args.to,
            "transport": args.transport,
            "pace": args.pace,
            "submitted_by": next(iter(instance.players)),
        },
        bundle=runtime.load_bundle("en"),
        content=JourneyContent(
            catalog=lambda: catalogue,
            default_source=lambda: f"module:{module_id}",
        ),
        rng=random.Random(int(args.seed)),
        seed=args.seed,
    )
    report["module"] = module_id
    report["map"] = str(definition.get("id") or "")
    report["party"] = {"size": len(levels), "levels": levels, "source": "declared"}
    return report


def _print(report: dict[str, Any]) -> None:
    if not report.get("ok"):
        print(f"[REFUSED] {report['code']}: {report['error']}")
        return
    route = report["route"]
    table = report["table"]
    print(f"[OK] {report['module']} / {report['map']}")
    print(
        f"  route: {route['from_ref']} -> {route['to_ref']} "
        f"({route['miles']} mi, {route['minutes']} min, {route['segments']} segments)"
    )
    print(f"  clock: {route['start_minutes']} -> {route['end_minutes']} minutes")
    print(
        f"  table: {table['ref']} ({table['source'] or 'built-in'}) "
        f"environment={table['environment']}"
    )
    composed = report.get("composed") or {}
    if composed:
        print(
            f"  composed: environment={composed['environment']} "
            f"layers={' -> '.join(composed['layers'])}"
        )
        for row in composed["rows"]:
            low, high = row["roll"]
            moment = f" ({row['when']['time']})" if row.get("when") else ""
            print(
                f"    {row['tier']} {low:>3}-{high:<3} {row['layer']:<6} "
                f"{row['id']}{moment}"
            )
    print(f"  gate: rolled={report['rolled']} triggered={report['triggered']}")
    halt = report.get("halt")
    if halt:
        scene = halt.get("scene") or {}
        print(f"  halt: {scene.get('id', '?')} -- {str(scene.get('premise') or '')[:70]}")
    for gap in report["gaps"]:
        print(f"  gap: {gap['code']}: {gap['message']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview one journey from a content module.")
    parser.add_argument("module", type=Path, help="Content module directory (plugin.json)")
    parser.add_argument("--map", default="", help="Map definition id (default: the default map)")
    parser.add_argument("--from", dest="origin", required=True, help="Origin location ref")
    parser.add_argument("--to", required=True, help="Destination location ref")
    parser.add_argument("--transport", default="foot", choices=("foot", "horse"))
    parser.add_argument("--pace", default="normal", choices=("slow", "normal", "fast"))
    parser.add_argument("--at", default="08:00", help="Departure clock, HH:MM")
    parser.add_argument("--levels", default="1", help="Party levels, comma separated")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = build_report(args)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print(report)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
