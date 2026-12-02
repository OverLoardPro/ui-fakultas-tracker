# UI Fakultas Tracker — FasilkomNav

Data-driven campus & indoor waypoint navigator for Universitas Indonesia (Depok), inspired by HKUST Path Advisor.

---

## Quick Start

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py import_graph
.venv\Scripts\python manage.py runserver
```

### Web Pages

| URL | Screen |
| --- | --- |
| `/` (and `/beranda/`) | Landing page with search, floor preview, and features |
| `/mulai/` | Start wizard to select building/zone, origin/destination, and step-free option |
| `/peta/` | Campus overview map with landmark cards and facility filters |
| `/navigasi/` (and `/map/`) | Interactive indoor waypoint navigator (georeferenced PNG overlay, POI search, NetworkX routing) |
| `/admin/` | Django Admin (`FloorOverlay`, `Node`, `Edge`) |

---

## GeoJSON Data Schema & Add-and-Sync Workflow

No Python, HTML, or JavaScript edits are needed to add new floors or buildings:

1. **Place the georeferenced PNG** in `static/floorplans/<building_id>/<image_filename>`.
2. **Create a floor folder** `data/<building_id>/<floor_slug>/` with three files:
   - `meta.json`: `building_id`, `building_name`, `floor_index`, `floor_label`, `image_filename`, `corners` (4 `[lng, lat]` pairs: TL, TR, BR, BL).
   - `nodes.geojson`: GeoJSON `Point` FeatureCollection with properties:
     - `name` — display name (e.g. `"Right Stairwell"`, `"Canteen"`)
     - `type` — one of `"room"`, `"poi"`, `"stairs"`, `"lift"`
     - `keywords` — comma-separated search keywords
     - `connector_id` — **strictly for `stairs` or `lift` nodes**; shared across floors within a building to automatically link vertical shafts and mark the point of origin on each entered floor
   - `edges.geojson`: GeoJSON `LineString` FeatureCollection of walkable floor corridors (no `step_free` or `is_bidirectional` fields needed; all floor corridors are undirected and step-free, while stairs vs lift accessibility is determined by vertical connector type).
3. **(Optional) Outdoor / cross-building links:** Place explicit links in `data/outdoor/{nodes.geojson, edges.geojson, connectors.json}`.
4. **Sync into SQLite:**
   ```powershell
   .venv\Scripts\python manage.py import_graph
   ```

---

## API Reference

| Endpoint | Query Params | Description |
| --- | --- | --- |
| `GET /api/floors/` | — | Discovered `floors` and grouped `buildings` metadata (corners, bounds, centers, image URLs) |
| `GET /api/pois/` | `q`, `floor`, `building` | Searchable POIs (excluding hidden hallway junctions) as a GeoJSON `FeatureCollection` |
| `GET /api/route/` | `start`, `end`, `step_free` | Weighted shortest path with `distance_m`, `estimated_time_s`, `steps`, `transitions`, and `route` GeoJSON |
