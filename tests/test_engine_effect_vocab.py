"""Neutral effect vocabulary tests (ADR-0019 §3.6, L3a pre-requisite A)."""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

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


def test_scopes_partition_the_vocabulary() -> None:
    scopes = effect_vocab.EFFECT_OP_SCOPES
    assert set(scopes) == EXPECTED_OPS
    assert set(scopes.values()) == {"neutral", "ruleset"}
    neutral = {op for op, scope in scopes.items() if scope == "neutral"}
    bound = {op for op, scope in scopes.items() if scope == "ruleset"}
    assert neutral == effect_vocab.NEUTRAL_EFFECT_OPS
    assert bound == effect_vocab.RULESET_BOUND_EFFECT_OPS
    assert neutral | bound == EXPECTED_OPS
    assert not (neutral & bound)
    assert bound == frozenset({
        "force_save", "make_attack", "set_concentration", "grant_action", "grant_reaction",
    })


def test_effect_op_scopes_is_immutable() -> None:
    assert isinstance(effect_vocab.EFFECT_OP_SCOPES, MappingProxyType)
    with pytest.raises(TypeError):
        effect_vocab.EFFECT_OP_SCOPES["deal_damage"] = "ruleset"  # type: ignore[index]


def test_effect_vocab_contains_no_ruleset_hardcoding() -> None:
    source = Path(effect_vocab.__file__).read_text(encoding="utf-8")
    assert "dnd2024" not in source.lower()
    assert not hasattr(effect_vocab, "DND2024_BOUND_EFFECT_OPS")


@pytest.mark.parametrize("op", sorted(EXPECTED_OPS))
def test_is_effect_op_accepts_every_known_op(op: str) -> None:
    assert effect_vocab.is_effect_op(op) is True
    assert effect_vocab.effect_op_scope(op) in {"neutral", "ruleset"}


@pytest.mark.parametrize("op", ["", "unknown_op", "DEAL_DAMAGE", None, 1])
def test_is_effect_op_rejects_unknown_values(op: object) -> None:
    assert effect_vocab.is_effect_op(op) is False


def test_effect_op_scope_rejects_unknown_ops() -> None:
    with pytest.raises(ValueError, match="unknown effect op"):
        effect_vocab.effect_op_scope("not_an_op")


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
