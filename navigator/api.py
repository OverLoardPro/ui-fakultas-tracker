"""Read-only JSON / GeoJSON API endpoints dynamically driven by SQLite."""
from collections import defaultdict

from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .models import FloorOverlay
from .services import routing
from .services.pois import poi_feature, poi_label_map, visible_nodes_qs

TRUTHY = {"1", "true", "on", "yes"}


def _pick_default_floor_index(floor_indices: list[int]) -> int:
    """Prefer the lowest non-negative floor (e.g. 0/GF or 1/1F), otherwise the highest basement."""
    non_neg = [idx for idx in floor_indices if idx >= 0]
    return min(non_neg) if non_neg else max(floor_indices)


@require_GET
def floors(request):
    overlays = list(FloorOverlay.objects.all())
    floor_items = [
        {
            "building_id": ov.building_id,
            "building_name": ov.building_name or ov.building_id,
            "floor_index": ov.floor_index,
            "floor_label": ov.floor_label,
            "image_url": ov.resolved_image_url(),
            "corners": ov.corners,
            "bounds": ov.bounds(),
            "center": ov.center(),
        }
        for ov in overlays
    ]

    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in floor_items:
        grouped[item["building_id"]].append(item)

    buildings = []
    for b_id, b_floors in grouped.items():
        b_floors.sort(key=lambda f: f["floor_index"], reverse=True)
        min_lng = min(f["bounds"][0][0] for f in b_floors)
        min_lat = min(f["bounds"][0][1] for f in b_floors)
        max_lng = max(f["bounds"][1][0] for f in b_floors)
        max_lat = max(f["bounds"][1][1] for f in b_floors)
        b_name = next((f["building_name"] for f in b_floors if f["building_name"]), b_id)
        buildings.append(
            {
                "building_id": b_id,
                "building_name": b_name,
                "default_floor_index": _pick_default_floor_index([f["floor_index"] for f in b_floors]),
                "bounds": [[min_lng, min_lat], [max_lng, max_lat]],
                "center": {"lng": (min_lng + max_lng) / 2.0, "lat": (min_lat + max_lat) / 2.0},
                "floors": b_floors,
            }
        )

    return JsonResponse({"floors": floor_items, "buildings": buildings})


@require_GET
def pois(request):
    qs = visible_nodes_qs()

    floor_raw = (request.GET.get("floor") or "").strip()
    if floor_raw != "":
        try:
            floor_idx = int(floor_raw)
        except ValueError:
            return JsonResponse(
                {"error": "Parameter 'floor' harus berupa angka bulat."},
                status=400,
            )
        qs = qs.filter(floor_index=floor_idx)

    building = (request.GET.get("building") or "").strip()
    if building:
        qs = qs.filter(building_id=building)

    labels = poi_label_map()
    nodes = list(qs)

    query = (request.GET.get("q") or "").strip()
    if query:
        q_low = query.lower()
        nodes = [
            n
            for n in nodes
            if n.node_id.lower() == q_low
            or q_low in (n.name or "").lower()
            or q_low in (n.keywords or "").lower()
            or q_low in labels.get(n.node_id, "").lower()
        ]

        def rank(node):
            name_low = (node.name or "").lower()
            label_low = labels.get(node.node_id, node.name or node.node_id).lower()
            if label_low == q_low or node.node_id.lower() == q_low:
                tier = 0
            elif name_low.startswith(q_low) or label_low.startswith(q_low):
                tier = 1
            elif q_low in name_low or q_low in label_low:
                tier = 2
            else:
                tier = 3
            return (tier, label_low)

        nodes.sort(key=rank)
    else:
        nodes.sort(
            key=lambda n: (
                n.building_id or "",
                n.floor_index,
                labels.get(n.node_id, n.name or n.node_id).lower(),
            )
        )

    return JsonResponse(
        {
            "type": "FeatureCollection",
            "features": [poi_feature(n, labels.get(n.node_id)) for n in nodes],
        }
    )


@require_GET
def route(request):
    start_id = (request.GET.get("start") or "").strip()
    end_id = (request.GET.get("end") or "").strip()
    if not start_id or not end_id:
        return JsonResponse(
            {"error": "Parameter 'start' dan 'end' wajib diisi."},
            status=400,
        )

    step_free = (request.GET.get("step_free") or "").strip().lower() in TRUTHY

    alt_raw = (request.GET.get("alternatives") or "").strip()
    if alt_raw == "":
        max_alternatives = 2
    else:
        try:
            max_alternatives = max(0, min(int(alt_raw), 4))
        except ValueError:
            return JsonResponse(
                {"error": "Parameter 'alternatives' harus berupa angka bulat."},
                status=400,
            )

    try:
        result = routing.compute_route(
            start_id,
            end_id,
            step_free=step_free,
            max_alternatives=max_alternatives,
        )
    except routing.RouteError as exc:
        return JsonResponse({"error": str(exc)}, status=exc.status)

    return JsonResponse(result)
