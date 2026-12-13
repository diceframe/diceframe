"""What a diagonal step costs, as arithmetic and nothing else.

Three readings of "one square" live here:

``flat``
    every step is one cell — the 2024 square-grid rule, and the default.
``alternating``
    a turn's first diagonal costs one cell, the second two, the third one again
    (the 5e DMG variant, inherited from 3.5e).
``steep``
    every diagonal is two cells, whatever order it falls in.  Named ``steep``
    rather than ``double`` because "double" in this game is read as Dash, and
    an option value is a stored contract: renaming it later means handling old
    saves.

The parity is the *turn's*, not the move's: a turn's movement may arrive as two
intents, and splitting "one diagonal" into 1 + 1 must still cost 5 + 10.  The
caller owns that count (``economy.diagonal_steps``); this module is handed how
many diagonals were already taken.

Why this is a module of its own: ``spatial.py`` prices the AI's step-by-step
walk and must stay a leaf (it imports nothing from the combat package), while
the rules table that chooses the mode lives elsewhere.  A pure function is the
only shape both can share without a cycle.
"""

from __future__ import annotations

FLAT = "flat"
ALTERNATING = "alternating"
STEEP = "steep"

MODES = (FLAT, ALTERNATING, STEEP)


def step_extra_cells(mode: str, taken: int) -> int:
    """Extra cells the diagonal step after ``taken`` diagonals costs.

    ``taken`` is how many diagonals the actor has already crossed this turn, so
    ``taken == 0`` is the turn's first diagonal.  An unknown mode prices as
    ``flat``: the read path already degraded a value this build does not accept,
    and a second fallback here keeps a hand-edited state from turning into a
    different game.
    """

    if mode == STEEP:
        return 1
    if mode == ALTERNATING:
        # ``taken`` counts diagonals already crossed, so after an odd number the
        # step being priced is the turn's even-numbered one and costs double.
        return 1 if taken % 2 else 0
    return 0


def extra_cells(mode: str, steps: int, taken: int = 0) -> int:
    """Extra cells a run of ``steps`` diagonals owes, starting after ``taken``."""

    if steps <= 0:
        return 0
    return sum(step_extra_cells(mode, taken + index) for index in range(steps))
