"""A06: two principals share one public contract without sharing control domains.

``AIPlayerProxy`` (PC seat proxy, domain ``player_seat``) and the AIGM enemy
controller test subject (domain ``encounter_actor_domain``) run the *same*
conformance checks.  They have distinct principals, permissions and knowledge
views.  The existing PC implementation is not rewritten: ``PcDecisionAdapter``
wraps the already-validated ``hosted_intent_choices`` / ``hosted_intent_context``
and ``player_control`` / authoritative ``resolve_intent`` entry points.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from src.engine import decision_control as dc
from src.engine import player_control
from src.engine.decision_principal import (
    DecisionControllerSubject,
    build_context,
    fence_mismatches,
    make_principal,
    submit_validated_choice,
)
from src.engine.game_instance import GameState
from src.engine.modules import ai_seats as ai_seat_module
from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control
from src.rulesets.dnd2024.combat.hosted_choices import hosted_intent_choices
from src.rulesets.dnd2024.combat.pc_decision_adapter import PcDecisionAdapter
from tests.test_ai_player_combat import (
    SequenceRng,
    _character,
    _setup,
    _set_turn,
    _start,
)

GM_SECRET = "GM-SECRET-A06"
OTHER_SEAT_SECRET = "OTHER-SEAT-SECRET-A06"
AIGM_DOMAIN = "encounter_actor_domain"


def _public_choices(candidates: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    fields = (
        "type", "actor_id", "target_id", "target_ids", "weapon_ref",
        "attack_id", "spell_ref", "slot_level", "distance", "capability_id",
        "direction_deg", "area_origin",
    )
    return [
        {"choice_id": choice_id, **{k: row[k] for k in fields if k in row}}
        for choice_id, row in candidates
    ]


class EnemyAigmTestSubject:
    """AIGM test controller for encounter actors; never a player-seat controller."""

    def __init__(self, engine: Any, *, enemy_actor_id: str = "enemy:goblin-1"):
        self.engine = engine
        self.enemy_actor_id = enemy_actor_id
        self.principal = make_principal(
            principal_id="aigm:gm",
            domain=AIGM_DOMAIN,
            subject_id="gm",
            permissions=("decide:encounter_actor",),
        )

    def _seat_refs(self, instance: Any) -> set[str]:
        return {f"player:{uid}" for uid in (getattr(instance, "players", {}) or {})}

    def controls_actor(self, instance: Any, actor_ref: str) -> bool:
        combat = ruleset_runtime.state(instance).get("combat", {})
        initiative = set(combat.get("initiative") or [])
        return actor_ref in initiative and actor_ref not in self._seat_refs(instance)

    def _require_actor(self, instance: Any, actor_ref: str) -> None:
        if not self.controls_actor(instance, actor_ref):
            raise dc.DecisionContractError("actor_domain_violation")

    def context_view(
        self, instance: Any, actor_ref: str, *,
        controller_epoch: int = 1, config_fingerprint: str = "",
    ) -> dict[str, Any]:
        self._require_actor(instance, actor_ref)
        combat_view = self.engine.gameplay_view(
            instance, viewer_id=self.principal.subject_id, viewer_is_gm=False,
        )["combat"]
        battlefield = {
            key: combat_view.get(key)
            for key in ("status", "round", "current_actor_id")
        }
        positions = {
            str(row["actor_id"]): row.get("position")
            for row in (combat_view.get("actors") or [])
            if isinstance(row, dict) and row.get("actor_id")
        }
        return build_context(
            principal=self.principal,
            actor_ref=actor_ref,
            knowledge_scope="encounter_observed",
            run_id=str(instance.run_id),
            combat_revision=int(self.engine.read_state(instance).get("version", 0)),
            controller_epoch=controller_epoch,
            config_fingerprint=f"aigm:{config_fingerprint}",
            seat_control_revision=None,
            facts={
                "battlefield": battlefield,
                "positions": positions,
                "options": self.choices(instance, actor_ref),
            },
        )

    def _candidates(
        self, instance: Any, actor_ref: str,
    ) -> list[tuple[str, dict[str, Any]]]:
        self._require_actor(instance, actor_ref)
        gm_uid = str(instance.gm_uid)
        version = int(self.engine.read_state(instance).get("version", 0))
        base = {
            "actor_id": actor_ref, "expected_version": version,
            "submitted_by": gm_uid,
        }
        raw: list[dict[str, Any]] = []
        for action in self.engine.available_intents(instance, gm_uid):
            if action.get("actor_id", actor_ref) != actor_ref:
                continue
            kind = action.get("type")
            if kind == "attack":
                for weapon in action.get("weapons", []):
                    for target in action.get("targets", []):
                        if weapon.get("weapon_ref"):
                            raw.append({
                                **base, "type": "attack",
                                "weapon_ref": weapon["weapon_ref"],
                                "target_id": target["actor_id"],
                            })
                        elif weapon.get("id"):
                            raw.append({
                                **base, "type": "attack",
                                "attack_id": str(weapon["id"]),
                                "target_id": target["actor_id"],
                            })
            elif kind in {"end_turn", "dodge", "disengage", "dash", "hide"}:
                raw.append({**base, "type": kind})
        out: list[tuple[str, dict[str, Any]]] = []
        seen: set[str] = set()
        for index, candidate in enumerate(raw[:32]):
            key = json.dumps(candidate, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            intent = {**candidate, "intent_id": f"a06-aigm-{version}-{index}"}
            if self.engine.validate_intent(instance, intent).get("ok") is True:
                out.append((f"c{len(out)}", intent))
        return out

    def choices(self, instance: Any, actor_ref: str) -> list[dict[str, Any]]:
        return _public_choices(self._candidates(instance, actor_ref))

    def submit_choice(
        self, instance: Any, actor_ref: str, *,
        context: dict[str, Any], choice_id: str, controller_epoch: int = 1,
        config_fingerprint: str = "", rng: Any,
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


def _table():
    runtime, engine, inst = _setup()
    inst.state = GameState.ACTIVE_ACTION
    extra = _character(runtime, "stalwart_guardian", "Bryn")
    inst.players["ai2"] = {"character_name": "Bryn", "character_sheet": extra}
    set_control(inst, "ai2", "ai")
    _start(engine, inst, rolls=[18, 15, 12, 1], enemy_hp=60)
    inst.players["gm"]["character_sheet"]["private_note"] = OTHER_SEAT_SECRET
    inst.npcs["hidden"] = {"secret": GM_SECRET}
    return engine, inst


def _subject(kind: str):
    engine, inst = _table()
    if kind == "pc_proxy":
        subject = PcDecisionAdapter(engine, "ai1")
        own, foreign = "player:ai1", "enemy:goblin-1"
    elif kind == "aigm":
        subject = EnemyAigmTestSubject(engine)
        own, foreign = "enemy:goblin-1", "player:ai1"
    else:  # pragma: no cover
        raise AssertionError(kind)
    return SimpleNamespace(
        kind=kind, engine=engine, inst=inst, subject=subject,
        own=own, foreign=foreign,
    )


@pytest.mark.parametrize("kind", ["pc_proxy", "aigm"])
def test_same_public_contract_suite_runs_for_both_subjects(kind: str) -> None:
    case = _subject(kind)
    subject, inst, engine = case.subject, case.inst, case.engine
    assert isinstance(subject, DecisionControllerSubject)

    other = _subject("aigm" if kind == "pc_proxy" else "pc_proxy").subject
    assert subject.principal != other.principal
    assert subject.principal.principal_id != other.principal.principal_id
    assert subject.principal.domain != other.principal.domain
    assert set(subject.principal.permissions) != set(other.principal.permissions)

    _set_turn(engine, inst, case.own)
    context = subject.context_view(inst, case.own)
    assert context["actor_ref"] == case.own
    assert context["principal_id"] == subject.principal.principal_id
    assert context["domain"] == subject.principal.domain
    assert context["facts"]
    blob = json.dumps(context, ensure_ascii=False)
    assert GM_SECRET not in blob and OTHER_SEAT_SECRET not in blob

    choices = subject.choices(inst, case.own)
    assert choices, "subject must have server-validated choices on its own turn"
    ids = [row["choice_id"] for row in choices]
    assert len(ids) == len(set(ids))
    assert all("submitted_by" not in row or row["submitted_by"] != "forged" for row in choices)

    chosen = next(
        (row["choice_id"] for row in choices if row["type"] != "end_turn"),
        choices[0]["choice_id"],
    )
    before_version = int(engine.read_state(inst)["version"])
    resolved = subject.submit_choice(
        inst, case.own, context=context, choice_id=chosen,
        rng=SequenceRng([5] * 40),
    )
    assert resolved["ok"] is True, resolved.get("error")
    applied = engine.apply_batch(inst, resolved["event_batch"])
    assert applied["applied"] is True
    assert int(engine.read_state(inst)["version"]) > before_version

    # Model-supplied mechanics fields are never part of the submission API:
    # only a listed choice_id is accepted, and unknown ids fail closed.
    with pytest.raises(dc.DecisionContractError) as exc:
        subject.submit_choice(
            inst, case.own, context=context, choice_id="forged-choice",
            rng=SequenceRng([20] * 10),
        )
    assert exc.value.code in {"invalid_choice_id", "stale_revision", "session_not_committing"}
    with pytest.raises(TypeError):
        subject.submit_choice(  # type: ignore[call-arg]
            inst, case.own, context=context, choice_id=chosen,
            damage="999d6", rng=SequenceRng([1]),
        )


@pytest.mark.parametrize("kind", ["pc_proxy", "aigm"])
def test_conformance_cross_domain_and_foreign_contexts_are_refused(kind: str) -> None:
    case = _subject(kind)
    subject, inst, engine = case.subject, case.inst, case.engine
    _set_turn(engine, inst, case.own)
    own_context = subject.context_view(inst, case.own)

    for bad_actor in (case.foreign, "player:gm", "player:ai2"):
        if subject.controls_actor(inst, bad_actor):
            continue
        with pytest.raises(dc.DecisionContractError) as e1:
            subject.context_view(inst, bad_actor)
        assert e1.value.code == "actor_domain_violation"
        with pytest.raises(dc.DecisionContractError) as e2:
            subject.choices(inst, bad_actor)
        assert e2.value.code == "actor_domain_violation"
        with pytest.raises(dc.DecisionContractError) as e3:
            subject.submit_choice(
                inst, bad_actor, context=own_context, choice_id="c0",
                rng=SequenceRng([10]),
            )
        assert e3.value.code in {"actor_domain_violation", "actor_context_mismatch"}

    # Another principal's context is never accepted for this principal.
    foreign_case = _subject("aigm" if kind == "pc_proxy" else "pc_proxy")
    _set_turn(foreign_case.engine, foreign_case.inst, foreign_case.own)
    foreign_ctx = foreign_case.subject.context_view(foreign_case.inst, foreign_case.own)
    with pytest.raises(dc.DecisionContractError) as exc:
        subject.submit_choice(
            inst, case.own, context=foreign_ctx, choice_id="c0",
            rng=SequenceRng([10]),
        )
    assert exc.value.code in {"principal_context_mismatch", "actor_context_mismatch"}


def test_pc_proxy_knowledge_view_hides_gm_private_and_exact_enemy_hp() -> None:
    case = _subject("pc_proxy")
    _set_turn(case.engine, case.inst, "player:ai1")
    ctx = case.subject.context_view(case.inst, "player:ai1")
    assert ctx["knowledge_scope"] == "seat_perception"
    facts = ctx["facts"]
    assert facts.get("SELF_STATUS"), "PC proxy sees its own status block"
    for other in facts.get("OTHERS") or []:
        assert "hp" not in other and "max_hp" not in other
        assert "private_note" not in other and "notes" not in other
    blob = json.dumps(facts, ensure_ascii=False)
    assert GM_SECRET not in blob and OTHER_SEAT_SECRET not in blob
    # AIGM has a different knowledge scope (observed battlefield), not the PC sheet view.
    _set_turn(case.engine, case.inst, "enemy:goblin-1")
    aigm_ctx = EnemyAigmTestSubject(case.engine).context_view(
        case.inst, "enemy:goblin-1",
    )
    assert aigm_ctx["knowledge_scope"] == "encounter_observed"
    assert aigm_ctx["knowledge_scope"] != ctx["knowledge_scope"]
    assert aigm_ctx["principal_id"] != ctx["principal_id"]
    assert "SELF_STATUS" not in aigm_ctx["facts"]


def test_pc_proxy_and_enemy_controller_domains_stay_separate() -> None:
    """A02 C7 / V04: PC proxy vs AIGM control domains never merge."""
    engine, inst = _table()
    pc = PcDecisionAdapter(engine, "ai1")
    aigm = EnemyAigmTestSubject(engine)

    # Raw rules authority: on ai1's turn the engine itself would accept a
    # gm_uid-submitted AI-PC intent (authority != control domain).
    _set_turn(engine, inst, "player:ai1")
    pc_raw = hosted_intent_choices(engine, inst, "ai1")
    assert pc_raw
    probe = dict(pc_raw[0], submitted_by="gm")
    assert engine.validate_intent(inst, probe).get("ok") is True

    # AIGM enemy controller cannot touch PC seats even with gm_uid authority.
    for pc_actor in ("player:ai1", "player:gm", "player:ai2"):
        assert aigm.controls_actor(inst, pc_actor) is False
        with pytest.raises(dc.DecisionContractError) as e1:
            aigm.context_view(inst, pc_actor)
        assert e1.value.code == "actor_domain_violation"
        with pytest.raises(dc.DecisionContractError) as e2:
            aigm.choices(inst, pc_actor)
        assert e2.value.code == "actor_domain_violation"
        with pytest.raises(dc.DecisionContractError) as e3:
            aigm.submit_choice(
                inst, pc_actor, context={"actor_ref": pc_actor}, choice_id="c0",
                rng=SequenceRng([20]),
            )
        assert e3.value.code in {"actor_domain_violation", "principal_context_mismatch"}

    # PC proxy cannot touch an enemy even on the enemy's own turn.
    _set_turn(engine, inst, "enemy:goblin-1")
    assert pc.controls_actor(inst, "enemy:goblin-1") is False
    with pytest.raises(dc.DecisionContractError) as e4:
        pc.context_view(inst, "enemy:goblin-1")
    assert e4.value.code == "actor_domain_violation"
    with pytest.raises(dc.DecisionContractError) as e5:
        pc.submit_choice(
            inst, "enemy:goblin-1", context={"actor_ref": "enemy:goblin-1"},
            choice_id="c0", rng=SequenceRng([20]),
        )
    assert e5.value.code in {"actor_domain_violation", "principal_context_mismatch"}

    # GM takeover of an enemy never rewrites PC seat control records.
    before_seats = {
        uid: dict(player_control.get_control(inst, uid))
        for uid in ("gm", "ai1", "ai2")
    }
    control = dc.new_control_state(encounter_id="enc-a06")
    taken = dc.takeover(control, actor_ref="enemy:goblin-1", mode="human")
    assert dc.effective_mode(taken, "enemy:goblin-1") == "human"
    for uid, snapshot in before_seats.items():
        assert player_control.get_control(inst, uid) == snapshot


def test_player_takeover_invalidates_only_that_pc_proposal() -> None:
    engine, inst = _table()
    _set_turn(engine, inst, "player:ai1")
    pc1, pc2 = PcDecisionAdapter(engine, "ai1"), PcDecisionAdapter(engine, "ai2")
    ctx1 = pc1.context_view(inst, "player:ai1")
    ctx2 = pc2.context_view(inst, "player:ai2")
    choice1 = pc1.choices(inst, "player:ai1")[0]["choice_id"]
    assert isinstance(ctx1["seat_control_revision"], int)
    assert isinstance(ctx2["seat_control_revision"], int)

    # Seat ai1 returns to its human player: only ai1's control revision bumps.
    pc1.human_takeover(inst)
    after_ai1 = player_control.get_control(inst, "ai1")
    assert after_ai1["mode"] == "human"
    assert after_ai1["revision"] > ctx1["seat_control_revision"]

    # Old context/plan for ai1 is rejected with seat_control_changed.
    with pytest.raises(dc.DecisionContractError) as exc:
        pc1.submit_choice(
            inst, "player:ai1", context=ctx1, choice_id=choice1,
            rng=SequenceRng([10] * 10),
        )
    assert exc.value.code == "seat_control_changed"
    assert fence_mismatches(ctx1, pc1.context_view(inst, "player:ai1")) == (
        "seat_control_changed",
    )

    # The other PC's context and its seat's control mode are untouched.
    assert fence_mismatches(ctx2, pc2.context_view(inst, "player:ai2")) == ()
    assert player_control.get_control(inst, "ai2")["mode"] == "ai"
    assert player_control.get_control(inst, "gm")["mode"] == "human"


def test_pc_config_and_party_changes_invalidate_own_plan() -> None:
    engine, inst = _table()
    _set_turn(engine, inst, "player:ai1")
    pc1, pc2 = PcDecisionAdapter(engine, "ai1"), PcDecisionAdapter(engine, "ai2")
    ctx1 = pc1.context_view(inst, "player:ai1")
    ctx2 = pc2.context_view(inst, "player:ai2")

    # Seed AI settings slot and change ai1's style through the real writer.
    from src.engine.module_state import set_module_state
    set_module_state(inst, "ai_seats", ai_seat_module.fresh())
    slot = ai_seat_module.settings_state(inst)
    ai_seat_module.update_settings(
        inst, {"style": "cautious"}, uid="ai1", expected_revision=slot["revision"],
    )
    assert "config_changed" in fence_mismatches(
        ctx1, pc1.context_view(inst, "player:ai1"),
    )
    assert fence_mismatches(ctx2, pc2.context_view(inst, "player:ai2")) == ()

    # External application/provider config fingerprint change also invalidates.
    ctx_ext = pc1.context_view(inst, "player:ai1", config_fingerprint="provider-A")
    with pytest.raises(dc.DecisionContractError) as exc:
        pc1.submit_choice(
            inst, "player:ai1", context=ctx_ext, choice_id="c0",
            config_fingerprint="provider-B", rng=SequenceRng([10]),
        )
    assert exc.value.code == "config_changed"

    # Party/seat removal removes control scope outright.
    del inst.players["ai1"]
    assert pc1.controls_actor(inst, "player:ai1") is False
    with pytest.raises(dc.DecisionContractError) as exc2:
        pc1.context_view(inst, "player:ai1")
    assert exc2.value.code == "actor_domain_violation"


@pytest.mark.parametrize("kind", ["pc_proxy", "aigm"])
def test_conformance_revision_and_epoch_changes_invalidate_plan(kind: str) -> None:
    case = _subject(kind)
    subject, inst, engine = case.subject, case.inst, case.engine
    _set_turn(engine, inst, case.own)
    ctx = subject.context_view(inst, case.own, controller_epoch=7)
    choice = subject.choices(inst, case.own)[0]["choice_id"]

    # Epoch change invalidates.
    with pytest.raises(dc.DecisionContractError) as e_epoch:
        subject.submit_choice(
            inst, case.own, context=ctx, choice_id=choice, controller_epoch=8,
            rng=SequenceRng([10]),
        )
    assert e_epoch.value.code == "stale_epoch"

    # Run change invalidates (tampered context run_id vs live instance.run_id).
    wrong_run = dict(ctx, run_id="run-other")
    with pytest.raises(dc.DecisionContractError) as e_run:
        subject.submit_choice(
            inst, case.own, context=wrong_run, choice_id=choice, controller_epoch=7,
            rng=SequenceRng([10]),
        )
    assert e_run.value.code == "run_changed"

    # Real combat revision advance invalidates the old plan context.
    resolved = engine.resolve_intent(
        inst, {
            "intent_id": "probe-rev", "type": "end_turn",
            "actor_id": case.own,
            "expected_version": int(engine.read_state(inst)["version"]),
            "submitted_by": str(inst.gm_uid),
        }, SequenceRng([1]),
    )
    assert resolved.get("ok") is True, resolved.get("error")
    applied = engine.apply_batch(inst, resolved["event_batch"])
    assert applied["applied"] is True
    assert int(engine.read_state(inst)["version"]) > ctx["combat_revision"]
    with pytest.raises(dc.DecisionContractError) as e_rev:
        subject.submit_choice(
            inst, case.own, context=ctx, choice_id=choice, controller_epoch=7,
            rng=SequenceRng([10]),
        )
    assert e_rev.value.code == "stale_revision"


def test_pc_adapter_is_not_bound_to_enemy_ai_auto_or_monster_profiles() -> None:
    from pathlib import Path

    import src.rulesets.dnd2024.combat.pc_decision_adapter as pc_mod

    source = Path(pc_mod.__file__).read_text(encoding="utf-8")
    assert "TacticalProfile" not in source
    assert "GMTacticalContext" not in source
    assert "ai_auto" not in source

    import src.engine.decision_principal as dp_mod

    generic_source = Path(dp_mod.__file__).read_text(encoding="utf-8").lower()
    for forbidden in (
        "initiative", "turn_slot", "spell_slot", "economy",
        "enemy:", "frightened", "dnd2024", "player:",
    ):
        assert forbidden not in generic_source, forbidden

    engine, inst = _table()
    _set_turn(engine, inst, "player:ai1")
    pc = PcDecisionAdapter(engine, "ai1")
    ctx_before = pc.context_view(inst, "player:ai1")
    control = dc.new_control_state(encounter_id="enc-ai-auto")
    control = dc.set_actor_mode(control, actor_ref="enemy:goblin-1", mode="ai_auto")
    ctx_after = pc.context_view(inst, "player:ai1")
    assert fence_mismatches(ctx_before, ctx_after) == ()
    assert ctx_after["domain"] == "player_seat"
    assert player_control.get_control(inst, "ai1")["mode"] == "ai"
