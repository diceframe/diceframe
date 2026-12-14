"""The one error type item declarations raise.

单独一个叶子模块，只因为它是**依赖图上的公共汇点**：``activation``（声明与
形状校验）、``activation_spells``（法术清单）、以及 ``items/__init__`` 的再导出
都要用它。放在 ``activation`` 里会让 ``activation_spells`` 反过来 import
``activation``，而 ``activation`` 已经在 ``combat.catalog`` 的循环里——多一条
反向边就会把新模块拉进那个 SCC，shrink-only 的 allowlist 当场判红（实测）。
"""

from __future__ import annotations


class ItemActivationError(ValueError):
    """Raised when an item activation declaration cannot be used."""
