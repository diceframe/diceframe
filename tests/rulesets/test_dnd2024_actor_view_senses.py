"""S0-GEO8: a player character's senses come from its species, not from nothing.

The gap this closes: a monster's stat block carried ``senses`` straight into its
view, while a player's view was declared from class/subclass features only.
Species are not a feature owner (``features_for`` walks ``by_class``), so
``darkvision_60`` sat in ``features.species_traits`` as a bare ref that nothing
resolved — elves saw no better in the dark than humans, and no test said so
because both answered "no senses".

The range now lives on the species entity, and the view declares it through the
same row shape features use, so one lookup (``sense_map``) answers for players
and monsters alike.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.species import (
    SENSE_CODES,
    SpeciesDeclarationError,
    validate_species_declarations,
)
from src.rulesets.dnd2024.combat.obscurement import SENSE_KINDS
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import monk_draft
from test_dnd2024_channel_control import _inject
from test_dnd2024_combat import _instance_with_sheet, _start

_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")

#: 2024 SRD 的黑暗视觉档位。精灵/侏儒/提夫林/龙裔 60，矮人与兽人 120——
#: 写成"60"一刀切会让矮人的验收假红。
_DARKVISION = {
    "dragonborn": 60, "elf": 60, "gnome": 60, "tiefling": 60,
    "dwarf": 120, "orc": 120,
    "goliath": 0, "halfling": 0, "human": 0,
}


def _sheet(species_id: str) -> dict:
    """A real level-1 character of ``species_id``, built through the real path.

    Species that declare choices need answers; species that declare none must
    not be handed the human preset's answers, or the draft fails validation for
    a reason that has nothing to do with this slice.
    """

    species = _BUNDLE.get("species", species_id) or {}
    draft = monk_draft(_RUNTIME)
    draft["species_ref"] = f"species:{species_id}"
    draft["species_size"] = (species.get("size_options") or ["medium"])[0]
    if not species.get("skill_choice"):
        draft.pop("species_skill_refs", None)
    if not species.get("feat_choice"):
        draft.pop("species_feat_refs", None)
    if not species.get("choice_specs"):
        draft.pop("species_choice_answers", None)
    if species_id == "elf":
        draft["species_choice_answers"] = {
            "elven_lineage": "high_elf", "lineage_spellcasting_ability": "int",
        }
        draft["species_skill_refs"] = ["skill:perception"]
    return _RUNTIME.finalize_character(None, draft)


def _view(species_id: str) -> dict:
    engine, instance = _instance_with_sheet(_sheet(species_id))
    _start(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, "player:gm")


def _obscured(species_id: str, *, magical: bool) -> dict:
    """This character looking at a target in darkness five feet away.

    ``magical`` lives on the zone, not on a declared obscurement row: the flag
    is what decides whether darkvision may downgrade it at all.
    """

    engine, instance = _instance_with_sheet(_sheet(species_id))
    _start(engine, instance)
    _inject(engine, instance, [{
        "type": "dnd2024.zone.created", "zone_id": "z1", "kind": "sphere",
        "level": "heavily", "origin": 0, "radius_ft": 20, "magical": magical,
        "spell_ref": "spell:darkness", "caster_id": "player:gm",
        "concentration": False, "rounds_left": 10,
    }])
    combat = ruleset_runtime.state(instance)["combat"]
    combat.setdefault("positions", {})["enemy:goblin-1"] = 10
    combat["positions"]["player:gm"] = 5
    return engine.effective_obscurement(instance, combat, "player:gm", "enemy:goblin-1")


# ---------------------------------------------------------------------------
# 1. The data says what the SRD says


def test_each_species_declares_the_darkvision_its_entry_grants() -> None:
    for species_id, expected in _DARKVISION.items():
        species = _BUNDLE.get("species", species_id)
        assert species is not None, species_id
        senses = species.get("senses") or {}
        assert senses.get("darkvision", 0) == expected, species_id


def test_the_species_vocabulary_is_the_combat_vocabulary() -> None:
    """Species may declare every combat sense except feature-only ones:
    content may not import battle rules, so a test keeps the spellings from
    drifting apart."""

    # devils_sight 是特性感官（Devil's Sight 经参数 devils_sight_range_ft
    # 声明），不是任何内容侧物种可写的码，所以物种词表仍是三码。
    assert tuple(SENSE_CODES) == tuple(
        code for code in SENSE_KINDS if code != "devils_sight"
    )


# ---------------------------------------------------------------------------
# 2. It reaches the view the player and the engine both read


def test_a_dwarf_carries_its_120_feet_into_the_actor_view() -> None:
    senses = _view("dwarf")["senses"]

    assert {"code": "darkvision", "range_ft": 120, "source": "species:dwarf"} in senses


def test_an_elf_carries_its_60_feet_into_the_actor_view() -> None:
    senses = _view("elf")["senses"]

    assert senses == [{"code": "darkvision", "range_ft": 60, "source": "species:elf"}]


def test_a_human_declares_nothing_at_all() -> None:
    """The control: "no senses" must still be `[]`, not a darkvision of zero."""

    assert _view("human")["senses"] == []


# ---------------------------------------------------------------------------
# 3. The declaration changes an answer, which is the whole point


def test_darkvision_lightens_nonmagical_darkness_for_that_character() -> None:
    dwarf = _obscured("dwarf", magical=False)
    human = _obscured("human", magical=False)

    assert (dwarf["level"], dwarf["bypass"]) == ("lightly", "darkvision")
    assert (human["level"], human["bypass"]) == ("heavily", "")


def test_species_darkvision_does_not_see_through_magical_darkness() -> None:
    dwarf = _obscured("dwarf", magical=True)

    assert dwarf["level"] == "heavily"
    assert dwarf["bypass"] == "darkvision_fails_magical_darkness"


# ---------------------------------------------------------------------------
# 4. A misspelling fails the load instead of blinding the character


class _StubBundle:
    def __init__(self, species: dict) -> None:
        self._species = species

    def list(self, kind: str) -> list:
        assert kind == "species", kind
        return [self._species]


def _species(**extra) -> dict:
    return {"id": "elf", "kind": "species", **extra}


def test_an_unknown_species_field_fails_the_load() -> None:
    """`sence` is the typo this exists for: silently ignored, the race loses
    its darkvision and nothing points at the content."""

    with pytest.raises(SpeciesDeclarationError, match="unknown field: 'sence'"):
        validate_species_declarations(_StubBundle(_species(sence={"darkvision": 60})))


def test_an_unknown_sense_code_fails_the_load() -> None:
    """Tremorsense is not in the closed set yet; accepting the word here would
    let content claim a sense no rule can answer."""

    with pytest.raises(SpeciesDeclarationError, match="unknown sense: 'tremorsense'"):
        validate_species_declarations(_StubBundle(_species(senses={"tremorsense": 30})))


def test_a_flag_is_not_a_range() -> None:
    with pytest.raises(SpeciesDeclarationError, match="whole number of feet"):
        validate_species_declarations(_StubBundle(_species(senses={"darkvision": True})))


def test_a_locale_overlay_does_not_count_as_an_unknown_field() -> None:
    """The loader merges `name`/`summary` onto the entity before this runs."""

    validate_species_declarations(
        _StubBundle(_species(name="Elf", summary="…", senses={"darkvision": 60}))
    )
