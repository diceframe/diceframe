"""IT-11: attunement requirements (``Requires Attunement by …``).

The declaration is structured (``attunement_requirement.any_of``), validated at
the single load boundary with the bundle's own class/species/item catalogs,
enforced only when binding in a short rest, and projected onto live item rows
with a localized display line.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.character.attunement import (
    AttunementError,
    attuned_refs,
    attunement_requirement_text,
    normalise_attunement_requirement,
    validate_item_declaration,
)
from src.rulesets.dnd2024.items.activation import validate_item_declarations
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

_SHEETS: dict[tuple[int, str, bool], dict] = {}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _sheet(
    runtime: Dnd2024Runtime, preset_id: str = "stalwart_guardian", *,
    dwarf: bool = False,
) -> dict:
    key = (id(runtime), preset_id, dwarf)
    if key not in _SHEETS:
        choices = runtime.builder_choices(None, {"locale": "en"})
        preset = next(
            row for row in choices["quick_presets"] if row["id"] == preset_id
        )
        draft = {**preset["draft"], "locale": "en", "name": "Arden"}
        if dwarf:
            draft.update({
                "species_ref": "species:dwarf",
                "species_skill_refs": [],
                "species_feat_refs": [],
                "species_choice_answers": {},
            })
        _SHEETS[key] = runtime.finalize_character(None, draft)
    return deepcopy(_SHEETS[key])


def _hold(sheet: dict, item_ref: str) -> str:
    sheet.setdefault("inventory", []).append({
        "name": item_ref, "item_ref": item_ref, "type": "gear", "qty": 1,
    })
    return item_ref


def _install(runtime: Dnd2024Runtime, item_id: str, **fields) -> str:
    item = {
        "schema_version": 1,
        "kind": "item",
        "id": item_id,
        "name": item_id.replace("_", " ").title(),
        "source_ref": f"test:item:{item_id}",
        "automation_level": "reference",
        "item_type": "wondrous",
        "rarity": "rare",
        "requires_attunement": True,
    }
    item.update(fields)
    for locale in ("en", "zh-CN"):
        runtime.load_bundle(locale).entities["item"][item_id] = deepcopy(item)
    return f"item:{item_id}"


def _short_rest(runtime: Dnd2024Runtime, sheet: dict, request: dict) -> dict:
    return runtime.complete_rest(None, sheet, "short", {}, attunement=request)


def _attunement_events(result: dict) -> list[dict]:
    return [
        event for event in result["events"]
        if event["type"] in {"attune_item", "unattune_item", "attunement_rejected"}
    ]


class _ItemPatchedBundle:
    """Patch one item row of the real bundle while keeping its catalogs."""

    def __init__(self, bundle, item_id: str, item: dict) -> None:
        self._bundle = bundle
        self._item_id = item_id
        self._item = item

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item" and entity_id == self._item_id:
            return deepcopy(self._item)
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        rows = self._bundle.list(kind)
        if kind != "item":
            return rows
        return [
            deepcopy(self._item)
            if str(row.get("id") or "") == self._item_id else row
            for row in rows
        ]

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _patched_requirement(runtime: Dnd2024Runtime, requirement: dict):
    bundle = runtime.load_bundle("en")
    item = deepcopy(bundle.get("item", "wand_of_the_war_mage_plus_1"))
    item["attunement_requirement"] = requirement
    return _ItemPatchedBundle(bundle, "wand_of_the_war_mage_plus_1", item)


# --------------------------------------------------------------------------
# 1. Data + declaration validation
# --------------------------------------------------------------------------

def test_three_landed_items_declare_the_printed_attunement_requirement(runtime) -> None:
    bundle = runtime.load_bundle("en")
    expected = {
        "staff_of_healing": [
            {"kind": "class", "id": "bard"},
            {"kind": "class", "id": "cleric"},
            {"kind": "class", "id": "druid"},
        ],
        "staff_of_the_magi": [
            {"kind": "class", "id": "sorcerer"},
            {"kind": "class", "id": "warlock"},
            {"kind": "class", "id": "wizard"},
        ],
        "wand_of_the_war_mage_plus_1": [{"kind": "spellcaster"}],
    }
    for item_id, any_of in expected.items():
        item = bundle.get("item", item_id)
        assert item["requires_attunement"] is True
        assert normalise_attunement_requirement(item) == {"any_of": any_of}


def test_requirement_text_is_localized_from_bundle_names(runtime) -> None:
    bundle_en = runtime.load_bundle("en")
    bundle_zh = runtime.load_bundle("zh-CN")
    healing_en = normalise_attunement_requirement(
        bundle_en.get("item", "staff_of_healing"),
    )
    healing_zh = normalise_attunement_requirement(
        bundle_zh.get("item", "staff_of_healing"),
    )
    assert attunement_requirement_text(bundle_en, healing_en) == (
        "Requires attunement by a Bard, a Cleric, or a Druid"
    )
    assert attunement_requirement_text(bundle_zh, healing_zh) == (
        "需由吟游诗人、牧师或德鲁伊同调"
    )
    wand_en = normalise_attunement_requirement(
        bundle_en.get("item", "wand_of_the_war_mage_plus_1"),
    )
    wand_zh = normalise_attunement_requirement(
        bundle_zh.get("item", "wand_of_the_war_mage_plus_1"),
    )
    assert attunement_requirement_text(bundle_en, wand_en) == (
        "Requires attunement by a spellcaster"
    )
    assert attunement_requirement_text(bundle_zh, wand_zh) == "需由施法者同调"


def test_requirement_text_spells_out_species_and_attuned_to(runtime) -> None:
    _install(runtime, "belt_of_dwarvenkind", name="Belt of Dwarvenkind")
    requirement = {
        "any_of": [
            {"kind": "species", "id": "dwarf"},
            {"kind": "attuned_to", "ref": "item:belt_of_dwarvenkind"},
        ],
    }
    bundle_en = runtime.load_bundle("en")
    bundle_zh = runtime.load_bundle("zh-CN")
    assert attunement_requirement_text(bundle_en, requirement) == (
        "Requires attunement by a Dwarf or a creature attuned to "
        "Belt of Dwarvenkind"
    )
    assert attunement_requirement_text(bundle_zh, requirement) == (
        "需由矮人或已同调Belt of Dwarvenkind的生物同调"
    )


@pytest.mark.parametrize(
    ("requirement", "match"),
    [
        ("spellcaster", "attunement_requirement must be an object"),
        ({"any_of": [{"kind": "spellcaster"}], "mode": "x"}, "unknown attunement_requirement field: mode"),
        ({}, "must declare any_of"),
        ({"any_of": []}, "non-empty array"),
        ({"any_of": ["wizard"]}, "any_of\\[0\\] must be an object"),
        ({"any_of": [{"kind": "alignment", "id": "lawful"}]}, "unknown attunement_requirement kind"),
        ({"any_of": [{"kind": "spellcaster", "id": "wizard"}]}, "unknown attunement_requirement.any_of\\[0\\] field: id"),
        ({"any_of": [{"kind": "class"}]}, "missing field: id"),
        ({"any_of": [{"kind": "attuned_to"}]}, "missing field: ref"),
        ({"any_of": [{"kind": "class", "id": "Wizard"}]}, "must be a lowercase id"),
        ({"any_of": [{"kind": "species", "id": ""}]}, "must be a lowercase id"),
        ({"any_of": [{"kind": "attuned_to", "ref": "belt_of_dwarvenkind"}]}, "explicit"),
        ({"any_of": [{"kind": "attuned_to", "ref": "item:belt@inst-1"}]}, "item:<id>"),
        (
            {"any_of": [{"kind": "class", "id": "wizard"}, {"kind": "class", "id": "wizard"}]},
            "duplicate attunement_requirement entry",
        ),
    ],
)
def test_malformed_requirement_declarations_are_rejected(
    requirement, match: str,
) -> None:
    item = {"requires_attunement": True, "attunement_requirement": requirement}
    with pytest.raises(AttunementError, match=match):
        validate_item_declaration(item)


def test_requirement_without_requires_attunement_is_rejected() -> None:
    with pytest.raises(AttunementError, match="requires_attunement to be true"):
        validate_item_declaration({
            "attunement_requirement": {"any_of": [{"kind": "spellcaster"}]},
        })
    with pytest.raises(AttunementError, match="requires_attunement to be true"):
        validate_item_declaration({
            "requires_attunement": False,
            "attunement_requirement": {"any_of": [{"kind": "spellcaster"}]},
        })


def test_valid_requirement_declaration_keeps_the_boolean_switch() -> None:
    item = {
        "requires_attunement": True,
        "attunement_requirement": {
            "any_of": [
                {"kind": "class", "id": "cleric"},
                {"kind": "attuned_to", "ref": "item:belt_of_dwarvenkind"},
            ],
        },
    }
    assert validate_item_declaration(item) is True
    assert normalise_attunement_requirement(item) == {
        "any_of": [
            {"kind": "class", "id": "cleric"},
            {"kind": "attuned_to", "ref": "item:belt_of_dwarvenkind"},
        ],
    }
    assert normalise_attunement_requirement({"requires_attunement": True}) is None


def test_unknown_requirement_targets_fail_at_the_bundle_boundary(runtime) -> None:
    cases = [
        ({"any_of": [{"kind": "class", "id": "wzard"}]}, "unknown class"),
        ({"any_of": [{"kind": "species", "id": "gnoll"}]}, "unknown species"),
        ({"any_of": [{"kind": "attuned_to", "ref": "item:nope"}]}, "unknown item"),
    ]
    for requirement, match in cases:
        patched = _patched_requirement(runtime, requirement)
        with pytest.raises(AttunementError, match=match):
            validate_item_declarations(patched)
    valid = _patched_requirement(
        runtime, {"any_of": [{"kind": "class", "id": "wizard"}]},
    )
    validate_item_declarations(valid)


# --------------------------------------------------------------------------
# 2. Enforcement at short-rest binding
# --------------------------------------------------------------------------

def test_fighter_cannot_bind_staff_of_healing_but_cleric_can(runtime) -> None:
    fighter = _sheet(runtime, "stalwart_guardian")
    _hold(fighter, "item:staff_of_healing")
    rejected = _short_rest(runtime, fighter, {"attune": "item:staff_of_healing"})

    events = _attunement_events(rejected)
    assert [event["type"] for event in events] == ["attunement_rejected"]
    assert "requires attunement by" in events[0]["reason"]
    assert "class" in events[0]["reason"]
    assert attuned_refs(rejected["character"]["ruleset_character"]) == frozenset()

    cleric = _sheet(runtime, "kindly_bulwark")
    _hold(cleric, "item:staff_of_healing")
    accepted = _short_rest(runtime, cleric, {"attune": "item:staff_of_healing"})
    assert [event["type"] for event in _attunement_events(accepted)] == ["attune_item"]
    assert attuned_refs(accepted["character"]["ruleset_character"]) == frozenset({
        "item:staff_of_healing",
    })


def test_spellcaster_requirement_is_true_for_cleric_and_false_for_martials(
    runtime,
) -> None:
    for preset_id in ("stalwart_guardian", "lucky_scout"):
        sheet = _sheet(runtime, preset_id)
        _hold(sheet, "item:wand_of_the_war_mage_plus_1")
        result = _short_rest(
            runtime, sheet, {"attune": "item:wand_of_the_war_mage_plus_1"},
        )
        assert [event["type"] for event in _attunement_events(result)] == [
            "attunement_rejected",
        ]
    cleric = _sheet(runtime, "kindly_bulwark")
    _hold(cleric, "item:wand_of_the_war_mage_plus_1")
    result = _short_rest(
        runtime, cleric, {"attune": "item:wand_of_the_war_mage_plus_1"},
    )
    assert [event["type"] for event in _attunement_events(result)] == ["attune_item"]


def test_magic_initiate_feat_does_not_make_a_fighter_a_spellcaster(runtime) -> None:
    fighter = _sheet(runtime, "stalwart_guardian")
    spellcasting = fighter["ruleset_character"]["spellcasting"]
    # The preset carries an (empty) magic_initiate block from the feat grant
    # path; what matters is that no class Spellcasting block exists.
    assert "magic_initiate" in spellcasting
    assert "class" not in spellcasting
    _hold(fighter, "item:wand_of_the_war_mage_plus_1")
    result = _short_rest(
        runtime, fighter, {"attune": "item:wand_of_the_war_mage_plus_1"},
    )
    assert [event["type"] for event in _attunement_events(result)] == [
        "attunement_rejected",
    ]


def test_class_requirement_allows_wizard_for_staff_of_the_magi(runtime) -> None:
    wizard = _sheet(runtime, "curious_arcanist")
    _hold(wizard, "item:staff_of_the_magi")
    accepted = _short_rest(runtime, wizard, {"attune": "item:staff_of_the_magi"})
    assert [event["type"] for event in _attunement_events(accepted)] == ["attune_item"]

    fighter = _sheet(runtime, "stalwart_guardian")
    _hold(fighter, "item:staff_of_the_magi")
    rejected = _short_rest(runtime, fighter, {"attune": "item:staff_of_the_magi"})
    assert [event["type"] for event in _attunement_events(rejected)] == [
        "attunement_rejected",
    ]


def test_species_or_attuned_belt_opens_the_dwarven_thrower(runtime) -> None:
    belt_ref = _install(runtime, "belt_of_dwarvenkind", name="Belt of Dwarvenkind")
    thrower_ref = _install(
        runtime, "dwarven_thrower",
        item_type="weapon",
        rarity="very_rare",
        attunement_requirement={
            "any_of": [
                {"kind": "species", "id": "dwarf"},
                {"kind": "attuned_to", "ref": "item:belt_of_dwarvenkind"},
            ],
        },
    )

    dwarf = _sheet(runtime, "stalwart_guardian", dwarf=True)
    _hold(dwarf, thrower_ref)
    dwarf_result = _short_rest(runtime, dwarf, {"attune": thrower_ref})
    assert [
        event["type"] for event in _attunement_events(dwarf_result)
    ] == ["attune_item"]

    human = _sheet(runtime, "stalwart_guardian")
    _hold(human, thrower_ref)
    without_belt = _short_rest(runtime, human, {"attune": thrower_ref})
    events = _attunement_events(without_belt)
    assert [event["type"] for event in events] == ["attunement_rejected"]
    assert "a dwarf" in events[0]["reason"]
    assert "attuned to item:belt_of_dwarvenkind" in events[0]["reason"]

    _hold(human, belt_ref)
    belt_result = _short_rest(runtime, human, {"attune": belt_ref})
    assert [event["type"] for event in _attunement_events(belt_result)] == [
        "attune_item",
    ]
    with_belt = _short_rest(
        runtime,
        {**human, "ruleset_character": {
            **human["ruleset_character"], "attunement": {"refs": [belt_ref]},
        }},
        {"attune": thrower_ref},
    )
    assert [event["type"] for event in _attunement_events(with_belt)] == [
        "attune_item",
    ]


def test_swapping_out_the_referenced_belt_cannot_satisfy_the_requirement_in_the_same_rest(
    runtime,
) -> None:
    belt_ref = _install(runtime, "belt_of_dwarvenkind", name="Belt of Dwarvenkind")
    thrower_ref = _install(
        runtime, "dwarven_thrower",
        item_type="weapon",
        attunement_requirement={
            "any_of": [
                {"kind": "species", "id": "dwarf"},
                {"kind": "attuned_to", "ref": "item:belt_of_dwarvenkind"},
            ],
        },
    )
    human = _sheet(runtime, "stalwart_guardian")
    _hold(human, thrower_ref)
    human["ruleset_character"]["attunement"] = {"refs": [belt_ref]}
    result = _short_rest(
        runtime, human, {"unattune": belt_ref, "attune": thrower_ref},
    )
    events = _attunement_events(result)
    assert [event["type"] for event in events] == ["attunement_rejected"]
    assert "requires attunement by" in events[0]["reason"]
    assert attuned_refs(result["character"]["ruleset_character"]) == frozenset({
        belt_ref,
    })


def test_unbinding_is_still_allowed_when_the_requirement_no_longer_matches(
    runtime,
) -> None:
    fighter = _sheet(runtime, "stalwart_guardian")
    fighter["ruleset_character"]["attunement"] = {
        "refs": ["item:staff_of_healing"],
    }
    result = _short_rest(
        runtime, fighter, {"unattune": "item:staff_of_healing"},
    )
    assert [event["type"] for event in _attunement_events(result)] == [
        "unattune_item",
    ]
    assert attuned_refs(result["character"]["ruleset_character"]) == frozenset()


# --------------------------------------------------------------------------
# 3. Projection
# --------------------------------------------------------------------------

def test_projection_carries_requirement_and_localized_text(runtime) -> None:
    character = deepcopy(_sheet(runtime, "stalwart_guardian")["ruleset_character"])
    for item_ref in (
        "item:staff_of_healing",
        "item:wand_of_the_war_mage_plus_1",
        "item:longsword",
    ):
        character["equipment"]["item_grants"].append({
            "item_ref": item_ref, "quantity": 1,
        })
    sheet = runtime.project_legacy_character(character)
    rows = {
        str(row.get("item_ref")): row
        for field in ("equipment", "inventory")
        for row in (sheet.get(field) or [])
    }
    staff = rows["item:staff_of_healing"]
    assert staff["requires_attunement"] is True
    assert staff["attunement_requirement"] == {
        "any_of": [
            {"kind": "class", "id": "bard"},
            {"kind": "class", "id": "cleric"},
            {"kind": "class", "id": "druid"},
        ],
    }
    assert staff["attunement_requirement_text"] == (
        "Requires attunement by a Bard, a Cleric, or a Druid"
    )
    wand = rows["item:wand_of_the_war_mage_plus_1"]
    assert wand["attunement_requirement_text"] == (
        "Requires attunement by a spellcaster"
    )
    assert "attunement_requirement" not in rows["item:longsword"]
    assert "attunement_requirement_text" not in rows["item:longsword"]


def test_reconciliation_refreshes_and_clears_requirement_fields(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian")
    sheet["equipment"] = []
    sheet["inventory"] = [
        {
            "name": "Staff of Healing", "item_ref": "item:staff_of_healing",
            "qty": 1,
        },
        {
            "name": "Longsword", "item_ref": "item:longsword", "qty": 1,
            "attunement_requirement": {"any_of": [{"kind": "spellcaster"}]},
            "attunement_requirement_text": "stale",
        },
    ]
    runtime._reconciler(runtime.load_bundle("en")).reconcile(
        sheet, frozenset({"equipment"}),
    )
    rows = {str(row.get("item_ref")): row for row in sheet["inventory"]}
    staff = rows["item:staff_of_healing"]
    assert staff["attunement_requirement"] == {
        "any_of": [
            {"kind": "class", "id": "bard"},
            {"kind": "class", "id": "cleric"},
            {"kind": "class", "id": "druid"},
        ],
    }
    assert staff["attunement_requirement_text"] == (
        "Requires attunement by a Bard, a Cleric, or a Druid"
    )
    assert "attunement_requirement" not in rows["item:longsword"]
    assert "attunement_requirement_text" not in rows["item:longsword"]
