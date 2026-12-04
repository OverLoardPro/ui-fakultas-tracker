"""
Static UI copy and display defaults for landing, wizard, and campus pages.
Buildings/zones are loaded dynamically from SQLite FloorOverlay records.
"""

MAP_CENTER = {"lng": 106.82749, "lat": -6.37029}
CAMPUS_ZOOM = 17.5
INDOOR_ZOOM = 19.5

FLOORS = [
    {"level": 3, "label": "Lantai 3", "short": "3"},
    {"level": 2, "label": "Lantai 2", "short": "2"},
    {"level": 1, "label": "Lantai 1", "short": "1"},
    {"level": 0, "label": "Lantai Dasar", "short": "G"},
]
DEFAULT_FLOOR = 1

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
        "body": "Pilih akses tanpa tangga dengan filter khusus lift.",
    },
    {
        "title": "Semua lantai",
        "body": "Pindah lantai dan gedung dengan mulus di satu peta.",
    },
]

SAMPLE_STEPS = [
    "Jalan ke Plaza Lift",
    "Naik lift ke lantai tujuan",
    "Ikuti koridor menuju ruangan tujuan",
]

WIZARD_STEPS = ["Pilih zona", "Tentukan rute", "Lihat peta"]


def get_zone(slug: str | None, zones: list[dict] | None = None) -> dict:
    pool = list(zones or [])
    if pool:
        return next((z for z in pool if z["slug"] == slug), pool[0])
    return {
        "slug": "",
        "name": "Belum ada gedung",
        "full_name": "Belum ada gedung",
        "description": "",
        "lng": MAP_CENTER["lng"],
        "lat": MAP_CENTER["lat"],
    }


def get_floor(level) -> dict:
    try:
        level_int = int(level)
    except (TypeError, ValueError):
        level_int = DEFAULT_FLOOR
    by_level = {f["level"]: f for f in FLOORS}
    return by_level.get(level_int, by_level[DEFAULT_FLOOR])
