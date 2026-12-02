from django.shortcuts import render

from . import data
from .forms import RouteForm


def _query(request, **updates):
    """Current GET params with some keys replaced — keeps state in the URL."""
    params = request.GET.copy()
    for key, value in updates.items():
        params[key] = value
    return "?" + params.urlencode()


def home(request):
    return render(
        request,
        "navigator/home.html",
        {
            "features": data.FEATURES,
            "zones": data.ZONES,
            "floors": data.FLOORS,
        },
    )


def start(request):
    """Step 1–2 of the wizard. Submits (GET) straight to the navigator."""
    initial = {"zona": data.DEFAULT_ZONE}
    for key in ("zona", "dari", "ke"):
        if request.GET.get(key):
            initial[key] = request.GET[key]
    return render(
        request,
        "navigator/start.html",
        {
            "form": RouteForm(initial=initial),
            "wizard_steps": data.WIZARD_STEPS,
            "current_step": 1,
        },
    )


def campus(request):
    active_poi = request.GET.get("poi", "")
    return render(
        request,
        "navigator/campus.html",
        {
            "zones": data.ZONES,
            "poi_filters": [
                {
                    "slug": slug,
                    "label": label,
                    "active": slug == active_poi,
                    # Clicking an active chip toggles it off.
                    "url": _query(request, poi="" if slug == active_poi else slug),
                }
                for slug, label in data.POI_FILTERS
            ],
            "query": request.GET.get("q", ""),
            "map_config": {
                "center": data.MAP_CENTER,
                "zoom": data.CAMPUS_ZOOM,
                "zones": [
                    {"name": z["full_name"], "description": z["description"], "lng": z["lng"], "lat": z["lat"]}
                    for z in data.ZONES
                ],
            },
        },
    )


def navigate(request):
    form = RouteForm(request.GET or None, initial={"zona": data.DEFAULT_ZONE})
    route = form.cleaned_data if form.is_bound and form.is_valid() else {}

    zone = data.get_zone(route.get("zona") or request.GET.get("zona"))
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
                for z in data.ZONES
            ],
            "map_config": {
                "center": {"lng": zone["lng"], "lat": zone["lat"]},
                "zoom": data.INDOOR_ZOOM,
                "zone": zone["slug"],
                "floor": floor["level"],
            },
        },
    )
