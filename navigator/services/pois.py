"""Helpers for visible POIs, disambiguated labels, and GeoJSON features."""
from collections import defaultdict

from navigator.models import Node


def visible_nodes_qs():
    """Searchable/displayable POIs (excludes hidden hallway junctions and hidden nodes)."""
    return Node.objects.exclude(node_type="hallway").exclude(display_setting="hidden")


def poi_label_map() -> dict[str, str]:
    """
    Map node_id -> display label.
    If multiple nodes share the same non-empty name on the same (building_id, floor_index),
    disambiguate them as 'Name (1)', 'Name (2)', ... ordered west to east by longitude.
    """
    rows = list(
        Node.objects.values("node_id", "name", "building_id", "floor_index", "longitude")
    )
    groups: dict[tuple[str | None, int, str], list[dict]] = defaultdict(list)
    labels: dict[str, str] = {}

    for row in rows:
        name = (row["name"] or "").strip()
        if not name:
            labels[row["node_id"]] = row["node_id"]
        else:
            groups[(row["building_id"], row["floor_index"], name)].append(row)

    for (_, _, name), members in groups.items():
        if len(members) == 1:
            labels[members[0]["node_id"]] = name
        else:
            members.sort(key=lambda r: (r["longitude"], r["node_id"]))
            for idx, member in enumerate(members, start=1):
                labels[member["node_id"]] = f"{name} ({idx})"

    return labels


def poi_feature(node: Node, label: str | None = None) -> dict:
    """Serialize a Node as a GeoJSON Point Feature."""
    resolved_label = label or node.name or node.node_id
    return {
        "type": "Feature",
        "geometry": {
            "type": "Point",
            "coordinates": [node.longitude, node.latitude],
        },
        "properties": {
            "node_id": node.node_id,
            "name": node.name,
            "label": resolved_label,
            "node_type": node.node_type,
            "type_label": node.get_node_type_display(),
            "display_setting": node.display_setting,
            "connector_id": node.connector_id or "",
            "building_id": node.building_id or "",
            "floor_index": node.floor_index,
            "floor_label": node.floor_label,
        },
    }
