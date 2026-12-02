"""Pure-Python spatial utilities for distance, local projection, and cost estimation."""
import math

EARTH_RADIUS_M = 6371008.8
WALK_SPEED_MPS = 1.4
VERTICAL_FLOOR_HEIGHT_M = 4.0
EDGE_PENALTY_S = {
    "walk": 0.0,
    "stairs": 15.0,
    "lift": 30.0,
}

# Neutral campus fallback used ONLY when SQLite has zero overlays and zero nodes.
EMPTY_DB_FALLBACK_CENTER = {"lng": 106.8275, "lat": -6.3650}
EMPTY_DB_FALLBACK_ZOOM = 16.0


def haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    """Great-circle distance in metres between two WGS84 points."""
    lon1, la1, lon2, la2 = map(math.radians, (lng1, lat1, lng2, lat2))
    dlat = la2 - la1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2.0) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlon / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def local_xy_m(lng: float, lat: float, ref_lat: float) -> tuple[float, float]:
    """Equirectangular local projection in metres around ref_lat (degrees)."""
    x = lng * 111320.0 * math.cos(math.radians(ref_lat))
    y = lat * 110540.0
    return x, y


def bearing_deg(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Bearing in degrees clockwise from north (0..360) from a=(lng, lat) to b=(lng, lat)."""
    ref_lat = (a[1] + b[1]) / 2.0
    x1, y1 = local_xy_m(a[0], a[1], ref_lat)
    x2, y2 = local_xy_m(b[0], b[1], ref_lat)
    dx = x2 - x1
    dy = y2 - y1
    return (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0


def estimate_cost_seconds(distance_m: float, edge_type: str = "walk") -> float:
    """Walking time in seconds plus fixed vertical transition penalty."""
    penalty = EDGE_PENALTY_S.get(edge_type, 0.0)
    return (distance_m / WALK_SPEED_MPS) + penalty
