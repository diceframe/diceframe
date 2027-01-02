"""Pure area-facts predicates shared by targeting, settlement and view."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def takes_chosen_targets(effect: Mapping[str, Any]) -> bool:
    """Whether an area spell keeps only the creatures the caster names.

    ``subject: chosen`` (sleep's "of your choice") is the one area that is both
    bounded by geometry *and* still names its victims.  The client cannot infer
    this from the shape, and guessing either way is wrong: require targets and
    fireball has to be aimed at a creature, which is exactly the placement this
    panel is meant to remove; drop the requirement and nobody is ever named for
    sleep, so the save covers an empty set.

    Two narrowings that matter:

    - only the settlements that fire **at cast time** count.  A
      ``holder_turn_start: chosen`` rule is the holder's own turn, not a name the
      caster gives now, and asking for it at cast time would be a prompt with no
      effect.
    - ``designated`` needs a name too (``settlement_declarations.declared_subjects`` reads
      ``zone.target_id`` for it), so it is the same question as ``chosen``.

    Lives here because two callers ask it for opposite reasons: the view projects
    it so a card can require a name, and the automatic ladder skips these spells
    because their placement is not a degree of freedom -- the anchor *is* the
    name.  A second copy would let the AI and the panel disagree about which
    spells those are.
    """

    settlements = effect.get("settlements")
    if not isinstance(settlements, list):
        return False
    return any(
        isinstance(rule, Mapping)
        and str(rule.get("at") or "on_create") == "on_create"
        and str(rule.get("subject") or "") in {"chosen", "designated"}
        for rule in settlements
    )


def anchored_on_target(area: Mapping[str, Any]) -> bool:
    """这块区域的源点是"第一个被点名的生物"，还是施法者自己。

    三种情况源点都在施法者身上，但**理由不同**，所以判据也不同：

    * ``origin_mode: face`` —— 源点在形状的面上，而那个面贴着你（立方
      "originating from you"）；
    * ``origin_mode: self`` —— 显式声明"以你为心"（例如以自身为中心的球）；
    * ``cone`` / ``line`` —— 规则里这两种形状的源点**定义**就在施法者身上
      （"a 15-foot Cone originating from you"、"a line emanating from you"），
      所以不看 ``origin_mode``，也不需要数据记得写它。

    其余形状在**没有落点**时回落到 ``picked[0]``（GEO1-D4 保留的旧行为：
    点一只怪就把球放在它脚下，现网客户端就是这么施法的）。

    这个判据有两个消费者：`_anchor_actor` 拿它决定原点，`view` 拿它投影成
    `area_anchor` 让卡片说出"没有落点时区域落在谁身上"。分成两份写就一定会
    分叉——新增一种以自身为源的形状时，第二份会先漏。
    """

    if str(area.get("origin_mode") or "center") in {"face", "self"}:
        return False
    return str(area.get("shape") or "") not in {"cone", "line"}


def spares_caster(area: Mapping[str, Any]) -> bool:
    """Whether this area's settlements can never reach its own caster.

    Only ``subject: others`` excludes the caster by construction. ``all``
    reaches whoever is inside, and ``chosen`` / ``designated`` reach an actor
    the caster names -- neither is a promise about the caster. This is the one
    question that decides whether aiming a shape whose apex is the caster
    forward is self-harm, so it is answered where the subject filter lives.
    """

    rules = area.get("settlements")
    if not isinstance(rules, (list, tuple)) or not rules:
        return False
    return all(
        isinstance(rule, Mapping) and str(rule.get("subject") or "all") == "others"
        for rule in rules
    )
