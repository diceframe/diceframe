"""Thin entry point for the deterministic adventure-module importer CLI.

Usage (from the repository root or anywhere)::

    python scripts/df_import.py extract source.pdf --out E:/imports/my-module
    python scripts/df_import.py plan-check E:/imports/my-module/plan.json
    python scripts/df_import.py build E:/imports/my-module/plan.json --out E:/imports/my-module/build/<plugin_id>
    python scripts/df_import.py doctor E:/imports/my-module
    python scripts/df_import.py package E:/imports/my-module/build/<plugin_id> --out E:/imports/my-module/dist
    python scripts/df_import.py report E:/imports/my-module
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.df_import.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
