"""Budget gate at ``combat.start``: the last place a roster can be refused.

The gate is deliberately narrow. It asks one question -- does this roster trip a
hard guard from the SRD budget table -- and answers it with the same
``verdict_of`` the auditor and the sampler use. It does **not** ask whether the
fight is pleasant, well composed, or on-tier: a GM who wants an unfair fight is
allowed to have one; what is not allowed is a fight that is several times the
party's whole budget, or one creature far past the party's reach, arriving by
accident from a model or a mislabelled preset.

Two asymmetries are intentional:

* **Presets are not gated.** A designer wrote that encounter into an adventure;
  refusing it at runtime would strand the party mid-story, and a wrong preset is
  a data bug for ``scripts/audit_encounters.py`` to report, not a locked door.
* **An unpriced roster is not a pass.** When a creature cannot be priced the
  gate has no verdict, and AI-authored encounters -- the path we control -- must
  supply a CR, so they are refused. Hand-written sandbox stat blocks may omit
  it, because there the GM is the price and blocking them would break every
  existing free-play table.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..encounters import EncounterBudgetError, EncounterPricing
from .primitives import CombatIntentError


class CombatValidationEncounterMixin:
    """Budget guard for ``combat.start`` and the AI temporary-encounter path."""

    __slots__ = ()

    if TYPE_CHECKING:
        # 引擎（而非本 mixin）持有内容包；这里只声明依赖，不复制状态。
        bundle: Any

    def _encounter_pricing(self, instance: Any) -> EncounterPricing:
        # 预算表缺失或损坏时**拒绝**，而不是静默放行：安全网不在，就不该开一场
        # 没人算过价的战斗。代价是内容包必须声明预算——这是刻意的。
        try:
            return EncounterPricing.for_instance(instance, self.bundle)
        except EncounterBudgetError as exc:
            raise CombatIntentError(
                f"encounter budget is unavailable: {exc}"
            ) from None

    def _validate_encounter_budget(
        self, instance: Any, enemies: Any, *, requires_pricing: bool,
    ) -> None:
        """Price an explicit roster; callers pass the data, not the intent.

        Reading intent keys here would add this module to the combat
        ``intent_switch`` debt for two fields it does not own -- the intent
        validator already reads both, and duplicating that read is how the two
        copies drift.
        """

        if not isinstance(enemies, list) or not enemies:
            return
        try:
            result = self._encounter_pricing(instance).price(enemies)
        except EncounterBudgetError as exc:
            # 定价层自己的拒绝（空队伍、非法的 roster 形状）也是一句"不能开"，
            # 不能以裸异常穿出 intent 校验——那不是引擎错误，是输入不合格。
            raise CombatIntentError(str(exc)) from None
        if result.unpriced:
            if requires_pricing:
                # AI 生成的遭遇必须能定价：模型给了 stat block 却没给 CR，
                # 说明这场遭遇没法用预算验证，宁可拒绝重来。
                raise CombatIntentError(
                    "temporary encounter creatures need a challenge rating: "
                    + ", ".join(result.unpriced)
                )
            return
        if result.blocked:
            raise CombatIntentError("; ".join(result.reasons))

    def _validate_temporary_encounter_enemies(self, instance: Any, enemies: Any) -> None:
        # 边界属于遭遇规则（``encounters.temporary``），不属于 director：
        # combat 不能反向依赖 director，否则与 director→combat 构成环。
        from ..encounters.temporary import validate_final_temporary_enemies

        # 定价对象在 try 外解析：预算不可用时的错误已经是一条 CombatIntentError，
        # 不该被下面的 ValueError 分支重新包一遍。
        pricing = self._encounter_pricing(instance)
        try:
            validate_final_temporary_enemies(pricing, enemies)
        except ValueError as exc:
            raise CombatIntentError(str(exc)) from None
