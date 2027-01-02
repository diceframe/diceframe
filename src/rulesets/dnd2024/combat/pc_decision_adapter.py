"""PC-seat decision adapter (A06): wraps existing PC automation, never rewrites it.

``PcDecisionAdapter`` adapts an existing ``Dnd2024CombatEngine`` and one
AI-hosted player seat into the common ``DecisionControllerSubject`` contract:

- principal: ``ai-player-proxy:<uid>`` in domain ``player_seat`` with the
  single permission ``decide:seat`` -- it is NOT a sub-role of an AIGM and
  never shares an encounter enemy controller's principal or auto-mode config.
- knowledge: only the table-visible seat perception produced by
  ``hosted_intent_context`` (own sheet status, coarse health bands for others,
  known targets, public battlefield).  It never reads GM context builders,
  GM-only lore, other players' private notes or hidden enemy HP.
- choices: ``hosted_intent_choices`` candidates that were already validated by
  the ruleset engine.  Submission resolves the server's copy by ``choice_id``
  through ``engine.resolve_intent`` and never accepts caller mechanics fields.
- takeover: ``human_takeover`` delegates to ``player_control.set_control`` for
  this seat only; the seat's ``control.revision`` bump is part of the context
  fence, so an in-flight plan for this seat dies without affecting any other
  PC seat or encounter controller.

This module does not migrate the live PC hosted loop (that is E02); it defines
and proves the PC adapter contract on the real engine and seat records.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.engine.decision_principal import (
    build_context,
    candidate_choice_digests,
    make_principal,
    submit_validated_choice,
)
from src.engine.modules.ai_seats import configuration_token
from src.engine.player_control import get_control, is_ai_controlled, set_control
from src.rulesets.dnd2024.combat.hosted_choices import (
    hosted_intent_choices,
    hosted_intent_context,
)
from src.engine.decision_control import DecisionContractError

PC_SEAT_DOMAIN = "player_seat"
PC_KNOWLEDGE_SCOPE = "seat_perception"

_PUBLIC_CHOICE_FIELDS: tuple[str, ...] = (
    "type", "actor_id", "target_id", "target_ids", "weapon_ref", "attack_id",
    "spell_ref", "slot_level", "distance", "capability_id",
    "direction_deg", "area_origin", "target_cell",
)


class PcDecisionAdapter:
    """Public decision-contract adapter for one AI-hosted PC seat."""

    def __init__(self, engine: Any, seat_uid: str) -> None:
        self.engine = engine
        self.seat_uid = str(seat_uid)
        self.actor_ref = f"player:{self.seat_uid}"
        self.principal = make_principal(
            principal_id=f"ai-player-proxy:{self.seat_uid}",
            domain=PC_SEAT_DOMAIN,
            subject_id=self.seat_uid,
            permissions=("decide:seat",),
        )

    def controls_actor(self, instance: Any, actor_ref: str) -> bool:
        players = getattr(instance, "players", None) or {}
        return actor_ref == self.actor_ref and self.seat_uid in players

    def _require_actor(self, instance: Any, actor_ref: str) -> None:
        if not self.controls_actor(instance, actor_ref):
            raise DecisionContractError("actor_domain_violation")

    def _config_token(self, instance: Any, extra: str) -> str:
        token = configuration_token(instance, self.seat_uid)
        pair = list(token) if token is not None else [-1, -1]
        return f"{extra}:{pair[0]}:{pair[1]}"

    def context_view(
        self, instance: Any, actor_ref: str, *,
        controller_epoch: int = 1, config_fingerprint: str = "",
    ) -> dict[str, Any]:
        self._require_actor(instance, actor_ref)
        facts = hosted_intent_context(self.engine, instance, self.seat_uid)
        seat_rev = int(get_control(instance, self.seat_uid)["revision"])
        version = int(self.engine.read_state(instance).get("version", 0))
        context = build_context(
            principal=self.principal,
            actor_ref=actor_ref,
            knowledge_scope=PC_KNOWLEDGE_SCOPE,
            run_id=str(instance.run_id),
            combat_revision=version,
            controller_epoch=controller_epoch,
            config_fingerprint=self._config_token(instance, config_fingerprint),
            seat_control_revision=seat_rev,
            facts=facts,
        )
        digests, set_digest = candidate_choice_digests(
            self._candidates(instance, actor_ref),
        )
        context["choice_digests"] = digests
        context["choice_set_digest"] = set_digest
        return context

    def _candidates(
        self, instance: Any, actor_ref: str,
    ) -> list[tuple[str, dict[str, Any]]]:
        self._require_actor(instance, actor_ref)
        if not is_ai_controlled(instance, self.seat_uid):
            return []
        rows = hosted_intent_choices(self.engine, instance, self.seat_uid)
        return [(f"c{index}", row) for index, row in enumerate(rows)]

    def choices(
        self, instance: Any, actor_ref: str,
    ) -> list[dict[str, Any]]:
        return [
            {
                "choice_id": choice_id,
                **{key: row[key] for key in _PUBLIC_CHOICE_FIELDS if key in row},
            }
            for choice_id, row in self._candidates(instance, actor_ref)
        ]

    def submit_choice(
        self, instance: Any, actor_ref: str, *,
        context: Mapping[str, Any], choice_id: str,
        controller_epoch: int = 1, config_fingerprint: str = "", rng: Any,
    ) -> dict[str, Any]:
        candidates = self._candidates(instance, actor_ref)
        return submit_validated_choice(
            instance=instance, adapter=self, actor_ref=actor_ref,
            context=context, choice_id=choice_id,
            controller_epoch=controller_epoch,
            config_fingerprint=config_fingerprint,
            candidates=candidates,
            resolve_intent=lambda intent: self.engine.resolve_intent(
                instance, intent, rng,
            ),
        )

    def human_takeover(self, instance: Any) -> dict[str, Any]:
        """Hand this one seat back to its human player via the sole writer."""

        self._require_actor(instance, self.actor_ref)
        return set_control(instance, self.seat_uid, "human")
