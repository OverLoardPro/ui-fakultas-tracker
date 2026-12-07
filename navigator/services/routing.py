"""In-memory cached NetworkX routing service supporting multi-floor & multi-building graphs."""
import threading

import networkx as nx
from django.db.models import Count, Max

from navigator.models import Edge, Node

from .geo import bearing_deg
from .pois import poi_label_map

_lock = threading.Lock()
_cache: dict[str, object] = {"graph": None, "fp": None}

SIGNIFICANT_SEGMENT_M = 0.75


class RouteError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _fingerprint() -> tuple:
    node_agg = Node.objects.aggregate(c=Count("id"), m=Max("updated_at"))
    edge_agg = Edge.objects.aggregate(c=Count("id"), m=Max("updated_at"))
    return (node_agg["c"], node_agg["m"], edge_agg["c"], edge_agg["m"])


def invalidate_graph() -> None:
    with _lock:
        _cache["graph"] = None
        _cache["fp"] = None


def build_graph(building_id: str | None = None, floor_index: int | None = None) -> nx.DiGraph:
    """Build a symmetric directed routing graph from SQLite (all walkable edges are undirected)."""
    graph = nx.DiGraph()

    nodes_qs = Node.objects.all()
    if building_id is not None:
        nodes_qs = nodes_qs.filter(building_id=building_id)
    if floor_index is not None:
        nodes_qs = nodes_qs.filter(floor_index=floor_index)

    for row in nodes_qs.values(
        "node_id",
        "name",
        "longitude",
        "latitude",
        "building_id",
        "floor_index",
        "floor_label",
        "node_type",
        "connector_id",
    ):
        graph.add_node(
            row["node_id"],
            name=row["name"],
            lng=row["longitude"],
            lat=row["latitude"],
            building_id=row["building_id"] or "",
            floor_index=row["floor_index"],
            floor_label=row["floor_label"],
            node_type=row["node_type"],
            connector_id=row["connector_id"] or "",
        )

    edges_qs = Edge.objects.all()
    if building_id is not None:
        edges_qs = edges_qs.filter(source__building_id=building_id, target__building_id=building_id)
    if floor_index is not None:
        edges_qs = edges_qs.filter(source__floor_index=floor_index, target__floor_index=floor_index)

    for row in edges_qs.values(
        "source__node_id",
        "target__node_id",
        "distance_m",
        "cost_seconds",
        "edge_type",
    ):
        s = row["source__node_id"]
        t = row["target__node_id"]
        if s not in graph or t not in graph:
            continue
        attrs = {
            "distance_m": row["distance_m"],
            "cost_seconds": row["cost_seconds"],
            "edge_type": row["edge_type"],
        }
        graph.add_edge(s, t, **attrs)
        graph.add_edge(t, s, **attrs)

    return graph


def get_graph() -> nx.DiGraph:
    """Return the cached DiGraph, rebuilding only when DB fingerprint changes or invalidated."""
    fp = _fingerprint()
    with _lock:
        if _cache["graph"] is None or _cache["fp"] != fp:
            _cache["graph"] = build_graph()
            _cache["fp"] = fp
        return _cache["graph"]  # type: ignore[return-value]


def _node_summary(graph: nx.DiGraph, node_id: str, labels: dict[str, str]) -> dict:
    attrs = graph.nodes[node_id]
    return {
        "node_id": node_id,
        "name": attrs["name"],
        "label": labels.get(node_id, attrs["name"] or node_id),
        "lng": attrs["lng"],
        "lat": attrs["lat"],
        "building_id": attrs["building_id"],
        "floor_index": attrs["floor_index"],
        "floor_label": attrs["floor_label"],
        "node_type": attrs["node_type"],
        "connector_id": attrs["connector_id"],
    }


