"""Feature-declaration errors.

单独一个文件是为了打断一条真实的环：声明解析需要抛这个错误，而 `models`
又要 import 解析器。放在 `models` 里就只能靠函数内 import 隐藏环——那让下一个
读的人看不见它，而不是消除它。

`models` 仍然 re-export 它，所以 `from ...features.models import ClassFeatureError`
的既有调用点不受影响。
"""

from __future__ import annotations


class ClassFeatureError(ValueError):
    """Raised when a class feature catalog cannot be used authoritatively."""
