"""
Data-driven graph ingestion pipeline.

Folder convention:
- data/<building_id>/<floor_slug>/
    - meta.json      (building_id, floor_index, floor_label, image_filename, corners, [building_name])
    - nodes.geojson  (GeoJSON FeatureCollection of Points: name, type, keywords, connector_id)
    - edges.geojson  (GeoJSON FeatureCollection of LineStrings: corridor geometries)
- data/<building_id>/connectors.json  (optional explicit inter-building/outdoor links)
- data/outdoor/{nodes.geojson, edges.geojson, connectors.json}  (optional campus outdoor network)
- static/floorplans/<building_id>/<image_filename>  (georeferenced floor plan PNG)
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction

from navigator.models import (
    CONNECTOR_NODE_TYPES,
    Edge,
    FloorOverlay,
    Node,
    default_display_setting,
)

from . import routing
from .geo import VERTICAL_FLOOR_HEIGHT_M, estimate_cost_seconds, haversine_m, local_xy_m

VALID_NODE_TYPES = {choice[0] for choice in Node.NODE_TYPE_CHOICES}
VALID_EDGE_TYPES = {choice[0] for choice in Edge.EDGE_TYPE_CHOICES}
MAX_SHAFT_HORIZ_DRIFT_M = 15.0
TIFF_MAGIC_HEADERS = (b"II*\x00", b"MM\x00*")


class IngestionError(Exception):
    """Raised when input files are missing or structurally invalid."""


@dataclass
class IngestionReport:
    floors_discovered: int = 0
    overlays_upserted: int = 0
    overlays_deleted: int = 0
    pois_count: int = 0
    junctions_count: int = 0
    nodes_created: int = 0
    nodes_updated: int = 0
    nodes_deleted: int = 0
    edges_created: int = 0
    edges_updated: int = 0
    edges_deleted: int = 0
    connector_edges_count: int = 0
    zero_length_skipped: int = 0
    connected_components: int = 0
    warnings: list[str] = field(default_factory=list)


def _floor_token(floor_index: int) -> str:
    return f"F{floor_index}" if floor_index >= 0 else f"FB{abs(floor_index)}"


def _load_json(path: Path, label: str) -> object:
    if not path.is_file():
        raise IngestionError(f"File {label} tidak ditemukan: {path}")
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise IngestionError(f"Gagal membaca JSON {label} ({path}): {exc}") from exc


def _find_companion_file(folder: Path, stem: str, required: bool = True) -> Path | None:
    for ext in (".geojson", ".json"):
        candidate = folder / f"{stem}{ext}"
        if candidate.is_file():
            return candidate
    if required:
        raise IngestionError(f"File '{stem}.geojson' (atau '{stem}.json') tidak ditemukan di {folder}")
    return None


def _resolve_floorplan_image(
    plans_root: Path,
    building_id: str,
    meta_folder: Path,
    image_filename: str,
) -> tuple[str, Path, bool]:
    """
    Resolve floorplan image under `plans_root`, supporting omitted extensions (.png/.jpg/.webp)
    and checking both `building_id` and the data folder's parent name.
    """
    has_ext = bool(Path(image_filename).suffix)
    candidates = (
        [image_filename]
        if has_ext
        else [image_filename, f"{image_filename}.png", f"{image_filename}.jpg", f"{image_filename}.webp"]
    )

    subdirs: list[str] = []
    for sub in (building_id, meta_folder.parent.name):
        if sub and sub not in subdirs:
            subdirs.append(sub)

    for sub in subdirs:
        for fname in candidates:
            full = plans_root / sub / fname
            if full.is_file():
                rel = full.resolve().relative_to(plans_root.resolve()).as_posix()
                return f"floorplans/{rel}", full, True

    if plans_root.is_dir():
        rglob_candidates = [c for c in candidates if Path(c).suffix]
        for fname in rglob_candidates:
            matches = [m for m in sorted(plans_root.rglob(fname)) if m.is_file()]
            if matches:
                rel = matches[0].relative_to(plans_root).as_posix()
                return f"floorplans/{rel}", matches[0], True

    default_fname = image_filename if has_ext else f"{image_filename}.png"
    fallback = plans_root / building_id / default_fname
    return f"floorplans/{building_id}/{default_fname}", fallback, False


def _validate_floorplan_file(img_path: Path, meta_path: Path) -> None:
    """Reject non-web raster formats (e.g. GeoTIFF renamed to .png) that browsers cannot render."""
    if not img_path.is_file():
        return
    try:
        with img_path.open("rb") as fh:
            header = fh.read(4)
    except OSError:
        return
    if header in TIFF_MAGIC_HEADERS:
        raise IngestionError(
            f"Gambar denah {img_path} berformat TIFF/GeoTIFF (direferensikan oleh {meta_path}); "
            f"ekspor sebagai PNG/WebP/JPEG agar dapat dirender browser."
        )


def _extract_node_records(payload: object, source_path: Path) -> list[dict]:
    """Normalize GeoJSON FeatureCollection or plain JSON node list into uniform dicts."""
    if isinstance(payload, dict) and payload.get("type") == "FeatureCollection":
        features = payload.get("features")
        if not isinstance(features, list):
            raise IngestionError(f"GeoJSON {source_path} tidak memiliki daftar 'features'.")
        records: list[dict] = []
        for idx, feat in enumerate(features, start=1):
            geom = feat.get("geometry") or {}
            coords = geom.get("coordinates")
            if geom.get("type") != "Point" or not isinstance(coords, list) or len(coords) < 2:
                raise IngestionError(f"Feature node #{idx} di {source_path} harus berupa Point [lng, lat].")
            props = dict(feat.get("properties") or {})
            props["longitude"] = float(coords[0])
            props["latitude"] = float(coords[1])
            records.append(props)
        return records

    raw_list = payload.get("nodes") if isinstance(payload, dict) else payload
    if not isinstance(raw_list, list):
        raise IngestionError(f"Format {source_path} harus berupa GeoJSON FeatureCollection atau list JSON.")

    records = []
    for idx, item in enumerate(raw_list, start=1):
        if not isinstance(item, dict):
            raise IngestionError(f"Entri node #{idx} di {source_path} harus berupa object JSON.")
        lng = item.get("longitude", item.get("lng"))
        lat = item.get("latitude", item.get("lat"))
        if lng is None or lat is None:
            raise IngestionError(f"Entri node #{idx} di {source_path} wajib memiliki longitude/latitude.")
        rec = dict(item)
        rec["longitude"] = float(lng)
        rec["latitude"] = float(lat)
        records.append(rec)
    return records


def _parse_scope_nodes_and_edges(
    *,
    building_id: str | None,
    floor_index: int,
    floor_label: str,
    nodes_path: Path | None,
    edges_path: Path | None,
    snap_tol: float,
    fallback_coords: list[list[float]] | None,
    warnings: list[str],
) -> tuple[list[dict], list[dict], int, int, int]:
    """
    Parse one floor (or outdoor) scope into:
      - node_specs (POIs + snapped hallway junctions)
      - edge_specs (undirected corridor segments referencing node_ids)
      - poi_count, junction_count, zero_length_skipped
    """
    scope_prefix = building_id or "OUTDOOR"
    ftok = _floor_token(floor_index)

    raw_nodes = _extract_node_records(_load_json(nodes_path, "nodes"), nodes_path) if nodes_path else []
    raw_edges_payload = _load_json(edges_path, "edges") if edges_path else None

    lats = [r["latitude"] for r in raw_nodes]
    if not lats and fallback_coords:
        lats = [float(c[1]) for c in fallback_coords]
    ref_lat = sum(lats) / len(lats) if lats else -6.37

    clusters: list[tuple[float, float]] = []
    clusters_xy: list[tuple[float, float]] = []
    poi_cluster_map: dict[int, dict] = {}
    local_ids: set[str] = set()
    seen_connectors_on_floor: set[str] = set()

    def add_cluster(lng: float, lat: float) -> int:
        idx = len(clusters)
        clusters.append((lng, lat))
        clusters_xy.append(local_xy_m(lng, lat, ref_lat))
        return idx

    def snap_coord(lng: float, lat: float) -> int:
        x, y = local_xy_m(lng, lat, ref_lat)
        best_idx = None
        best_dist = snap_tol
        for c_idx, (cx, cy) in enumerate(clusters_xy):
            d = math.hypot(x - cx, y - cy)
            if d <= best_dist:
                best_dist = d
                best_idx = c_idx
        return best_idx if best_idx is not None else add_cluster(lng, lat)

    reserved_fids = {
        int(r["fid"])
        for r in raw_nodes
        if not (r.get("node_id") or r.get("id")) and r.get("fid") is not None
    }
    used_auto_nums: set[int] = set()
    next_auto_num = 1

    for idx, rec in enumerate(raw_nodes, start=1):
        lng, lat = rec["longitude"], rec["latitude"]
        raw_id = rec.get("node_id") or rec.get("id")
        if raw_id:
            node_id = str(raw_id).strip()
        else:
            fid = rec.get("fid")
            if fid is not None:
                fid_num = int(fid)
            else:
                while next_auto_num in reserved_fids or next_auto_num in used_auto_nums:
                    next_auto_num += 1
                fid_num = next_auto_num
                next_auto_num += 1
            used_auto_nums.add(fid_num)
            node_id = f"{scope_prefix}-{ftok}-P{fid_num:03d}"

        if node_id in local_ids:
            raise IngestionError(f"Duplicate node_id '{node_id}' di {nodes_path}")
        local_ids.add(node_id)

        raw_type = str(rec.get("node_type") or rec.get("type") or "poi").strip().lower()
        if raw_type == "facility":
            node_type = "poi"
        elif raw_type in VALID_NODE_TYPES:
            node_type = raw_type
        else:
            warnings.append(
                f"Tipe node tidak dikenal '{raw_type}' pada {node_id} ({nodes_path}); dipetakan ke 'poi'."
            )
            node_type = "poi"

        raw_connector = str(rec.get("connector_id") or "").strip()
        if raw_connector and node_type not in CONNECTOR_NODE_TYPES:
            warnings.append(
                f"connector_id '{raw_connector}' pada {node_id} ({nodes_path}) diabaikan "
                f"karena tipe '{node_type}' bukan 'stairs' atau 'lift'."
            )
            raw_connector = ""
        elif raw_connector:
            if raw_connector in seen_connectors_on_floor:
                warnings.append(
                    f"connector_id duplikat '{raw_connector}' pada {node_id} ({nodes_path}) di lantai {floor_index}; diabaikan."
                )
                raw_connector = ""
            else:
                seen_connectors_on_floor.add(raw_connector)

        c_idx = add_cluster(lng, lat)
        poi_cluster_map[c_idx] = {
            "node_id": node_id,
            "name": str(rec.get("name") or "").strip(),
            "longitude": lng,
            "latitude": lat,
            "building_id": building_id,
            "floor_index": floor_index,
            "floor_label": floor_label,
            "node_type": node_type,
            "keywords": str(rec.get("keywords") or "").strip(),
            "connector_id": raw_connector,
        }

    snapped_segments: dict[tuple[int, int], dict] = {}
    explicit_edges: list[dict] = []
    zero_length_skipped = 0

    def parse_edge_type(props: dict, ctx: str) -> str:
        etype = str(props.get("edge_type") or "walk").strip().lower()
        if etype not in VALID_EDGE_TYPES:
            warnings.append(f"edge_type tidak dikenal '{etype}' pada {ctx}; dipetakan ke 'walk'.")
            return "walk"
        return etype

    if raw_edges_payload is not None:
        if isinstance(raw_edges_payload, dict) and raw_edges_payload.get("type") == "FeatureCollection":
            features = raw_edges_payload.get("features")
            if not isinstance(features, list):
                raise IngestionError(f"GeoJSON {edges_path} tidak memiliki daftar 'features'.")
            for idx, feat in enumerate(features, start=1):
                props = feat.get("properties") or {}
                etype = parse_edge_type(props, f"{edges_path} #{idx}")
                if props.get("source") and props.get("target"):
                    explicit_edges.append(
                        {
                            "source": str(props["source"]).strip(),
                            "target": str(props["target"]).strip(),
                            "edge_type": etype,
                            "distance_m": props.get("distance_m"),
                            "cost_seconds": props.get("cost_seconds"),
                            "origin": str(edges_path),
                        }
                    )
                    continue

                geom = feat.get("geometry") or {}
                gtype = geom.get("type")
                raw_coords = geom.get("coordinates")
                if gtype == "LineString":
                    parts = [raw_coords]
                elif gtype == "MultiLineString":
                    parts = raw_coords
                else:
                    raise IngestionError(
                        f"Feature edge #{idx} di {edges_path} harus LineString/MultiLineString (ditemukan: {gtype})."
                    )

                for part in parts:
                    if not isinstance(part, list) or len(part) < 2:
                        continue
                    snapped = [snap_coord(float(c[0]), float(c[1])) for c in part]
                    for a, b in zip(snapped, snapped[1:]):
                        if a == b:
                            zero_length_skipped += 1
                            continue
                        key = (min(a, b), max(a, b))
                        if key not in snapped_segments:
                            snapped_segments[key] = {
                                "source_idx": a,
                                "target_idx": b,
                                "edge_type": etype,
                            }
        else:
            edge_list = (
                raw_edges_payload.get("edges")
                if isinstance(raw_edges_payload, dict)
                else raw_edges_payload
            )
            if not isinstance(edge_list, list):
                raise IngestionError(f"Format {edges_path} harus berupa FeatureCollection atau list JSON.")
            for idx, item in enumerate(edge_list, start=1):
                if not isinstance(item, dict) or not item.get("source") or not item.get("target"):
                    raise IngestionError(f"Edge #{idx} di {edges_path} wajib memiliki 'source' dan 'target'.")
                etype = parse_edge_type(item, f"{edges_path} #{idx}")
                explicit_edges.append(
                    {
                        "source": str(item["source"]).strip(),
                        "target": str(item["target"]).strip(),
                        "edge_type": etype,
                        "distance_m": item.get("distance_m"),
                        "cost_seconds": item.get("cost_seconds"),
                        "origin": str(edges_path),
                    }
                )

    junction_indices = [i for i in range(len(clusters)) if i not in poi_cluster_map]
    junction_indices.sort(key=lambda i: (round(clusters[i][0], 7), round(clusters[i][1], 7)))

    node_specs_by_cluster: dict[int, dict] = dict(poi_cluster_map)
    for j_num, c_idx in enumerate(junction_indices, start=1):
        lng, lat = clusters[c_idx]
        node_specs_by_cluster[c_idx] = {
            "node_id": f"{scope_prefix}-{ftok}-J{j_num:03d}",
            "name": "",
            "longitude": lng,
            "latitude": lat,
            "building_id": building_id,
            "floor_index": floor_index,
            "floor_label": floor_label,
            "node_type": "hallway",
            "keywords": "",
            "connector_id": "",
        }

    for seg in snapped_segments.values():
        explicit_edges.append(
            {
                "source": node_specs_by_cluster[seg["source_idx"]]["node_id"],
                "target": node_specs_by_cluster[seg["target_idx"]]["node_id"],
                "edge_type": seg["edge_type"],
                "distance_m": None,
                "cost_seconds": None,
                "origin": str(edges_path),
            }
        )

    ordered_nodes = [node_specs_by_cluster[i] for i in sorted(node_specs_by_cluster)]
    return ordered_nodes, explicit_edges, len(poi_cluster_map), len(junction_indices), zero_length_skipped


def _build_shaft_connector_edges(
    nodes_by_id: dict[str, Node],
    warnings: list[str],
    floors_per_building: dict[str, int] | None = None,
) -> list[dict]:
    """
    Automatically connect stairs/lift nodes sharing the same (building_id, connector_id)
    across consecutive floors.
    """
    by_shaft: dict[tuple[str, str], dict[int, Node]] = defaultdict(dict)
    for node in nodes_by_id.values():
        if not node.building_id or not node.connector_id:
            continue
        if node.node_type not in CONNECTOR_NODE_TYPES:
            continue
        key = (node.building_id, node.connector_id)
        if node.floor_index in by_shaft[key]:
            warnings.append(
                f"connector_id duplikat '{node.connector_id}' pada lantai {node.floor_index} "
                f"di gedung {node.building_id}; menggunakan node pertama."
            )
            continue
        by_shaft[key][node.floor_index] = node

    resolved: list[dict] = []
    for (building_id, shaft_id), floor_map in sorted(by_shaft.items()):
        if len(floor_map) < 2:
            if floors_per_building and floors_per_building.get(building_id, 0) >= 2:
                only_floor = next(iter(floor_map))
                warnings.append(
                    f"connector_id '{shaft_id}' di gedung {building_id} hanya ditemukan pada 1 lantai "
                    f"(lantai {only_floor}); tidak terhubung ke lantai lain."
                )
            continue

        distinct_types = {n.node_type for n in floor_map.values()}
        if len(distinct_types) > 1:
            warnings.append(
                f"connector_id '{shaft_id}' di gedung {building_id} memiliki tipe campuran "
                f"({', '.join(sorted(distinct_types))}) antar lantai."
            )

        ordered_floors = sorted(floor_map)
        for f_low, f_high in zip(ordered_floors, ordered_floors[1:]):
            n_low = floor_map[f_low]
            n_high = floor_map[f_high]
            horiz = haversine_m(n_low.longitude, n_low.latitude, n_high.longitude, n_high.latitude)
            if horiz > MAX_SHAFT_HORIZ_DRIFT_M:
                warnings.append(
                    f"connector_id '{shaft_id}' di gedung {building_id} bergeser {horiz:.1f} m "
                    f"secara horizontal antara {n_low.node_id} (lantai {f_low}) dan "
                    f"{n_high.node_id} (lantai {f_high})."
                )
            etype = "lift" if (n_low.node_type == "lift" and n_high.node_type == "lift") else "stairs"
            resolved.append(
                {
                    "source": n_low.node_id,
                    "target": n_high.node_id,
                    "edge_type": etype,
                    "distance_m": None,
                    "cost_seconds": None,
                    "origin": f"connector_id:{building_id}/{shaft_id}",
                }
            )

    return resolved


def _parse_connector_file(
    conn_path: Path,
    nodes_by_id: dict[str, Node],
    warnings: list[str],
) -> list[dict]:
    """Resolve optional explicit cross-building / outdoor links from connectors.json."""
    payload = _load_json(conn_path, "connectors")
    raw_items: list[dict] = []

    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict) and payload.get("type") == "FeatureCollection":
        for feat in payload.get("features") or []:
            raw_items.append(dict(feat.get("properties") or {}))
    elif isinstance(payload, dict):
        raw_items = list(payload.get("connectors") or [])
    else:
        raise IngestionError(f"Format connectors tidak valid di {conn_path}")

    resolved: list[dict] = []
    for idx, item in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            raise IngestionError(f"Connector #{idx} di {conn_path} harus berupa object JSON.")
        src_id = str(item.get("source") or "").strip()
        dst_id = str(item.get("target") or "").strip()
        if not src_id or not dst_id:
            warnings.append(f"Connector #{idx} di {conn_path} dilewati karena 'source'/'target' kosong.")
            continue
        if src_id not in nodes_by_id or dst_id not in nodes_by_id:
            missing = [nid for nid in (src_id, dst_id) if nid not in nodes_by_id]
            warnings.append(
                f"Connector #{idx} di {conn_path} merujuk ke node_id yang tidak ditemukan: {', '.join(missing)}"
            )
            continue

        src_node = nodes_by_id[src_id]
        dst_node = nodes_by_id[dst_id]
        raw_etype = item.get("edge_type")
        if raw_etype:
            etype = str(raw_etype).strip().lower()
            if etype not in VALID_EDGE_TYPES:
                warnings.append(f"edge_type tidak dikenal '{etype}' di {conn_path}; dipetakan ke 'walk'.")
                etype = "walk"
        elif "lift" in (src_node.node_type, dst_node.node_type) and src_node.floor_index != dst_node.floor_index:
            etype = "lift"
        elif "stairs" in (src_node.node_type, dst_node.node_type) and src_node.floor_index != dst_node.floor_index:
            etype = "stairs"
        else:
            etype = "walk"

        resolved.append(
            {
                "source": src_id,
                "target": dst_id,
                "edge_type": etype,
                "distance_m": item.get("distance_m"),
                "cost_seconds": item.get("cost_seconds"),
                "origin": str(conn_path),
            }
        )

    return resolved


def _compute_edge_metrics(src: Node, dst: Node, raw_dist, raw_cost, edge_type: str) -> tuple[float, float]:
    if raw_dist is not None:
        dist = float(raw_dist)
    else:
        horiz = haversine_m(src.longitude, src.latitude, dst.longitude, dst.latitude)
        floor_diff = (
            abs(src.floor_index - dst.floor_index)
            if src.building_id and src.building_id == dst.building_id
            else 0
        )
        dist = horiz + floor_diff * VERTICAL_FLOOR_HEIGHT_M

    cost = float(raw_cost) if raw_cost is not None else estimate_cost_seconds(dist, edge_type)
    return dist, cost


def import_all(
    data_dir: Path | None = None,
    floorplans_dir: Path | None = None,
    default_snap_tolerance: float = 0.05,
    prune: bool = True,
) -> IngestionReport:
    """
    Auto-discover all floor packages under `data_dir`, run a two-pass SQLite upsert,
    automatically link matching connector_id shafts across floors, and validate with NetworkX.
    """
    data_root = Path(data_dir) if data_dir is not None else Path(settings.GRAPH_DATA_DIR)
    plans_root = Path(floorplans_dir) if floorplans_dir is not None else Path(settings.FLOORPLANS_DIR)

    if not data_root.is_dir():
        raise IngestionError(f"Direktori data tidak ditemukan: {data_root}")

    report = IngestionReport()
    meta_paths = sorted(data_root.rglob("meta.json"))

    outdoor_dir = data_root / "outdoor"
    has_outdoor = (
        outdoor_dir.is_dir()
        and not (outdoor_dir / "meta.json").is_file()
        and (
            _find_companion_file(outdoor_dir, "nodes", required=False) is not None
            or _find_companion_file(outdoor_dir, "edges", required=False) is not None
        )
    )

    if not meta_paths and not has_outdoor:
        raise IngestionError(f"Tidak ada folder lantai (meta.json) yang ditemukan di {data_root}")

    overlay_specs: list[dict] = []
    all_node_specs: list[dict] = []
    floor_edge_specs: list[dict] = []
    seen_overlays: set[tuple[str, int]] = set()
    seen_labels: dict[tuple[str, str], Path] = {}
    seen_images: dict[tuple[str, str], Path] = {}
    seen_node_ids: dict[str, Path] = {}

    for meta_path in meta_paths:
        folder = meta_path.parent
        meta = _load_json(meta_path, "meta.json")
        if not isinstance(meta, dict):
            raise IngestionError(f"{meta_path} harus berupa object JSON.")

        building_id = str(meta.get("building_id") or "").strip()
        building_name = str(meta.get("building_name") or "").strip()
        floor_label = str(meta.get("floor_label") or "").strip()
        image_filename = str(meta.get("image_filename") or "").strip()
        raw_floor_index = meta.get("floor_index")
        corners = meta.get("corners")

        if not building_id:
            raise IngestionError(f"'building_id' wajib diisi di {meta_path}")
        if isinstance(raw_floor_index, bool) or not isinstance(raw_floor_index, int):
            raise IngestionError(f"'floor_index' harus berupa bilangan bulat di {meta_path}")
        if not floor_label:
            raise IngestionError(f"'floor_label' wajib diisi di {meta_path}")
        if not image_filename:
            raise IngestionError(f"'image_filename' wajib diisi di {meta_path}")

        floor_key = (building_id, raw_floor_index)
        if floor_key in seen_overlays:
            raise IngestionError(
                f"Duplikat lantai ({building_id}, floor_index={raw_floor_index}) terdeteksi di {meta_path}"
            )
        seen_overlays.add(floor_key)

        label_key = (building_id, floor_label.lower())
        if label_key in seen_labels:
            raise IngestionError(
                f"Duplikat floor_label '{floor_label}' pada gedung {building_id} "
                f"antara {seen_labels[label_key]} dan {meta_path}"
            )
        seen_labels[label_key] = meta_path

        image_rel_url, img_path, img_found = _resolve_floorplan_image(
            plans_root, building_id, folder, image_filename
        )
        if img_found:
            _validate_floorplan_file(img_path, meta_path)

        img_key = (building_id, image_rel_url)
        if img_key in seen_images:
            report.warnings.append(
                f"Gambar denah sama '{image_rel_url}' digunakan oleh {seen_images[img_key]} dan {meta_path}."
            )
        else:
            seen_images[img_key] = meta_path
        probe = FloorOverlay(
            building_id=building_id,
            building_name=building_name,
            floor_index=raw_floor_index,
            floor_label=floor_label,
            image_url=image_rel_url,
            corners=corners,
        )
        try:
            probe.clean()
        except ValidationError as exc:
            raise IngestionError(f"Koordinat 'corners' tidak valid di {meta_path}: {exc}") from exc

        if not img_found:
            report.warnings.append(
                f"Gambar denah tidak ditemukan di static/{image_rel_url} "
                f"(direferensikan oleh {meta_path})"
            )

        overlay_specs.append(
            {
                "building_id": building_id,
                "building_name": building_name,
                "floor_index": raw_floor_index,
                "floor_label": floor_label,
                "image_url": image_rel_url,
                "corners": corners,
            }
        )

        nodes_file = _find_companion_file(folder, "nodes", required=True)
        edges_file = _find_companion_file(folder, "edges", required=True)
        snap_tol = float(meta.get("snap_tolerance_m", default_snap_tolerance))

        f_nodes, f_edges, poi_cnt, junc_cnt, skipped = _parse_scope_nodes_and_edges(
            building_id=building_id,
            floor_index=raw_floor_index,
            floor_label=floor_label,
            nodes_path=nodes_file,
            edges_path=edges_file,
            snap_tol=snap_tol,
            fallback_coords=corners,
            warnings=report.warnings,
        )

        for n_spec in f_nodes:
            nid = n_spec["node_id"]
            if nid in seen_node_ids:
                raise IngestionError(
                    f"node_id '{nid}' bentrok antara {seen_node_ids[nid]} dan {folder}"
                )
            seen_node_ids[nid] = folder

        all_node_specs.extend(f_nodes)
        floor_edge_specs.extend(f_edges)
        report.floors_discovered += 1
        report.pois_count += poi_cnt
        report.junctions_count += junc_cnt
        report.zero_length_skipped += skipped

    if has_outdoor:
        out_nodes_file = _find_companion_file(outdoor_dir, "nodes", required=False)
        out_edges_file = _find_companion_file(outdoor_dir, "edges", required=False)
        o_nodes, o_edges, poi_cnt, junc_cnt, skipped = _parse_scope_nodes_and_edges(
            building_id=None,
            floor_index=0,
            floor_label="Outdoor",
            nodes_path=out_nodes_file,
            edges_path=out_edges_file,
            snap_tol=default_snap_tolerance,
            fallback_coords=None,
            warnings=report.warnings,
        )
        for n_spec in o_nodes:
            nid = n_spec["node_id"]
            if nid in seen_node_ids:
                raise IngestionError(
                    f"node_id '{nid}' bentrok antara {seen_node_ids[nid]} dan {outdoor_dir}"
                )
            seen_node_ids[nid] = outdoor_dir
        all_node_specs.extend(o_nodes)
        floor_edge_specs.extend(o_edges)
        report.pois_count += poi_cnt
        report.junctions_count += junc_cnt
        report.zero_length_skipped += skipped

    connector_paths = sorted(data_root.rglob("connectors.json"))

    with transaction.atomic():
        # PASS 1: Upsert FloorOverlay and Node records
        for ov in overlay_specs:
            FloorOverlay.objects.update_or_create(
                building_id=ov["building_id"],
                floor_index=ov["floor_index"],
                defaults={
                    "building_name": ov["building_name"],
                    "floor_label": ov["floor_label"],
                    "image_url": ov["image_url"],
                    "corners": ov["corners"],
                },
            )
            report.overlays_upserted += 1

        if prune:
            stale_ov_ids = [
                ov.id
                for ov in FloorOverlay.objects.all()
                if (ov.building_id, ov.floor_index) not in seen_overlays
            ]
            if stale_ov_ids:
                report.overlays_deleted, _ = FloorOverlay.objects.filter(id__in=stale_ov_ids).delete()

        incoming_ids = {spec["node_id"] for spec in all_node_specs}
        existing_nodes = {n.node_id: n for n in Node.objects.filter(node_id__in=incoming_ids)}
        nodes_by_id: dict[str, Node] = {}

        for spec in all_node_specs:
            nid = spec["node_id"]
            if nid in existing_nodes:
                node = existing_nodes[nid]
                node.name = spec["name"]
                node.latitude = spec["latitude"]
                node.longitude = spec["longitude"]
                node.building_id = spec["building_id"]
                node.floor_index = spec["floor_index"]
                node.floor_label = spec["floor_label"]
                node.node_type = spec["node_type"]
                node.keywords = spec["keywords"]
                node.connector_id = spec["connector_id"]
                if spec["node_type"] == "hallway":
                    node.display_setting = "hidden"
                node.save()
                report.nodes_updated += 1
            else:
                node = Node.objects.create(
                    node_id=nid,
                    name=spec["name"],
                    latitude=spec["latitude"],
                    longitude=spec["longitude"],
                    building_id=spec["building_id"],
                    floor_index=spec["floor_index"],
                    floor_label=spec["floor_label"],
                    node_type=spec["node_type"],
                    display_setting=default_display_setting(spec["node_type"]),
                    keywords=spec["keywords"],
                    connector_id=spec["connector_id"],
                )
                report.nodes_created += 1
            nodes_by_id[nid] = node

        if prune:
            stale_qs = Node.objects.exclude(node_id__in=incoming_ids)
            report.nodes_deleted = stale_qs.count()
            if report.nodes_deleted:
                stale_qs.delete()
        else:
            for extra in Node.objects.exclude(node_id__in=incoming_ids):
                nodes_by_id[extra.node_id] = extra

        # PASS 2: Upsert intra-floor edges, automatic connector_id shaft edges, and explicit connectors.json
        floors_per_building: dict[str, int] = defaultdict(int)
        for b_id, _ in seen_overlays:
            floors_per_building[b_id] += 1
        shaft_edges = _build_shaft_connector_edges(
            nodes_by_id,
            report.warnings,
            floors_per_building=floors_per_building,
        )
        explicit_connector_edges: list[dict] = []
        for conn_path in connector_paths:
            explicit_connector_edges.extend(
                _parse_connector_file(conn_path, nodes_by_id, report.warnings)
            )
        all_connector_edges = shaft_edges + explicit_connector_edges
        report.connector_edges_count = len(all_connector_edges)

        desired_edges: dict[tuple[str, str], dict] = {}
        for espec in floor_edge_specs + all_connector_edges:
            src_id = espec["source"]
            dst_id = espec["target"]
            if src_id == dst_id:
                report.zero_length_skipped += 1
                continue
            if src_id not in nodes_by_id or dst_id not in nodes_by_id:
                missing = [x for x in (src_id, dst_id) if x not in nodes_by_id]
                report.warnings.append(
                    f"Edge di {espec['origin']} dilewati karena node_id tidak ditemukan: {', '.join(missing)}"
                )
                continue

            if src_id > dst_id:
                src_id, dst_id = dst_id, src_id

            src_node = nodes_by_id[src_id]
            dst_node = nodes_by_id[dst_id]
            dist, cost = _compute_edge_metrics(
                src_node,
                dst_node,
                espec["distance_m"],
                espec["cost_seconds"],
                espec["edge_type"],
            )
            desired_edges[(src_id, dst_id)] = {
                "source": src_node,
                "target": dst_node,
                "edge_type": espec["edge_type"],
                "distance_m": dist,
                "cost_seconds": cost,
            }

        existing_edges: dict[tuple[str, str], Edge] = {
            (e.source.node_id, e.target.node_id): e
            for e in Edge.objects.select_related("source", "target")
        }

        if prune:
            stale_edge_ids = [
                e.id for key, e in existing_edges.items() if key not in desired_edges
            ]
            if stale_edge_ids:
                report.edges_deleted, _ = Edge.objects.filter(id__in=stale_edge_ids).delete()

        edges_to_create: list[Edge] = []
        for key, spec in desired_edges.items():
            if key in existing_edges:
                edge_obj = existing_edges[key]
                changed = (
                    not math.isclose(edge_obj.distance_m, spec["distance_m"], rel_tol=1e-9, abs_tol=1e-9)
                    or not math.isclose(edge_obj.cost_seconds, spec["cost_seconds"], rel_tol=1e-9, abs_tol=1e-9)
                    or edge_obj.edge_type != spec["edge_type"]
                )
                if changed:
                    edge_obj.distance_m = spec["distance_m"]
                    edge_obj.cost_seconds = spec["cost_seconds"]
                    edge_obj.edge_type = spec["edge_type"]
                    edge_obj.save()
                report.edges_updated += 1
            else:
                edges_to_create.append(Edge(**spec))

        if edges_to_create:
            Edge.objects.bulk_create(edges_to_create)
            report.edges_created = len(edges_to_create)

    routing.invalidate_graph()
    _validate_imported_graph(report, seen_overlays)
    return report


def _validate_imported_graph(report: IngestionReport, floor_scopes: set[tuple[str, int]]) -> None:
    """Validate global & per-floor graph topology using NetworkX."""
    global_graph = routing.build_graph()
    undirected = global_graph.to_undirected()
    components = sorted(nx.connected_components(undirected), key=len, reverse=True)
    report.connected_components = len(components)

    for nid in sorted(n for n, deg in undirected.degree() if deg == 0):
        name = global_graph.nodes[nid]["name"] or "(tanpa nama)"
        report.warnings.append(
            f"Node terisolasi (derajat 0, tidak terhubung ke jaringan): {name} ({nid})"
        )

    for building_id, floor_index in sorted(floor_scopes):
        floor_graph = routing.build_graph(building_id=building_id, floor_index=floor_index).to_undirected()
        f_comps = sorted(nx.connected_components(floor_graph), key=len, reverse=True)
        for comp_idx, comp in enumerate(f_comps[1:], start=2):
            named = [
                f"{floor_graph.nodes[nid]['name']} ({nid})"
                for nid in sorted(comp)
                if floor_graph.nodes[nid]["name"]
            ]
            label = ", ".join(named) if named else ", ".join(sorted(comp)[:5])
            report.warnings.append(
                f"Subgraf terpisah pada {building_id} lantai {floor_index} "
                f"(komponen #{comp_idx}, {len(comp)} node): {label}"
            )

    floors_by_building: dict[str, list[int]] = defaultdict(list)
    for b_id, f_idx in floor_scopes:
        floors_by_building[b_id].append(f_idx)

    for b_id, f_list in sorted(floors_by_building.items()):
        if len(f_list) < 2:
            continue
        b_directed = routing.build_graph(building_id=b_id)
        b_graph = b_directed.to_undirected()
        b_comps = sorted(nx.connected_components(b_graph), key=len, reverse=True)
        if len(b_comps) > 1:
            report.warnings.append(
                f"Gedung {b_id} memiliki {len(f_list)} lantai tetapi terbagi menjadi "
                f"{len(b_comps)} komponen terpisah (periksa connector_id pada stairs/lift)."
            )
        else:
            step_free_graph = nx.subgraph_view(
                b_directed,
                filter_edge=lambda u, v: b_directed[u][v]["edge_type"] != "stairs",
            ).to_undirected()
            expected_floors = set(f_list)
            sf_spans_all = any(
                expected_floors.issubset({b_directed.nodes[nid]["floor_index"] for nid in comp})
                for comp in nx.connected_components(step_free_graph)
            )
            if not sf_spans_all:
                report.warnings.append(
                    f"Gedung {b_id} tidak memiliki rute bebas tangga (lift) yang menghubungkan "
                    f"seluruh {len(f_list)} lantai."
                )
