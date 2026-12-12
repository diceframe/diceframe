"""S10 §4.5: which Adventure scenes park on which piece of road.

The travel resolver already knows what to do with a scheduled preset -- a
segment holding one consumes no random roll, and the preset opens the same open
scene a d100 row would.  These cases cover the half that decides *what* to
schedule, and the load-time anchor that keeps it trustworthy.

Two halves, and they fail differently:

* projection: only nodes progress has *opened* become presets, and nothing is
  invented when a node names no scene, no marker, or a scene that is not there;
* the anchor: ``map_marker_id`` must be declared by the scene's own map
  location, otherwise an author's scene parks nowhere and silently never fires.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from src.adventures import AdventureBundleError, AdventureBundleLoader
from src.adventures.graph_v2 import ADVENTURE_GRAPH_FORMAT_V2
from src.adventures.road_schedule import scheduled_scenes

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = ROOT / "templates" / "adventures"


# ----------------------------------------------------------------------
# projection
# ----------------------------------------------------------------------

class _Manifest:
    format = ADVENTURE_GRAPH_FORMAT_V2
    adventure_id = "core:road_demo"


class _Bundle:
    """The three bundle facts the scheduler reads, and nothing more."""

    manifest = _Manifest()

    def __init__(self, adventure: dict, scenes: dict[str, dict]) -> None:
        self._adventure = adventure
        self._scenes = scenes

    @property
    def adventure(self) -> dict:
        return json.loads(json.dumps(self._adventure))

    def get(self, kind: str, entity_id: str) -> dict | None:
        return self._scenes.get(entity_id) if kind == "scene" else None


class _Resolution:
    def __init__(self, bundle: _Bundle) -> None:
        self.bundle = bundle


def _graph(**node: object) -> dict:
    """One scene node, so a single edit can be the failing change."""

    return {
        "id": "road_demo",
        "format": ADVENTURE_GRAPH_FORMAT_V2,
        "schema_version": 2,
        "chapters": [{"id": "ch1", "name": "One"}],
        "nodes": [{
            "id": "n_road",
            "type": "scene",
            "chapter_id": "ch1",
            "name": "The ridge",
            "description": "Mist sits on the ridge, and the old shrine is open.",
            "transitions": [],
            **node,
        }],
        "start_node_ids": ["n_road"],
        "objectives": [],
        "milestones": [],
    }


def _resolution(graph: dict | None = None, *, scenes: dict | None = None) -> _Resolution:
    bundle = _Bundle(
        graph if graph is not None else _graph(),
        scenes if scenes is not None else {
            "greymoor_old_shrine": {"id": "greymoor_old_shrine", "map_marker_id": "old_shrine"},
        },
    )
    return _Resolution(bundle)


def _active(*node_ids: str) -> dict:
    return {"active_nodes": list(node_ids)}


def test_an_active_node_parks_where_its_scene_says() -> None:
    presets = scheduled_scenes(
        _resolution(_graph(scene_ref="scene:greymoor_old_shrine")),
        _active("n_road"),
    )

    assert len(presets) == 1
    preset = presets[0]
    assert preset["occurrence_id"] == "adventure:core:road_demo:n_road"
    assert preset["source"] == "adventure:n_road"
    assert preset["at_ref"] == "old_shrine"
    scene = preset["scene"]
    assert scene["id"] == "n_road"
    assert scene["premise"].startswith("Mist sits on the ridge")
    # 预设的阵容与耗时都留给作者：没有人物就空着，耗时到 resume 才结算。
    assert scene["present"] == []
    assert scene["minutes"] == 0


def test_a_node_progress_never_opened_is_no_promise() -> None:
    presets = scheduled_scenes(
        _resolution(_graph(scene_ref="scene:greymoor_old_shrine")),
        _active(),
    )

    # 装了冒险、或冒险正在跑，都不许关掉随机遭遇（验收 10）。
    assert presets == ()


def test_a_node_without_a_scene_is_not_a_scene() -> None:
    assert scheduled_scenes(_resolution(), _active("n_road")) == ()


def test_a_scene_without_a_marker_parks_nowhere() -> None:
    scenes = {"greymoor_old_shrine": {"id": "greymoor_old_shrine"}}

    presets = scheduled_scenes(
        _resolution(_graph(scene_ref="scene:greymoor_old_shrine"), scenes=scenes),
        _active("n_road"),
    )

    assert presets == ()


def test_a_missing_scene_is_not_invented() -> None:
    presets = scheduled_scenes(
        _resolution(_graph(scene_ref="scene:nowhere")),
        _active("n_road"),
    )

    assert presets == ()


def test_a_v1_adventure_gains_nothing_from_this_seam() -> None:
    loader = AdventureBundleLoader(INSTALLED)
    resolution = loader.resolve("core:lanterns_of_greymoor", "zh-CN")

    assert scheduled_scenes(resolution, _active("mistbound_road")) == ()


# ----------------------------------------------------------------------
# the anchor, checked when the package loads
# ----------------------------------------------------------------------

def _copied_package(tmp_path: Path) -> tuple[AdventureBundleLoader, Path]:
    destination = tmp_path / "adventures" / "lanterns_of_greymoor"
    shutil.copytree(INSTALLED / "lanterns_of_greymoor", destination)
    return AdventureBundleLoader(tmp_path / "adventures"), destination


def test_a_marker_the_map_location_never_declared_is_refused(tmp_path: Path) -> None:
    loader, package = _copied_package(tmp_path)
    path = package / "content" / "scenes" / "greymoor_old_shrine.json"
    scene = json.loads(path.read_text(encoding="utf-8"))
    scene["map_marker_id"] = "a_road_nobody_authored"
    path.write_text(json.dumps(scene), encoding="utf-8")

    with pytest.raises(AdventureBundleError) as raised:
        loader.load("lanterns_of_greymoor", "zh-CN")

    assert "map_marker_id" in str(raised.value)


def test_a_declared_marker_still_loads(tmp_path: Path) -> None:
    loader, _ = _copied_package(tmp_path)

    # 真实包本来就该过这条新校验；不过就是内容与锚点不一致，必须先修内容。
    bundle = loader.load("lanterns_of_greymoor", "zh-CN")

    markers = {
        scene["map_marker_id"]
        for scene in bundle.list("scene")
        if scene.get("map_marker_id")
    }
    assert markers == {
        "mistbound_road", "waykeeper_cottage", "forked_trail", "thorn_glade", "old_shrine",
    }
