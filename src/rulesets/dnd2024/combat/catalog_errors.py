"""Catalog error shared by the catalog and the declarators beside it.

``catalog.py`` sits at the size ratchet line; validators that would otherwise
grow it live in their own modules and still have to raise the one error the
catalog's callers catch.  A leaf module is what lets both sides name the same
class without importing the catalog back.
"""

from __future__ import annotations


class CombatCatalogError(ValueError):
    """Raised when compact combat data cannot be used authoritatively."""
