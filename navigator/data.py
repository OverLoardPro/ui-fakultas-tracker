"""
Static UI content for the design phase.

Everything here is placeholder data so the templates can be designed and
reviewed. It will later be replaced by Django models (Zone, Floor, Node, Edge)
edited through Django Admin.
"""

# Map defaults. Centre taken from the georeferenced Zona 3 / Lantai 1 overlay
# bounds in faculty_maps/FASILKOM/groundfloor/coordinates from provider.txt.
MAP_CENTER = {"lng": 106.82749, "lat": -6.37029}
CAMPUS_ZOOM = 17.5
INDOOR_ZOOM = 19.5

# NOTE: zone coordinates other than Zona 3 are rough placeholders —
# replace them with QGIS-measured centroids.
ZONES = [
    {
        "slug": "fasilkom-new",
        "name": "Navigation",
        "full_name": "",
        "description": "Gedung baru",
        "lng": 106.82700,
        "lat": -6.36990,
    },
    {
        "slug": "Slug",
        "name": "Placeholder Text",
        "full_name": "Full Name",
        "description": "Description",
        "lng": 106.82800,
        "lat": -6.36990,
    },
\
]
DEFAULT_ZONE = ZONES[0]["slug"]

# Ordered top → bottom, the way the floor switcher shows them.
FLOORS = [
    {"level": 3, "label": "Lantai 3", "short": "3"},
    {"level": 2, "label": "Lantai 2", "short": "2"},
    {"level": 1, "label": "Lantai 1", "short": "1"},
    {"level": 0, "label": "Lantai Dasar", "short": "G"},
]
DEFAULT_FLOOR = 1

# POI quick filters (slug, label). Later driven by Node.type + display_setting.
POI_FILTERS = [
    ("lift", "Lift"),
    ("tangga", "Tangga"),
    ("toilet", "Toilet"),
    ("kantin", "Kantin"),
]

FEATURES = [
    {
        "title": "Pathfinding ruang ke ruang",
        "body": "Rute tercepat dari ruangan mana pun ke tujuanmu.",
    },
    {
        "title": "Lift & tangga terdekat",
        "body": "Pilih akses tanpa tangga atau hindari eskalator.",
    },
    {
        "title": "Semua lantai",
        "body": "Pindah lantai dan zona dengan mulus di satu peta.",
    },
]

# Shown only as a visual preview until the routing engine exists.
SAMPLE_STEPS = [
    "Jalan ke Lift 4",
    "Naik ke Lantai 3",
    "Belok kanan ke Ruang 3.14",
]

WIZARD_STEPS = ["Pilih zona", "Tentukan rute", "Lihat peta"]


def get_zone(slug):
    return next((z for z in ZONES if z["slug"] == slug), ZONES[0])


def get_floor(level):
    try:
        level = int(level)
    except (TypeError, ValueError):
        level = DEFAULT_FLOOR
    by_level = {f["level"]: f for f in FLOORS}
    return by_level.get(level, by_level[DEFAULT_FLOOR])
