"""Error type shared by the pure-leaf monster ability contract."""

from __future__ import annotations


class AbilityRuleError(ValueError):
    """A stat-block ``ability_rules`` row violates the closed contract."""