def _build_route_features(
    graph: nx.DiGraph,
    path: list[str],
    labels: dict[str, str],
) -> list[dict]:
    """
    Group consecutive path nodes by (building_id, floor_index) into LineString legs.
    Tracks each leg's origin node and connector_id so multi-floor clients know where
    navigation originates on each entered floor.
    """
    if len(path) < 2:
        return []

    groups: list[tuple[tuple[str, int], str, list[str]]] = []
    for nid in path:
        attrs = graph.nodes[nid]
        key = (attrs["building_id"], attrs["floor_index"])
        if not groups or groups[-1][0] != key:
            groups.append((key, attrs["floor_label"], [nid]))
        else:
            groups[-1][2].append(nid)

    features: list[dict] = []
    for g_idx, (key, floor_label, node_ids) in enumerate(groups):
        if len(node_ids) < 2:
            continue
        origin_id = node_ids[0]
        exit_id = node_ids[-1]
        origin_attrs = graph.nodes[origin_id]
        exit_attrs = graph.nodes[exit_id]

        entered_from_prev_floor = (
            g_idx > 0
            and groups[g_idx - 1][0][0] == key[0]
            and groups[g_idx - 1][0][1] != key[1]
        )
        exits_to_next_floor = (
            g_idx < len(groups) - 1
            and groups[g_idx + 1][0][0] == key[0]
            and groups[g_idx + 1][0][1] != key[1]
        )

        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[graph.nodes[nid]["lng"], graph.nodes[nid]["lat"]] for nid in node_ids],
                },
                "properties": {
                    "leg": len(features) + 1,
                    "building_id": key[0],
                    "floor_index": key[1],
                    "floor_label": floor_label,
                    "origin_node_id": origin_id,
                    "origin_label": labels.get(origin_id, origin_attrs["name"] or origin_id),
                    "origin_connector_id": origin_attrs["connector_id"] if entered_from_prev_floor else "",
                    "exit_node_id": exit_id,
                    "exit_connector_id": exit_attrs["connector_id"] if exits_to_next_floor else "",
                },
            }
        )

    return features


def _build_floor_transitions(
    graph: nx.DiGraph,
    path: list[str],
    labels: dict[str, str],
) -> list[dict]:
    """List every vertical cross-floor transition along the path and its destination-floor origin."""
    transitions: list[dict] = []
    for u, v in zip(path, path[1:]):
        u_attrs = graph.nodes[u]
        v_attrs = graph.nodes[v]
        if u_attrs["building_id"] == v_attrs["building_id"] and u_attrs["floor_index"] != v_attrs["floor_index"]:
            transitions.append(
                {
                    "connector_id": v_attrs["connector_id"] or u_attrs["connector_id"],
                    "edge_type": graph[u][v]["edge_type"],
                    "from_node_id": u,
                    "from_label": labels.get(u, u_attrs["name"] or u),
                    "from_building_id": u_attrs["building_id"],
                    "from_floor_index": u_attrs["floor_index"],
                    "from_floor_label": u_attrs["floor_label"],
                    "from_lng": u_attrs["lng"],
                    "from_lat": u_attrs["lat"],
                    "origin_node_id": v,
                    "origin_label": labels.get(v, v_attrs["name"] or v),
                    "building_id": v_attrs["building_id"],
                    "floor_index": v_attrs["floor_index"],
                    "floor_label": v_attrs["floor_label"],
                    "lng": v_attrs["lng"],
                    "lat": v_attrs["lat"],
                }
            )
    return transitions


def _format_floor_display(floor_label: str, floor_index: int) -> str:
    raw = (floor_label or "").strip()
    if not raw:
        return f"Lantai {floor_index}"
    low = raw.lower()
    if low.startswith("lantai") or low == "outdoor":
        return raw
    if len(raw) >= 2 and raw[-1].upper() == "F" and (raw[:-1].lstrip("-").isdigit() or raw.upper() == "GF"):
        return raw
    return f"Lantai {raw}"


