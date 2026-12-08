# NAVIU, an Indoor Wayfinder for the Universitas Indonesia Campus.

<div style="height: 30px;"></div>
<p align="center">
  <img src="https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSYOOQG33U3eKxFj4jcr-mh-e-loyJFm8OgeOXtNJArdA&s=10" alt="Alt text" width="200">
</p>
<div style="height: 30px;"></div>

**NAVIU** (`ui-fakultas-tracker`) is a data-driven campus and multi-floor indoor waypoint navigator for **Universitas Indonesia (Depok Campus)**, inspired by HKUST Path Advisor. Built with a Python-first Django backend, in-memory NetworkX pathfinding, and lightweight vanilla JavaScript + MapLibre GL JS with zero frontend build steps.

---

## Features

- **Multi-Floor Indoor Routing:** Computes weighted shortest paths across rooms, corridors, stairs, and lifts using a cached `NetworkX` graph (auto-invalidated on database updates).
- **Alternative Routes:** Suggests up to 2 alternative routes (e.g., 2nd and 3rd closest lifts or stairwells) with time/distance deltas, selectable from either the sidebar or directly on the map.
- **Step-Free Accessibility (`Use lift only`):** Filters out stairwells to produce wheelchair- and accessibility-friendly inter-floor routes.
- **Interactive Georeferenced Floorplans:** Renders georeferenced PNG floorplan overlays on OpenFreeMap Positron vector tiles with floor switching, traversed-floor indicators, and clickable POI markers.
- **Database-Driven Search & Wizard:** Building cards, building icons, floor lists, and searchable POI autocompletes are loaded dynamically from SQLite.
- **Built-in Graph Validation:** `manage.py import_graph` validates floorplan image formats (rejects GeoTIFFs renamed to `.png`), duplicate floor labels, vertical shaft alignment, orphan connectors, and step-free inter-floor reachability.

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| **Backend** | Python 3.12+ · Django 6.1 · SQLite |
| **Routing & Geo** | NetworkX 3.7 · Pure-Python Haversine & equirectangular math (`navigator/services/geo.py`) |
| **Frontend** | Django Templates · Vanilla CSS & JavaScript (no build step) |
| **Maps** | MapLibre GL JS 4.7.1 · OpenFreeMap Positron vector tiles |

---

## Currently Mapped Data

| Building | Floors | Vertical Shafts | Status |
| --- | --- | --- | --- |
| **FASILKOM New Building** (`fasilkom_new_building`) | Floor `D` (`0`), Floor `1` (`1`) | 7 linked shafts (4 lifts, 3 stairwells) | Active (54 POIs, 146 nodes, 163 edges) |

---

## Quick Start

