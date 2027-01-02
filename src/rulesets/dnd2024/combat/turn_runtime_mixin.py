"""Runtime mixin implementing DecisionTurnControlRuntime for D&D 2024 (B04)."""

from __future__ import annotations

from typing import Any

from src.engine import turn_control as generic_tc
from src.rulesets.dnd2024.combat import outcome_receipt, turn_control as bridge


class DecisionTurnRuntimeMixin:
    """Server-authoritative turn-control bridge methods on Dnd2024Runtime."""

    def _decision_combat_engine(self, instance: Any) -> Any:
        locale = str(getattr(instance, "language", "") or "")
        return self._combat_engine(instance, locale=locale)  # type: ignore[attr-defined]

    def turn_control_context(
        self, instance: Any, viewer_id: str, viewer_is_gm: bool,
    ) -> dict[str, Any]:
        del viewer_id
        engine = self._decision_combat_engine(instance)
        authorized = viewer_is_gm is True
        ctx = outcome_receipt.controlled_context_view(
            instance, engine, viewer_is_authorized=authorized,
        )
        ctx["legal_choices_scope"] = outcome_receipt.LEGAL_CHOICES_SCOPE
        ctx["latest_receipt"] = ctx.get("outcome_receipt") if authorized else None
        if authorized:
            scope = bridge.encounter_scope_id(instance)
            ctx["configured"] = bool(
                scope and generic_tc.read_entry(instance, scope) is not None,
            )
            ctx["legal_choice_types"] = (
                sorted({
                    str(choice.get("type") or "")
                    for choice in bridge.legal_turn_choices(instance, engine)
                    if choice.get("type")
                })
                if ctx.get("can_control") else []
            )
        return ctx

    def apply_turn_control_action(
        self, instance: Any, action: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        engine = self._decision_combat_engine(instance)
        return bridge.apply_control_action(instance, engine, action, payload or {})

    def should_route_turn_intent(
        self, instance: Any, intent: dict[str, Any], requester_is_gm: bool,
    ) -> bool:
        engine = self._decision_combat_engine(instance)
        return bridge.should_route_intent(instance, engine, intent, requester_is_gm)

    def turn_decision_preparer(self, instance: Any) -> Any:
        engine = self._decision_combat_engine(instance)
        return bridge.make_turn_decision_preparer(
            engine,
            viewer_is_authorized=True,
            receipt_rebuilder=outcome_receipt.receipt_for_ref,
        )
