"""Neutral effect vocabulary tests (ADR-0019 §3.6, L3a pre-requisite A)."""

from __future__ import annotations

import pytest

from src.engine import effect_vocab
from src.rulesets import bundle


EXPECTED_OPS = frozenset({
    "grant_proficiency",
    "grant_language",
    "grant_item",
    "modify_ability",
    "modify_derived_stat",
    "add_resource",
    "consume_resource",
    "restore_resource",
    "apply_condition",
    "remove_condition",
    "deal_damage",
    "heal",
    "force_save",
    "make_attack",
    "set_concentration",
    "grant_action",
    "grant_reaction",
})


def test_effect_ops_match_the_legacy_closed_set() -> None:
    assert effect_vocab.EFFECT_OPS == EXPECTED_OPS
    assert len(effect_vocab.EFFECT_OPS) == 17


def test_bundle_allowed_effect_ops_is_the_same_object() -> None:
    assert bundle.ALLOWED_EFFECT_OPS is effect_vocab.EFFECT_OPS
    assert bundle.ALLOWED_EFFECT_OPS == EXPECTED_OPS


def test_owner_hints_partition_the_vocabulary() -> None:
    hints = effect_vocab.EFFECT_OP_OWNER_HINTS
    assert set(hints) == EXPECTED_OPS
    assert set(hints.values()) == {"neutral", "dnd2024"}
    neutral = {op for op, owner in hints.items() if owner == "neutral"}
    bound = {op for op, owner in hints.items() if owner == "dnd2024"}
    assert neutral == effect_vocab.NEUTRAL_EFFECT_OPS
    assert bound == effect_vocab.DND2024_BOUND_EFFECT_OPS
    assert neutral | bound == EXPECTED_OPS
    assert not (neutral & bound)
    assert bound == frozenset({
        "force_save", "make_attack", "set_concentration", "grant_action", "grant_reaction",
    })


@pytest.mark.parametrize("op", sorted(EXPECTED_OPS))
def test_is_effect_op_accepts_every_known_op(op: str) -> None:
    assert effect_vocab.is_effect_op(op) is True
    assert effect_vocab.effect_op_owner_hint(op) in {"neutral", "dnd2024"}


@pytest.mark.parametrize("op", ["", "unknown_op", "DEAL_DAMAGE", None, 1])
def test_is_effect_op_rejects_unknown_values(op: object) -> None:
    assert effect_vocab.is_effect_op(op) is False


def test_effect_op_owner_hint_rejects_unknown_ops() -> None:
    with pytest.raises(ValueError, match="unknown effect op"):
        effect_vocab.effect_op_owner_hint("not_an_op")


def test_bundle_still_rejects_unknown_effect_ops() -> None:
    with pytest.raises(bundle.RulesetBundleError, match="unknown effect operation"):
        bundle._validate_effects(
            {"effects": [{"op": "not_an_op", "target": "item:x"}]},
            bundle.Path("fixture.json"),
        )
    # A known op still passes validation through the re-exported vocabulary.
    bundle._validate_effects(
        {"effects": [{"op": "deal_damage", "target": "npc:goblin"}]},
        bundle.Path("fixture.json"),
    )
