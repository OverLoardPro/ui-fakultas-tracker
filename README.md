# UI Fakultas Tracker — FasilkomNav

Campus & indoor waypoint navigator for Universitas Indonesia (Depok), inspired by HKUST Path Advisor.
**Current stage: UI design only** (placeholder data, no routing yet).

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python manage.py runserver
```

| URL | Screen |
| --- | --- |
| `/` | Landing: hero search, floor preview, features, zones |
| `/mulai/` | Start wizard: pick zone, from/to, step-free option |
| `/peta/` | Campus overview map (MapLibre) with zone list & POI filters |
| `/navigasi/` | Indoor navigator: route sidebar, floor switcher, zone tabs |

Placeholder content lives in `navigator/data.py` and will be replaced by models
(Zone, Floor, Node, Edge) managed through Django Admin.
