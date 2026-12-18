"""Export or verify the frozen character workbench contract schema snapshot.

``--write`` refreshes ``tests/fixtures/character_workbench/contract.schema.json``;
``--check`` compares the rendered schema against that snapshot without writing
and exits non-zero when they drift; no flag prints the schema to stdout.
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.dnd2024.character.authoring.contracts import contract_schema  # noqa: E402

DEFAULT_SCHEMA_PATH = (
    ROOT / "tests" / "fixtures" / "character_workbench" / "contract.schema.json"
)


def render_schema(schema: dict[str, Any] | None = None) -> str:
    """Deterministic JSON text of the workbench contract schema."""

    payload = contract_schema() if schema is None else schema
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export or check the character workbench contract schema snapshot.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="compare against the stored snapshot and exit 1 when it differs",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="write the rendered schema to the snapshot path",
    )
    parser.add_argument("--path", type=Path, default=DEFAULT_SCHEMA_PATH)
    args = parser.parse_args(argv)

    rendered = render_schema()
    if args.write:
        args.path.parent.mkdir(parents=True, exist_ok=True)
        args.path.write_text(rendered, encoding="utf-8", newline="\n")
        sys.stdout.write(f"wrote {args.path}\n")
        return 0
    if args.check:
        current = (
            args.path.read_text(encoding="utf-8")
            if args.path.exists()
            else ""
        )
        if current == rendered:
            return 0
        diff = difflib.unified_diff(
            current.splitlines(keepends=True),
            rendered.splitlines(keepends=True),
            fromfile=str(args.path),
            tofile="contract_schema()",
        )
        sys.stdout.writelines(diff)
        return 1
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
