from collections import defaultdict

from django.db.models import Avg, Q
from django.shortcuts import render
from django.urls import reverse

from . import data
from .forms import RouteForm
from .models import FloorOverlay, Node
from .services.geo import EMPTY_DB_FALLBACK_CENTER, EMPTY_DB_FALLBACK_ZOOM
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


def _active_zones() -> list[dict]:
    """Build building/zone cards strictly from imported FloorOverlay records in SQLite."""
    overlays = list(FloorOverlay.objects.all())
    if not overlays:
        return []

    grouped: dict[str, list[FloorOverlay]] = defaultdict(list)
    for ov in overlays:
        grouped[ov.building_id].append(ov)

    zones: list[dict] = []
    for b_id, b_overlays in grouped.items():
        centers = [ov.center() for ov in b_overlays]
        avg_lng = sum(c["lng"] for c in centers) / len(centers)
        avg_lat = sum(c["lat"] for c in centers) / len(centers)
        name = next((ov.building_name for ov in b_overlays if ov.building_name), b_id)
        count = len(b_overlays)
        zones.append(
            {
                "slug": b_id,
                "name": name,
                "full_name": name,
                "description": f"{count} lantai tersedia",
                "lng": avg_lng,
                "lat": avg_lat,
            }
        )

    return zones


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


def home(request):
    return render(
        request,
        "navigator/home.html",
        {
            "features": data.FEATURES,
            "zones": _active_zones(),
            "floors": _home_floors(),
        },
    )


def start(request):
    """Start wizard: choose building/zone and optional origin/destination, submits to /navigasi/."""
    zones = _active_zones()
    initial = {"zona": zones[0]["slug"]} if zones else {}
    for key in ("zona", "dari", "ke"):
        if request.GET.get(key):
            initial[key] = request.GET[key]
    return render(
        request,
        "navigator/start.html",
        {
            "zones": zones,
            "form": RouteForm(initial=initial, zones=zones),
            "wizard_steps": data.WIZARD_STEPS,
            "current_step": 1,
        },
    )


def campus(request):
    all_zones = _active_zones()
    active_poi = request.GET.get("poi", "")
    query = (request.GET.get("q") or "").strip()

    if query:
        q_low = query.lower()
        matching_buildings = set(
            visible_nodes_qs()
            .filter(Q(name__icontains=query) | Q(keywords__icontains=query))
            .exclude(building_id__isnull=True)
            .values_list("building_id", flat=True)
        )
        zones = [
            z
            for z in all_zones
            if q_low in z["name"].lower()
            or q_low in z["full_name"].lower()
            or q_low in z["slug"].lower()
            or z["slug"] in matching_buildings
        ]
    else:
        zones = all_zones

    center_pool = zones or all_zones
    center = (
        {"lng": center_pool[0]["lng"], "lat": center_pool[0]["lat"]}
        if center_pool
        else EMPTY_DB_FALLBACK_CENTER
    )
    return render(
        request,
        "navigator/campus.html",
        {
            "zones": zones,
            "poi_filters": [
                {
                    "slug": slug,
                    "label": label,
                    "active": slug == active_poi,
                    "url": _query(request, poi="" if slug == active_poi else slug),
                }
                for slug, label in data.POI_FILTERS
            ],
            "query": query,
            "map_config": {
                "center": center,
                "zoom": data.CAMPUS_ZOOM,
                "zones": [
                    {
                        "name": z["full_name"] or z["name"],
                        "description": z["description"],
                        "lng": z["lng"],
                        "lat": z["lat"],
                    }
                    for z in zones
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
                    "building": (request.GET.get("zona") or request.GET.get("building") or "").strip(),
                    "floor": (request.GET.get("lantai") or request.GET.get("floor") or "").strip(),
                    "start": (request.GET.get("dari") or request.GET.get("start") or "").strip(),
                    "end": (request.GET.get("ke") or request.GET.get("end") or "").strip(),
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
    zones = _active_zones()
    initial = {"zona": zones[0]["slug"]} if zones else {}
    form = RouteForm(request.GET or None, initial=initial, zones=zones)
    route = form.cleaned_data if form.is_bound and form.is_valid() else {}

    zone = data.get_zone(route.get("zona") or request.GET.get("zona"), zones=zones)
    floor = data.get_floor(request.GET.get("lantai"))
    has_route = bool(route.get("dari") and route.get("ke"))

    return render(
        request,
        "navigator/navigate.html",
        {
            "form": form,
            "zone": zone,
            "floor": floor,
            "has_route": has_route,
            "steps": data.SAMPLE_STEPS if has_route else [],
            "floor_links": [
                {**f, "active": f["level"] == floor["level"], "url": _query(request, lantai=f["level"])}
                for f in data.FLOORS
            ],
            "zone_links": [
                {**z, "active": z["slug"] == zone["slug"], "url": _query(request, zona=z["slug"])}
                for z in zones
            ],
            "map_config": {
                "center": {"lng": zone["lng"], "lat": zone["lat"]},
                "zoom": data.INDOOR_ZOOM,
                "zone": zone["slug"],
                "floor": floor["level"],
            },
        },
    )
