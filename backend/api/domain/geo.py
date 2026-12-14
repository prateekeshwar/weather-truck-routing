"""Geometry helpers. Coordinates are (lon, lat) pairs (GeoJSON / Mapbox order)."""
from __future__ import annotations

import math
from typing import Sequence

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344

Coord = tuple[float, float]  # (lon, lat)


def haversine_miles(a: Coord, b: Coord) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(h))


def cumulative_miles(coords: Sequence[Coord]) -> list[float]:
    """Distance from the start to each vertex. Result has len(coords) entries."""
    out = [0.0]
    for i in range(1, len(coords)):
        out.append(out[-1] + haversine_miles(coords[i - 1], coords[i]))
    return out


def interpolate(a: Coord, b: Coord, t: float) -> Coord:
    """Linear interpolation; fine for the short segments in a route polyline."""
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


MILES_PER_DEG_LAT = 69.0


def point_at_mile(coords: Sequence[Coord], cum: Sequence[float], mile: float) -> Coord:
    """Coordinate `mile` miles along the polyline (clamped to its ends)."""
    import bisect

    mile = min(max(mile, 0.0), cum[-1])
    j = min(max(bisect.bisect_right(cum, mile) - 1, 0), len(coords) - 2)
    seg = cum[j + 1] - cum[j]
    t = 0.0 if seg <= 0 else (mile - cum[j]) / seg
    return interpolate(coords[j], coords[j + 1], min(max(t, 0.0), 1.0))


def resample(coords: Sequence[Coord], step_miles: float) -> list[Coord]:
    """Evenly spaced points along the polyline, always including both ends."""
    cum = cumulative_miles(coords)
    total = cum[-1]
    if total <= 0 or step_miles <= 0:
        return [coords[0], coords[-1]]
    out, m = [], 0.0
    while m < total:
        out.append(point_at_mile(coords, cum, m))
        m += step_miles
    out.append(coords[-1])
    return out


def offset_point(origin: Coord, east_miles: float, north_miles: float) -> Coord:
    """Move a coordinate by a local east/north displacement (flat-earth, short range)."""
    lon, lat = origin
    dlat = north_miles / MILES_PER_DEG_LAT
    dlon = east_miles / (MILES_PER_DEG_LAT * math.cos(math.radians(lat)) * 1.0029)
    return (lon + dlon, lat + dlat)


def approx_miles(a: Coord, b: Coord) -> float:
    """Fast equirectangular distance; accurate enough for overlap checks."""
    mid_lat = math.radians((a[1] + b[1]) / 2)
    dx = (b[0] - a[0]) * math.cos(mid_lat) * 69.17
    dy = (b[1] - a[1]) * MILES_PER_DEG_LAT
    return math.hypot(dx, dy)