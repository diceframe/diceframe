"""Deterministic ``df-import`` toolchain for adventure module import.

The CLI turns one authored ``plan.json`` (plus optional source extraction
output) into a self-contained ``content-pack`` plugin directory, validates it
with the real product code paths (``doctor``), packages it as ``.dfplugin`` and
writes a zero-spoiler report for the player.

No model calls and no network access happen here; content judgment belongs to
the external author agent, while everything mechanical stays deterministic.
"""

__all__ = ["__version__"]

__version__ = "0.1.0"
