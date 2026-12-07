"""Declarative map presentation contract: validation and viewer visibility filtering."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.engine.participant_view import Viewer
from src.plugin_host.map_validation import validate_map_definition
from src.webui.map_domain.presentation import apply_map_presentation, public_map_definition
from src.webui.services.maps import MapDependencies, get_map_locations


def _rich_definition() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": "manor-map",
        "name": "Manor Map",
        "mode": "graph",
        "layout_style": "station",
        "plugin_id": "demo-pack",
        "plugin_name": "Demo Pack",
        "route_groups": [
            {"id": "main", "label": "Main Path", "tone": "primary", "priority": 0},
            {"id": "wing", "label": "East Wing", "tone": "teal", "priority": 1},
            {"id": "secret", "label": "Hidden Vault", "tone": "crimson", "priority": 2},
        ],
        "bands": [
            {"id": "upper", "label": "2F", "y": -25, "divider_after": -5, "route_group": "wing"},
            {"id": "ground", "label": "1F", "y": 15, "divider_after": 30},
            {"id": "cellar", "label": "B1", "y": 40, "route_group": "secret"},
        ],
        "nodes": [
            {"location_ref": "hall", "x": 0, "y": 15, "short_name": "Hall", "glyph": "H", "hub": True, "band": "ground"},
            {"location_ref": "gallery", "x": -18, "y": -25, "band": "upper"},
            {"location_ref": "study", "x": 18, "y": -25, "band": "upper"},
            {"location_ref": "vault", "x": 0, "y": 40, "short_name": "Secret Vault", "band": "cellar"},
        ],
        "edges": [
            {"from": "hall", "to": "gallery", "group": "main"},
            {"from": "hall", "to": "vault", "group": "secret"},
        ],
        "default_view": {"x": 0, "y": 0, "zoom": 1},
    }


def test_validate_map_definition_accepts_declarative_transit_fields() -> None:
    validate_map_definition(_rich_definition(), Path("maps/definitions/manor.json"))


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.update({"layout_style": "isometric"}),
        lambda d: d["route_groups"][0].update({"tone": "#ff0000"}),
        lambda d: d["route_groups"][0].update({"priority": True}),
        lambda d: d["bands"][0].update({"y": 60}),
        lambda d: d["bands"][0].update({"y": True}),
        lambda d: d["bands"][0].update({"divider_after": -55}),
        lambda d: d["bands"][0].update({"route_group": "undeclared"}),
        lambda d: d["nodes"][0].update({"band": "undeclared"}),
        lambda d: d["nodes"][0].update({"hub": "yes"}),
        lambda d: d["nodes"][0].update({"glyph": "ABC"}),
        lambda d: d["nodes"][0].update({"short_name": "x" * 25}),
        lambda d: d["edges"].append({"from": "hall", "to": "hall", "group": "main"}),
        lambda d: d["edges"].append({"from": "hall", "to": "study", "group": "undeclared"}),
    ],
)
def test_validate_map_definition_rejects_invalid_presentation_fields(mutator) -> None:
    definition = _rich_definition()
    mutator(definition)
    with pytest.raises(ValueError):
        validate_map_definition(definition, Path("maps/definitions/manor.json"))


def test_public_map_definition_prunes_hidden_edges_bands_and_groups_for_players() -> None:
    definition = _rich_definition()
    assets: dict[str, list[dict[str, Any]]] = {"icons": [], "scenes": []}
    visible_locations = [
        {"id": "hall", "name": "Grand Hall", "connected_to": ["gallery"]},
        {"id": "gallery", "name": "Portrait Gallery", "connected_to": ["hall"]},
    ]
    apply_map_presentation(visible_locations, definition, assets)
    assert visible_locations[0]["short_name"] == "Hall"
    assert visible_locations[0]["glyph"] == "H"
    assert visible_locations[0]["hub"] is True
    assert visible_locations[0]["band"] == "ground"

    player_map = public_map_definition(
        definition,
        assets,
        visible_locations=visible_locations,
        restrict_to_visible=True,
    )
    assert player_map is not None
    assert player_map["layout_style"] == "station"
    # Hidden cellar band, hidden edge to vault, and secret route group must not leak.
    assert [band["id"] for band in player_map["bands"]] == ["upper", "ground"]
    assert player_map["edges"] == [{"from": "hall", "to": "gallery", "group": "main"}]
    assert [group["id"] for group in player_map["route_groups"]] == ["main", "wing"]

    gm_map = public_map_definition(
        definition,
        assets,
        visible_locations=[
            *visible_locations,
            {"id": "study", "name": "Study", "connected_to": []},
            {"id": "vault", "name": "Vault", "connected_to": ["hall"]},
        ],
        restrict_to_visible=False,
    )
    assert gm_map is not None
    assert [band["id"] for band in gm_map["bands"]] == ["upper", "ground", "cellar"]
    assert len(gm_map["edges"]) == 2
    assert [group["id"] for group in gm_map["route_groups"]] == ["main", "wing", "secret"]


def test_get_map_locations_hides_secret_band_and_edge_from_seat_viewer() -> None:
    definition = _rich_definition()
    definition["worlds"] = ["manor"]
    definition["default"] = True

    entries = [
        {
            "id": "hall", "name": "Grand Hall", "type": "location",
            "connected_to": ["gallery", "vault"], "visible_to": ["public"],
        },
        {
            "id": "gallery", "name": "Portrait Gallery", "type": "location",
            "connected_to": ["hall"], "visible_to": ["public"],
        },
        {
            "id": "vault", "name": "Secret Vault", "type": "location",
            "connected_to": ["hall"], "visible_to": [],
        },
    ]

    from src.engine.modules import media, narrative_notes

    instance = SimpleNamespace(
        world_id="manor",
        rule_id="freeform_coc",
        gm_uid="gm-1",
        players={"p-1": {"character_name": "Investigator"}},
        modules={
            "narrative_notes": {**narrative_notes.fresh(), "scene": "Grand Hall"},
            "media": media.fresh(),
        },
    )

    async def _noop_save(_inst: Any) -> None:
        return None

    deps = MapDependencies(
        get_instance=lambda _key: instance,
        parse_game_key=lambda key: (key,),
        list_lore_entries=lambda _wid, _kind: [dict(item) for item in entries],
        list_map_assets=lambda _wid: {"maps": [definition], "locations": [], "icons": [], "scenes": []},
        validate_background_selection=lambda _raw: {"kind": "auto"},
        save_instance=_noop_save,
        load_world_template=lambda _wid: {"id": "manor"},
        map_background_file=lambda _aid: None,
        generated_image_file=lambda _aid: None,
    )

    seat_view = get_map_locations(deps, "game-1", viewer=Viewer("seat", "p-1"))
    seat_active = seat_view["active_map"]
    assert [loc["id"] for loc in seat_view["locations"]] == ["hall", "gallery"]
    assert [band["id"] for band in seat_active["bands"]] == ["upper", "ground"]
    assert seat_active["edges"] == [{"from": "hall", "to": "gallery", "group": "main"}]
    assert "secret" not in [group["id"] for group in seat_active["route_groups"]]

    gm_view = get_map_locations(deps, "game-1", viewer=Viewer("gm", "gm-1"))
    gm_active = gm_view["active_map"]
    assert {loc["id"] for loc in gm_view["locations"]} == {"hall", "gallery", "vault"}
    assert [band["id"] for band in gm_active["bands"]] == ["upper", "ground", "cellar"]
    assert len(gm_active["edges"]) == 2
    assert "secret" in [group["id"] for group in gm_active["route_groups"]]