def _build_steps(
    graph: nx.DiGraph,
    path: list[str],
    labels: dict[str, str],
) -> list[dict]:
    """Generate human-readable Indonesian turn-by-turn, floor, and building transition steps."""
    start_id = path[0]
    end_id = path[-1]
    start_attrs = graph.nodes[start_id]
    end_attrs = graph.nodes[end_id]

    steps: list[dict] = [
        {
            "text": f"Mulai dari {labels.get(start_id, start_attrs['name'] or start_id)}",
            "distance_m": 0.0,
            "building_id": start_attrs["building_id"],
            "floor_index": start_attrs["floor_index"],
            "floor_label": start_attrs["floor_label"],
            "kind": "start",
        }
    ]

    acc = 0.0
    last_bearing: float | None = None
    walk_building_id = start_attrs["building_id"]
    walk_floor_index = start_attrs["floor_index"]
    walk_floor_label = start_attrs["floor_label"]

    def flush_walk():
        nonlocal acc
        if acc > 0:
            steps.append(
                {
                    "text": f"Jalan {max(1, round(acc))} m",
                    "distance_m": round(acc, 1),
                    "building_id": walk_building_id,
                    "floor_index": walk_floor_index,
                    "floor_label": walk_floor_label,
                    "kind": "walk",
                }
            )
            acc = 0.0

    for i in range(len(path) - 1):
        u = path[i]
        v = path[i + 1]
        u_attrs = graph.nodes[u]
        v_attrs = graph.nodes[v]
        edge = graph[u][v]
        edge_dist = float(edge["distance_m"])

        is_building_change = u_attrs["building_id"] != v_attrs["building_id"]
        is_floor_change = u_attrs["floor_index"] != v_attrs["floor_index"]

        if is_building_change:
            flush_walk()
            last_bearing = None
            if not v_attrs["building_id"]:
                transition_text = "Keluar gedung menuju jalur luar"
            elif not u_attrs["building_id"]:
                transition_text = f"Masuk ke gedung {v_attrs['building_id']}"
            else:
                transition_text = f"Pindah ke gedung {v_attrs['building_id']}"
            steps.append(
                {
                    "text": transition_text,
                    "distance_m": round(edge_dist, 1),
                    "building_id": v_attrs["building_id"],
                    "floor_index": v_attrs["floor_index"],
                    "floor_label": v_attrs["floor_label"],
                    "kind": "building_change",
                }
            )
            walk_building_id = v_attrs["building_id"]
            walk_floor_index = v_attrs["floor_index"]
            walk_floor_label = v_attrs["floor_label"]
            continue

        if is_floor_change:
            flush_walk()
            last_bearing = None
            direction = "Naik" if v_attrs["floor_index"] > u_attrs["floor_index"] else "Turun"
            mode = "lift" if edge["edge_type"] == "lift" else "tangga"
            target_label = _format_floor_display(v_attrs["floor_label"], v_attrs["floor_index"])
            conn_label = labels.get(u, u_attrs["name"]) or labels.get(v, v_attrs["name"])
            via = f" melalui {conn_label}" if conn_label else ""
            steps.append(
                {
                    "text": f"{direction} {mode}{via} ke {target_label}",
                    "distance_m": round(edge_dist, 1),
                    "building_id": v_attrs["building_id"],
                    "floor_index": v_attrs["floor_index"],
                    "floor_label": v_attrs["floor_label"],
                    "connector_id": v_attrs["connector_id"] or u_attrs["connector_id"],
                    "origin_node_id": v,
                    "kind": "floor_change",
                }
            )
            walk_building_id = v_attrs["building_id"]
            walk_floor_index = v_attrs["floor_index"]
            walk_floor_label = v_attrs["floor_label"]
            continue

        seg_bearing = (
            bearing_deg((u_attrs["lng"], u_attrs["lat"]), (v_attrs["lng"], v_attrs["lat"]))
            if edge_dist >= SIGNIFICANT_SEGMENT_M
            else None
        )

        if i > 0 and last_bearing is not None and seg_bearing is not None:
            turn = ((seg_bearing - last_bearing + 540.0) % 360.0) - 180.0
            abs_turn = abs(turn)
            if abs_turn >= 35.0:
                if abs_turn > 150.0:
                    action = "putar balik"
                elif turn > 0:
                    action = "belok kanan"
                else:
                    action = "belok kiri"

                landmark = ""
                if (
                    u_attrs["name"]
                    and u_attrs["node_type"] != "hallway"
                    and u != start_id
                    and u != end_id
                ):
                    landmark = f" di dekat {labels.get(u, u_attrs['name'])}"

                text = (
                    f"Jalan {max(1, round(acc))} m lalu {action}{landmark}"
                    if acc > 0
                    else f"{action.capitalize()}{landmark}"
                )
                steps.append(
                    {
                        "text": text,
                        "distance_m": round(acc, 1),
                        "building_id": walk_building_id,
                        "floor_index": walk_floor_index,
                        "floor_label": walk_floor_label,
                        "kind": "turn",
                    }
                )
                acc = 0.0

        if acc == 0.0:
            walk_building_id = u_attrs["building_id"]
            walk_floor_index = u_attrs["floor_index"]
            walk_floor_label = u_attrs["floor_label"]
        acc += edge_dist
        if seg_bearing is not None:
            last_bearing = seg_bearing

    flush_walk()
    steps.append(
        {
            "text": f"Sampai di {labels.get(end_id, end_attrs['name'] or end_id)}",
            "distance_m": 0.0,
            "building_id": end_attrs["building_id"],
            "floor_index": end_attrs["floor_index"],
            "floor_label": end_attrs["floor_label"],
            "kind": "arrive",
        }
    )
    return steps


