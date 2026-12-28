"""Declarative views vocabulary and template validation tests (L4a)."""

from __future__ import annotations

import pytest

from src.plugin_host.mechanics.hooks import PACK_ACTION_RE
from src.plugin_host.views import (
    VIEW_ACTION_RE,
    VIEW_COMPONENTS,
    VIEW_SURFACES,
    validate_view_template,
)


def codes(blockers: tuple[str, ...]) -> list[str]:
    return [item.split(":", 1)[0] for item in blockers]


def test_vocabulary_is_closed_and_matches_mechanics_action_shape() -> None:
    assert len(VIEW_COMPONENTS) == 11
    assert len(VIEW_SURFACES) == 8
    assert VIEW_ACTION_RE.pattern == PACK_ACTION_RE.pattern


def test_valid_template_with_every_component_passes() -> None:
    root = {
        "component": "card",
        "title": {"$t": "view.demo.title"},
        "badge": {"$ref": "record.rarity"},
        "children": [
            {"component": "text", "text": {"$ref": "record.name"}, "variant": "caption"},
            {"component": "rich_text", "text": "**bold** and *italic* and `code`"},
            {"component": "number", "value": {"$ref": "record.charges"}, "label": "Charges", "signed": True},
            {"component": "meter", "value": {"$ref": "record.charges"}, "min": 0, "max": 3, "label": "Charge"},
            {"component": "list", "items": ["one", {"$t": "view.demo.item"}, {"component": "badge", "label": "x"}], "ordered": True},
            {"component": "table", "columns": ["A", "B"], "rows": [["x", 1], [{"$ref": "record.name"}, "y"]]},
            {"component": "badge", "label": {"$ref": "record.rarity"}, "tone": "success"},
            {
                "component": "button",
                "label": {"$t": "view.demo.activate"},
                "action": {"type": "mechanics.action", "action": "module:demo:ui.activate", "params": {"n": 1}},
                "disabled": False,
            },
            {
                "component": "select",
                "label": "Pick",
                "options": [{"value": "a", "label": "A"}, {"value": "b", "label": {"$t": "view.demo.b"}}],
                "action": {"type": "intent", "name": "attack", "arguments": {"target": "x"}},
            },
            {"component": "dice_roll", "label": "Damage", "value": 4, "notation": "1d6"},
            {"component": "text", "text": "gm secret", "visibility": "gm"},
        ],
        "footer": "footer",
    }
    blockers = validate_view_template(
        root,
        plugin_id="demo",
        mechanics_contribution_ids=("ui",),
    )
    assert blockers == ()


def test_unknown_component_is_rejected() -> None:
    blockers = validate_view_template({"component": "html", "html": "<script>alert(1)</script>"})
    assert blockers == ("view_component_unknown:html",)


@pytest.mark.parametrize("field", ["class", "style", "html", "href", "src", "onclick"])
def test_forbidden_render_fields_are_rejected(field: str) -> None:
    blockers = validate_view_template({"component": "text", "text": "x", field: "y"})
    assert f"view_field_unknown:{field}" in blockers


def test_missing_or_wrong_type_fields_are_rejected() -> None:
    assert "view_node_invalid:text.text" in validate_view_template({"component": "text"})
    assert "view_node_invalid:meter.value" in validate_view_template({"component": "meter"})
    assert "view_node_invalid:meter.range" in validate_view_template(
        {"component": "meter", "value": 1, "min": 5, "max": 5},
    )
    assert "view_node_invalid:card.children" in validate_view_template(
        {"component": "card", "children": []},
    )
    assert "view_node_invalid:badge.tone" in validate_view_template(
        {"component": "badge", "label": "x", "tone": "evil"},
    )
    assert "view_node_invalid:table.rows[0]" in validate_view_template(
        {"component": "table", "columns": ["A", "B"], "rows": [["only-one"]]},
    )


def test_text_and_rich_text_limits_and_forbidden_markup() -> None:
    assert "view_text_too_long:text.text" in validate_view_template(
        {"component": "text", "text": "a" * 2001},
    )
    assert validate_view_template({"component": "rich_text", "text": "**bold** *it* `c`"}) == ()
    for payload in (
        "<script>alert(1)</script>",
        "<b>bold</b>",
        "{{ constructor.constructor('alert(1)')() }}",
        "javascript:alert(1)",
    ):
        blockers = validate_view_template({"component": "rich_text", "text": payload})
        assert "view_text_forbidden" in codes(blockers)


def test_list_table_select_budgets() -> None:
    blockers = validate_view_template({
        "component": "list",
        "items": ["x"] * 101,
    })
    assert "view_list_too_large" in codes(blockers)
    blockers = validate_view_template({
        "component": "table",
        "columns": [f"c{i}" for i in range(13)],
        "rows": [],
    })
    assert "view_table_too_large" in codes(blockers)
    blockers = validate_view_template({
        "component": "table",
        "columns": ["A"],
        "rows": [["x"]] * 51,
    })
    assert "view_table_too_large" in codes(blockers)
    blockers = validate_view_template({
        "component": "select",
        "options": [{"value": f"v{i}", "label": "x"} for i in range(33)],
        "action": {"type": "intent", "name": "pick"},
    })
    assert "view_list_too_large" in codes(blockers)
    blockers = validate_view_template({
        "component": "select",
        "options": [{"value": "bad value!", "label": "x"}],
        "action": {"type": "intent", "name": "pick"},
    })
    assert "view_node_invalid" in codes(blockers)


