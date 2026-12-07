"""Convert map definitions and assets into the public map presentation."""

from __future__ import annotations

from typing import Any

from src.plugin_host.map_validation import (
    MAP_LAYOUT_STYLES,
    MAP_ROUTE_TONES,
    MAX_MAP_BANDS,
    MAX_MAP_EDGES,
    MAX_MAP_GLYPH_LENGTH,
    MAX_MAP_LABEL_LENGTH,
    MAX_MAP_ROUTE_GROUPS,
    MAX_MAP_SHORT_NAME_LENGTH,
)

from .selection import map_definition_ref


def apply_map_presentation(
    locations: list[dict[str, Any]],
    active_map: dict[str, Any] | None,
    assets: dict[str, list[dict[str, Any]]],
) -> None:
    definition_plugin = str((active_map or {}).get("plugin_id") or "")
    nodes = active_map.get("nodes", []) if isinstance(active_map, dict) else []
    band_ids = {
        str(band.get("id") or "").strip()
        for band in (active_map.get("bands") if isinstance(active_map, dict) and isinstance(active_map.get("bands"), list) else [])
        if isinstance(band, dict) and str(band.get("id") or "").strip()
    }
    nodes_by_reference = {
        str(node.get("location_ref") or ""): node
        for node in nodes
        if isinstance(node, dict) and str(node.get("location_ref") or "")
    }
    for location in locations:
        location_id = str(location.get("id") or "")
        location_name = str(location.get("name") or "")
        node = nodes_by_reference.get(location_id) or nodes_by_reference.get(location_name) or {}
        x = bounded_number(node.get("x"), -50, 50)
        y = bounded_number(node.get("y"), -50, 50)
        if x is not None and y is not None:
            location["x"] = x
            location["y"] = y
        short_name = _trimmed_text(node.get("short_name"), MAX_MAP_SHORT_NAME_LENGTH)
        if short_name:
            location["short_name"] = short_name
        glyph = _trimmed_text(node.get("glyph"), MAX_MAP_GLYPH_LENGTH)
        if glyph:
            location["glyph"] = glyph
        if isinstance(node.get("hub"), bool):
            location["hub"] = node["hub"]
        band = str(node.get("band") or "").strip()
        if band and (not band_ids or band in band_ids):
            location["band"] = band
        source_plugin = definition_plugin if node else str(location.get("plugin_id") or "")
        icon = find_asset(
            assets.get("icons", []),
            source_plugin,
            node.get("icon") or location.get("icon"),
        )
        scene = find_asset(
            assets.get("scenes", []),
            source_plugin,
            node.get("image") or location.get("image"),
        )
        if icon:
            location["icon_asset"] = icon
            location["icon_url"] = icon.get("url", "")
        if scene:
            location["image_asset"] = scene
            location["image_url"] = scene.get("url", "")


def public_map_definition(
    definition: dict[str, Any] | None,
    assets: dict[str, list[dict[str, Any]]],
    *,
    visible_locations: list[dict[str, Any]] | None = None,
    restrict_to_visible: bool = False,
) -> dict[str, Any] | None:
    if not definition:
        return None
    plugin_id = str(definition.get("plugin_id") or "")
    background = find_asset(assets.get("scenes", []), plugin_id, definition.get("background"))
    default_view = (
        definition.get("default_view")
        if isinstance(definition.get("default_view"), dict)
        else {}
    )
    layout_style = str(definition.get("layout_style") or "auto").strip()
    if layout_style not in MAP_LAYOUT_STYLES:
        layout_style = "auto"

    all_groups = _normalize_route_groups(definition.get("route_groups"))
    group_ids = {group["id"] for group in all_groups}
    all_bands = _normalize_bands(definition.get("bands"), group_ids)
    all_edges = _normalize_edges(definition.get("edges"), group_ids)

    visible_bands = _filter_bands_for_viewer(
        all_bands, definition.get("nodes"), visible_locations, restrict_to_visible=restrict_to_visible,
    )
    visible_edges = _filter_edges_for_viewer(
        all_edges, visible_locations, restrict_to_visible=restrict_to_visible,
    )
    visible_groups = _filter_route_groups_for_viewer(
        all_groups,
        all_bands=all_bands,
        all_edges=all_edges,
        visible_bands=visible_bands,
        visible_edges=visible_edges,
        restrict_to_visible=restrict_to_visible,
    )

    payload: dict[str, Any] = {
        "id": map_definition_ref(definition),
        "source_id": str(definition.get("id") or ""),
        "name": str(definition.get("name") or definition.get("id") or ""),
        "description": str(definition.get("description") or ""),
        "mode": "graph",
        "layout_style": layout_style,
        "plugin_id": plugin_id,
        "plugin_name": str(definition.get("plugin_name") or ""),
        "background": background,
        "default_view": {
            "x": bounded_number(default_view.get("x"), -50, 50) or 0,
            "y": bounded_number(default_view.get("y"), -50, 50) or 0,
            "zoom": bounded_number(default_view.get("zoom"), 0.25, 8) or 1,
        },
    }
    if visible_bands:
        payload["bands"] = visible_bands
    if visible_groups:
        payload["route_groups"] = visible_groups
    if visible_edges:
        payload["edges"] = visible_edges
    return payload


def _trimmed_text(value: Any, max_length: int) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text[:max_length] if text else ""