def _path_metrics(graph: nx.DiGraph, path: list[str]) -> tuple[float, float]:
    total_distance = sum(float(graph[u][v]["distance_m"]) for u, v in zip(path, path[1:]))
    total_time = sum(float(graph[u][v]["cost_seconds"]) for u, v in zip(path, path[1:]))
    return total_distance, total_time


def _floors_in_path(graph: nx.DiGraph, path: list[str]) -> list[int]:
    floors_ordered: list[int] = []
    for nid in path:
        f_idx = graph.nodes[nid]["floor_index"]
        if f_idx not in floors_ordered:
            floors_ordered.append(f_idx)
    return floors_ordered


def _build_via_label(
    graph: nx.DiGraph,
    path: list[str],
    transitions: list[dict],
    labels: dict[str, str],
    is_primary: bool,
    used_landmarks: set[str],
) -> str:
    if transitions:
        conns: list[str] = []
        for tr in transitions:
            conn = (tr["from_label"] or tr["origin_label"] or "").strip()
            if not conn:
                conn = "Lift" if tr["edge_type"] == "lift" else "Tangga"
            elif not any(tok in conn.lower() for tok in ("lift", "stair", "tangga")):
                suffix = "Lift" if tr["edge_type"] == "lift" else "Tangga"
                conn = f"{conn} ({suffix})"
            if not conns or conns[-1] != conn:
                conns.append(conn)
        return "via " + " → ".join(conns)

    first_named: str | None = None
    for nid in path[1:-1]:
        attrs = graph.nodes[nid]
        if attrs["node_type"] == "hallway" or not attrs["name"]:
            continue
        lbl = labels.get(nid, attrs["name"])
        if first_named is None:
            first_named = lbl
        if lbl not in used_landmarks:
            used_landmarks.add(lbl)
            return f"via {lbl}"
    if first_named:
        used_landmarks.add(first_named)
        return f"via {first_named}"
    return "Rute langsung" if is_primary else "Koridor alternatif"


