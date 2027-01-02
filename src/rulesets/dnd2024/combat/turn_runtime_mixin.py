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

    def decision_choices(self, instance: Any, decision_ref: str) -> dict[str, Any]:
        from src.engine.modules import ruleset_runtime

        engine = self._decision_combat_engine(instance)
        state = ruleset_runtime.read_state(instance)
        combat = state.get("combat") or {}
        try:
            current_actor = str(engine._current_actor(combat))
        except Exception:
            current_actor = ""
        if not current_actor:
            return {
                "decision_ref": decision_ref, "actor": "", "catalog_id": "",
                "digest": "", "count": 0, "groups": {}, "items": [],
            }
        version = int(state.get("version", 0) or 0)
        catalog = bridge._catalog(instance, engine, current_actor, version)
        return {
            "decision_ref": decision_ref,
            "actor": current_actor,
            "catalog_id": str(catalog["id"]),
            "digest": str(catalog["digest"]),
            "count": int(catalog["count"]),
            "groups": {
                str(name): dict(value)
                for name, value in (catalog.get("groups") or {}).items()
            },
            "items": [
                {
                    "choice_id": item["choice_id"],
                    "intent_digest": item["intent_digest"],
                    "group": item["group"],
                    "intent": dict(item["intent"]),
                }
                for item in catalog["items"]
            ],
        }

    def decision_choice_intent(
        self, instance: Any, decision_ref: str, choice_id: str,
    ) -> dict[str, Any] | None:
        choices = self.decision_choices(instance, decision_ref)
        for item in choices.get("items") or []:
            if str(item.get("choice_id") or "") == str(choice_id):
                return dict(item.get("intent") or {})
        return None

    def decision_context(
        self, instance: Any, decision_ref: str, viewer_ref: str,
        *, authoritative: bool = False,
    ) -> dict[str, Any]:
        from src.rulesets.dnd2024.combat.decision_context import decision_context_bundle

        engine = self._decision_combat_engine(instance)
        return decision_context_bundle(
            engine, instance, decision_ref, viewer_ref,
            authoritative=authoritative,
        )
