"""Author CLI for D&D content pack contract conformance.

Usage:
    python scripts/content_contract.py conformance [--json] [kind ...]

C2 provides the conformance subcommand; C1 will add ``describe-schema``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.dnd2024 import Dnd2024Runtime  # noqa: E402,F401 - triggers registration
from src.rulesets.dnd2024.content.conformance import run_conformance  # noqa: E402

FIXTURES_DIR = ROOT / "tests" / "fixtures" / "content_contract"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="D&D content pack contract tooling (conformance).",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    conformance = commands.add_parser(
        "conformance", help="Run contract conformance fixtures.",
    )
    conformance.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Print the conformance report as JSON.",
    )
    conformance.add_argument(
        "kinds", nargs="*", help="Optional kind filter (default: all fixtures).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command != "conformance":  # pragma: no cover - argparse enforces choices
        return 2
    try:
        report = run_conformance(FIXTURES_DIR, args.kinds or None)
    except ValueError as exc:
        print(f"conformance error: {exc}", file=sys.stderr)
        return 1
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        status = "OK" if report["ok"] else "FAILED"
        print(f"[{status}] conformance: {report['passed']}/{report['total']} passed")
        for item in report["failed"]:
            print(
                f"  failed: {item['kind']}/{item['name']}: "
                f"expected {item['expected']}, actual {item['actual']}"
            )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
