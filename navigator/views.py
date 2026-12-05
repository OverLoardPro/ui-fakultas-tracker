from collections import defaultdict

from django.db.models import Avg, Q
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from . import data
from .forms import RouteForm
from .models import FloorOverlay, Node
from .services.geo import EMPTY_DB_FALLBACK_CENTER, EMPTY_DB_FALLBACK_ZOOM
from .services.icons import ICON_CONTENT_TYPES, find_building_icon
from .services.pois import visible_nodes_qs

TRUTHY = {"1", "true", "on", "yes"}


def _query(request, **updates) -> str:
    """Current GET params with some keys replaced — keeps filter state in the URL."""
    params = request.GET.copy()
    for key, value in updates.items():
        params[key] = value
    return "?" + params.urlencode()


def _initial_viewport() -> tuple[dict[str, float], float]:
    """Derive initial map center and zoom strictly from SQLite records."""
    first_overlay = FloorOverlay.objects.first()
    if first_overlay is not None:
        return first_overlay.center(), 19.0

    agg = Node.objects.aggregate(lng=Avg("longitude"), lat=Avg("latitude"))
    if agg["lng"] is not None and agg["lat"] is not None:
        return {"lng": float(agg["lng"]), "lat": float(agg["lat"])}, 18.0

    return EMPTY_DB_FALLBACK_CENTER, EMPTY_DB_FALLBACK_ZOOM


def _active_buildings() -> list[dict]:
    """Build building cards strictly from imported FloorOverlay records in SQLite."""
    overlays = list(FloorOverlay.objects.all())
    if not overlays:
        return []

    grouped: dict[str, list[FloorOverlay]] = defaultdict(list)
    for ov in overlays:
        grouped[ov.building_id].append(ov)

    buildings: list[dict] = []
    for b_id, b_overlays in grouped.items():
        centers = [ov.center() for ov in b_overlays]
        avg_lng = sum(c["lng"] for c in centers) / len(centers)
        avg_lat = sum(c["lat"] for c in centers) / len(centers)
        name = next((ov.building_name for ov in b_overlays if ov.building_name), b_id)
        count = len(b_overlays)
        icon_path = find_building_icon(b_id)
        icon_url = (
            f"{reverse('navigator:building_icon', args=[b_id])}?v={int(icon_path.stat().st_mtime)}"
            if icon_path is not None
            else ""
        )
        buildings.append(
            {
                "slug": b_id,
                "name": name,
                "full_name": name,
                "description": f"{count} floors" if count > 1 else f"1 floor" if count == 1 else "No floors",
                "icon_url": icon_url,
                "lng": avg_lng,
                "lat": avg_lat,
            }
        )

    return buildings


def _home_floors() -> list[dict]:
    overlays = list(FloorOverlay.objects.all())
    if not overlays:
        return list(data.FLOORS)
    return [
        {
            "level": ov.floor_index,
            "label": f"Lantai {ov.floor_label}",
            "short": ov.floor_label,
        }
        for ov in overlays
    ]


@require_GET
def building_icon(request, building_id: str):
    """Serve `/data/<building>/(icon).png` securely from GRAPH_DATA_DIR."""
    icon_path = find_building_icon(building_id)
    if icon_path is None:
        raise Http404("Icon gedung tidak ditemukan.")
    content_type = ICON_CONTENT_TYPES.get(icon_path.suffix.lower(), "application/octet-stream")
    return FileResponse(icon_path.open("rb"), content_type=content_type)


def home(request):
    return render(
        request,
        "navigator/home.html",
        {
            "features": data.FEATURES,
            "buildings": _active_buildings(),
            "floors": _home_floors(),
        },
    )