def _normalize_route_groups(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    groups: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw[:MAX_MAP_ROUTE_GROUPS]):
        if not isinstance(item, dict):
            continue
        group_id = str(item.get("id") or "").strip()
        label = _trimmed_text(item.get("label"), MAX_MAP_LABEL_LENGTH)
        if not group_id or not label or group_id in seen:
            continue
        tone = str(item.get("tone") or "secondary").strip()
        if tone not in MAP_ROUTE_TONES:
            tone = "secondary"
        raw_priority = item.get("priority")
        priority = raw_priority if isinstance(raw_priority, int) and not isinstance(raw_priority, bool) else index
        seen.add(group_id)
        groups.append({
            "id": group_id,
            "label": label,
            "tone": tone,
            "priority": priority,
        })
    return groups


def _normalize_bands(raw: Any, group_ids: set[str]) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    bands: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw[:MAX_MAP_BANDS]:
        if not isinstance(item, dict):
            continue
        band_id = str(item.get("id") or "").strip()
        label = _trimmed_text(item.get("label"), MAX_MAP_LABEL_LENGTH)
        y = bounded_number(item.get("y"), -50, 50)
        if not band_id or not label or y is None or band_id in seen:
            continue
        seen.add(band_id)
        entry: dict[str, Any] = {"id": band_id, "label": label, "y": y}
        divider = bounded_number(item.get("divider_after"), -50, 50)
        if divider is not None:
            entry["divider_after"] = divider
        route_group = str(item.get("route_group") or "").strip()
        if route_group and route_group in group_ids:
            entry["route_group"] = route_group
        bands.append(entry)
    return bands


def _normalize_edges(raw: Any, group_ids: set[str]) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    edges: list[dict[str, Any]] = []
    for item in raw[:MAX_MAP_EDGES]:
        if not isinstance(item, dict):
            continue
        source = str(item.get("from") or "").strip()
        target = str(item.get("to") or "").strip()
        if not source or not target or source == target:
            continue
        entry: dict[str, Any] = {"from": source, "to": target}
        group = str(item.get("group") or "").strip()
        if group and group in group_ids:
            entry["group"] = group
        edges.append(entry)
    return edges


def _filter_bands_for_viewer(
    bands: list[dict[str, Any]],
    raw_nodes: Any,
    visible_locations: list[dict[str, Any]] | None,
    *,
    restrict_to_visible: bool,
) -> list[dict[str, Any]]:
    if not bands or not restrict_to_visible or visible_locations is None:
        return bands
    referenced_bands = {
        str(node.get("band") or "").strip()
        for node in (raw_nodes if isinstance(raw_nodes, list) else [])
        if isinstance(node, dict) and str(node.get("band") or "").strip()
    }
    visible_bands = {
        str(loc.get("band") or "").strip()
        for loc in visible_locations
        if isinstance(loc, dict) and str(loc.get("band") or "").strip()
    }
    return [
        band for band in bands
        if band["id"] not in referenced_bands or band["id"] in visible_bands
    ]


def _filter_edges_for_viewer(
    edges: list[dict[str, Any]],
    visible_locations: list[dict[str, Any]] | None,
    *,
    restrict_to_visible: bool,
) -> list[dict[str, Any]]:
    if not edges:
        return []
    if visible_locations is None:
        return [] if restrict_to_visible else edges
    token_to_id: dict[str, str] = {}
    for loc in visible_locations:
        if not isinstance(loc, dict):
            continue
        canonical = str(loc.get("id") or loc.get("name") or "").strip()
        if not canonical:
            continue
        for token in (loc.get("id"), loc.get("name")):
            key = str(token or "").strip()
            if key:
                token_to_id.setdefault(key, canonical)
    filtered: list[dict[str, Any]] = []
    for edge in edges:
        src = token_to_id.get(edge["from"])
        dst = token_to_id.get(edge["to"])
        if src and dst and src != dst:
            resolved = {**edge, "from": src, "to": dst}
            filtered.append(resolved)
        elif not restrict_to_visible:
            filtered.append(edge)
    return filtered


def _filter_route_groups_for_viewer(
    groups: list[dict[str, Any]],
    *,
    all_bands: list[dict[str, Any]],
    all_edges: list[dict[str, Any]],
    visible_bands: list[dict[str, Any]],
    visible_edges: list[dict[str, Any]],
    restrict_to_visible: bool,
) -> list[dict[str, Any]]:
    if not groups or not restrict_to_visible:
        return groups
    referenced_in_all = {
        *(str(band.get("route_group") or "") for band in all_bands if band.get("route_group")),
        *(str(edge.get("group") or "") for edge in all_edges if edge.get("group")),
    }
    referenced_in_visible = {
        *(str(band.get("route_group") or "") for band in visible_bands if band.get("route_group")),
        *(str(edge.get("group") or "") for edge in visible_edges if edge.get("group")),
    }
    return [
        group for group in groups
        if group["id"] not in referenced_in_all or group["id"] in referenced_in_visible
    ]


def find_asset(
    assets: list[dict[str, Any]],
    plugin_id: str,
    reference: Any,
) -> dict[str, Any] | None:
    asset_id = str(reference or "").strip()
    if not asset_id:
        return None
    for asset in assets:
        if plugin_id and str(asset.get("plugin_id") or "") != plugin_id:
            continue
        if asset_id in {str(asset.get("id") or ""), str(asset.get("ref") or "")}:
            return asset
    return None


def bounded_number(value: Any, minimum: float, maximum: float) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if minimum <= number <= maximum else None
