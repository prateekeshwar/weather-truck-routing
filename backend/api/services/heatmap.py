"""Corridor heatmap: risk at points along every route, for each of the next 49 hours.

Frame h = start + h hours, where start is the departure time rounded down to
the hour. Output is GeoJSON points whose properties "0".."48" hold the risk
level (0 Low .. 4 No Travel, -1 unknown), so the map can switch frames by
changing one paint expression with no refetch.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Sequence

from api.domain.geo import Coord, resample
from api.domain.risk import Risk, assess
from api.services import analysis, weather

HOURS = 49                 # frames 0..48
STEP_MILES = 25.0
CELL_DEG = 0.2             # points closer than this (~10-14 mi) share one cell
MAX_POINTS = 160
UNKNOWN = -1


def corridor_points(
    routes: Sequence[Sequence[Coord]],
    step_miles: float = STEP_MILES,
    max_points: int = MAX_POINTS,
) -> list[Coord]:
    """Evenly spaced points along all routes, merged where routes overlap.

    If the trip is so long that the result exceeds `max_points`, the spacing
    grows until it fits (the weather batch stays a sane size).
    """
    step = step_miles
    while True:
        seen: set[tuple[int, int]] = set()
        pts: list[Coord] = []
        for coords in routes:
            for lon, lat in resample(coords, step):
                cell = (round(lon / CELL_DEG), round(lat / CELL_DEG))
                if cell not in seen:
                    seen.add(cell)
                    pts.append((lon, lat))
        if len(pts) <= max_points:
            return pts
        step *= 1.5


def _continuous_intensity(wind: float, rain: float, snow: float, risk: Risk) -> float:
    """Continuous 0..1 intensity so calm-weather wind/precip shifts stay visible on the slider."""
    if risk == Risk.NO_TRAVEL:
        return 1.0
    if risk == Risk.SEVERE:
        frac = max((wind - 45.0) / 10.0, (rain - 0.50) / 0.50, (snow - 2.0) / 1.0, 0.0)
        return round(0.80 + 0.12 * min(frac, 1.0), 3)
    if risk == Risk.HIGH:
        frac = max((wind - 35.0) / 10.0, (rain - 0.25) / 0.25, (snow - 1.0) / 1.0, 0.0)
        return round(0.62 + 0.14 * min(frac, 1.0), 3)
    if risk == Risk.MODERATE:
        frac = max((wind - 25.0) / 10.0, (rain - 0.10) / 0.15, (snow - 0.5) / 0.5, 0.0)
        return round(0.44 + 0.14 * min(frac, 1.0), 3)
    frac = max(wind / 25.0, rain / 0.10, snow / 0.5, 0.0)
    return round(0.14 + 0.20 * min(frac, 1.0), 3)


def build_heatmap(
    routes: Sequence[Sequence[Coord]],
    departure: datetime,
    load_lb: float,
    *,
    cache=None,
    hours: int = HOURS,
) -> dict:
    start = departure.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    pts = corridor_points(routes)
    series = weather.fetch_series(
        pts, start, start + timedelta(hours=hours - 1), cache=cache
    )
    base = int(start.timestamp())

    features = []
    telemetry = []
    for (lon, lat), s in zip(pts, series):
        props = {}
        point_frames = []
        for h in range(hours):
            vals = s.get(base + 3600 * h) if s else None
            if vals is None:
                props[str(h)] = UNKNOWN
                point_frames.append(None)
            else:
                risk = assess(*vals, load_lb).risk
                props[str(h)] = int(risk)
                wind, rain, snow = vals
                point_frames.append([
                    _continuous_intensity(wind, rain, snow, risk),
                    round(wind, 1),
                    round(rain, 2),
                    round(snow, 2),
                ])
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(lon, 4), round(lat, 4)]},
            "properties": props,
        })
        telemetry.append(point_frames)

    return {
        "start": start.isoformat(),
        "hours": hours,
        "point_count": len(features),
        "unknown_points": sum(1 for s in series if not s),
        "geojson": {"type": "FeatureCollection", "features": features},
        "telemetry": telemetry,
    }


def heatmap_for_trip(
    origin: dict,
    destination: dict,
    departure: datetime,
    load_lb: float,
    *,
    token: str,
    truck_factor: float = 1.0,
    cache=None,
) -> dict:
    _, _, routes = analysis.find_routes(
        origin, destination, token=token, truck_factor=truck_factor, cache=cache
    )
    return build_heatmap([r.coords for r in routes], departure, load_lb, cache=cache)