def start(request):
    """Start wizard: choose building and optional origin/destination, submits to /navigasi/."""
    buildings = _active_buildings()
    initial = {"building": buildings[0]["slug"]} if buildings else {}
    for key in ("building", "dari", "ke"):
        if request.GET.get(key):
            initial[key] = request.GET[key]
    return render(
        request,
        "navigator/start.html",
        {
            "buildings": buildings,
            "form": RouteForm(initial=initial, buildings=buildings),
            "wizard_steps": data.WIZARD_STEPS,
            "current_step": 1,
        },
    )


def campus(request):
    all_buildings = _active_buildings()
    query = (request.GET.get("q") or "").strip()

    if query:
        q_low = query.lower()
        matching_buildings = set(
            visible_nodes_qs()
            .filter(Q(name__icontains=query) | Q(keywords__icontains=query))
            .exclude(building_id__isnull=True)
            .values_list("building_id", flat=True)
        )
        buildings = [
            b
            for b in all_buildings
            if q_low in b["name"].lower()
            or q_low in b["full_name"].lower()
            or q_low in b["slug"].lower()
            or b["slug"] in matching_buildings
        ]
    else:
        buildings = all_buildings

    center_pool = buildings or all_buildings
    center = (
        {"lng": center_pool[0]["lng"], "lat": center_pool[0]["lat"]}
        if center_pool
        else EMPTY_DB_FALLBACK_CENTER
    )
    return render(
        request,
        "navigator/campus.html",
        {
            "buildings": buildings,
            "query": query,
            "map_config": {
                "center": center,
                "zoom": data.CAMPUS_ZOOM,
                "buildings": [
                    {
                        "name": b["full_name"] or b["name"],
                        "description": b["description"],
                        "lng": b["lng"],
                        "lat": b["lat"],
                    }
                    for b in buildings
                ],
            },
        },
    )


def index(request):
    """Interactive indoor waypoint navigator powered by MapLibre GL JS & NetworkX API."""
    center, zoom = _initial_viewport()
    return render(
        request,
        "navigator/index.html",
        {
            "map_config": {
                "center": center,
                "zoom": zoom,
                "api": {
                    "floors": reverse("navigator:api_floors"),
                    "pois": reverse("navigator:api_pois"),
                    "route": reverse("navigator:api_route"),
                },
                "initial": {
                    "building": (request.GET.get("building") or "").strip(),
                    "floor": (request.GET.get("lantai") or request.GET.get("floor") or "").strip(),
                    "start": (request.GET.get("start") or request.GET.get("dari") or "").strip(),
                    "end": (request.GET.get("end") or request.GET.get("ke") or "").strip(),
                    "step_free": (
                        (request.GET.get("tanpa_tangga") or request.GET.get("step_free") or "")
                        .strip()
                        .lower()
                        in TRUTHY
                    ),
                },
            }
        },
    )


def navigate_preview(request):
    """Static design preview of the indoor navigator template (navigate.html)."""
    buildings = _active_buildings()
    initial = {"building": buildings[0]["slug"]} if buildings else {}
    form = RouteForm(request.GET or None, initial=initial, buildings=buildings)
    route = form.cleaned_data if form.is_bound and form.is_valid() else {}

    building = data.get_building(route.get("building") or request.GET.get("building"), buildings=buildings)
    floor = data.get_floor(request.GET.get("lantai"))
    has_route = bool(route.get("dari") and route.get("ke"))

    return render(
        request,
        "navigator/navigate.html",
        {
            "form": form,
            "building": building,
            "floor": floor,
            "has_route": has_route,
            "steps": data.SAMPLE_STEPS if has_route else [],
            "floor_links": [
                {**f, "active": f["level"] == floor["level"], "url": _query(request, lantai=f["level"])}
                for f in data.FLOORS
            ],
            "building_links": [
                {**b, "active": b["slug"] == building["slug"], "url": _query(request, building=b["slug"])}
                for b in buildings
            ],
            "map_config": {
                "center": {"lng": building["lng"], "lat": building["lat"]},
                "zoom": data.INDOOR_ZOOM,
                "building": building["slug"],
                "floor": floor["level"],
            },
        },
    )
