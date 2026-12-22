"""Pure-leaf monster ability rules for D&D 2024 stat blocks.

The package depends only on the standard library and its own modules: effect
vocabulary, stat-block text rules and target resolvers are injected by callers,
so ``combat`` / ``content`` may depend on ``abilities`` but never the reverse.
"""

from __future__ import annotations