def _serialize_route_option(
    graph: nx.DiGraph,
    path: list[str],
    labels: dict[str, str],
    *,
    rank: int,
    is_primary: bool,
    used_landmarks: set[str],
) -> dict:
    total_distance, total_time = _path_metrics(graph, path)
    transitions = _build_floor_transitions(graph, path, labels)
    via_label = _build_via_label(graph, path, transitions, labels, is_primary, used_landmarks)
    return {
        "rank": rank,
        "is_primary": is_primary,
        "via_label": via_label,
        "distance_m": round(total_distance, 1),
        "estimated_time_s": round(total_time),
        "floors": _floors_in_path(graph, path),
        "node_ids": path,
        "transitions": transitions,
        "steps": _build_steps(graph, path, labels),
        "route": {
            "type": "FeatureCollection",
            "features": _build_route_features(graph, path, labels),
        },
    }


def _find_alternative_paths(
    graph: nx.DiGraph,
    base_view: nx.DiGraph,
    primary_path: list[str],
    labels: dict[str, str],
    max_alternatives: int,
) -> list[list[str]]:
    if max_alternatives <= 0 or len(primary_path) < 2:
        return []

    start_id = primary_path[0]
    end_id = primary_path[-1]
    primary_transitions = _build_floor_transitions(graph, primary_path, labels)

    if primary_transitions:
        banned_shafts: set[tuple[str, str]] = set()
        banned_vedges: set[tuple[str, str]] = set()

        def ban_transitions(trs: list[dict]) -> None:
            for tr in trs:
                if tr["connector_id"]:
                    b_id = tr["building_id"] or tr["from_building_id"]
                    banned_shafts.add((b_id, tr["connector_id"]))
                banned_vedges.add((tr["from_node_id"], tr["origin_node_id"]))
                banned_vedges.add((tr["origin_node_id"], tr["from_node_id"]))

        ban_transitions(primary_transitions)
        seen_paths = {tuple(primary_path)}
        alts: list[list[str]] = []

        for _ in range(max_alternatives):
            def allow_edge(u: str, v: str) -> bool:
                u_a = graph.nodes[u]
                v_a = graph.nodes[v]
                if u_a["building_id"] == v_a["building_id"] and u_a["floor_index"] != v_a["floor_index"]:
                    if (u, v) in banned_vedges:
                        return False
                    cid = u_a["connector_id"] or v_a["connector_id"]
                    if cid and (u_a["building_id"], cid) in banned_shafts:
                        return False
                return True

            cand_view = nx.subgraph_view(base_view, filter_edge=allow_edge)
            try:
                cand_path = nx.shortest_path(cand_view, start_id, end_id, weight="cost_seconds")
            except nx.NetworkXNoPath:
                break

            cand_tr = _build_floor_transitions(graph, cand_path, labels)
            if tuple(cand_path) not in seen_paths:
                seen_paths.add(tuple(cand_path))
                alts.append(cand_path)
            if not cand_tr:
                break
            ban_transitions(cand_tr)

        return alts

    # Same-floor / non-vertical route: penalize used corridors without jumping floors
    flat_view = nx.subgraph_view(
        base_view,
        filter_edge=lambda u, v: not (
            graph.nodes[u]["building_id"] == graph.nodes[v]["building_id"]
            and graph.nodes[u]["floor_index"] != graph.nodes[v]["floor_index"]
        ),
    )
    _, primary_cost = _path_metrics(graph, primary_path)
    accepted: list[list[str]] = [primary_path]
    penalties: dict[tuple[str, str], float] = {}
    last_penalized = primary_path

    for _ in range(5):
        if len(accepted) >= 1 + max_alternatives:
            break
        for u, v in zip(last_penalized, last_penalized[1:]):
            ekey = (u, v) if u <= v else (v, u)
            penalties[ekey] = penalties.get(ekey, 1.0) * 2.6

        def penalized_weight(u: str, v: str, d: dict) -> float:
            ekey = (u, v) if u <= v else (v, u)
            return float(d["cost_seconds"]) * penalties.get(ekey, 1.0)

        try:
            cand_path = nx.shortest_path(flat_view, start_id, end_id, weight=penalized_weight)
        except nx.NetworkXNoPath:
            break

        last_penalized = cand_path
        cand_dist, cand_cost = _path_metrics(graph, cand_path)
        if cand_cost > primary_cost * 2.2 + 20.0:
            break

        cand_edges = {(u, v) if u <= v else (v, u) for u, v in zip(cand_path, cand_path[1:])}
        too_similar = False
        for prev in accepted:
            prev_edges = {(u, v) if u <= v else (v, u) for u, v in zip(prev, prev[1:])}
            shared_dist = sum(float(graph[u][v]["distance_m"]) for u, v in (cand_edges & prev_edges))
            prev_dist, _ = _path_metrics(graph, prev)
            if shared_dist / max(min(cand_dist, prev_dist), 0.1) > 0.70:
                too_similar = True
                break
        if not too_similar:
            accepted.append(cand_path)

    alt_paths = accepted[1:]
    alt_paths.sort(key=lambda p: (_path_metrics(graph, p)[1], _path_metrics(graph, p)[0]))
    return alt_paths[:max_alternatives]