def _nested_cards(depth: int) -> dict:
    node: dict = {"component": "text", "text": "leaf"}
    for _ in range(depth - 1):
        node = {"component": "card", "children": [node]}
    return node


def test_depth_and_node_budgets() -> None:
    assert validate_view_template(_nested_cards(8)) == ()
    blockers = validate_view_template(_nested_cards(9))
    assert "view_depth_exceeded" in codes(blockers)
    wide = {"component": "card", "children": [{"component": "text", "text": "x"} for _ in range(256)]}
    blockers = validate_view_template(wide)
    assert "view_nodes_exceeded" in codes(blockers)
    big = {"component": "list", "items": ["a" * 2000 for _ in range(100)]}
    blockers = validate_view_template(big)
    assert "view_bytes_exceeded" in codes(blockers)


def test_binding_shapes() -> None:
    assert validate_view_template({"component": "text", "text": {"$t": "view.demo.title"}}) == ()
    assert validate_view_template({"component": "text", "text": {"$t": "Bad Key"}}) == (
        "view_i18n_invalid:text.text",
    )
    assert validate_view_template({"component": "text", "text": {"$ref": "record.name"}}) == ()
    assert validate_view_template({"component": "text", "text": {"$ref": "i18n.view.demo.title"}}) == ()
    for raw in ("secret.name", "record.a.b.c.d.e", "record..x", "record", "record.bad-name"):
        blockers = validate_view_template({"component": "text", "text": {"$ref": raw}})
        assert "view_binding_invalid" in codes(blockers), raw
    blockers = validate_view_template({"component": "text", "text": {"$ref": "record.x", "extra": 1}})
    assert "view_binding_invalid" in codes(blockers)
    assert validate_view_template({"component": "text", "text": 5}) == ("view_node_invalid:text.text",)


def test_visibility_and_ids() -> None:
    assert validate_view_template({"component": "text", "text": "x", "visibility": "owner"}) == ()
    blockers = validate_view_template({"component": "text", "text": "x", "visibility": "party"})
    assert "view_visibility_invalid:party" in blockers
    blockers = validate_view_template({"component": "text", "text": "x", "id": "bad id!"})
    assert "view_node_invalid:text.id" in blockers


def test_action_bindings() -> None:
    valid_mechanics = {
        "component": "button",
        "label": "Activate",
        "action": {"type": "mechanics.action", "action": "module:demo:ui.activate", "params": {"n": 1}},
    }
    assert validate_view_template(
        valid_mechanics, plugin_id="demo", mechanics_contribution_ids=("ui",),
    ) == ()
    other_package = {
        **valid_mechanics,
        "action": {"type": "mechanics.action", "action": "module:other:ui.activate"},
    }
    assert "view_action_invalid" in codes(validate_view_template(
        other_package, plugin_id="demo", mechanics_contribution_ids=("ui",),
    ))
    undeclared = {
        **valid_mechanics,
        "action": {"type": "mechanics.action", "action": "module:demo:ui.activate"},
    }
    assert "view_action_invalid" in codes(validate_view_template(
        undeclared, plugin_id="demo", mechanics_contribution_ids=(),
    ))
    float_params = {
        **valid_mechanics,
        "action": {"type": "mechanics.action", "action": "module:demo:ui.activate", "params": {"n": 1.5}},
    }
    assert "view_action_invalid" in codes(validate_view_template(
        float_params, plugin_id="demo", mechanics_contribution_ids=("ui",),
    ))
    for action in (
        {"type": "link", "href": "javascript:alert(1)"},
        {"type": "mechanics.action", "action": "module:demo:ui.activate", "href": "x"},
        {"type": "intent", "name": "Bad Name"},
        {"type": "intent", "name": "attack", "arguments": {"x": [1.0]}},
    ):
        blockers = validate_view_template(
            {"component": "button", "label": "x", "action": action},
            plugin_id="demo", mechanics_contribution_ids=("ui",),
        )
        assert "view_action_invalid" in codes(blockers), action

def test_private_ref_segments_and_reserved_intent_arguments_are_rejected() -> None:
    assert validate_view_template({"component": "text", "text": {"$ref": "record.name"}}) == ()
    for ref in ("record._secret", "record.name._hidden", "derived._x"):
        blockers = validate_view_template({"component": "text", "text": {"$ref": ref}})
        assert "view_binding_invalid" in codes(blockers), ref
    for key in ("type", "action_id", "preview", "entropy"):
        blockers = validate_view_template({
            "component": "button",
            "label": "x",
            "action": {"type": "intent", "name": "attack", "arguments": {"target": "x", key: "y"}},
        })
        assert "view_action_invalid" in codes(blockers), key


def test_meter_single_sided_bounds_and_table_int_range() -> None:
    assert validate_view_template({"component": "meter", "value": 5, "min": 200}) == ("view_node_invalid:meter.range",)
    assert validate_view_template({"component": "meter", "value": 5, "max": -1}) == ("view_node_invalid:meter.range",)
    assert validate_view_template({"component": "meter", "value": 5, "min": 10}) == ()
    assert validate_view_template({"component": "meter", "value": 5, "max": 10}) == ()
    row = [[2 ** 53]]
    blockers = validate_view_template({"component": "table", "columns": ["A"], "rows": row})
    assert "view_node_invalid:table.rows[0][0]" in blockers