### 1. Clone & Install Dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Migrate, Import Graph Data, and Run

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py import_graph
.\.venv\Scripts\python manage.py runserver
```

**macOS / Linux:**
```bash
python manage.py migrate
python manage.py import_graph
python manage.py runserver
```

Open **http://127.0.0.1:8000/** in your browser.

---

## Web Pages

| URL | Description |
| --- | --- |
| `/` (and `/beranda/`) | Landing page with destination search, feature highlights, and overview |
| `/mulai/` | Step-by-step start wizard: choose building, origin/destination autocomplete, and `Use lift only` |
| `/peta/` | Campus overview map with searchable database-driven building cards |
| `/navigasi/` (and `/map/`) | Interactive multi-floor indoor navigator with route summary, alternatives, step-by-step directions, and floor switcher |
| `/building-icon/<building_id>/` | Serves the building's icon image from `data/<building_id>/` |
| `/admin/` | Django Admin for inspecting `FloorOverlay`, `Node`, and `Edge` records |

---

## Project Structure

```text
ui-fakultas-tracker/
├── config/                         # Django project settings, URLs, WSGI/ASGI
├── data/                           # GeoJSON floor graphs & building metadata
│   └── fasilkom_new_building/
│       ├── icon.png                # Optional building icon shown on /mulai/
│       ├── D/                      # Ground floor (floor_index: 0)
│       │   ├── meta.json
│       │   ├── nodes.geojson
│       │   └── edges.geojson
│       └── 1/                      # First floor (floor_index: 1)
│           ├── meta.json
│           ├── nodes.geojson
│           └── edges.geojson
├── static/
│   └── floorplans/                 # Georeferenced PNG floorplan overlays
│       └── fasilkom_new_building/
│           ├── floor_d.png
│           └── floor_1.png
├── navigator/
│   ├── api.py                      # JSON / GeoJSON API endpoints
│   ├── views.py                    # HTML views & building icon endpoint
│   ├── models.py                   # FloorOverlay, Node, Edge models
│   ├── services/
│   │   ├── ingestion.py            # Auto-discovery, graph building & validation
│   │   ├── routing.py              # Cached NetworkX shortest-path & alternatives
│   │   ├── pois.py                 # Visible POI queries & label disambiguation
│   │   ├── geo.py                  # Pure-Python Haversine & projection helpers
│   │   └── icons.py                # Building icon discovery
│   ├── static/navigator/           # CSS, images, and vanilla JS controllers
│   ├── templates/navigator/        # Django HTML templates
│   └── tests/                      # Ingestion, routing, view, and API test suite
├── manage.py
└── requirements.txt
```

---

## Add-and-Sync Workflow

No Python, HTML, or JavaScript changes are required to add new floors or buildings:

1. **Export a standard PNG floorplan** (not a GeoTIFF renamed to `.png`) and place it in:
   ```text
   static/floorplans/<building_id>/<image_filename>.png
   ```
2. **Create a floor folder** `data/<building_id>/<floor_slug>/` containing:
   - `meta.json` — floor metadata and georeferenced corners (`[lng, lat]` in `TL, TR, BR, BL` order):
     ```json
     {
       "building_id": "fasilkom_new_building",
       "building_name": "FASILKOM New Building",
       "floor_index": 2,
       "floor_label": "2",
       "image_filename": "floor_2",
       "corners": [
         [106.827003, -6.370142],
         [106.827971, -6.370142],
         [106.827971, -6.370458],
         [106.827003, -6.370458]
       ]
     }
     ```
     *Floor index convention:* Ground floor `D` = `0`, Floor `1` = `1`, Floor `2` = `2`, basements = `-1`, etc.
   - `nodes.geojson` — GeoJSON `Point` FeatureCollection with properties:
     - `fid` *(optional)* — unique integer feature ID within the floor
     - `name` — display name (e.g., `"A2.01"`, `"Plaza Lift"`)
     - `type` — one of `"room"`, `"poi"`, `"stairs"`, `"lift"`
     - `keywords` — comma-separated search keywords
     - `connector_id` — **strictly for `stairs` or `lift` nodes**; nodes sharing the same `connector_id` across adjacent floors in a building are automatically linked as vertical shafts
   - `edges.geojson` — GeoJSON `LineString` FeatureCollection of walkable indoor corridors (undirected and step-free by default; vertical accessibility is determined by connector type).
3. *(Optional)* Add a building icon (`icon.png` or any `.png`/`.webp`/`.svg`) inside `data/<building_id>/` to display it on `/mulai/`.
4. *(Optional)* Add cross-building outdoor paths in `data/outdoor/{nodes.geojson, edges.geojson, connectors.json}`.
5. **Sync into SQLite:**
   ```powershell
   .\.venv\Scripts\python manage.py import_graph
   ```

---

## API Reference

| Endpoint | Query Parameters | Description |
| --- | --- | --- |
| `GET /api/floors/` | — | Returns discovered `floors` and grouped `buildings` metadata (`corners`, `bounds`, `center`, `image_url`, `default_floor_index`). |
| `GET /api/pois/` | `q`, `floor`, `building` | Returns searchable POIs (excluding hidden hallway junctions) as a GeoJSON `FeatureCollection`. Matches node IDs, names, disambiguated labels, and keywords. |
| `GET /api/route/` | `start`, `end`, `step_free`, `alternatives` | Returns the optimal route (`distance_m`, `estimated_time_s`, `via_label`, `steps`, `transitions`, `route` GeoJSON) plus up to `alternatives` (`0`–`4`, default `2`) distinct alternative routes. |

---

## Testing & Checks

```powershell
.\.venv\Scripts\python manage.py check
.\.venv\Scripts\python manage.py test navigator -v 2
```

---

## Configuration (Environment Variables)

| Variable | Default | Description |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | `dev-only-insecure-key-change-me` | Django secret key (override in production) |
| `DJANGO_DEBUG` | `1` | Set to `0` to disable debug mode |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated allowed hostnames |

---

## License

See [MIT License](LICENSE).