def compute_route(
    start_node_id: str,
    end_node_id: str,
    step_free: bool = False,
    max_alternatives: int = 2,
) -> dict:
    """Compute shortest weighted path and distinct alternatives between two node_ids."""
    graph = get_graph()

    if start_node_id not in graph:
        raise RouteError(f"Titik awal '{start_node_id}' tidak ditemukan.", status=404)
    if end_node_id not in graph:
        raise RouteError(f"Titik tujuan '{end_node_id}' tidak ditemukan.", status=404)

    labels = poi_label_map()
    start_summary = _node_summary(graph, start_node_id, labels)
    end_summary = _node_summary(graph, end_node_id, labels)

    if start_node_id == end_node_id:
        return {
            "start": start_summary,
            "end": end_summary,
            "step_free": bool(step_free),
            "via_label": "",
            "distance_m": 0.0,
            "estimated_time_s": 0,
            "floors": [start_summary["floor_index"]],
            "node_ids": [start_node_id],
            "transitions": [],
            "steps": [
                {
                    "text": f"Kamu sudah berada di {start_summary['label']}.",
                    "distance_m": 0.0,
                    "building_id": start_summary["building_id"],
                    "floor_index": start_summary["floor_index"],
                    "floor_label": start_summary["floor_label"],
                    "kind": "arrive",
                }
            ],
            "route": {"type": "FeatureCollection", "features": []},
            "alternatives": [],
        }

    view = (
        nx.subgraph_view(graph, filter_edge=lambda u, v: graph[u][v]["edge_type"] != "stairs")
        if step_free
        else graph
    )

    try:
        primary_path = nx.shortest_path(view, start_node_id, end_node_id, weight="cost_seconds")
    except nx.NetworkXNoPath as exc:
        qualifier = " bebas tangga" if step_free else ""
        raise RouteError(f"Tidak ada rute{qualifier} antara kedua titik.", status=422) from exc

    used_landmarks: set[str] = set()
    primary_opt = _serialize_route_option(
        graph,
        primary_path,
        labels,
        rank=1,
        is_primary=True,
        used_landmarks=used_landmarks,
    )
    alt_paths = _find_alternative_paths(
        graph,
        view,
        primary_path,
        labels,
        max(0, int(max_alternatives)),
    )
    alternatives = [
        _serialize_route_option(
            graph,
            alt_path,
            labels,
            rank=idx,
            is_primary=False,
            used_landmarks=used_landmarks,
        )
        for idx, alt_path in enumerate(alt_paths, start=2)
    ]

    return {
        "start": start_summary,
        "end": end_summary,
        "step_free": bool(step_free),
        "via_label": primary_opt["via_label"],
        "distance_m": primary_opt["distance_m"],
        "estimated_time_s": primary_opt["estimated_time_s"],
        "floors": primary_opt["floors"],
        "node_ids": primary_opt["node_ids"],
        "transitions": primary_opt["transitions"],
        "steps": primary_opt["steps"],
        "route": primary_opt["route"],
        "alternatives": alternatives,
    }
