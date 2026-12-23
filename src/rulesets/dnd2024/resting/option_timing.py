"""When each declared rest option is legal, before any character state is read.

The generic rest service forwards only the option names the runtime declares;
this module is the runtime's own gate for options that are legal on one kind
of rest only (or whose outer shape is part of the wire contract).  It reads
the request, never the character.  Option-specific rules that need the sheet
stay in the rest engine.
"""

from __future__ import annotations

from typing import Any


def check_rest_option_timing(rest: str, options: dict[str, Any]) -> None:
    """Reject an option on the wrong rest kind or with the wrong outer shape."""

    if "attunement" in options and rest != "short":
        raise ValueError("attunement changes are only valid during a short rest")
    if "prepared_spells" in options and rest not in {"long", "short"}:
        # 两种休息都可以换准备，但预算不同：长休按职业策略，短休按特性
        # 声明（Memorize Spell）。时机不在这里按休息种类拒绝，引擎按预算判。
        raise ValueError("prepared spells can only be changed during a rest")
    if "land_terrain" in options and rest != "long":
        raise ValueError("land_terrain is only valid for a long rest")
    if "free_cast" in options and rest != "long":
        raise ValueError("free_cast is only valid for a long rest")
    if "species_cantrips" in options:
        if rest != "long":
            raise ValueError("species cantrips are only replaced on a long rest")
        if not isinstance(options["species_cantrips"], dict):
            raise ValueError("species_cantrips must be an object keyed by rule id")
    if "recovery" in options and rest != "short":
        raise ValueError("recovery is only valid for a short rest")
    # Hunter 的两组选项在短休与长休都可以替换（SRD 原文 "Whenever you finish
    # a Short or Long Rest"），所以这里只校验形状，不按休息种类拒绝。
    if "hunter_options" in options and not isinstance(options["hunter_options"], dict):
        raise ValueError("hunter_options must be an object keyed by feature id")
    if "wild_shape_forms" in options:
        if rest != "long":
            raise ValueError("wild shape forms are only replaced on a long rest")
        if not isinstance(options["wild_shape_forms"], dict):
            raise ValueError("wild_shape_forms must be an object")
