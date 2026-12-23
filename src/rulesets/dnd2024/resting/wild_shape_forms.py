"""Long-rest replacement of one known Wild Shape form."""

from __future__ import annotations

from typing import Any, Mapping

from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.forms import (
    KnownFormsError,
    bootstrap_known_forms,
    replace_one,
)

from .rituals import RestError


def plan_wild_shape_forms(
    bundle: LoadedRulesetBundle,
    character: Mapping[str, Any],
    request: Any,
    class_id: str,
    level: int,
) -> list[str] | None:
    """The Long Rest form-replacement plan; no request keeps the list."""

    if request is None:
        return None
    if class_id != "druid":
        raise RestError("only a druid can replace known forms")
    if not isinstance(request, Mapping):
        raise RestError("wild_shape_forms must be an object")
    old_ref = str(request.get("old_form_ref") or "")
    new_ref = str(request.get("new_form_ref") or "")
    entries = [
        entry for catalog in bundle.list("monster_catalog")
        for entry in catalog.get("entries") or []
    ]
    known = [
        str(item) for item in (
            (character.get("forms") or {}).get("known", {}).get("wild_shape") or []
        )
    ]
    if not known:
        # 旧存档没有已知列表：战斗校验按推荐形态兜底，长休必须给出同一个答案。
        # 否则这些角色在战斗里"会"的形态，到长休却一个都不认识，永远换不了。
        known = bootstrap_known_forms(entries, level)
    try:
        return replace_one(known, old_ref, new_ref, level, entries)
    except KnownFormsError as exc:
        raise RestError(str(exc)) from exc
