"""Validation for declarative map contributions carried by content packs."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from PIL import Image, UnidentifiedImageError
from src.engine.travel_graph import JOURNEY_MARKERS, TravelGraphError, parse_network
from src.localization.messages import t


class MapContribution(Protocol):
    kind: str
    key: str
    path: Path


MAP_KINDS = frozenset({"map_definition", "map_location", "map_icon", "map_scene"})
MAP_IMAGE_KINDS = frozenset({"map_icon", "map_scene"})
MAP_ROUTE_TONES = frozenset({
    "primary", "secondary", "teal", "olive", "amber", "crimson", "violet", "muted",
})
MAP_LAYOUT_STYLES = frozenset({"auto", "station", "dot"})

MAX_MAP_BANDS = 12
MAX_MAP_ROUTE_GROUPS = 8
MAX_MAP_EDGES = 1000
MAX_MAP_LABEL_LENGTH = 48
MAX_MAP_SHORT_NAME_LENGTH = 24
MAX_MAP_GLYPH_LENGTH = 2


def _parse_bounded_coord(value: object, *, relative_path: Path, not_number_key: str, out_of_range_key: str) -> float:
    if isinstance(value, bool):
        raise ValueError(t(f"plugin_host.map_validation.{not_number_key}", relative_path=relative_path))
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(t(f"plugin_host.map_validation.{not_number_key}", relative_path=relative_path)) from exc
    if not (-50 <= number <= 50):
        raise ValueError(t(f"plugin_host.map_validation.{out_of_range_key}", relative_path=relative_path))
    return number


def _validate_route_groups(data: dict, relative_path: Path) -> set[str]:
    raw_groups = data.get("route_groups")
    if raw_groups is None:
        return set()
    if not isinstance(raw_groups, list) or len(raw_groups) > MAX_MAP_ROUTE_GROUPS:
        raise ValueError(t("plugin_host.map_validation.route_groups_invalid", relative_path=relative_path))
    group_ids: set[str] = set()
    for group in raw_groups:
        if not isinstance(group, dict):
            raise ValueError(t("plugin_host.map_validation.route_group_not_object", relative_path=relative_path))
        group_id = str(group.get("id") or "").strip()
        if not group_id or group_id in group_ids:
            raise ValueError(t("plugin_host.map_validation.route_group_id_invalid", relative_path=relative_path))
        group_ids.add(group_id)
        label = group.get("label")
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > MAX_MAP_LABEL_LENGTH:
            raise ValueError(t("plugin_host.map_validation.route_group_label_invalid", relative_path=relative_path))
        tone = str(group.get("tone") or "secondary").strip()
        if tone not in MAP_ROUTE_TONES:
            raise ValueError(t("plugin_host.map_validation.route_group_tone_invalid", relative_path=relative_path))
        priority = group.get("priority")
        if priority is not None and (isinstance(priority, bool) or not isinstance(priority, int)):
            raise ValueError(t("plugin_host.map_validation.route_group_priority_invalid", relative_path=relative_path))
    return group_ids


def _validate_bands(data: dict, route_group_ids: set[str], relative_path: Path) -> set[str]:
    raw_bands = data.get("bands")
    if raw_bands is None:
        return set()
    if not isinstance(raw_bands, list) or len(raw_bands) > MAX_MAP_BANDS:
        raise ValueError(t("plugin_host.map_validation.bands_invalid", relative_path=relative_path))
    band_ids: set[str] = set()
    for band in raw_bands:
        if not isinstance(band, dict):
            raise ValueError(t("plugin_host.map_validation.band_not_object", relative_path=relative_path))
        band_id = str(band.get("id") or "").strip()
        if not band_id or band_id in band_ids:
            raise ValueError(t("plugin_host.map_validation.band_id_invalid", relative_path=relative_path))
        band_ids.add(band_id)
        label = band.get("label")
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > MAX_MAP_LABEL_LENGTH:
            raise ValueError(t("plugin_host.map_validation.band_label_invalid", relative_path=relative_path))
        if "y" not in band:
            raise ValueError(t("plugin_host.map_validation.band_y_invalid", relative_path=relative_path))
        _parse_bounded_coord(
            band.get("y"),
            relative_path=relative_path,
            not_number_key="band_y_invalid",
            out_of_range_key="band_y_out_of_range",
        )
        if band.get("divider_after") is not None:
            _parse_bounded_coord(
                band.get("divider_after"),
                relative_path=relative_path,
                not_number_key="band_divider_invalid",
                out_of_range_key="band_divider_out_of_range",
            )
        route_group = band.get("route_group")
        if route_group is not None:
            if not isinstance(route_group, str):
                raise ValueError(t("plugin_host.map_validation.band_route_group_invalid", relative_path=relative_path))
            group_ref = route_group.strip()
            if group_ref and group_ref not in route_group_ids:
                raise ValueError(t("plugin_host.map_validation.band_route_group_unknown", relative_path=relative_path))
    return band_ids


def _validate_edge_groups(raw_edges: Any, route_group_ids: set[str], relative_path: Path) -> None:
    """Check the renderer-only ``group`` field; topology goes through the parser.

    结构检查（端点、自环、里程、独占性）由 ``parse_network`` 一处负责，这里只看
    ``group``：它是画布分组标签，不是图的一部分，parser 会原样忽略。
    """

    if not isinstance(raw_edges, list):
        return
    for edge in raw_edges:
        if not isinstance(edge, dict):
            continue
        group = edge.get("group")
        if group is not None:
            if not isinstance(group, str):
                raise ValueError(t("plugin_host.map_validation.edge_group_invalid", relative_path=relative_path))
            group_ref = group.strip()
            if group_ref and group_ref not in route_group_ids:
                raise ValueError(t("plugin_host.map_validation.edge_group_unknown", relative_path=relative_path))

#: ``TravelGraphError.code`` → 本地化消息键。显式列出来而不是拼字符串：
#: 这些文案是内容作者能看到的唯一反馈，键名拼错会静默退化成通用提示。
_EDGE_MESSAGE_KEYS = {
    "edges_not_array": "edges_not_array",
    "edges_too_many": "edges_too_many",
    "edge_not_object": "edge_not_object",
    "edge_endpoint_missing": "edge_endpoint_missing",
    "edge_self_loop": "edge_self_loop",
    "edge_endpoint_unknown": "edge_endpoint_unknown",
    "edge_endpoint_too_long": "edge_endpoint_too_long",
    "edge_miles_invalid": "edge_miles_invalid",
    "edge_miles_out_of_range": "edge_miles_out_of_range",
    "edge_surface_invalid": "edge_surface_invalid",
    "edge_duplicate": "edge_duplicate",
    "graph_disconnected": "graph_disconnected",
    "edge_triangle_violated": "edge_triangle_violated",
}


def validate_map_image(kind: str, path: Path, relative_path: Path) -> None:
    expected_format = {
        ".png": "PNG",
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".webp": "WEBP",
    }[path.suffix.lower()]
    label = {
        "map_icon": t("plugin_host.map_validation.label_map_icon"),
        "map_scene": t("plugin_host.map_validation.label_map_scene"),
    }[kind]
    try:
        with Image.open(path) as image:
            width, height = image.size
            if image.format != expected_format:
                raise ValueError(t("plugin_host.map_validation.image_content_extension_mismatch", label=label, relative_path=relative_path))
            limit = 16_000_000 if kind == "map_icon" else 40_000_000
            max_side = 4096 if kind == "map_icon" else 8192
            if width < 1 or height < 1 or width > max_side or height > max_side or width * height > limit:
                raise ValueError(t("plugin_host.map_validation.image_dimensions_out_of_range", label=label, relative_path=relative_path))
            image.verify()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(t("plugin_host.map_validation.image_unreadable", label=label, relative_path=relative_path)) from exc


def _location_index(items: Sequence[MapContribution]) -> dict[str, dict[str, Any]]:
    """``map_location`` id → its JSON, for the cross-contribution checks.

    A location that cannot be re-read here is skipped rather than reported: the
    per-file pass already produced the real message, and repeating it as a
    reference error would point the author at the wrong field.
    """

    locations: dict[str, dict[str, Any]] = {}
    for item in items:
        if item.kind != "map_location" or not item.key:
            continue
        try:
            data = json.loads(item.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            locations[item.key] = data
    return locations


def _connection_tokens(locations: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """token → location id, mirroring ``MapGraph.vue``'s ``nameIdx``.

    ``connected_to`` may name a location by id or by name; the component
    indexes both and writes ``id`` last, so an id wins a collision.  Mirroring
    it exactly is the point: a map that draws must also validate.
    """

    tokens: dict[str, str] = {}
    for ref, data in locations.items():
        name = str(data.get("name") or "").strip()
        if name:
            tokens[name] = ref
    for ref in locations:
        tokens[ref] = ref
    return tokens


def check_journey_connections(
    definition: Mapping[str, Any],
    locations: Mapping[str, Mapping[str, Any]],
    *,
    relative_path: Path,
) -> None:
    """``connected_to`` and ``edges`` must describe the same graph.

    Only checked when the map declares ``edges``: a map without them does not
    take part in journeying, and its ``connected_to`` is drawing-only.

    Pairs are unordered because both sources are: the component dedupes either
    direction, and an author may write only one side of a connection.
    """

    raw_edges = definition.get("edges")
    if raw_edges is None:
        return
    nodes = definition.get("nodes")
    if not isinstance(nodes, list):
        return
    node_refs = [
        str(node.get("location_ref") or "").strip()
        for node in nodes
        if isinstance(node, dict)
    ]
    try:
        network = parse_network(
            node_refs, raw_edges, require_connected=False, require_triangle=False,
        )
    except TravelGraphError:
        # ``validate_map_definition`` already reported the real problem;
        # repeating it here would only produce a second, worse message.
        return

    walkable = {frozenset({edge.from_ref, edge.to_ref}) for edge in network.edges}

    tokens = _connection_tokens(locations)
    known = set(node_refs)
    drawn: set[frozenset[str]] = set()
    for ref in node_refs:
        raw = locations.get(ref, {}).get("connected_to")
        if not isinstance(raw, list):
            continue
        for token in raw:
            other = tokens.get(str(token).strip())
            if other is None or other == ref or other not in known:
                continue
            drawn.add(frozenset({ref, other}))

    # A drawn road the party cannot walk is the one a player actually hits: the
    # panel invites the click.  The invisible option is reported second.
    for pair in sorted(drawn - walkable, key=lambda pair: tuple(sorted(pair))):
        left, right = sorted(pair)
        raise ValueError(t(
            "plugin_host.map_validation.journey_connection_without_edge",
            relative_path=relative_path, from_ref=left, to_ref=right,
        ))
    for pair in sorted(walkable - drawn, key=lambda pair: tuple(sorted(pair))):
        left, right = sorted(pair)
        raise ValueError(t(
            "plugin_host.map_validation.journey_edge_without_connection",
            relative_path=relative_path, from_ref=left, to_ref=right,
        ))


def validate_map_references(items: Sequence[MapContribution], plugin_dir: Path) -> None:
    keys_by_kind = {
        kind: {item.key for item in items if item.kind == kind}
        for kind in MAP_IMAGE_KINDS
    }
    locations = _location_index(items)
    for item in items:
        if item.kind not in {"map_definition", "map_location"}:
            continue
        data = json.loads(item.path.read_text(encoding="utf-8"))
        references: list[tuple[str, str, str]] = []
        if item.kind == "map_definition":
            references.append(("background", str(data.get("background") or ""), "map_scene"))
            nodes = data.get("nodes") if isinstance(data.get("nodes"), list) else []
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                references.extend([
                    ("nodes.icon", str(node.get("icon") or ""), "map_icon"),
                    ("nodes.image", str(node.get("image") or ""), "map_scene"),
                ])
        else:
            references.extend([
                ("icon", str(data.get("icon") or ""), "map_icon"),
                ("image", str(data.get("image") or ""), "map_scene"),
            ])
        for field, reference, target_kind in references:
            if reference and reference not in keys_by_kind[target_kind]:
                relative_path = item.path.relative_to(plugin_dir)
                raise ValueError(t("plugin_host.map_validation.reference_missing", relative_path=relative_path, field=field, reference=reference))
        if item.kind == "map_definition":
            check_journey_connections(
                data, locations, relative_path=item.path.relative_to(plugin_dir),
            )


def validate_map_definition(data: dict, relative_path: Path) -> None:
    if data.get("schema_version") != 1:
        raise ValueError(t("plugin_host.map_validation.schema_version_invalid", relative_path=relative_path))
    if str(data.get("mode") or "graph") != "graph":
        raise ValueError(t("plugin_host.map_validation.mode_unsupported", relative_path=relative_path))
    layout_style = data.get("layout_style")
    if layout_style is not None:
        if not isinstance(layout_style, str) or layout_style.strip() not in MAP_LAYOUT_STYLES:
            raise ValueError(t("plugin_host.map_validation.layout_style_unsupported", relative_path=relative_path))
    route_group_ids = _validate_route_groups(data, relative_path)
    band_ids = _validate_bands(data, route_group_ids, relative_path)
    _validate_edge_groups(data.get("edges"), route_group_ids, relative_path)
    value = data.get("worlds")
    if value is not None and (
        not isinstance(value, list)
        or len(value) > 128
        or any(not isinstance(item, str) or not item.strip() for item in value)
    ):
        raise ValueError(t("plugin_host.map_validation.worlds_invalid", relative_path=relative_path))
    background = data.get("background")
    if background is not None and not isinstance(background, str):
        raise ValueError(t("plugin_host.map_validation.background_reference_invalid", relative_path=relative_path))
    nodes = data.get("nodes", [])
    if not isinstance(nodes, list) or len(nodes) > 500:
        raise ValueError(t("plugin_host.map_validation.nodes_invalid", relative_path=relative_path))
    refs: set[str] = set()
    ordered_refs: list[str] = []
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError(t("plugin_host.map_validation.node_not_object", relative_path=relative_path))
        location_ref = str(node.get("location_ref") or "").strip()
        if not location_ref or location_ref in refs:
            raise ValueError(t("plugin_host.map_validation.node_location_ref_invalid", relative_path=relative_path))
        refs.add(location_ref)
        ordered_refs.append(location_ref)
        has_x = "x" in node
        has_y = "y" in node
        if has_x != has_y:
            raise ValueError(t("plugin_host.map_validation.node_xy_incomplete", relative_path=relative_path))
        if has_x:
            try:
                x = float(node["x"])
                y = float(node["y"])
            except (TypeError, ValueError) as exc:
                raise ValueError(t("plugin_host.map_validation.node_xy_not_number", relative_path=relative_path)) from exc
            if not (-50 <= x <= 50 and -50 <= y <= 50):
                raise ValueError(t("plugin_host.map_validation.node_xy_out_of_range", relative_path=relative_path))
        if node.get("icon") is not None and not isinstance(node.get("icon"), str):
            raise ValueError(t("plugin_host.map_validation.node_icon_invalid", relative_path=relative_path))
        if node.get("image") is not None and not isinstance(node.get("image"), str):
            raise ValueError(t("plugin_host.map_validation.node_image_invalid", relative_path=relative_path))
        short_name = node.get("short_name")
        if short_name is not None and (
            not isinstance(short_name, str) or len(short_name.strip()) > MAX_MAP_SHORT_NAME_LENGTH
        ):
            raise ValueError(t("plugin_host.map_validation.node_short_name_invalid", relative_path=relative_path))
        glyph = node.get("glyph")
        if glyph is not None and (
            not isinstance(glyph, str) or len(glyph.strip()) > MAX_MAP_GLYPH_LENGTH
        ):
            raise ValueError(t("plugin_host.map_validation.node_glyph_invalid", relative_path=relative_path))
        if node.get("hub") is not None and not isinstance(node.get("hub"), bool):
            raise ValueError(t("plugin_host.map_validation.node_hub_invalid", relative_path=relative_path))
        band = node.get("band")
        if band is not None:
            if not isinstance(band, str):
                raise ValueError(t("plugin_host.map_validation.node_band_invalid", relative_path=relative_path))
            band_ref = band.strip()
            if band_ref and band_ref not in band_ids:
                raise ValueError(t("plugin_host.map_validation.node_band_unknown", relative_path=relative_path))
        # ``journey_marker`` 只有两个合法值：它是"到了这里会不会有事"的声明，
        # 不是自由标签。未知值当没有会让作者以为自己写对了，所以直接拒绝。
        marker = node.get("journey_marker")
        if marker is not None and str(marker).strip().casefold() not in JOURNEY_MARKERS:
            raise ValueError(t(
                "plugin_host.map_validation.node_journey_marker_invalid",
                marker=marker, relative_path=relative_path,
            ))
    default_view = data.get("default_view")
    if default_view is not None:
        if not isinstance(default_view, dict):
            raise ValueError(t("plugin_host.map_validation.default_view_not_object", relative_path=relative_path))
        try:
            zoom = float(default_view.get("zoom", 1))
        except (TypeError, ValueError) as exc:
            raise ValueError(t("plugin_host.map_validation.zoom_not_number", relative_path=relative_path)) from exc
        if not 0.25 <= zoom <= 8:
            raise ValueError(t("plugin_host.map_validation.zoom_out_of_range", relative_path=relative_path))
    _validate_edges(data.get("edges"), ordered_refs, relative_path)
    _validate_journey(data.get("journey"), relative_path)


#: A journey key is a canonical content key, never a display name.
_JOURNEY_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
_JOURNEY_REF_KEYS = frozenset({"source", "source_kind", "source_id", "kind", "id", "digest"})


def _validate_journey(raw: Any, relative_path: Path) -> None:
    """The map's ``journey`` block: which landscape, and which table.

    Only the shape is checked here.  Whether the named table exists, and
    whether it covers the named landscape, needs the content catalog -- a
    question for the ruleset that owns the reference, not for the generic map
    validator.  Rejecting a wrong *kind* here is still worth doing: it is the
    mistake an author makes by hand, and it reads as a typo, not as a missing
    content pack.
    """

    if raw is None:
        return
    if not isinstance(raw, dict):
        raise ValueError(t("plugin_host.map_validation.journey_not_object", relative_path=relative_path))
    extra = sorted(set(raw) - {"environment", "event_table_ref"})
    if extra:
        raise ValueError(t(
            "plugin_host.map_validation.journey_unknown_field",
            field=extra[0], relative_path=relative_path,
        ))
    environment = raw.get("environment")
    if environment is not None:
        text = str(environment).strip()
        if not _JOURNEY_KEY_RE.fullmatch(text):
            raise ValueError(t(
                "plugin_host.map_validation.journey_environment_invalid",
                environment=environment, relative_path=relative_path,
            ))
    reference = raw.get("event_table_ref")
    if reference is None:
        if not raw:
            # 一个空的 journey 块什么也没说，却看起来像是配置过了。
            raise ValueError(t("plugin_host.map_validation.journey_empty", relative_path=relative_path))
        return
    _validate_journey_ref(reference, relative_path)
    if environment is None:
        # 没有环境的多环境表会静默不采样；引用与土地必须一起声明。
        raise ValueError(t("plugin_host.map_validation.journey_environment_required", relative_path=relative_path))


def _validate_journey_ref(reference: Any, relative_path: Path) -> None:
    if isinstance(reference, str):
        kind, _, ref_id = reference.strip().partition(":")
        if kind != "event_table" or not _JOURNEY_KEY_RE.fullmatch(ref_id):
            raise ValueError(t(
                "plugin_host.map_validation.journey_ref_invalid",
                reference=reference, relative_path=relative_path,
            ))
        return
    if not isinstance(reference, dict):
        raise ValueError(t(
            "plugin_host.map_validation.journey_ref_invalid",
            reference=reference, relative_path=relative_path,
        ))
    extra = sorted(set(reference) - _JOURNEY_REF_KEYS)
    if extra:
        raise ValueError(t(
            "plugin_host.map_validation.journey_ref_invalid",
            reference=reference, relative_path=relative_path,
        ))
    if reference.get("kind") != "event_table":
        raise ValueError(t(
            "plugin_host.map_validation.journey_ref_invalid",
            reference=reference, relative_path=relative_path,
        ))
    if not _JOURNEY_KEY_RE.fullmatch(str(reference.get("id") or "")):
        raise ValueError(t(
            "plugin_host.map_validation.journey_ref_invalid",
            reference=reference, relative_path=relative_path,
        ))
    for field in ("source", "source_kind", "source_id", "digest"):
        value = reference.get(field)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(t(
                "plugin_host.map_validation.journey_ref_invalid",
                reference=reference, relative_path=relative_path,
            ))


_NETWORK_EDGE_KEYS = ("from_ref", "to_ref", "miles", "surface")


def _edges_are_a_network(raw_edges: Any) -> bool:
    """Whether this array is a priced road network or a drawing.

    A presentation edge names a pair of places (``from`` / ``to``) so the canvas
    can draw a line; a network edge also prices it (``from_ref`` / ``to_ref`` /
    ``miles`` / ``surface``).  One network key decides the whole array: a road
    that forgot ``to_ref`` must fail as a road, not pass as a drawing with one
    unreadable key.  A non-list returns ``True`` so the parser produces its own
    "edges must be an array" message instead of this helper inventing one.
    """

    if not isinstance(raw_edges, list):
        return True
    for edge in raw_edges:
        if not isinstance(edge, dict):
            return True  # the parser reports it, with its index
        if any(key in edge for key in _NETWORK_EDGE_KEYS):
            return True
    return False


def _validate_presentation_endpoints(raw_edges: list[Any], relative_path: Path) -> None:
    """The drawing's own two rules: two named ends, and they are not the same.

    A canvas edge is a line between two places; a line from a place to itself
    draws nothing a player can use, and an edge with one end missing is a typo
    that would show up as a dangling line nobody can explain later.
    """

    for edge in raw_edges:
        source = edge.get("from")
        target = edge.get("to")
        if (
            not isinstance(source, str)
            or not isinstance(target, str)
            or not source.strip()
            or not target.strip()
            or source.strip() == target.strip()
        ):
            raise ValueError(t(
                "plugin_host.map_validation.edge_endpoints_invalid",
                relative_path=relative_path,
            ))


def _validate_edges(raw_edges: Any, node_refs: list[str], relative_path: Path) -> None:
    """Check ``edges`` through the same parser the runtime will use.

    Sharing the parser matters more than it looks: a map that validates here
    but throws in ``plan_journey`` would only fail at the table, mid-session,
    in front of players.  ``edges`` absent means "this map has no topology",
    which is a legal statement, not a missing field.  A presentation-only array
    is skipped: it has no distance to price, and its endpoints and groups are
    checked by the canvas validator.
    """

    if not _edges_are_a_network(raw_edges):
        _validate_presentation_endpoints(raw_edges, relative_path)
        return
    try:
        parse_network(node_refs, raw_edges)
    except TravelGraphError as exc:
        key = _EDGE_MESSAGE_KEYS.get(exc.code, "edges_invalid")
        raise ValueError(t(
            f"plugin_host.map_validation.{key}",
            relative_path=relative_path,
            **exc.detail,
        )) from exc
