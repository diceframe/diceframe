"""Parsers for the array-shaped feature declarations.

`params` 收标量，`check_modifiers` / `effect_items` 收对象数组。后两者的校验
规则不同（一个要求必填键，一个只查形状），所以各自一个函数，而不是一个
"按 kind 分派"的万能解析器。

放在这里而不是 `models`：`models` 已经 1500 行，而这两个函数不依赖它的任何
数据类。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .errors import ClassFeatureError


def parse_effect_items(feature_id: str, raw: Any) -> tuple[dict[str, Any], ...]:
    """A feature's declared effects, structurally checked here.

    Only "is an array of objects" is enforced at this layer; the closed field
    sets live in `combat.effect_items` and are validated at load time by the
    runtime.  Splitting it this way keeps `features` free of a `combat`
    dependency — the alternative (a function-local import) hides a cycle
    rather than removing it.
    """

    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ClassFeatureError(f"{feature_id}.effect_items must be an array")
    parsed: list[dict[str, Any]] = []
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ClassFeatureError(
                f"{feature_id}.effect_items[{index}] must be an object"
            )
        parsed.append(entry)
    return tuple(parsed)


def find_effect_items(
    definitions: Iterable[Any], feature_id: str, owner: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """The `effect_items` of the owned definition that matches.

    Empty means "this feature does not declare its effects (yet)"; the caller
    then keeps its own construction.
    """

    wanted = str(feature_id)
    for definition in definitions:
        if definition.id != wanted:
            continue
        if owner is not None and definition.owner != owner:
            continue
        return definition.effect_items
    return ()


__all__ = ["find_effect_items", "parse_effect_items"]
